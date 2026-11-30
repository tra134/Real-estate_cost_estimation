import { mockApi } from "./mock";
import { ApiError } from "./errors";
import type {
  Api,
  ChatMessage,
  ChatResponse,
  ListingsQuery,
  ListingsResponse,
  PredictRequest,
  PredictResponse,
  TrendPoint,
  WardMarket,
} from "./types";

const baseUrl = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

export const usingMock: boolean = baseUrl === "";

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

const httpApi: Api = {
  predict: (req: PredictRequest) =>
    request<PredictResponse>("/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    }),
  wards: () => request<string[]>("/wards"),
  marketWards: () => request<WardMarket[]>("/market/wards"),
  marketTrends: () => request<TrendPoint[]>("/market/trends"),
  listings: (q: ListingsQuery) => request<ListingsResponse>("/listings" + listingsQuery(q)),
  chat: (messages: ChatMessage[]) =>
    request<ChatResponse>("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages }),
    }),
};

export const api: Api = usingMock ? mockApi : httpApi;
