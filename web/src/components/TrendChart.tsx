import type { TrendPoint } from "../api/types";
import { formatPpm2 } from "../format";
import "./TrendChart.css";

const W = 640;
const H = 260;
const PAD = { top: 12, right: 12, bottom: 28, left: 64 };

function ddmm(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}`;
}

export default function TrendChart({ points }: { points: TrendPoint[] }) {
  if (points.length === 0) return <p className="muted">Chưa có dữ liệu.</p>;

  const data = [...points].sort((a, b) => a.date.localeCompare(b.date));
  const vals = data.map((p) => p.median_price_per_m2_vnd);
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (hi === lo) {
    lo *= 0.95;
    hi *= 1.05;
  }
  const pad = (hi - lo) * 0.1;
  lo = Math.max(0, lo - pad);
  hi += pad;

  const iw = W - PAD.left - PAD.right;
  const ih = H - PAD.top - PAD.bottom;
  const x = (i: number) => PAD.left + (data.length === 1 ? iw / 2 : (i / (data.length - 1)) * iw);
  const y = (v: number) => PAD.top + ih - ((v - lo) / (hi - lo)) * ih;

  const grid = [0, 1, 2, 3].map((k) => lo + ((hi - lo) * k) / 3);
  const labelCount = Math.min(data.length, 5);
  const labelIdx = Array.from(
    new Set(
      Array.from({ length: labelCount }, (_, k) =>
        labelCount === 1 ? 0 : Math.round((k / (labelCount - 1)) * (data.length - 1)),
      ),
    ),
  );
  const path = data.map((p, i) => `${i === 0 ? "M" : "L"}${x(i)},${y(p.median_price_per_m2_vnd)}`).join(" ");

  return (
    <svg className="trend-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Giá trung vị theo tuần">
      {grid.map((v) => (
        <g key={v}>
          <line className="tc-grid" x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} />
          <text className="tc-label" x={PAD.left - 6} y={y(v)} textAnchor="end" dominantBaseline="middle">
            {formatPpm2(v)}
          </text>
        </g>
      ))}
      {labelIdx.map((i) => (
        <text key={i} className="tc-label" x={x(i)} y={H - 8} textAnchor="middle">
          {ddmm(data[i].date)}
        </text>
      ))}
      <path className="tc-line" d={path} />
      {data.map((p, i) => (
        <circle key={p.date} className="tc-point" cx={x(i)} cy={y(p.median_price_per_m2_vnd)} r={3.5}>
          <title>{`${ddmm(p.date)}: ${formatPpm2(p.median_price_per_m2_vnd)} (${p.listings} tin)`}</title>
        </circle>
      ))}
    </svg>
  );
}
