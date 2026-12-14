// Contract for the future FastAPI service (plan.md §8). Keep in sync with the backend.

export type PropertyType = "house" | "apartment" | "land" | "villa" | "shophouse";

export type LegalStatus = "so_do" | "so_hong" | "so_chung" | "hdmb" | "dang_cho_so" | "other";

export interface PredictRequest {
  property_type: PropertyType;
  ward_new: string;
  area_m2: number;
  street?: string;
  frontage_m?: number;
  road_width_m?: number;
  floors?: number;
  bedrooms?: number;
  legal_status?: LegalStatus;
}

export interface PriceFactor {
  name: string; // human-readable, e.g. "Diện tích"
  effect_vnd: number; // signed contribution to the estimate
}

export interface Comparable {
  listing_id: string;
  source_url: string;
  title: string;
  property_type: PropertyType;
  ward_new: string;
  area_m2: number;
  price_vnd: number;
  price_per_m2_vnd: number;
  similarity: number; // 1 = identical on every compared field
  first_seen_at: string; // ISO date
}

export interface PredictResponse {
  price_vnd: number; // median estimate
  interval_low_vnd: number;
  interval_high_vnd: number;
  interval_level: number; // e.g. 0.8 for an 80% interval
  price_per_m2_vnd: number;
  model_version: string;
  factors: PriceFactor[];
  comparables: Comparable[];
  comparable_level: "ward_type" | "city_type" | "city_all";
  comparable_count: number; // listings in the pool the interval comes from
  neighbour_count: number; // nearest listings the price comes from
}

export interface WardMarket {
  ward_new: string;
  property_type: PropertyType;
  listings: number;
  median_price_per_m2_vnd: number;
  change_28d: number | null; // relative change of the median vs 28 days earlier
}

export interface TrendPoint {
  date: string; // ISO date, weekly
  property_type: PropertyType;
  median_price_per_m2_vnd: number;
  listings: number;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatListing {
  listing_id: string;
  title: string;
  ward_new: string | null;
  property_type: string | null;
  price_vnd: number | null;
  area_m2: number | null;
  source_url: string | null;
}

export interface ChatResponse {
  answer: string;
  mode: "llm" | "offline";
  model: string | null;
  listing_ids: string[];
  listings: ChatListing[];
  notice: string | null;
}

export type ListingSort = "newest" | "price_asc" | "price_desc";

export interface Listing {
  listing_id: string;
  source: string; // "mogi" | "muaban"
  source_url: string;
  title: string;
  property_type: PropertyType | null;
  price_vnd: number | null;
  area_m2: number | null;
  price_per_m2_vnd: number | null;
  bedrooms: number | null;
  floors: number | null;
  ward_new: string | null;
  street: string | null;
  address: string | null;
  first_seen_at: string; // ISO date or datetime
  image_url: string | null;
  image_urls: string[];
}

export interface ListingsQuery {
  property_type?: PropertyType;
  ward?: string;
  min_price_vnd?: number;
  max_price_vnd?: number;
  sort?: ListingSort;
  limit?: number; // default 12, max 48
  offset?: number;
}

export interface ListingsResponse {
  total: number;
  items: Listing[];
}

export type TrendInterval = "day" | "week" | "month";

export interface TrendPeriod {
  period_start: string; // ISO date
  median_price_per_m2_vnd: number | null;
  listing_count: number;
  low_data: boolean; // fewer than 5 listings in the period
  partial: boolean; // current, still incomplete period (excluded from `change`)
  backlog: boolean; // period of the first bulk crawl: first_seen is left-censored (excluded from `change`)
}

export interface MarketTrendQuery {
  ward?: string; // empty / omitted = whole city
  property_type?: PropertyType;
  interval: TrendInterval;
  periods: number;
}

// All *_pct fields are fractions (0.042 = +4.2%), like WardMarket.change_28d.
export interface MarketTrendResponse {
  ward: string | null;
  property_type: PropertyType | null;
  interval: TrendInterval;
  points: TrendPeriod[];
  city_points: TrendPeriod[];
  change: {
    first_to_last_pct: number | null;
    last_period_pct: number | null;
    periods_with_data: number;
  };
  price_changes: {
    listings_tracked: number;
    up: number;
    down: number;
    median_change_pct: number | null;
  };
  low_data: boolean;
  note: string | null;
}

export interface PricePoint {
  date: string;
  price_vnd: number | null;
}

export interface OtherSource {
  listing_id: string;
  source: string;
  source_url: string;
  price_vnd: number | null;
}

export interface ListingDetail extends Listing {
  bathrooms: number | null;
  frontage_m: number | null;
  road_width_m: number | null;
  direction: string | null;
  legal_status: string | null;
  ward_old: string | null;
  posted_at: string | null;
  last_seen_at: string | null;
  days_observed: number | null;
  price_history: PricePoint[];
  ward_median_price_per_m2_vnd: number | null;
  vs_ward_pct: number | null; // fraction: 0.12 = 12% above the ward median
  other_sources: OtherSource[];
}

export interface LiveMetrics {
  n: number;
  mdape: number; // fraction: 0.22 = 22 %
  ppe10: number;
  ppe20: number;
}

export interface LiveErrorDay {
  ds: string;
  daily: LiveMetrics | null; // null: no live listings scored that day
  rolling: LiveMetrics | null; // trailing 7 days, pooled
}

export type CrawlState = "ok" | "failed" | "incomplete" | "missed" | "running" | "pending";

export interface CrawlDay {
  ds: string;
  state: CrawlState;
  status: number | null;
  new: number;
  bronze_missing: string[];
  sources: Record<string, { discovered: number; new: number; fetched: number }>;
}

export interface OpsAlert {
  rule: string;
  severity: "info" | "warning" | "retrain";
  message: string;
}

export interface OpsSummary {
  generated_at: string;
  crawl: { new_last_7: number; warnings: string[]; latest_problem: boolean; days: CrawlDay[] };
  live_error: LiveErrorDay[];
  monitor: { ds: string; alerts: OpsAlert[]; retrain_requested: boolean } | null;
  champion: { version: string; mdape: number | null; ppe20: number | null; coverage90: number | null } | null;
  silver: {
    rows: Record<string, number | null>;
    last_build_ds: string | null;
    last_built_at: string | null;
  };
}

export interface Api {
  opsSummary(): Promise<OpsSummary>;
  marketTrend(q: MarketTrendQuery): Promise<MarketTrendResponse>;
  listing(id: string): Promise<ListingDetail>;
  listings(q: ListingsQuery): Promise<ListingsResponse>;
  predict(req: PredictRequest): Promise<PredictResponse>;
  wards(): Promise<string[]>;
  marketWards(): Promise<WardMarket[]>;
  marketTrends(): Promise<TrendPoint[]>;
  chat(messages: ChatMessage[]): Promise<ChatResponse>;
}
