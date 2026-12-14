import type { LiveErrorDay } from "../api/types";
import "./LiveErrorChart.css";

const W = 640;
const H = 260;
const PAD = { top: 12, right: 12, bottom: 28, left: 48 };

function ddmm(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}`;
}

const pct = (v: number) => `${(v * 100).toFixed(1).replace(".", ",")} %`;

/** MdAPE per day (points) and the 7-day rolling MdAPE (line). `limit` draws the alert line. */
export default function LiveErrorChart({ days, limit }: { days: LiveErrorDay[]; limit: number | null }) {
  const daily = days.map((d) => d.daily?.mdape ?? null);
  const rolling = days.map((d) => d.rolling?.mdape ?? null);
  const vals = [...daily, ...rolling, limit].filter((v): v is number => v !== null);
  if (vals.length === 0) return <p className="muted">Chưa có dữ liệu chấm điểm.</p>;

  const hi = Math.max(...vals) * 1.1;
  const iw = W - PAD.left - PAD.right;
  const ih = H - PAD.top - PAD.bottom;
  const x = (i: number) => PAD.left + (days.length === 1 ? iw / 2 : (i / (days.length - 1)) * iw);
  const y = (v: number) => PAD.top + ih - (v / hi) * ih;

  const grid = [0, 1, 2, 3].map((k) => (hi * k) / 3);
  const labelIdx = Array.from(new Set([0, 1, 2, 3, 4].map((k) => Math.round((k / 4) * (days.length - 1)))));

  // Break the line where the rolling value is missing.
  let path = "";
  let pen = false;
  rolling.forEach((v, i) => {
    if (v === null) {
      pen = false;
      return;
    }
    path += `${pen ? "L" : "M"}${x(i)},${y(v)} `;
    pen = true;
  });

  return (
    <svg className="live-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Sai số MdAPE theo ngày và trung bình trượt 7 ngày">
      {grid.map((v) => (
        <g key={v}>
          <line className="lc-grid" x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} />
          <text className="lc-label" x={PAD.left - 6} y={y(v)} textAnchor="end" dominantBaseline="middle">
            {`${Math.round(v * 100)}%`}
          </text>
        </g>
      ))}
      {limit !== null && <line className="lc-limit" x1={PAD.left} x2={W - PAD.right} y1={y(limit)} y2={y(limit)} />}
      {labelIdx.map((i) => (
        <text key={i} className="lc-label" x={x(i)} y={H - 8} textAnchor="middle">
          {ddmm(days[i].ds)}
        </text>
      ))}
      <path className="lc-line" d={path} />
      {days.map((d, i) =>
        d.daily ? (
          <circle key={d.ds} className="lc-point" cx={x(i)} cy={y(d.daily.mdape)} r={3}>
            <title>{`${ddmm(d.ds)}: MdAPE ${pct(d.daily.mdape)} (${d.daily.n} tin)`}</title>
          </circle>
        ) : null,
      )}
    </svg>
  );
}
