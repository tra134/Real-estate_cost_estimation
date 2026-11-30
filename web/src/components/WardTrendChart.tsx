import { useState } from "react";
import type { TrendInterval, TrendPeriod } from "../api/types";
import { formatDayMonth, formatMonthYear, formatPpm2 } from "../format";
import { useElementWidth } from "../useElementWidth";
import "./WardTrendChart.css";

interface Props {
  points: TrendPeriod[];
  cityPoints: TrendPeriod[] | null; // null: the main line already is the city
  interval: TrendInterval;
  label: string; // "Hải Châu" or "Toàn thành phố"
}

const PAD = { top: 14, right: 14, bottom: 30, left: 62 };

function periodLabel(iso: string, interval: TrendInterval): string {
  return interval === "month" ? formatMonthYear(iso) : formatDayMonth(iso);
}

function periodName(p: TrendPeriod, interval: TrendInterval): string {
  if (interval === "month") return `Tháng ${formatMonthYear(p.period_start)}`;
  return interval === "week" ? `Tuần từ ${formatDayMonth(p.period_start)}` : `Ngày ${formatDayMonth(p.period_start)}`;
}

function flags(p: TrendPeriod): string[] {
  const out: string[] = [];
  if (p.partial) out.push("Đang cập nhật");
  if (p.backlog) out.push("Đợt thu thập đầu tiên");
  if (p.low_data) out.push("Ít dữ liệu");
  return out;
}

export default function WardTrendChart({ points, cityPoints, interval, label }: Props) {
  const [ref, width] = useElementWidth<HTMLDivElement>(640);
  const [active, setActive] = useState<number | null>(null);

  const n = points.length;
  const H = width < 480 ? 250 : 300;
  const iw = Math.max(width - PAD.left - PAD.right, 10);
  const ih = H - PAD.top - PAD.bottom;

  const vals = [...points, ...(cityPoints ?? [])]
    .map((p) => p.median_price_per_m2_vnd)
    .filter((v): v is number => v !== null);
  if (n === 0 || vals.length === 0) return <p className="muted">Chưa có dữ liệu giá cho lựa chọn này.</p>;

  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (hi === lo) {
    lo *= 0.95;
    hi *= 1.05;
  }
  const pad = (hi - lo) * 0.12;
  lo = Math.max(0, lo - pad);
  hi += pad;

  const x = (i: number) => PAD.left + (n === 1 ? iw / 2 : (i / (n - 1)) * iw);
  const y = (v: number) => PAD.top + ih - ((v - lo) / (hi - lo)) * ih;
  const grid = [0, 1, 2, 3].map((k) => lo + ((hi - lo) * k) / 3);
  const maxLabels = Math.max(2, Math.floor(iw / 70));
  const every = Math.ceil(n / maxLabels);

  const segs = (list: TrendPeriod[]) => {
    const out: { d: string; dashed: boolean; faded: boolean }[] = [];
    for (let i = 1; i < list.length; i++) {
      const a = list[i - 1];
      const b = list[i];
      if (a.median_price_per_m2_vnd === null || b.median_price_per_m2_vnd === null) continue;
      out.push({
        d: `M${x(i - 1)},${y(a.median_price_per_m2_vnd)} L${x(i)},${y(b.median_price_per_m2_vnd)}`,
        dashed: a.partial || b.partial,
        faded: a.backlog || b.backlog,
      });
    }
    return out;
  };

  const tip = active !== null ? points[active] : null;
  const tipLines: string[] = [];
  if (tip) {
    tipLines.push(periodName(tip, interval));
    tipLines.push(
      `${label}: ${tip.median_price_per_m2_vnd !== null ? formatPpm2(tip.median_price_per_m2_vnd) : "chưa có tin"}`,
    );
    const c = cityPoints?.[active!]?.median_price_per_m2_vnd;
    if (cityPoints && c != null) tipLines.push(`Toàn thành phố: ${formatPpm2(c)}`);
    tipLines.push(`${tip.listing_count} tin`);
    tipLines.push(...flags(tip));
  }
  const tipW = 190;
  const tipH = tipLines.length * 17 + 12;
  const tipY0 = tip && tip.median_price_per_m2_vnd !== null ? y(tip.median_price_per_m2_vnd) : PAD.top + ih / 2;
  const tipX = active !== null ? Math.min(Math.max(x(active) + 12 + tipW > width - 4 ? x(active) - 12 - tipW : x(active) + 12, 4), width - tipW - 4) : 0;
  const tipY = Math.min(Math.max(tipY0 - tipH / 2, 4), H - PAD.bottom - tipH);

  return (
    <div ref={ref} className="wtc">
      <ul className="wtc-legend" aria-label="Chú giải">
        <li>
          <svg width="28" height="10" aria-hidden="true">
            <line x1="1" x2="27" y1="5" y2="5" className="wtc-line" />
          </svg>
          {label}
        </li>
        {cityPoints && (
          <li>
            <svg width="28" height="10" aria-hidden="true">
              <line x1="1" x2="27" y1="5" y2="5" className="wtc-line city" />
            </svg>
            Toàn thành phố
          </li>
        )}
        <li>
          <svg width="14" height="14" aria-hidden="true">
            <circle cx="7" cy="7" r="4.5" className="wtc-dot hollow" />
          </svg>
          Ít dữ liệu hoặc đang cập nhật
        </li>
        {points.some((p) => p.backlog) && (
          <li>
            <svg width="14" height="14" aria-hidden="true">
              <circle cx="7" cy="7" r="4.5" className="wtc-dot faded" />
            </svg>
            Đợt thu thập đầu tiên
          </li>
        )}
      </ul>

      <svg
        width={width}
        height={H}
        viewBox={`0 0 ${width} ${H}`}
        role="group"
        aria-label={`Biểu đồ giá trung vị theo m² của ${label}`}
        onPointerLeave={() => setActive(null)}
      >
        {grid.map((v) => (
          <g key={v}>
            <line className="wtc-grid" x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} />
            <text className="wtc-axis" x={PAD.left - 6} y={y(v)} textAnchor="end" dominantBaseline="middle">
              {formatPpm2(v)}
            </text>
          </g>
        ))}
        {points.map((p, i) =>
          i % every === 0 || i === n - 1 ? (
            <text key={p.period_start} className="wtc-axis" x={x(i)} y={H - 10} textAnchor="middle">
              {periodLabel(p.period_start, interval)}
            </text>
          ) : null,
        )}

        {cityPoints &&
          segs(cityPoints).map((s, i) => <path key={"c" + i} d={s.d} className={`wtc-line city${s.faded ? " faded" : ""}`} />)}
        {segs(points).map((s, i) => (
          <path key={i} d={s.d} className={`wtc-line${s.dashed ? " dashed" : ""}${s.faded ? " faded" : ""}`} />
        ))}

        {active !== null && <line className="wtc-cross" x1={x(active)} x2={x(active)} y1={PAD.top} y2={PAD.top + ih} />}

        {points.map((p, i) => {
          const v = p.median_price_per_m2_vnd;
          const hollow = p.low_data || p.partial;
          const cls = `wtc-dot${hollow ? " hollow" : ""}${p.partial ? " dashed" : ""}${p.backlog ? " faded" : ""}`;
          const desc = `${periodName(p, interval)}: ${v !== null ? formatPpm2(v) : "chưa có tin"}, ${p.listing_count} tin${flags(p).length ? ", " + flags(p).join(", ") : ""}`;
          return (
            <g key={p.period_start}>
              <rect
                className="wtc-hit"
                x={x(i) - (n === 1 ? iw / 2 : iw / (n - 1) / 2)}
                y={PAD.top}
                width={n === 1 ? iw : iw / (n - 1)}
                height={ih}
                onPointerEnter={() => setActive(i)}
                onClick={() => setActive(i)}
              />
              {v !== null && (
                <circle
                  className={cls}
                  cx={x(i)}
                  cy={y(v)}
                  r={active === i ? 6 : 4.5}
                  tabIndex={0}
                  role="img"
                  aria-label={desc}
                  onFocus={() => setActive(i)}
                  onBlur={() => setActive((a) => (a === i ? null : a))}
                  onKeyDown={(e) => e.key === "Escape" && setActive(null)}
                />
              )}
            </g>
          );
        })}

        {tip && (
          <g className="wtc-tip" transform={`translate(${tipX},${tipY})`} pointerEvents="none">
            <rect width={tipW} height={tipH} rx="8" />
            {tipLines.map((t, i) => (
              <text key={i} x="10" y={20 + i * 17} className={i === 0 ? "head" : i >= tipLines.length - flags(tip).length && flags(tip).length > 0 ? "flag" : undefined}>
                {t}
              </text>
            ))}
          </g>
        )}
      </svg>

      <details className="wtc-table">
        <summary>Xem số liệu dạng bảng</summary>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Kỳ</th>
                <th scope="col" className="num">{label}</th>
                {cityPoints && <th scope="col" className="num">Toàn thành phố</th>}
                <th scope="col" className="num">Số tin</th>
                <th scope="col">Ghi chú</th>
              </tr>
            </thead>
            <tbody>
              {points.map((p, i) => (
                <tr key={p.period_start}>
                  <td>{periodLabel(p.period_start, interval)}</td>
                  <td className="num">{p.median_price_per_m2_vnd !== null ? formatPpm2(p.median_price_per_m2_vnd) : "—"}</td>
                  {cityPoints && (
                    <td className="num">
                      {cityPoints[i]?.median_price_per_m2_vnd != null ? formatPpm2(cityPoints[i].median_price_per_m2_vnd!) : "—"}
                    </td>
                  )}
                  <td className="num">{p.listing_count}</td>
                  <td className="muted small">{flags(p).join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
