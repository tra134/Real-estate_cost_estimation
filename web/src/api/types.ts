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

export interface Api {
  listings(q: ListingsQuery): Promise<ListingsResponse>;
  predict(req: PredictRequest): Promise<PredictResponse>;
  wards(): Promise<string[]>;
  marketWards(): Promise<WardMarket[]>;
  marketTrends(): Promise<TrendPoint[]>;
  chat(messages: ChatMessage[]): Promise<ChatResponse>;
}
