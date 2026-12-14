import { useEffect, useState } from "react";
import { api } from "../api/client";
import { friendlyError } from "../api/errors";
import type { CrawlState, OpsSummary } from "../api/types";
import { formatDate } from "../format";
import LiveErrorChart from "../components/LiveErrorChart";
import "./OpsPage.css";

const STATE_LABEL: Record<CrawlState, string> = {
  ok: "Hoàn tất",
  failed: "Lỗi",
  incomplete: "Dở dang",
  missed: "Bỏ lỡ",
  running: "Đang chạy",
  pending: "Chưa chạy",
};

const SEVERITY_LABEL = { info: "Thông tin", warning: "Cảnh báo", retrain: "Huấn luyện lại" } as const;

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1).replace(".", ",")} %`);
const ddmm = (iso: string) => iso.slice(8, 10) + "/" + iso.slice(5, 7);

export default function OpsPage() {
  const [data, setData] = useState<OpsSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .opsSummary()
      .then((d) => alive && setData(d))
      .catch((e: unknown) => alive && setError(friendlyError(e, "vận hành")));
    return () => {
      alive = false;
    };
  }, []);

  if (error)
    return (
      <p className="alert" role="alert">
        {error}
      </p>
    );
  if (!data) return <p className="muted">Đang tải…</p>;

  const latest = [...data.live_error].reverse().find((d) => d.rolling !== null)?.rolling ?? null;
  const alerts = data.monitor?.alerts ?? [];

  return (
    <div className="ops">
      <div className="page-intro">
        <h1>Vận hành</h1>
        <p className="muted">Sai số thực tế của mô hình theo ngày, tình trạng thu thập dữ liệu và cảnh báo.</p>
      </div>

      <section className="card">
        <h2>Sai số thực tế theo ngày</h2>
        <p className="muted small">
          Chấm điểm các tin mới trước khi mô hình biết chúng. Chấm: MdAPE từng ngày. Đường: trung bình trượt 7 ngày. Đường đứt: ngưỡng cảnh báo (cao hơn mô hình đang dùng 15 %).
        </p>
        <LiveErrorChart days={data.live_error} limit={data.champion?.mdape != null ? data.champion.mdape * 1.15 : null} />
        <dl className="ops-tiles">
          <div>
            <dt>MdAPE 7 ngày</dt>
            <dd>{pct(latest?.mdape)}</dd>
          </div>
          <div>
            <dt>PPE20 7 ngày</dt>
            <dd>{pct(latest?.ppe20)}</dd>
          </div>
          <div>
            <dt>Số tin chấm điểm</dt>
            <dd>{latest?.n ?? "—"}</dd>
          </div>
        </dl>
      </section>

      <section className="card">
        <h2>Cảnh báo</h2>
        {data.monitor === null ? (
          <p className="muted">Chưa có báo cáo giám sát. Chạy <code>dn monitor</code>.</p>
        ) : (
          <>
            <p className="muted small">Báo cáo ngày {formatDate(data.monitor.ds)}</p>
            {data.monitor.retrain_requested && (
              <p className="alert" role="status">
                Đã yêu cầu huấn luyện lại mô hình.
              </p>
            )}
            {alerts.length === 0 ? (
              <p>Không có cảnh báo.</p>
            ) : (
              <ul className="ops-alerts">
                {alerts.map((a) => (
                  <li key={a.rule}>
                    <span className={`chip sev-${a.severity}`}>{SEVERITY_LABEL[a.severity]}</span> {a.message}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </section>

      <section className="card">
        <h2>Thu thập dữ liệu, 7 ngày gần nhất</h2>
        <ul className="ops-days">
          {data.crawl.days.map((d) => (
            <li key={d.ds}>
              <span className="muted">{ddmm(d.ds)}</span>
              <span className={`chip state-${d.state}`}>{STATE_LABEL[d.state]}</span>
              <span className="small muted">{d.state === "ok" ? `${d.new} tin mới` : ""}</span>
            </li>
          ))}
        </ul>
        <p className="small muted">Tin mới trong 7 ngày: {data.crawl.new_last_7}</p>
        {data.crawl.warnings.map((w) => (
          <p key={w} className="alert" role="status">
            {w}
          </p>
        ))}
      </section>

      <div className="ops-grid">
        <section className="card">
          <h2>Mô hình đang dùng</h2>
          {data.champion === null ? (
            <p className="muted">Chưa có mô hình trong sổ đăng ký. Đang dùng phương pháp so sánh tin tương tự.</p>
          ) : (
            <dl className="ops-facts">
              <dt>Phiên bản</dt>
              <dd>{data.champion.version}</dd>
              <dt>MdAPE khi duyệt</dt>
              <dd>{pct(data.champion.mdape)}</dd>
              <dt>PPE20 khi duyệt</dt>
              <dd>{pct(data.champion.ppe20)}</dd>
              <dt>Độ phủ 90%</dt>
              <dd>{pct(data.champion.coverage90)}</dd>
            </dl>
          )}
        </section>

        <section className="card">
          <h2>Dữ liệu Silver</h2>
          <dl className="ops-facts">
            {Object.entries(data.silver.rows).map(([table, n]) => (
              <div key={table} className="ops-fact-row">
                <dt>{table}</dt>
                <dd>{n === null ? "—" : n.toLocaleString("vi-VN")}</dd>
              </div>
            ))}
            <div className="ops-fact-row">
              <dt>Lần dựng gần nhất</dt>
              <dd>{data.silver.last_build_ds ? formatDate(data.silver.last_build_ds) : "—"}</dd>
            </div>
          </dl>
        </section>
      </div>
    </div>
  );
}
