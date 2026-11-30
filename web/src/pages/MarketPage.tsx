import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { PropertyType, TrendPoint, WardMarket } from "../api/types";
import { TYPE_LABEL, formatPct, formatPpm2 } from "../format";
import { friendlyError } from "../api/errors";
import TrendChart from "../components/TrendChart";
import TrendSection from "../components/TrendSection";
import "./MarketPage.css";

type SortKey = "ward" | "listings" | "price" | "change";
const MIN_LISTINGS = 10;

function sortValue(w: WardMarket, k: SortKey): string | number | null {
  if (k === "ward") return w.ward_new;
  if (k === "listings") return w.listings;
  if (k === "price") return w.median_price_per_m2_vnd;
  return w.change_28d;
}

export default function MarketPage() {
  const [wards, setWards] = useState<WardMarket[] | null>(null);
  const [trends, setTrends] = useState<TrendPoint[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [type, setType] = useState<PropertyType>("house");
  const [sortKey, setSortKey] = useState<SortKey>("price");
  const [asc, setAsc] = useState(false);

  useEffect(() => {
    let alive = true;
    Promise.all([api.marketWards(), api.marketTrends()])
      .then(([w, t]) => {
        if (!alive) return;
        setWards(w);
        setTrends(t);
      })
      .catch((e: unknown) => {
        if (alive) setError(friendlyError(e, "thị trường"));
      });
    return () => {
      alive = false;
    };
  }, []);

  const rows = useMemo(() => {
    const list = (wards ?? []).filter((w) => w.property_type === type);
    return list.sort((a, b) => {
      const va = sortValue(a, sortKey);
      const vb = sortValue(b, sortKey);
      if (va === null && vb === null) return 0;
      if (va === null) return 1;
      if (vb === null) return -1;
      const c = typeof va === "string" ? va.localeCompare(vb as string, "vi") : va - (vb as number);
      return asc ? c : -c;
    });
  }, [wards, type, sortKey, asc]);

  const trend = useMemo(() => (trends ?? []).filter((t) => t.property_type === type), [trends, type]);
  const hasLow = rows.some((r) => r.listings < MIN_LISTINGS);

  function sortBy(k: SortKey) {
    if (k === sortKey) setAsc(!asc);
    else {
      setSortKey(k);
      setAsc(k === "ward");
    }
  }

  function th(k: SortKey, label: string, num: boolean) {
    const active = k === sortKey;
    return (
      <th scope="col" className={num ? "num" : undefined} aria-sort={active ? (asc ? "ascending" : "descending") : "none"}>
        <button type="button" className="sort-btn" onClick={() => sortBy(k)}>
          {label}
          {active ? (asc ? " ▲" : " ▼") : ""}
        </button>
      </th>
    );
  }

  const types = Object.keys(TYPE_LABEL) as PropertyType[];

  return (
    <div className="market">
      <div className="page-intro">
        <h1>Thị trường Đà Nẵng</h1>
        <p className="muted">Giá trung vị theo phường và xu hướng theo tuần, tính từ giá rao bán.</p>
      </div>
      <TrendSection />

      <div className="seg" role="group" aria-label="Loại bất động sản">
        {types.map((t) => (
          <button key={t} type="button" aria-pressed={t === type} className={t === type ? "on" : undefined} onClick={() => setType(t)}>
            {TYPE_LABEL[t]}
          </button>
        ))}
      </div>

      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
      {!error && !wards && <p className="muted">Đang tải…</p>}

      {wards && (
        <section className="card">
          <h2>Giá theo phường</h2>
          {rows.length === 0 ? (
            <p className="muted">Chưa có dữ liệu.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {th("ward", "Phường", false)}
                    {th("listings", "Số tin", true)}
                    {th("price", "Giá trung vị/m²", true)}
                    {th("change", "Thay đổi 28 ngày", true)}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const c = r.change_28d;
                    return (
                      <tr key={r.ward_new}>
                        <td>{r.ward_new}</td>
                        <td className={r.listings < MIN_LISTINGS ? "num muted" : "num"}>{r.listings}</td>
                        <td className="num">{formatPpm2(r.median_price_per_m2_vnd)}</td>
                        <td className={`num ${c !== null && c > 0 ? "up" : c !== null && c < 0 ? "down" : ""}`}>
                          {c === null ? "—" : formatPct(c)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {hasLow && <p className="muted note">Ít hơn 10 tin: số liệu chưa ổn định.</p>}
        </section>
      )}

      {trends && (
        <section className="card">
          <h2>Xu hướng</h2>
          <TrendChart points={trend} />
        </section>
      )}
    </div>
  );
}
