// k6 load test for the local FastAPI service (`dn serve`).
// Kept small on purpose: the laptop is also the crawl server.
//
// All k6 traffic comes from one IP, so the per-client rate limit would turn most of it into
// 429s. Start the server with the limits off for this script:
//   DNPRICE_RATE_LIMIT_DEFAULT=0 DNPRICE_RATE_LIMIT_CHAT=0 dn serve
//   k6 run -e BASE_URL=http://127.0.0.1:8000 tests/load/api_smoke.js
// To test the limiter itself, use tests/load/rate_limit.js against a server with limits ON.
import http from "k6/http";
import { check, group, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://127.0.0.1:8000";
const JSON_HEADERS = { headers: { "Content-Type": "application/json" } };

export const options = {
  stages: [
    { duration: "15s", target: 10 },
    { duration: "30s", target: 20 },
    { duration: "15s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    "http_req_duration{endpoint:read}": ["p(95)<300"],
    "http_req_duration{endpoint:predict}": ["p(95)<500"],
    "http_req_duration{endpoint:chat}": ["p(95)<1500"],
  },
};

const TYPES = ["house", "apartment", "land"];

export function setup() {
  const res = http.get(`${BASE}/wards`);
  const body = res.json();
  const wards = Array.isArray(body) ? body : body.wards || [];
  return { wards: wards.map((w) => (typeof w === "string" ? w : w.ward_new || w.name)) };
}

export default function (data) {
  const wards = data.wards.length ? data.wards : ["Hải Châu"];
  const ward = wards[Math.floor(Math.random() * wards.length)];

  group("read", () => {
    for (const path of ["/healthz", "/wards", "/market/wards", "/market/trends"]) {
      const r = http.get(`${BASE}${path}`, { tags: { endpoint: "read" } });
      check(r, { [`${path} 200`]: (x) => x.status === 200 });
    }
  });

  group("predict", () => {
    const payload = {
      property_type: TYPES[Math.floor(Math.random() * TYPES.length)],
      ward_new: ward,
      area_m2: 40 + Math.floor(Math.random() * 160),
      road_width_m: 5,
      floors: 2,
      legal_status: "so_hong",
    };
    const r = http.post(`${BASE}/predict`, JSON.stringify(payload), {
      ...JSON_HEADERS,
      tags: { endpoint: "predict" },
    });
    check(r, { "predict 200": (x) => x.status === 200 });
  });

  // One chat in five iterations: chat is the heaviest call.
  if (Math.random() < 0.2) {
    group("chat", () => {
      const msg = { messages: [{ role: "user", content: `Giá nhà ở ${ward} khoảng bao nhiêu?` }] };
      const r = http.post(`${BASE}/chat`, JSON.stringify(msg), {
        ...JSON_HEADERS,
        tags: { endpoint: "chat" },
        timeout: "10s",
      });
      check(r, { "chat 200": (x) => x.status === 200 });
    });
  }

  sleep(1);
}
