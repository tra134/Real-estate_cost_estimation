import { mockApi } from "./mock";
import { ApiError } from "./errors";
import type {
  Api,
  ChatMessage,
  ChatResponse,
  ListingDetail,
  ListingsQuery,
  ListingsResponse,
  MarketTrendQuery,
  OpsSummary,
  MarketTrendResponse,
  PredictRequest,
  PredictResponse,
  TrendPoint,
  WardMarket,
} from "./types";

// Empty or unset: mock data. "/" means the API is on the same origin as the page (the Docker
// image serves both), so requests go to relative paths like "/predict".
const rawApiUrl = (import.meta.env.VITE_API_URL ?? "").trim();
const baseUrl = rawApiUrl.replace(/\/+$/, "");

export const usingMock: boolean = rawApiUrl === "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(baseUrl + path, init);
  if (!res.ok) {
    let detail: string | null = null;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* body was not JSON */
    }
    const ra = Number(res.headers.get("Retry-After"));
    throw new ApiError(res.status, detail, Number.isFinite(ra) && ra > 0 ? Math.ceil(ra) : null);
  }
  return (await res.json()) as T;
}

function listingsQuery(q: ListingsQuery): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) {
    if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

// The API sends the `*_pct` fields of /market/trend and /listings/{id} as percent numbers
// (55.9 = +55,9 %); the UI formatters take fractions (0.559), like `change_28d`.
const fromPercent = (v: number | null): number | null => (v === null ? null : v / 100);

const httpApi: Api = {
  opsSummary: () => request<OpsSummary>("/ops/summary"),
  predict: (req: PredictRequest) =>
    request<PredictResponse>("/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    }),
  wards: () => request<string[]>("/wards"),
  marketWards: () => request<WardMarket[]>("/market/wards"),
  marketTrends: () => request<TrendPoint[]>("/market/trends"),
  marketTrend: (q: MarketTrendQuery) => {
    const p = new URLSearchParams();
    if (q.ward) p.set("ward", q.ward);
    if (q.property_type) p.set("property_type", q.property_type);
    p.set("interval", q.interval);
    p.set("periods", String(q.periods));
    return request<MarketTrendResponse>(`/market/trend?${p.toString()}`).then((r) => ({
      ...r,
      change: {
        ...r.change,
        first_to_last_pct: fromPercent(r.change.first_to_last_pct),
        last_period_pct: fromPercent(r.change.last_period_pct),
      },
      price_changes: {
        ...r.price_changes,
        median_change_pct: fromPercent(r.price_changes.median_change_pct),
      },
    }));
  },
  listing: (id: string) =>
    request<ListingDetail>(`/listings/${encodeURIComponent(id)}`).then((d) => ({
      ...d,
      vs_ward_pct: fromPercent(d.vs_ward_pct),
    })),
  listings: (q: ListingsQuery) => request<ListingsResponse>("/listings" + listingsQuery(q)),
  chat: (messages: ChatMessage[]) =>
    request<ChatResponse>("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages }),
    }),
};

export const api: Api = usingMock ? mockApi : httpApi;
