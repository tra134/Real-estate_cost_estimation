// Synthetic data only. Deterministic: no Math.random, no crawled data.
import type {
  Api,
  ChatListing,
  ChatResponse,
  Listing,
  ListingsQuery,
  ListingsResponse,
  Comparable,
  PredictRequest,
  PredictResponse,
  PriceFactor,
  PropertyType,
  TrendPoint,
  WardMarket,
} from "./types";

// Synthetic base price per m² (million VND, houses) by ward.
const WARD_BASE: Record<string, number> = {
  "An Hải": 100,
  "An Khê": 80,
  "Bà Nà": 15,
  "Cẩm Lệ": 65,
  "Hòa Cường": 90,
  "Hòa Khánh": 45,
  "Hòa Tiến": 35,
  "Hòa Vang": 12,
  "Hòa Xuân": 40,
  "Hải Châu": 120,
  "Hải Vân": 25,
  "Liên Chiểu": 50,
  "Ngũ Hành Sơn": 85,
  "Sơn Trà": 105,
  "Thanh Khê": 95,
};

const TYPE_MULT: Record<PropertyType, number> = {
  house: 1,
  apartment: 0.75,
  land: 0.6,
  villa: 1.3,
  shophouse: 1.5,
};

const TYPES = Object.keys(TYPE_MULT) as PropertyType[];
const WARDS = Object.keys(WARD_BASE);
const CITY_AVG = 60; // million VND per m², reference level for the factor breakdown
const M = 1_000_000;

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) / 4294967295; // 0..1
}

const LEGAL_MULT: Record<string, number> = {
  so_do: 1,
  so_hong: 1,
  so_chung: 0.93,
  hdmb: 0.88,
  dang_cho_so: 0.85,
  other: 0.8,
};

function ppm2(ward: string, type: PropertyType): number {
  const base = WARD_BASE[ward] ?? 40;
  return base * TYPE_MULT[type] * M;
}

const TYPE_NAME: Record<PropertyType, string> = {
  house: "Nhà",
  apartment: "Căn hộ",
  land: "Đất",
  villa: "Biệt thự",
  shophouse: "Shophouse",
};

function predict(req: PredictRequest): PredictResponse {
  const key = JSON.stringify(req);
  const mult = TYPE_MULT[req.property_type];
  const area = req.area_m2;
  const baseline = CITY_AVG * mult * M * area;

  const wardEffect = (ppm2(req.ward_new, req.property_type) - CITY_AVG * mult * M) * area;
  let price = baseline + wardEffect;
  const factors: PriceFactor[] = [{ name: "Khu vực", effect_vnd: wardEffect }];

  const apply = (name: string, factor: number) => {
    const effect = price * (factor - 1);
    price += effect;
    if (Math.abs(effect) > 0) factors.push({ name, effect_vnd: effect });
  };

  apply("Diện tích", area > 150 ? 0.94 : area < 50 ? 1.04 : 1);
  if (req.frontage_m) apply("Mặt tiền", 1 + Math.min(req.frontage_m - 5, 10) * 0.012);
  if (req.road_width_m) apply("Đường", 1 + Math.min(req.road_width_m - 6, 20) * 0.01);
  if (req.floors) apply("Số tầng", 1 + (req.floors - 2) * 0.03);
  if (req.bedrooms) apply("Phòng ngủ", 1 + (req.bedrooms - 2) * 0.015);
  if (req.legal_status) apply("Pháp lý", LEGAL_MULT[req.legal_status] ?? 1);
  if (req.street) apply("Đường phố", 1 + (hash(req.street.toLowerCase()) - 0.5) * 0.1);

  price = Math.round(price / 1e6) * 1e6;
  const spread = 0.1 + hash(key) * 0.05;
  const comparables: Comparable[] = Array.from({ length: 5 }, (_, i) => {
    const f = 0.85 + hash(key + "c" + i) * 0.3;
    const a = Math.round(area * (0.8 + hash(key + "a" + i) * 0.4));
    const day = 1 + Math.floor(hash(key + "d" + i) * 16);
    return {
      listing_id: `mau-${i + 1}`,
      source_url: "#",
      title: `${TYPE_NAME[req.property_type]} ${a} m² tại ${req.ward_new} (mẫu)`,
      property_type: req.property_type,
      ward_new: req.ward_new,
      area_m2: a,
      price_vnd: Math.round((price / area) * f * a / 1e6) * 1e6,
      first_seen_at: `2026-11-${String(day).padStart(2, "0")}`,
    };
  });

  return {
    price_vnd: price,
    interval_low_vnd: Math.round((price * (1 - spread)) / 1e6) * 1e6,
    interval_high_vnd: Math.round((price * (1 + spread)) / 1e6) * 1e6,
    interval_level: 0.8,
    price_per_m2_vnd: Math.round(price / area),
    model_version: "mau-0.0",
    factors: factors.sort((a, b) => Math.abs(b.effect_vnd) - Math.abs(a.effect_vnd)),
    comparables,
  };
}

// Weekly dates ending 2026-11-16, 12 points.
const END = Date.UTC(2026, 10, 16);
const DATES = Array.from({ length: 12 }, (_, i) =>
  new Date(END - (11 - i) * 7 * 86400000).toISOString().slice(0, 10),
);

function trendValue(type: PropertyType, i: number): number {
  const drift = 1 + (hash("drift" + type) - 0.3) * 0.004 * i;
  const noise = 1 + (hash(type + i) - 0.5) * 0.02;
  return Math.round((ppm2("Hải Châu", type) * 0.55 * drift * noise) / 1e5) * 1e5;
}

function marketWards(): WardMarket[] {
  const rows: WardMarket[] = [];
  for (const w of WARDS) {
    for (const t of TYPES) {
      const k = w + t;
      rows.push({
        ward_new: w,
        property_type: t,
        listings: 3 + Math.floor(hash(k + "n") * 120),
        median_price_per_m2_vnd: Math.round((ppm2(w, t) * (0.95 + hash(k) * 0.1)) / 1e5) * 1e5,
        change_28d: hash(k + "x") < 0.08 ? null : Math.round((hash(k + "c") * 0.12 - 0.05) * 1000) / 1000,
      });
    }
  }
  return rows;
}

function marketTrends(): TrendPoint[] {
  return TYPES.flatMap((t) =>
    DATES.map((date, i) => ({
      date,
      property_type: t,
      median_price_per_m2_vnd: trendValue(t, i),
      listings: 200 + Math.floor(hash(t + "l" + i) * 150),
    })),
  );
}

const wait = (): Promise<void> => new Promise((r) => setTimeout(r, 300 + (Date.now() % 200)));

function chatReply(question: string): ChatResponse {
  const ward = WARDS.find((w) => question.toLowerCase().includes(w.toLowerCase())) ?? "Hải Châu";
  const listings: ChatListing[] = [0, 1, 2].map((i) => {
    const a = 50 + Math.floor(hash(question + "a" + i) * 80);
    const f = 0.85 + hash(question + "p" + i) * 0.3;
    return {
      listing_id: `mau:${i + 1}`,
      title: `Nhà ${a} m² tại ${ward} (mẫu)`,
      ward_new: ward,
      property_type: "house",
      price_vnd: Math.round((ppm2(ward, "house") * f * a) / 1e6) * 1e6,
      area_m2: a,
      source_url: "#",
    };
  });
  return {
    answer:
      `Có ${listings.length} tin mẫu ở ${ward}:\n` +
      listings.map((l) => `- ${l.title} [${l.listing_id}]`).join("\n"),
    mode: "offline",
    model: null,
    listing_ids: listings.map((l) => l.listing_id),
    listings,
    notice: null,
  };
}

const STREETS = ["Nguyễn Văn Linh", "Điện Biên Phủ", "Võ Nguyên Giáp", "Ngô Quyền", "Lê Duẩn", "Nguyễn Hữu Thọ", "Trường Chinh", "Hồ Nghinh", "Phạm Văn Đồng", "Tôn Đức Thắng"];

function makeListings(): Listing[] {
  return Array.from({ length: 40 }, (_, i) => {
    const k = "ls" + i;
    const type = TYPES[Math.floor(hash(k + "t") * TYPES.length)];
    const ward = WARDS[Math.floor(hash(k + "w") * WARDS.length)];
    const area = type === "apartment" ? 45 + Math.floor(hash(k + "a") * 70) : 50 + Math.floor(hash(k + "a") * 150);
    const f = 0.85 + hash(k + "p") * 0.3;
    const ppm = Math.round((ppm2(ward, type) * f) / 1e5) * 1e5;
    const price = Math.round((ppm * area) / 1e7) * 1e7;
    const street = STREETS[Math.floor(hash(k + "s") * STREETS.length)];
    const source = i % 3 === 0 ? "muaban" : "mogi";
    const day = 28 - Math.floor(i / 3);
    return {
      listing_id: `mau-ls-${i + 1}`,
      source,
      source_url: source === "mogi" ? "https://mogi.vn/" : "https://muaban.net/",
      title: `${TYPE_NAME[type]} ${area} m² đường ${street}, ${ward} (mẫu)`,
      property_type: type,
      price_vnd: hash(k + "n") < 0.05 ? null : price,
      area_m2: area,
      price_per_m2_vnd: ppm,
      bedrooms: type === "land" ? null : 1 + Math.floor(hash(k + "b") * 5),
      floors: type === "house" || type === "villa" || type === "shophouse" ? 1 + Math.floor(hash(k + "f") * 4) : null,
      ward_new: ward,
      street,
      address: `Đường ${street}, ${ward}, Đà Nẵng`,
      first_seen_at: `2026-11-${String(Math.max(1, day)).padStart(2, "0")}T08:00:00`,
      image_url: null,
      image_urls: [],
    };
  });
}

function listings(q: ListingsQuery): ListingsResponse {
  let rows = makeListings().filter(
    (l) =>
      (!q.property_type || l.property_type === q.property_type) &&
      (!q.ward || l.ward_new === q.ward) &&
      (q.min_price_vnd === undefined || (l.price_vnd !== null && l.price_vnd >= q.min_price_vnd)) &&
      (q.max_price_vnd === undefined || (l.price_vnd !== null && l.price_vnd <= q.max_price_vnd)),
  );
  if (q.sort === "price_asc") rows = rows.sort((a, b) => (a.price_vnd ?? Infinity) - (b.price_vnd ?? Infinity));
  else if (q.sort === "price_desc") rows = rows.sort((a, b) => (b.price_vnd ?? -1) - (a.price_vnd ?? -1));
  else rows = rows.sort((a, b) => b.first_seen_at.localeCompare(a.first_seen_at));
  const off = q.offset ?? 0;
  return { total: rows.length, items: rows.slice(off, off + Math.min(q.limit ?? 12, 48)) };
}

export const mockApi: Api = {
  async listings(q) {
    await wait();
    return listings(q);
  },
  async chat(messages) {
    await wait();
    const last = messages[messages.length - 1];
    return chatReply(last ? last.content : "");
  },
  async predict(req) {
    await wait();
    return predict(req);
  },
  async wards() {
    await wait();
    return [...WARDS].sort((a, b) => a.localeCompare(b, "vi"));
  },
  async marketWards() {
    await wait();
    return marketWards();
  },
  async marketTrends() {
    await wait();
    return marketTrends();
  },
};
