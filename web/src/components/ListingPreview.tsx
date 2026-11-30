import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { api } from "../api/client";
import { friendlyError } from "../api/errors";
import type { ListingDetail, PricePoint } from "../api/types";
import {
  LEGAL_LABEL,
  SOURCE_LABEL,
  TYPE_LABEL,
  formatDate,
  formatDayMonth,
  formatPct,
  formatPctAbs,
  formatPpm2,
  formatVnd,
} from "../format";
import { getParam, setParam } from "../urlState";
import { useElementWidth } from "../useElementWidth";
import { ChevronLeftIcon, ChevronRightIcon, CloseIcon, PropertyArt } from "./icons";
import { ListingPreviewContext } from "./listingPreviewContext";
import "./ListingPreview.css";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Owns the "which listing is open" state (mirrored in ?listing=<id>) and renders the dialog. */
export function ListingPreviewProvider({ children }: { children: ReactNode }) {
  const [id, setId] = useState<string | null>(() => getParam("listing"));
  const pushed = useRef(false); // true when we added a history entry for the open dialog
  const returnTo = useRef<HTMLElement | null>(null);

  const open = useCallback((listingId: string) => {
    returnTo.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setParam("listing", listingId, "push");
    pushed.current = true;
    setId(listingId);
  }, []);

  const close = useCallback(() => {
    if (pushed.current) {
      pushed.current = false;
      window.history.back(); // popstate below clears the id
    } else {
      setParam("listing", null);
      setId(null);
    }
  }, []);

  useEffect(() => {
    const onPop = () => {
      const next = getParam("listing");
      if (!next) pushed.current = false;
      setId(next);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  // Give focus back to whatever opened the preview.
  const wasOpen = useRef(false);
  useEffect(() => {
    if (id) {
      wasOpen.current = true;
    } else if (wasOpen.current) {
      wasOpen.current = false;
      const el = returnTo.current;
      returnTo.current = null;
      if (el && el.isConnected) el.focus();
    }
  }, [id]);

  const value = useMemo(() => ({ open }), [open]);

  return (
    <ListingPreviewContext.Provider value={value}>
      {children}
      {id && <ListingPreviewDialog key={id} id={id} onClose={close} />}
    </ListingPreviewContext.Provider>
  );
}

function ListingPreviewDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const [detail, setDetail] = useState<ListingDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [index, setIndex] = useState(0);
  const dialog = useRef<HTMLDivElement>(null);
  const closeBtn = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let alive = true;
    api
      .listing(id)
      .then((d) => alive && setDetail(d))
      .catch((e: unknown) => alive && setError(friendlyError(e, "tin rao")));
    return () => {
      alive = false;
    };
  }, [id]);

  // Scroll lock while open.
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prev;
    };
  }, []);

  useEffect(() => {
    closeBtn.current?.focus();
  }, []);

  const images = useMemo(() => {
    if (!detail) return [];
    const list = detail.image_urls.length > 0 ? detail.image_urls : detail.image_url ? [detail.image_url] : [];
    return Array.from(new Set(list));
  }, [detail]);

  const step = (d: number) => {
    if (images.length > 1) setIndex((i) => (i + d + images.length) % images.length);
  };

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Escape") {
      e.stopPropagation();
      e.preventDefault();
      onClose();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      if (images.length > 1) {
        e.preventDefault();
        step(e.key === "ArrowLeft" ? -1 : 1);
      }
    } else if (e.key === "Tab" && dialog.current) {
      // Focus trap: keep Tab inside the dialog.
      const items = Array.from(dialog.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => el.offsetParent !== null);
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || !dialog.current.contains(active))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (active === last || !dialog.current.contains(active))) {
        e.preventDefault();
        first.focus();
      }
    }
  }

  return (
    <div className="lp-overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={dialog}
        className="lp-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="lp-title"
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <header className="lp-head">
          <h2 id="lp-title">{detail ? detail.title : "Xem trước tin rao"}</h2>
          <button ref={closeBtn} type="button" className="secondary lp-close" onClick={onClose} aria-label="Đóng xem trước">
            <CloseIcon />
          </button>
        </header>

        <div className="lp-body">
          {!detail && !error && <p className="muted" role="status">Đang tải…</p>}
          {error && (
            <p className="alert" role="alert">
              {error}
            </p>
          )}
          {detail && <PreviewContent d={detail} images={images} index={index} setIndex={setIndex} step={step} />}
        </div>

        {detail && (
          <footer className="lp-foot">
            <p className="muted small">Giá hiển thị là giá rao bán, không phải giá thẩm định hay giá giao dịch.</p>
            <a className="lp-cta" href={detail.source_url} target="_blank" rel="noopener noreferrer">
              Xem tin gốc ↗
            </a>
          </footer>
        )}
      </div>
    </div>
  );
}

function PreviewContent({
  d,
  images,
  index,
  setIndex,
  step,
}: {
  d: ListingDetail;
  images: string[];
  index: number;
  setIndex: (i: number) => void;
  step: (d: number) => void;
}) {
  const type = d.property_type ? TYPE_LABEL[d.property_type] : null;
  const legal = d.legal_status ? (LEGAL_LABEL[d.legal_status as keyof typeof LEGAL_LABEL] ?? d.legal_status) : null;
  const wardNew = d.ward_new;
  const posted = d.posted_at ?? d.first_seen_at;

  const facts: [string, string | null][] = [
    ["Diện tích", d.area_m2 != null ? `${d.area_m2} m²` : null],
    ["Phòng ngủ", d.bedrooms != null ? String(d.bedrooms) : null],
    ["Phòng tắm", d.bathrooms != null ? String(d.bathrooms) : null],
    ["Số tầng", d.floors != null ? String(d.floors) : null],
    ["Mặt tiền", d.frontage_m != null ? `${String(d.frontage_m).replace(".", ",")} m` : null],
    ["Đường rộng", d.road_width_m != null ? `${String(d.road_width_m).replace(".", ",")} m` : null],
    ["Hướng", d.direction],
    ["Pháp lý", legal],
    ["Phường (mới)", wardNew],
    ["Phường (cũ)", d.ward_old],
    ["Ngày đăng", posted ? formatDate(posted) : null],
    ["Đã thấy", d.days_observed != null ? `${d.days_observed} ngày` : null],
  ];
  const address = d.address || [d.street, d.ward_new].filter(Boolean).join(", ");

  return (
    <>
      <Gallery images={images} index={index} setIndex={setIndex} step={step} type={d.property_type} />

      <section className="lp-price" aria-label="Giá">
        <p className="lp-price-main">
          {d.price_vnd != null ? formatVnd(d.price_vnd) : "Thỏa thuận"}
          {d.price_per_m2_vnd != null && <span className="ppm"> · {formatPpm2(d.price_per_m2_vnd)}</span>}
        </p>
        <VsWard pct={d.vs_ward_pct} ward={wardNew} median={d.ward_median_price_per_m2_vnd} />
        <p className="muted small lp-tags">
          <span className={`lp-src src-${d.source}`}>{SOURCE_LABEL[d.source] ?? d.source}</span>
          {type && <span>{type}</span>}
          {address && <span>{address}</span>}
        </p>
      </section>

      <section aria-labelledby="lp-facts-h">
        <h3 id="lp-facts-h">Thông tin chính</h3>
        <dl className="lp-facts">
          {facts.map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd className={v === null ? "muted" : undefined}>{v ?? "—"}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section aria-labelledby="lp-hist-h">
        <h3 id="lp-hist-h">Lịch sử giá rao</h3>
        <PriceHistory points={d.price_history} />
      </section>

      {d.other_sources.length > 0 && (
        <section aria-labelledby="lp-other-h">
          <h3 id="lp-other-h">Cũng đăng trên</h3>
          <ul className="lp-other">
            {d.other_sources.map((o) => (
              <li key={o.listing_id}>
                <a href={o.source_url} target="_blank" rel="noopener noreferrer">
                  {SOURCE_LABEL[o.source] ?? o.source} ↗
                </a>
                <span className="muted">{o.price_vnd != null ? formatVnd(o.price_vnd) : "Thỏa thuận"}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function VsWard({ pct, ward, median }: { pct: number | null; ward: string | null; median: number | null }) {
  if (pct === null) return null;
  const where = ward ? `trung vị ${ward}` : "trung vị phường";
  const near = Math.abs(pct) < 0.005;
  const cls = near ? "near" : pct > 0 ? "high" : "low";
  const text = near ? `Ngang ${where}` : `${pct > 0 ? "Cao" : "Thấp"} hơn ${formatPctAbs(pct)} so với ${where}`;
  return (
    <p className={`lp-vs ${cls}`}>
      <span aria-hidden="true">{near ? "≈" : pct > 0 ? "▲" : "▼"}</span> {text}
      {median != null && <span className="lp-vs-med"> ({formatPpm2(median)})</span>}
    </p>
  );
}

function Gallery({
  images,
  index,
  setIndex,
  step,
  type,
}: {
  images: string[];
  index: number;
  setIndex: (i: number) => void;
  step: (d: number) => void;
  type: ListingDetail["property_type"];
}) {
  const [broken, setBroken] = useState<Set<string>>(new Set());
  const usable = images.filter((u) => !broken.has(u));
  const cur = Math.min(index, Math.max(usable.length - 1, 0));
  const markBroken = (u: string) => setBroken((b) => new Set(b).add(u));

  if (usable.length === 0) {
    return (
      <div className="lp-gallery">
        <div className="lp-stage">
          <PropertyArt type={type} />
        </div>
        <p className="muted small">Tin này chưa có ảnh.</p>
      </div>
    );
  }

  return (
    <div className="lp-gallery" role="group" aria-roledescription="carousel" aria-label="Ảnh tin rao">
      <div className="lp-stage">
        <img
          key={usable[cur]}
          src={usable[cur]}
          alt={`Ảnh ${cur + 1} trên ${usable.length}`}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => markBroken(usable[cur])}
        />
        {usable.length > 1 && (
          <>
            <button type="button" className="lp-nav prev secondary" onClick={() => step(-1)} aria-label="Ảnh trước">
              <ChevronLeftIcon />
            </button>
            <button type="button" className="lp-nav next secondary" onClick={() => step(1)} aria-label="Ảnh sau">
              <ChevronRightIcon />
            </button>
            <span className="lp-count" aria-live="polite">
              {cur + 1}/{usable.length}
            </span>
          </>
        )}
      </div>
      {usable.length > 1 && (
        <ul className="lp-thumbs">
          {usable.map((u, i) => (
            <li key={u}>
              <button
                type="button"
                className="secondary"
                aria-label={`Xem ảnh ${i + 1}`}
                aria-current={i === cur ? "true" : undefined}
                onClick={() => setIndex(i)}
              >
                <img src={u} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => markBroken(u)} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function PriceHistory({ points }: { points: PricePoint[] }) {
  const [ref, width] = useElementWidth<HTMLDivElement>(560);
  const pts = points.filter((p): p is { date: string; price_vnd: number } => p.price_vnd !== null);

  if (pts.length <= 1) {
    return <p className="muted">Giá chưa thay đổi kể từ lần đầu thấy tin.</p>;
  }

  const H = 150;
  const pad = { top: 22, right: 20, bottom: 26, left: 20 };
  const t = pts.map((p) => Date.parse(p.date));
  const t0 = t[0];
  const span = Math.max(t[t.length - 1] - t0, 1);
  const vals = pts.map((p) => p.price_vnd);
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (lo === hi) {
    lo *= 0.97;
    hi *= 1.03;
  }
  const iw = width - pad.left - pad.right;
  const ih = H - pad.top - pad.bottom;
  const x = (i: number) => pad.left + ((t[i] - t0) / span) * iw;
  const y = (v: number) => pad.top + ih - ((v - lo) / (hi - lo)) * ih;
  // Step line: a price holds until the next change.
  let d = `M${x(0)},${y(vals[0])}`;
  for (let i = 1; i < pts.length; i++) d += ` H${x(i)} V${y(vals[i])}`;

  const first = vals[0];
  const last = vals[vals.length - 1];
  const change = first ? (last - first) / first : 0;
  const dir = change > 0 ? "up" : change < 0 ? "down" : "";

  return (
    <div ref={ref} className="lp-hist">
      <p className={`lp-hist-sum ${dir}`}>
        {change === 0 ? "Giá không đổi" : `${change > 0 ? "Tăng" : "Giảm"} ${formatPctAbs(change)}`}
        <span className="muted"> · từ {formatVnd(first)} xuống {formatVnd(last)} sau {pts.length - 1} lần đổi</span>
      </p>
      <svg width={width} height={H} viewBox={`0 0 ${width} ${H}`} role="img" aria-label={`Lịch sử giá: ${pts.map((p) => `${formatDayMonth(p.date)} ${formatVnd(p.price_vnd)}`).join(", ")}`}>
        <line className="lp-axis" x1={pad.left} x2={width - pad.right} y1={H - pad.bottom} y2={H - pad.bottom} />
        <path className="lp-line" d={d} />
        {pts.map((p, i) => {
          const anchor = i === 0 ? "start" : i === pts.length - 1 ? "end" : "middle";
          return (
            <g key={p.date + i}>
              <circle className="lp-dot" cx={x(i)} cy={y(p.price_vnd)} r={4}>
                <title>{`${formatDate(p.date)}: ${formatVnd(p.price_vnd)}`}</title>
              </circle>
              <text className="lp-label" x={x(i)} y={y(p.price_vnd) - 9} textAnchor={anchor}>
                {formatVnd(p.price_vnd)}
              </text>
              <text className="lp-label muted" x={x(i)} y={H - 8} textAnchor={anchor}>
                {formatDayMonth(p.date)}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="sr-only">{`Thay đổi ${formatPct(change)}`}</p>
    </div>
  );
}
