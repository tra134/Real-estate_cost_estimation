// Synthetic data only. Deterministic: no Math.random, no crawled data.
import type {
  Api,
  ChatListing,
  ChatResponse,
  Listing,
  ListingDetail,
  ListingsQuery,
  ListingsResponse,
  Comparable,
  MarketTrendQuery,
  MarketTrendResponse,
  CrawlDay,
  LiveErrorDay,
  OpsSummary,
  OtherSource,
  PricePoint,
  PredictRequest,
  PredictResponse,
  PriceFactor,
  PropertyType,
  TrendPoint,
  WardMarket,
} from "./types";
import { ApiError } from "./errors";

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
      price_per_m2_vnd: Math.round((price / area) * f),
      similarity: Math.round((0.95 - i * 0.08) * 1000) / 1000,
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
    comparable_level: "ward_type",
    comparable_count: 24,
    neighbour_count: 10,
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

// Small deterministic placeholder pictures (inline SVG), so the gallery can be exercised offline.
function mockImage(i: number, n: number): string {
  const hue = Math.floor(hash("img" + i + "-" + n) * 360);
  const svg =
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 120">' +
    '<rect width="160" height="120" fill="hsl(' + hue + ',55%,82%)"/>' +
    '<rect y="92" width="160" height="28" fill="hsl(' + ((hue + 40) % 360) + ',40%,62%)"/>' +
    '<path d="M30 92V54l30-24 30 24v38z" fill="hsl(' + hue + ',45%,96%)" stroke="hsl(' + hue + ',50%,30%)" stroke-width="3"/>' +
    '<rect x="54" y="64" width="14" height="28" fill="hsl(' + hue + ',50%,35%)"/>' +
    '<text x="150" y="112" font-size="6" text-anchor="end" fill="#fff">ảnh mẫu ' + (n + 1) + '</text></svg>';
  return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
}

function makeListing(i: number): Listing {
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
      image_url: i % 2 === 0 ? mockImage(i, 0) : null,
      image_urls: i % 2 === 0 ? [0, 1, 2, 3].map((n) => mockImage(i, n)) : [],
    };
}

function makeListings(): Listing[] {
  return Array.from({ length: 40 }, (_, i) => makeListing(i));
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

// Ward -> how thin the data is (listings per period); thin wards show the "low data" state.
const THIN_WARDS: Record<string, number> = { "Bà Nà": 1.2, "Hòa Vang": 2.5, "Hải Vân": 3 };

function trendSeries(ward: string | null, type: PropertyType | null, interval: "day" | "week" | "month", periods: number) {
  const step = interval === "week" ? 7 : 1;
  const end = interval === "week" ? Date.UTC(2026, 10, 16) : Date.UTC(2026, 10, 30);
  const periodStart = (i: number): string =>
    interval === "month"
      ? new Date(Date.UTC(2026, 10 - (periods - 1 - i), 1)).toISOString().slice(0, 10)
      : new Date(end - (periods - 1 - i) * step * 86400000).toISOString().slice(0, 10);
  const base = ward ? (WARD_BASE[ward] ?? 40) : CITY_AVG;
  const mult = type ? TYPE_MULT[type] : 1;
  const thin = ward ? (THIN_WARDS[ward] ?? 0) : 0;
  const key = (ward ?? "city") + (type ?? "all") + interval;
  const drift = (hash(key + "drift") - 0.35) * (interval === "week" ? 0.012 : 0.002);
  const perPeriod = interval === "month" ? 100 : interval === "week" ? 24 : 4;
  return Array.from({ length: periods }, (_, i) => {
    const date = periodStart(i);
    const count = thin
      ? Math.floor(hash(key + "n" + i) * thin * (interval === "month" ? 12 : interval === "week" ? 3 : 1))
      : Math.round(perPeriod * (0.6 + hash(key + "n" + i) * 0.9) * (ward ? 0.5 + base / 160 : 6));
    const noise = 1 + (hash(key + "v" + i) - 0.5) * (thin ? 0.08 : 0.03);
    const median = count === 0 ? null : Math.round((base * mult * M * (1 + drift * i) * noise) / 1e5) * 1e5;
    return {
      period_start: date,
      median_price_per_m2_vnd: median,
      listing_count: count,
      low_data: count < 5,
      partial: i === periods - 1,
      backlog: i === 0 && !thin,
    };
  });
}

function pctChange(a: number | null | undefined, b: number | null | undefined): number | null {
  return a == null || b == null || a === 0 ? null : Math.round(((b - a) / a) * 1000) / 1000;
}

function marketTrend(q: MarketTrendQuery): MarketTrendResponse {
  if (q.ward && !WARDS.includes(q.ward)) throw new ApiError(422, "Phường không hợp lệ.", null);
  const ward = q.ward || null;
  const type = q.property_type ?? null;
  const points = trendSeries(ward, type, q.interval, q.periods);
  const city_points = ward ? trendSeries(null, type, q.interval, q.periods) : points;
  const withData = points.filter((p) => p.median_price_per_m2_vnd !== null);
  const stable = withData.filter((p) => !p.partial && !p.backlog);
  const last = stable[stable.length - 1];
  const prev = stable[stable.length - 2];
  const tracked = Math.round(points.reduce((s, p) => s + p.listing_count, 0) * 0.18);
  const noChanges = ward !== null && ward in THIN_WARDS;
  const up = noChanges ? 0 : Math.round(tracked * (0.3 + hash((ward ?? "c") + "up") * 0.2));
  const down = noChanges ? 0 : Math.round(tracked * (0.15 + hash((ward ?? "c") + "dn") * 0.15));
  const lowData = withData.length < Math.ceil(q.periods / 2) || (points.some((p) => p.low_data) && tracked < 6);
  return {
    ward,
    property_type: type,
    interval: q.interval,
    points,
    city_points,
    change: {
      first_to_last_pct: pctChange(stable[0]?.median_price_per_m2_vnd, last?.median_price_per_m2_vnd),
      last_period_pct: pctChange(prev?.median_price_per_m2_vnd, last?.median_price_per_m2_vnd),
      periods_with_data: stable.length,
    },
    price_changes: {
      listings_tracked: tracked,
      up,
      down,
      median_change_pct: tracked === 0 || noChanges ? null : Math.round((hash((ward ?? "c") + "med") * 0.08 - 0.03) * 1000) / 1000,
    },
    low_data: lowData,
    note: lowData ? "Dữ liệu còn ít, xu hướng chỉ mang tính tham khảo." : null,
  };
}

const MOCK_DIRECTIONS = ["Đông", "Tây", "Nam", "Bắc", "Đông Nam", "Tây Bắc", "Đông Bắc", "Tây Nam"];
const MOCK_LEGAL = ["so_do", "so_hong", "so_chung"];
const OLD_WARDS = ["Thạch Thang", "Hòa Thuận Đông", "Phước Ninh", "Mỹ An", "An Hải Bắc", "Thọ Quang"];

function listingDetail(id: string): ListingDetail {
  // Ids from the chat mock ("mau:1") and comparables ("mau-1") map onto the same 40 mock listings.
  const found = makeListings().find((l) => l.listing_id === id);
  const num = /^mau[:-](?:ls-)?(\d+)$/.exec(id);
  const base = found ?? (num ? makeListing((Number(num[1]) - 1 + 40) % 40) : null);
  if (!base) throw new ApiError(404, "Không tìm thấy tin rao.", null);
  const k = "dt" + base.listing_id;
  const isLand = base.property_type === "land";
  const wardMedian = base.ward_new && base.property_type ? ppm2(base.ward_new, base.property_type) : null;
  const vs = wardMedian && base.price_per_m2_vnd ? Math.round((base.price_per_m2_vnd / wardMedian - 1) * 1000) / 1000 : null;
  const seen = Date.parse(base.first_seen_at);
  const days = 3 + Math.floor(hash(k + "d") * 40);
  const history: PricePoint[] = [{ date: base.first_seen_at.slice(0, 10), price_vnd: base.price_vnd }];
  if (base.price_vnd && hash(k + "h") < 0.6) {
    const steps = 1 + Math.floor(hash(k + "hs") * 2);
    for (let s = 1; s <= steps; s++) {
      const d = new Date(seen + s * 6 * 86400000).toISOString().slice(0, 10);
      const f = 1 - s * (0.02 + hash(k + "hp" + s) * 0.03) * (hash(k + "hu") < 0.8 ? 1 : -1);
      history.push({ date: d, price_vnd: Math.round((base.price_vnd * f) / 1e7) * 1e7 });
    }
  }
  const other: OtherSource[] =
    hash(k + "o") < 0.4
      ? [
          {
            listing_id: `${base.source === "mogi" ? "muaban" : "mogi"}:${base.listing_id}`,
            source: base.source === "mogi" ? "muaban" : "mogi",
            source_url: base.source === "mogi" ? "https://muaban.net/" : "https://mogi.vn/",
            price_vnd: base.price_vnd ? Math.round((base.price_vnd * 0.98) / 1e7) * 1e7 : null,
          },
        ]
      : [];
  return {
    ...base,
    bathrooms: isLand ? null : 1 + Math.floor(hash(k + "ba") * 4),
    frontage_m: hash(k + "fm") < 0.15 ? null : 4 + Math.floor(hash(k + "fr") * 80) / 10,
    road_width_m: hash(k + "rw") < 0.2 ? null : 3 + Math.floor(hash(k + "rd") * 12),
    direction: hash(k + "di") < 0.25 ? null : MOCK_DIRECTIONS[Math.floor(hash(k + "dr") * MOCK_DIRECTIONS.length)],
    legal_status: hash(k + "lg") < 0.15 ? null : MOCK_LEGAL[Math.floor(hash(k + "lgs") * MOCK_LEGAL.length)],
    ward_old: hash(k + "wo") < 0.3 ? null : OLD_WARDS[Math.floor(hash(k + "wd") * OLD_WARDS.length)],
    posted_at: hash(k + "pa") < 0.2 ? null : new Date(seen - 2 * 86400000).toISOString().slice(0, 10),
    last_seen_at: "2026-11-29",
    days_observed: days,
    price_history: history,
    ward_median_price_per_m2_vnd: wardMedian,
    vs_ward_pct: vs,
    other_sources: other,
  };
}

function opsSummary(): OpsSummary {
  const end = Date.UTC(2026, 11, 10);
  const iso = (offset: number) => new Date(end - offset * 86400000).toISOString().slice(0, 10);
  const errors = Array.from({ length: 30 }, (_, i) => {
    const wobble = Math.sin(i * 1.3) * 0.04 + (i > 22 ? (i - 22) * 0.012 : 0);
    return 0.2 + wobble;
  });
  const live_error: LiveErrorDay[] = errors.map((m, i) => {
    const window = errors.slice(Math.max(0, i - 6), i + 1);
    const rolling = window.reduce((a, b) => a + b, 0) / window.length;
    const missing = i % 11 === 5;
    return {
      ds: iso(29 - i),
      daily: missing ? null : { n: 6 + (i % 5), mdape: m, ppe10: 0.3, ppe20: 0.55 - (m - 0.2) },
      rolling: { n: 45, mdape: rolling, ppe10: 0.3, ppe20: 0.55 - (rolling - 0.2) },
    };
  });
  const states: CrawlDay["state"][] = ["ok", "ok", "failed", "ok", "incomplete", "ok", "ok"];
  const days: CrawlDay[] = states.map((state, i) => ({
    ds: iso(6 - i),
    state,
    status: state === "failed" ? 1 : state === "ok" ? 0 : null,
    new: state === "ok" ? 4 + i : 0,
    bronze_missing: [],
    sources: state === "ok" ? ({ mogi: { discovered: 40, new: 2, fetched: 20 }, muaban: { discovered: 90, new: 2 + i, fetched: 600 } } as CrawlDay["sources"]) : {},
  }));
  return {
    generated_at: `${iso(0)}T21:30:00+00:00`,
    crawl: { new_last_7: days.reduce((a, d) => a + d.new, 0), warnings: [], latest_problem: false, days },
    live_error,
    monitor: {
      ds: iso(0),
      retrain_requested: false,
      alerts: [
        {
          rule: "coverage_out_of_range",
          severity: "warning",
          message: "Độ phủ khoảng tin cậy 28 ngày 79,0% nằm ngoài 85%-95%: cần hiệu chỉnh lại.",
        },
      ],
    },
    champion: { version: "2026-12-01-ridge", mdape: 0.2, ppe20: 0.55, coverage90: 0.9 },
    silver: {
      rows: { listings_current: 871, listing_versions: 1020, property_clusters: 871 },
      last_build_ds: iso(0),
      last_built_at: `${iso(0)}T14:05:00+00:00`,
    },
  };
}

export const mockApi: Api = {
  async marketTrend(q) {
    await wait();
    return marketTrend(q);
  },
  async listing(id) {
    await wait();
    return listingDetail(id);
  },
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
  async opsSummary() {
    await wait();
    return opsSummary();
  },
  async marketTrends() {
    await wait();
    return marketTrends();
  },
};
