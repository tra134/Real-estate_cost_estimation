// k6 check that the rate limiter works. Short (about 30 s) and light.
// Run against a server started WITH the limits (the defaults, or small values to be quick):
//   DNPRICE_RATE_LIMIT_DEFAULT=60 DNPRICE_RATE_LIMIT_CHAT=10 dn serve
//   k6 run -e BASE_URL=http://127.0.0.1:8000 tests/load/rate_limit.js
// Do not use it with the limits at 0: then there is nothing to see.
import http from "k6/http";
import { check, sleep } from "k6";
import { Counter } from "k6/metrics";

const BASE = __ENV.BASE_URL || "http://127.0.0.1:8000";
const JSON_HEADERS = { headers: { "Content-Type": "application/json" } };

const limited = new Counter("rate_limited_429");
const healthz_limited = new Counter("healthz_429");

export const options = {
  scenarios: {
    // One IP sending as fast as it can: the default bucket must run dry.
    hammer_wards: { executor: "constant-vus", vus: 5, duration: "15s", exec: "hammerWards" },
    // A few chats in a row: the (smaller) chat bucket must run dry.
    hammer_chat: { executor: "constant-vus", vus: 2, duration: "15s", exec: "hammerChat" },
    // Liveness probes must never be limited.
    probe_health: { executor: "constant-vus", vus: 1, duration: "15s", exec: "probeHealth" },
  },
  thresholds: {
    rate_limited_429: ["count>0"],
    healthz_429: ["count==0"],
    "checks{check:429 has Retry-After}": ["rate==1"],
    "checks{check:429 has Vietnamese message}": ["rate==1"],
  },
};

function check429(r) {
  limited.add(1);
  check(r, {
    "429 has Retry-After": (x) => Number(x.headers["Retry-After"]) >= 1,
    "429 has Vietnamese message": (x) => String(x.json("detail")).includes("quá nhanh"),
  });
}

export function hammerWards() {
  const r = http.get(`${BASE}/wards`, { tags: { endpoint: "wards" } });
  if (r.status === 429) check429(r);
  else check(r, { "wards 200 or 429": (x) => x.status === 200 });
}

export function hammerChat() {
  const msg = { messages: [{ role: "user", content: "Giá nhà ở Hải Châu khoảng bao nhiêu?" }] };
  const r = http.post(`${BASE}/chat`, JSON.stringify(msg), {
    ...JSON_HEADERS,
    tags: { endpoint: "chat" },
    timeout: "10s",
  });
  if (r.status === 429) check429(r);
  else check(r, { "chat 200 or 429": (x) => x.status === 200 });
}

export function probeHealth() {
  const r = http.get(`${BASE}/healthz`, { tags: { endpoint: "healthz" } });
  if (r.status === 429) healthz_limited.add(1);
  check(r, { "healthz 200": (x) => x.status === 200 });
  sleep(0.1);
}
