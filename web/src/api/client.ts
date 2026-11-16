import { mockApi } from "./mock";
import type { Api, ChatMessage, ChatResponse, PredictRequest, PredictResponse, TrendPoint, WardMarket } from "./types";

const baseUrl = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

export const usingMock: boolean = baseUrl === "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(baseUrl + path, init);
  if (!res.ok) throw new Error(`Lỗi ${res.status} khi gọi ${path}`);
  return (await res.json()) as T;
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
  chat: (messages: ChatMessage[]) =>
    request<ChatResponse>("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages }),
    }),
};

export const api: Api = usingMock ? mockApi : httpApi;
