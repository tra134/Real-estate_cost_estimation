import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { friendlyError } from "../api/errors";
import type { MarketTrendResponse, PropertyType, TrendInterval } from "../api/types";
import { TYPE_LABEL, formatDayMonth, formatPct, formatPpm2 } from "../format";
import { getParam, readStored, setParam, writeStored } from "../urlState";
import WardTrendChart from "./WardTrendChart";
import "./TrendSection.css";

const WARD_KEY = "trend_ward";
const PERIODS: Record<TrendInterval, number> = { week: 12, day: 14 };
const UNIT: Record<TrendInterval, string> = { week: "tuần", day: "ngày" };
const LOW_NOTE = "Dữ liệu còn ít, xu hướng chỉ mang tính tham khảo.";

function Delta({ label, value, sub, weak }: { label: string; value: number | null; sub: string; weak: boolean }) {
  const dir = weak || value === null || value === 0 ? "flat" : value > 0 ? "up" : "down";
  return (
    <div className={`tstat ${dir}`}>
      <p className="tstat-label">{label}</p>
      <p className="tstat-value">
        {value === null ? (
          "—"
        ) : (
          <>
            <span aria-hidden="true">{dir === "up" ? "▲ " : dir === "down" ? "▼ " : ""}</span>
            {formatPct(value)}
          </>
        )}
      </p>
      <p className="tstat-sub muted">{value === null ? "Chưa đủ dữ liệu để so sánh" : weak ? "Chưa đủ dữ liệu để kết luận" : sub}</p>
    </div>
  );
}

export default function TrendSection() {
  const [wards, setWards] = useState<string[]>([]);
  const [ward, setWard] = useState<string>(() => getParam(WARD_KEY) ?? readStored(WARD_KEY) ?? "");
  const [type, setType] = useState<"" | PropertyType>("house");
  const [interval, setInterval] = useState<TrendInterval>("week");
  const [data, setData] = useState<MarketTrendResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const reqId = useRef(0);

  useEffect(() => {
    let alive = true;
    api
      .wards()
      .then((w) => {
        if (!alive) return;
        setWards(w);
        // A remembered ward that no longer exists falls back to the whole city.
        setWard((cur) => (cur && !w.includes(cur) ? "" : cur));
      })
      .catch(() => undefined); // the picker just offers "Toàn thành phố"
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    const id = ++reqId.current;
    setLoading(true);
    setError(null);
    api
      .marketTrend({ ward: ward || undefined, property_type: type || undefined, interval, periods: PERIODS[interval] })
      .then((res) => id === reqId.current && setData(res))
      .catch((e: unknown) => {
        if (id !== reqId.current) return;
        setData(null);
        setError(friendlyError(e, "xu hướng giá"));
      })
      .finally(() => id === reqId.current && setLoading(false));
  }, [ward, type, interval]);

  function pickWard(w: string) {
    setWard(w);
    setParam(WARD_KEY, w || null);
    writeStored(WARD_KEY, w);
  }

  const label = ward || "Toàn thành phố";
  const withData = (data?.points ?? []).filter((p) => p.median_price_per_m2_vnd !== null);
  const latest = withData[withData.length - 1];
  const total = (data?.points ?? []).reduce((s, p) => s + p.listing_count, 0);
  const pc = data?.price_changes;
  const unit = UNIT[interval];
  const Unit = unit[0].toUpperCase() + unit.slice(1);

  return (
    <section className="card trend-sec" aria-labelledby="trend-h" aria-busy={loading}>
      <h2 id="trend-h">Xu hướng giá theo khu vực</h2>
      <p className="muted small">
        Giá trung vị trên m² của các tin rao, theo từng {unit}. Đây là giá rao bán, không phải giá giao dịch.
      </p>

      <form className="trend-controls" onSubmit={(e) => e.preventDefault()} aria-label="Chọn khu vực xem xu hướng">
        <div className="field">
          <label htmlFor="trend-ward">Khu vực</label>
          <select id="trend-ward" value={ward} onChange={(e) => pickWard(e.target.value)}>
            <option value="">Toàn thành phố</option>
            {wards.map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="trend-type">Loại</label>
          <select id="trend-type" value={type} onChange={(e) => setType(e.target.value as "" | PropertyType)}>
            <option value="">Tất cả</option>
            {(Object.keys(TYPE_LABEL) as PropertyType[]).map((t) => (
              <option key={t} value={t}>
                {TYPE_LABEL[t]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <span className="trend-lbl" id="trend-int-l">
            Theo
          </span>
          <div className="seg" role="group" aria-labelledby="trend-int-l">
            {(["week", "day"] as TrendInterval[]).map((i) => (
              <button key={i} type="button" aria-pressed={i === interval} onClick={() => setInterval(i)}>
                {i === "week" ? "Tuần" : "Ngày"}
              </button>
            ))}
          </div>
        </div>
      </form>

      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
      {loading && !data && !error && (
        <p className="muted" role="status">
          Đang tải…
        </p>
      )}

      {data && (
        <div className={loading ? "trend-body stale" : "trend-body"}>
          {data.low_data && (
            <p className="trend-info" role="note">
              <strong>{data.note ?? LOW_NOTE}</strong>
            </p>
          )}
          {!data.low_data && data.note && (
            <p className="trend-info" role="note">
              {data.note}
            </p>
          )}

          <div className="tstats">
            <Delta
              label={`Thay đổi ${data.change.periods_with_data} ${unit} gần đây`}
              value={data.change.first_to_last_pct}
              weak={data.low_data}
              sub={`Từ ${unit} đầu đến ${unit} cuối`}
            />
            <Delta label={`So với ${unit} trước`} value={data.change.last_period_pct} weak={data.low_data} sub={`${Unit} gần nhất`} />
            <div className="tstat flat">
              <p className="tstat-label">Giá trung vị mới nhất</p>
              <p className="tstat-value">{latest ? formatPpm2(latest.median_price_per_m2_vnd!) : "—"}</p>
              <p className="tstat-sub muted">{latest ? `${label}, ${formatDayMonth(latest.period_start)}` : "Chưa có dữ liệu"}</p>
            </div>
            <div className="tstat flat">
              <p className="tstat-label">Số tin</p>
              <p className="tstat-value">{total}</p>
              <p className="tstat-sub muted">
                Trong {data.points.length} {unit} qua
              </p>
            </div>
          </div>

          <WardTrendChart points={data.points} cityPoints={ward ? data.city_points : null} interval={data.interval} label={label} />

          <div className="trend-changes">
            <h3>Giá rao thay đổi</h3>
            {!pc || pc.listings_tracked === 0 || (pc.up === 0 && pc.down === 0) ? (
              <p className="muted">Chưa có tin nào đổi giá trong khoảng này.</p>
            ) : (
              <p>
                Trong {pc.listings_tracked} tin được theo dõi: <strong className="up">{pc.up} tin tăng giá</strong>,{" "}
                <strong className="down">{pc.down} tin giảm giá</strong>
                {pc.median_change_pct !== null && <>, mức đổi trung vị {formatPct(pc.median_change_pct)}</>}.
              </p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
