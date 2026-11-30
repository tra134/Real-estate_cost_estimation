import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { friendlyError } from "../api/errors";
import type { Listing, ListingSort, ListingsQuery, PropertyType } from "../api/types";
import { TYPE_LABEL } from "../format";
import ListingCard from "./ListingCard";
import "./Listings.css";

const PAGE = 12;
const BILLION = 1e9;

interface Filters {
  type: "" | PropertyType;
  ward: string;
  minB: string; // price in billions (tỷ), as typed
  maxB: string;
  sort: ListingSort;
}

const INITIAL: Filters = { type: "", ward: "", minB: "", maxB: "", sort: "newest" };

function toVnd(s: string): number | undefined {
  const n = Number(s.trim().replace(",", "."));
  return s.trim() !== "" && Number.isFinite(n) && n >= 0 ? Math.round(n * BILLION) : undefined;
}

function buildQuery(f: Filters, offset: number): ListingsQuery {
  return {
    property_type: f.type || undefined,
    ward: f.ward || undefined,
    min_price_vnd: toVnd(f.minB),
    max_price_vnd: toVnd(f.maxB),
    sort: f.sort,
    limit: PAGE,
    offset,
  };
}

export default function ListingsSection({ headingId = "listings-h", level = 2 }: { headingId?: string; level?: 2 | 3 }) {
  const [filters, setFilters] = useState<Filters>(INITIAL);
  const [applied, setApplied] = useState<Filters>(INITIAL);
  const [wards, setWards] = useState<string[]>([]);
  const [items, setItems] = useState<Listing[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const reqId = useRef(0);
  const H = `h${level}` as "h2" | "h3";

  useEffect(() => {
    let alive = true;
    api
      .wards()
      .then((w) => alive && setWards(w))
      .catch(() => undefined); // the filter just stays empty
    return () => {
      alive = false;
    };
  }, []);

  // Debounce so typing a price does not fire a request per keystroke.
  useEffect(() => {
    const t = setTimeout(() => setApplied(filters), 350);
    return () => clearTimeout(t);
  }, [filters]);

  function load(f: Filters, offset: number) {
    const id = ++reqId.current;
    setLoading(true);
    setError(null);
    api
      .listings(buildQuery(f, offset))
      .then((res) => {
        if (id !== reqId.current) return;
        setItems((prev) => (offset === 0 ? res.items : [...prev, ...res.items]));
        setTotal(res.total);
      })
      .catch((e: unknown) => {
        if (id === reqId.current) setError(friendlyError(e, "tin rao"));
      })
      .finally(() => {
        if (id === reqId.current) setLoading(false);
      });
  }

  useEffect(() => {
    load(applied, 0);
  }, [applied]);

  const set = <K extends keyof Filters>(k: K, v: Filters[K]) => setFilters((f) => ({ ...f, [k]: v }));
  const dirty = JSON.stringify(filters) !== JSON.stringify(INITIAL);

  return (
    <section className="listings" aria-labelledby={headingId}>
      <div className="listings-head">
        <H id={headingId}>Tin rao mới</H>
        <p className="muted small" aria-live="polite">
          {loading && items.length === 0 ? "Đang tải…" : `${total} tin`}
        </p>
      </div>

      <form className="lfilters card" onSubmit={(e) => e.preventDefault()} aria-label="Bộ lọc tin rao">
        <div className="field">
          <label htmlFor={`${headingId}-type`}>Loại</label>
          <select id={`${headingId}-type`} value={filters.type} onChange={(e) => set("type", e.target.value as Filters["type"])}>
            <option value="">Tất cả</option>
            {(Object.keys(TYPE_LABEL) as PropertyType[]).map((t) => (
              <option key={t} value={t}>
                {TYPE_LABEL[t]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${headingId}-ward`}>Phường</label>
          <select id={`${headingId}-ward`} value={filters.ward} onChange={(e) => set("ward", e.target.value)}>
            <option value="">Tất cả</option>
            {wards.map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${headingId}-min`}>Giá từ (tỷ)</label>
          <input id={`${headingId}-min`} type="number" inputMode="decimal" min="0" step="any" value={filters.minB} onChange={(e) => set("minB", e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${headingId}-max`}>Giá đến (tỷ)</label>
          <input id={`${headingId}-max`} type="number" inputMode="decimal" min="0" step="any" value={filters.maxB} onChange={(e) => set("maxB", e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${headingId}-sort`}>Sắp xếp</label>
          <select id={`${headingId}-sort`} value={filters.sort} onChange={(e) => set("sort", e.target.value as ListingSort)}>
            <option value="newest">Mới nhất</option>
            <option value="price_asc">Giá tăng dần</option>
            <option value="price_desc">Giá giảm dần</option>
          </select>
        </div>
        {dirty && (
          <button type="button" className="secondary" onClick={() => setFilters(INITIAL)}>
            Xóa lọc
          </button>
        )}
      </form>

      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}

      {!error && !loading && items.length === 0 && <p className="muted">Không có tin nào khớp bộ lọc.</p>}

      {items.length > 0 && (
        <div className="lgrid">
          {items.map((l) => (
            <ListingCard key={l.listing_id} l={l} />
          ))}
        </div>
      )}

      {items.length > 0 && items.length < total && (
        <div className="lmore">
          <button type="button" className="secondary" disabled={loading} onClick={() => load(applied, items.length)}>
            {loading ? "Đang tải…" : `Xem thêm (${total - items.length} tin)`}
          </button>
        </div>
      )}
    </section>
  );
}
