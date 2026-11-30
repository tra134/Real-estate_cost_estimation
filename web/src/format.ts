import type { LegalStatus, PropertyType } from "./api/types";

export const TYPE_LABEL: Record<PropertyType, string> = {
  house: "Nhà",
  apartment: "Căn hộ",
  land: "Đất",
  villa: "Biệt thự",
  shophouse: "Shophouse",
};

export const LEGAL_LABEL: Record<LegalStatus, string> = {
  so_do: "Sổ đỏ",
  so_hong: "Sổ hồng",
  so_chung: "Sổ chung",
  hdmb: "Hợp đồng mua bán",
  dang_cho_so: "Đang chờ sổ",
  other: "Khác",
};

const dec = (n: number, digits: number) =>
  new Intl.NumberFormat("vi-VN", { maximumFractionDigits: digits }).format(n);

export function formatVnd(v: number): string {
  const sign = v < 0 ? "−" : "";
  const a = Math.abs(v);
  if (a >= 1e9) return `${sign}${dec(a / 1e9, 2)} tỷ`;
  return `${sign}${dec(a / 1e6, 0)} triệu`;
}

export function formatPpm2(v: number): string {
  return `${dec(v / 1e6, 1)} tr/m²`;
}

export function formatDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("vi-VN");
}

export const SOURCE_LABEL: Record<string, string> = { mogi: "Mogi", muaban: "Muaban" };

/** Like formatPct but without a sign, for sentences ("cao hơn 12%"). */
export function formatPctAbs(v: number): string {
  return `${dec(Math.abs(v) * 100, 1)}%`;
}

/** "11/2026" from an ISO date (a month period start). */
export function formatMonthYear(iso: string): string {
  const [y, m] = iso.slice(0, 10).split("-");
  return `${m}/${y}`;
}

/** "28/11" from an ISO date. */
export function formatDayMonth(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}`;
}

export function formatPct(v: number): string {
  const sign = v > 0 ? "+" : v < 0 ? "−" : "";
  return `${sign}${dec(Math.abs(v) * 100, 1)}%`;
}
