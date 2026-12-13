import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "../api/client";
import type {
  LegalStatus,
  PredictRequest,
  PredictResponse,
  PropertyType,
} from "../api/types";
import { friendlyError } from "../api/errors";
import ListingsSection from "../components/ListingsSection";
import { LEGAL_LABEL, TYPE_LABEL, formatDate, formatPpm2, formatVnd } from "../format";
import "./PredictPage.css";

interface FormState {
  type: PropertyType;
  ward: string;
  area: string;
  frontage: string;
  road: string;
  floors: string;
  bedrooms: string;
  legal: "" | LegalStatus;
  street: string;
}

type Errors = Partial<Record<keyof FormState, string>>;

const INITIAL: FormState = {
  type: "house",
  ward: "",
  area: "",
  frontage: "",
  road: "",
  floors: "",
  bedrooms: "",
  legal: "",
  street: "",
};

const LEVEL_TEXT: Record<PredictResponse["comparable_level"], string> = {
  ward_type: "cùng loại trong phường",
  city_type: "cùng loại trên toàn thành phố (phường này ít dữ liệu)",
  city_all: "trên toàn thành phố (loại này ít dữ liệu)",
};

function parseNum(s: string): number {
  return Number(s.trim().replace(",", "."));
}

function validate(f: FormState): Errors {
  const e: Errors = {};
  if (!f.ward) e.ward = "Chọn phường";
  if (f.area.trim() === "") e.area = "Nhập diện tích";
  else if (!(parseNum(f.area) > 0)) e.area = "Phải lớn hơn 0";
  const optional: [keyof FormState, boolean][] = [
    ["frontage", false],
    ["road", false],
    ["floors", true],
    ["bedrooms", true],
  ];
  for (const [k, int] of optional) {
    const v = f[k] as string;
    if (v.trim() === "") continue;
    const n = parseNum(v);
    if (!(n > 0)) e[k] = "Phải lớn hơn 0";
    else if (int && !Number.isInteger(n)) e[k] = "Phải là số nguyên";
  }
  return e;
}

function optNum(s: string): number | undefined {
  return s.trim() === "" ? undefined : parseNum(s);
}

function formatSigned(v: number): string {
  return (v >= 0 ? "+" : "−") + formatVnd(Math.abs(v));
}

export default function PredictPage() {
  const [form, setForm] = useState<FormState>(INITIAL);
  const [wards, setWards] = useState<string[]>([]);
  const [errors, setErrors] = useState<Errors>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PredictResponse | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .wards()
      .then((w) => {
        if (alive) setWards(w);
      })
      .catch(() => {
        if (alive) setError("Không tải được danh sách phường. Hãy tải lại trang.");
      });
    return () => {
      alive = false;
    };
  }, []);

  const set = <K extends keyof FormState>(k: K, v: FormState[K]) =>
    setForm((f) => ({ ...f, [k]: v }));

  const hasFloors = form.type !== "apartment" && form.type !== "land";

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault();
    const errs = validate(form);
    setErrors(errs);
    if (Object.keys(errs).length > 0) return;
    const req: PredictRequest = {
      property_type: form.type,
      ward_new: form.ward,
      area_m2: parseNum(form.area),
      street: form.street.trim() || undefined,
      frontage_m: optNum(form.frontage),
      road_width_m: optNum(form.road),
      floors: hasFloors ? optNum(form.floors) : undefined,
      bedrooms: optNum(form.bedrooms),
      legal_status: form.legal || undefined,
    };
    setLoading(true);
    setError(null);
    try {
      setResult(await api.predict(req));
    } catch (e) {
      setResult(null);
      setError(friendlyError(e, "khu vực"));
    } finally {
      setLoading(false);
    }
  }

  const numField = (
    k: "area" | "frontage" | "road" | "floors" | "bedrooms",
    label: string,
    step: string,
  ) => (
    <div className="field">
      <label htmlFor={`f-${k}`}>{label}</label>
      <input
        id={`f-${k}`}
        type="number"
        inputMode="decimal"
        min="0"
        step={step}
        value={form[k]}
        onChange={(e) => set(k, e.target.value)}
      />
      {errors[k] && <span className="error">{errors[k]}</span>}
    </div>
  );

  const maxEffect = result
    ? Math.max(1, ...result.factors.map((f) => Math.abs(f.effect_vnd)))
    : 1;

  return (
    <>
    <div className="page-intro">
      <h1>Định giá nhà đất Đà Nẵng</h1>
      <p className="muted">Nhập thông tin bất động sản để xem giá ước tính, khoảng giá và các tin tương tự.</p>
    </div>
    <div className="predict">
      <form className="card predict-form" onSubmit={onSubmit} noValidate>
        <div className="field">
          <label htmlFor="f-type">Loại</label>
          <select
            id="f-type"
            value={form.type}
            onChange={(e) => set("type", e.target.value as PropertyType)}
          >
            {(Object.keys(TYPE_LABEL) as PropertyType[]).map((t) => (
              <option key={t} value={t}>
                {TYPE_LABEL[t]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="f-ward">Phường</label>
          <select
            id="f-ward"
            value={form.ward}
            onChange={(e) => set("ward", e.target.value)}
          >
            <option value="">Chọn phường</option>
            {wards.map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
          {errors.ward && <span className="error">{errors.ward}</span>}
        </div>
        {numField("area", "Diện tích (m²)", "any")}
        <div className="row">
          {numField("frontage", "Mặt tiền (m)", "any")}
          {numField("road", "Độ rộng đường (m)", "any")}
        </div>
        <div className="row">
          {hasFloors && numField("floors", "Số tầng", "1")}
          {numField("bedrooms", "Phòng ngủ", "1")}
        </div>
        <div className="field">
          <label htmlFor="f-legal">Pháp lý</label>
          <select
            id="f-legal"
            value={form.legal}
            onChange={(e) => set("legal", e.target.value as "" | LegalStatus)}
          >
            <option value="">Không rõ</option>
            {(Object.keys(LEGAL_LABEL) as LegalStatus[]).map((l) => (
              <option key={l} value={l}>
                {LEGAL_LABEL[l]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="f-street">Tên đường</label>
          <input
            id="f-street"
            type="text"
            value={form.street}
            onChange={(e) => set("street", e.target.value)}
          />
        </div>
        <button type="submit" className="submit" disabled={loading}>
          {loading ? "Đang định giá…" : "Định giá"}
        </button>
      </form>

      <div className="predict-result">
        {error && (
          <p className="alert" role="alert">
            {error}
          </p>
        )}
        {!result && !error && (
          <div className="card empty-result">
            <p className="muted">Nhập thông tin ở khung bên trái để xem giá ước tính.</p>
          </div>
        )}
        {result && (
          <>
            <section className="card hero" aria-live="polite">
              <p className="hero-label">Giá ước tính</p>
              <div className="price">{formatVnd(result.price_vnd)}</div>
              <div>
                Khoảng {formatVnd(result.interval_low_vnd)} –{" "}
                {formatVnd(result.interval_high_vnd)} (
                {Math.round(result.interval_level * 100)}% khả năng)
              </div>
              <div>{formatPpm2(result.price_per_m2_vnd)}</div>
              <div className="muted small">Mô hình: {result.model_version}</div>
              <p className="disclaimer small">
                Đây là giá rao bán ước tính từ các tin đang đăng, không phải giá thẩm định hay giá giao dịch.
              </p>
            </section>

            {result.factors.length > 0 && (
              <section className="card">
                <h2>Yếu tố ảnh hưởng</h2>
                <ul className="factors">
                  {result.factors.map((f) => (
                    <li key={f.name}>
                      <span className="factor-name">{f.name}</span>
                      <span className="factor-track">
                        <span
                          className={
                            "factor-bar " + (f.effect_vnd >= 0 ? "pos" : "neg")
                          }
                          style={{
                            width: `${(Math.abs(f.effect_vnd) / maxEffect) * 100}%`,
                          }}
                        />
                      </span>
                      <span className="factor-value">
                        {formatSigned(f.effect_vnd)}
                      </span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {result.comparables.length > 0 && (
              <section className="card">
                <h2>Tin tương tự</h2>
                <p className="muted small">
                  Giá ước tính là trung vị giá/m² (có trọng số theo độ giống) của{" "}
                  {result.neighbour_count} tin giống nhất, chọn theo loại nhà, diện tích,
                  phường, tên đường, số phòng ngủ và số tầng. Khoảng giá lấy từ{" "}
                  {result.comparable_count} tin {LEVEL_TEXT[result.comparable_level]}.
                </p>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Tin</th>
                        <th className="num">Diện tích</th>
                        <th className="num">Giá</th>
                        <th className="num">Giá/m²</th>
                        <th className="num">Độ giống</th>
                        <th className="num">Ngày</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.comparables.map((c) => (
                        <tr key={c.listing_id}>
                          <td>
                            <a
                              href={c.source_url}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              {c.title}
                            </a>
                          </td>
                          <td className="num">{c.area_m2} m²</td>
                          <td className="num">{formatVnd(c.price_vnd)}</td>
                          <td className="num">
                            {formatPpm2(c.price_per_m2_vnd)}
                          </td>
                          <td className="num">{Math.round(c.similarity * 100)}%</td>
                          <td className="num">{formatDate(c.first_seen_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            )}
          </>
        )}
      </div>
    </div>
    <div className="predict-listings">
      <ListingsSection headingId="predict-listings-h" />
    </div>
    </>
  );
}
