# API

A FastAPI service in `src/dnprice/api/`. It is meant for localhost on the laptop for now.

## Run

```bash
uv sync --extra api --extra rag
uv run dn serve                      # 127.0.0.1:8000
uv run dn serve --silver data/silver # default; or set DNPRICE_SILVER
```

Silver is loaded once at startup, one document per dedup cluster. Restart to pick up a new `dn silver` run.

CORS allows the Vite dev server (`http://localhost:5173`). Add more origins with `DNPRICE_CORS_ORIGINS` (comma-separated).

## Rate limiting and caching

In memory, per process, stdlib only (`src/dnprice/api/limits.py`).

| Env var | Default | Meaning |
| --- | --- | --- |
| `DNPRICE_RATE_LIMIT_CHAT` | 10 | `/chat` requests per minute per client IP |
| `DNPRICE_RATE_LIMIT_DEFAULT` | 120 | requests per minute per client IP for every other endpoint |
| `DNPRICE_PREDICT_CACHE_SIZE` | 1024 | max cached `/predict` responses (LRU) |
| `DNPRICE_CLIENT_IP_HEADER` | unset | header a trusted proxy overwrites with the real client IP (`Fly-Client-IP` on Fly.io); the limiter keys on it. Set it only behind such a proxy |

Setting any of the numbers to `0` turns that feature off.

- **Limiter:** a token bucket per client IP (the socket peer; `X-Forwarded-For` is not trusted because anyone can forge it, so behind a reverse proxy set `DNPRICE_CLIENT_IP_HEADER` to the header the proxy itself writes). The burst equals one minute of allowance. Over the limit the API answers `429` with a `Retry-After` header (seconds) and `{"detail": "Bạn gửi yêu cầu quá nhanh. Vui lòng thử lại sau N giây."}`. `/healthz` is exempt. Idle buckets are swept every minute and at most 10,000 clients are tracked.
- **Cache:** `/predict` responses are keyed by the request body with the ward and street folded (case, accents, spacing) and field order ignored. Responses carry `X-Cache: hit` or `miss`. The cache belongs to the loaded Silver state, so loading Silver again (`reload_silver(app)`, or a restart) empties it. Errors are never cached.
- **Load tests:** all k6 traffic comes from one IP, so run `tests/load/api_smoke.js` with `DNPRICE_RATE_LIMIT_DEFAULT=0 DNPRICE_RATE_LIMIT_CHAT=0 dn serve`. `tests/load/rate_limit.js` (about 15 s) needs the limits on and checks that 429s with `Retry-After` appear while `/healthz` stays 200. Both run with `k6 run -e BASE_URL=http://127.0.0.1:8000 <file>`.

The web app uses the API when `web/.env` contains `VITE_API_URL=http://127.0.0.1:8000`; `VITE_API_URL=/` means the same origin as the page.

## Public demo settings

Used by the `Dockerfile` and `fly.toml` (see `docs/deploy.md`):

| Env var | Meaning |
| --- | --- |
| `DNPRICE_WEB_DIST` | folder of the built web app; when it holds `index.html` the API also serves it at `/`, after every API route |
| `DNPRICE_PUBLIC=1` | turns off `/docs`, `/redoc` and `/openapi.json` |
| `DNPRICE_HIDE_IMAGES=1` | empties `image_url`/`image_urls` in `/listings` and `/listings/{id}`, so the site does not hotlink Mogi/Muaban photos; the link to the original listing stays |

## Endpoints

### `GET /healthz`

```json
{"status": "ok"}
```

### `GET /ops/summary`

Read-only data for the web "Vận hành" view. Not served when `DNPRICE_PUBLIC=1` (404), and the public web build (`VITE_PUBLIC=1`, set in the Dockerfile) has no such tab: the image has no crawl logs or monitor files, so it would only show false alarms. Paths come from env vars, with defaults under `data/`: `DNPRICE_SCORES` (`data/scores`), `DNPRICE_MONITOR` (`data/monitor`), `DNPRICE_MODELS_DIR` (`data/models`, same as the `dn` model commands), `DNPRICE_LOGS` (`data/logs`), `DNPRICE_BRONZE` (`data/bronze`); Silver is the one `dn serve` loaded. Everything is optional: missing folders give empty values, not errors. Error fields are fractions (0.22 = 22%).

```json
{
  "generated_at": "2026-12-10T21:30:00+00:00",
  "crawl": {"new_last_7": 24, "warnings": [], "latest_problem": false,
            "days": [{"ds": "2026-12-10", "state": "ok|failed|incomplete|missed|running|pending",
                      "status": 0, "new": 4, "bronze_missing": [],
                      "sources": {"mogi": {"discovered": 40, "new": 2, "fetched": 20}}}]},
  "live_error": [{"ds": "2026-12-10",
                  "daily": {"n": 8, "mdape": 0.21, "ppe10": 0.3, "ppe20": 0.55},
                  "rolling": {"n": 45, "mdape": 0.22, "ppe10": 0.3, "ppe20": 0.55}}],
  "monitor": {"ds": "2026-12-10", "retrain_requested": false,
              "alerts": [{"rule": "coverage_out_of_range", "severity": "info|warning|retrain", "message": "..."}]},
  "champion": {"version": "v7", "mdape": 0.18, "ppe20": 0.6, "coverage90": 0.9},
  "silver": {"rows": {"listings_current": 871, "listing_versions": 1020, "property_clusters": 871},
             "last_build_ds": "2026-12-09", "last_built_at": "2026-12-09T14:05:00+00:00"}
}
```

`live_error` has one row per day for the last 30 days ending at the latest score partition (`daily` is null on a day with no live listings; `rolling` pools the trailing 7 days). `monitor` is the newest `dt=*.json` written by `dn monitor`, or null. `champion` is null without a registry (`registry.json` with a `champion` version and `<version>/meta.json`).

### `GET /wards`

Wards present in Silver.

### `GET /market/wards`

One row per ward and type: listing count, median price/m², and the 28-day change. The change is given only when both 28-day windows have at least 5 listings; otherwise it is null.

### `GET /market/trends`

Weekly median price/m² and listing count per type, grouped by `first_seen_at`.

### `GET /market/trend`

Trend of the median asking price/m² for one ward and/or property type, for the market page chart. Not to be confused with `GET /market/trends` (all weeks, all types). Served from the Silver loaded at startup, under the default rate limit.

| Query | Default | Meaning |
|---|---|---|
| `ward` | whole city | a known `ward_new`, matched ignoring case and accents; unknown gives `422` `"Không tìm thấy phường: ..."` |
| `property_type` | any | `house`, `apartment`, `land`, `villa`, `shophouse` or `other` |
| `interval` | `week` | `day`, `week` (periods start on Monday) or `month` (calendar months, start on the 1st); dates are UTC. A month is `partial` until the data reaches its last day |
| `periods` | 12 | 1 to 366 periods (366 = one year of days), ending at the newest `first_seen_at` in the data (not the wall clock). The UI maps its ranges 1 tháng / 3 tháng / 6 tháng / 1 năm to e.g. 5 / 13 / 26 / 52 weeks or 3 / 6 / 12 months |

Response:

```json
{"ward": "Hải Châu", "property_type": "house", "interval": "week",
 "points": [{"period_start": "2026-11-09", "median_price_per_m2_vnd": 60000000.0, "listing_count": 6, "low_data": false, "partial": false, "backlog": false}],
 "city_points": [],
 "change": {"first_to_last_pct": 20.0, "last_period_pct": 10.0, "periods_with_data": 3},
 "price_changes": {"listings_tracked": 3, "up": 1, "down": 1, "median_change_pct": -5.0},
 "low_data": false, "note": "Kỳ gần nhất chưa kết thúc, không dùng để tính thay đổi. Đây là giá rao bán, không phải giá giao dịch."}
```

- `points`: listings (one per dedup cluster) grouped by `first_seen_at` period. The window always has `periods` entries; a period with no listings has a null median and `listing_count` 0. Listings without a price/m² or a date are not counted.
- Each point has three flags. `low_data`: fewer than 5 listings (the median is still shown). `partial`: the window's last period, when the data does not reach its final day (a day period is always partial, since a crawl can stop mid-day). `backlog`: the period holding the earliest crawl date; the first bulk crawl has `first_seen_at` cut off on the left (plan §5.3), so those listings are not really new that week. Backlog points are still returned for drawing.
- `change` uses only points that are none of low-data, partial or backlog. `first_to_last_pct` compares the first and last such point; `last_period_pct` the last against the previous one (not necessarily the neighbouring week). Both are null when fewer than 2 such points exist. `periods_with_data` counts them.
- `city_points`: the same series for the whole city with the same `property_type` filter, for a comparison line.
- `price_changes`: from `listing_versions`, over the listings in the filter whose first and latest version both have a price. `listings_tracked` counts them, `up`/`down` those whose asking price moved, `median_change_pct` is the median % move of the changed ones (null if none).
- Top-level `low_data` is true when fewer than 3 points are usable for `change`. `note` is a short Vietnamese text naming each caveat that applies (few weeks of data, first-crawl backlog in the window, last period incomplete) followed by "asking prices, not transactions"; it is null when none applies.

### `GET /listings/{listing_id}`

One listing for the in-site preview. Ids contain `:` (for example `mogi:22755260`). Any listing in `listings_current` works, not only the dedup-cluster card. Unknown id: `404` `{"detail": "Không tìm thấy tin rao."}`. Default rate limit.

Fields: every card field of `GET /listings`, plus `bathrooms, frontage_m, road_width_m, direction, legal_status, ward_old, posted_at, last_seen_at, days_observed` (any can be null), and:

- `price_history`: `[{"date": "YYYY-MM-DD", "price_vnd": float|null}]` from `listing_versions`, oldest first. Consecutive versions with the same price (for example a text-only edit) collapse into one point. Empty when the listing has no versions.
- `ward_median_price_per_m2_vnd`: median price/m² of the cards with the same ward and type; null when fewer than 3 cards or the listing has no ward.
- `vs_ward_pct`: `(own price/m² - median) / median x 100`; null when either is missing.
- `other_sources`: `[{"listing_id", "source", "source_url", "price_vnd"}]` for the other listings in the same dedup cluster.

Never returned: description text, contact fields, seller information. Photo URLs (`image_url`, `image_urls`) are allowed.

### `GET /listings`

Listing cards for the "Tin rao mới" grid. Served from the Silver loaded at startup and covered by the default rate limit.

| Query | Default | Meaning |
|---|---|---|
| `property_type` | any | `house`, `apartment`, `land`, `villa`, `shophouse` or `other` |
| `ward` | any | a known `ward_new`, matched ignoring case and accents; unknown gives `422` `"Không tìm thấy phường: ..."` |
| `min_price_vnd`, `max_price_vnd` | none | inclusive; a card with no price never matches a price filter |
| `sort` | `newest` | `newest` (`first_seen_at` desc), `price_asc`, `price_desc`; cards with no date or price come last |
| `limit` | 12 | 1 to 48 |
| `offset` | 0 | cards to skip |

Response: `{"total": n, "items": [...]}` where `total` counts all matches (for paging). Each item has `listing_id, source, source_url, title, property_type, price_vnd, area_m2, price_per_m2_vnd, bedrooms, floors, ward_new, street, address, first_seen_at, image_url, image_urls`. Numbers, `ward_new`, `street`, `source_url` and `first_seen_at` can be null. `address` is "street, ward, Đà Nẵng" with empty parts skipped. `image_urls` comes from the Silver row's `image_urls` (http/https only) and is `[]` when Silver has none; `image_url` is its first entry or null.

- One card per dedup cluster: the member seen most recently. Its own `first_seen_at` is used.
- No "active" filter: Silver has no active flag, and a listing missing from one crawl may be a crawl gap, so every listing in `listings_current` is eligible.
- Never returned: description text and contact fields.

### `POST /predict`

Request:

```json
{"property_type": "house", "ward_new": "Hải Châu", "area_m2": 80, "road_width_m": 5, "floors": 3, "legal_status": "so_hong"}
```

Response (shape abridged; header `X-Cache: hit|miss`): the estimate, an 80% range (calibrated on out-of-time errors per property type, experiment #006), the model name `comparables-knn-v1`, the 5 most similar comparables (each with `price_per_m2_vnd` and a `similarity` from 0 to 1), and `comparable_level` / `comparable_count` / `neighbour_count`.

Errors (never cached): `422` with a Vietnamese `detail` for an invalid body or a ward not in Silver (`"Không tìm thấy phường: ..."`), and `404` (`"Chưa có tin rao so sánh để định giá."`) when Silver holds no listings to compare with.

Caveat: this is not a trained model. It works like a valuer: it takes the similarity-weighted median price/m² of the 10 listings of the same type most like the request (closest area, same ward, same street, similar bedrooms and floors) and multiplies by the area. The 80% range keeps the 10th–90th percentile width of the ward × type pool (backing off to the whole city when there are fewer than 5), re-centred on that estimate. Small, documented heuristic adjustments apply for road width, floors and legal status. Leave-one-out MdAPE 0.206 vs 0.241 for the old ward × type median (`docs/experiments.md` #005). It will be replaced by a promoted model that beats it (`plan.md` §7.1, §8).

### `POST /chat`

The RAG advisor (`docs/rag.md`).

```json
{"messages": [{"role": "user", "content": "Giá nhà ở Hải Châu khoảng bao nhiêu?"}]}
```

Without a Gemini key (`GEMINI_API_KEY`) it runs in offline rule-based mode, answering from the loaded Silver data.
If the model is overloaded or times out (about 20 s per request), it retries once with a fallback model, then answers offline for that request with a Vietnamese `notice`; it does not return 500 for those cases.

## Privacy

Silver is already scrubbed. The API serves no phone numbers or other contact data.

## Not for public use yet

There is no authentication. Per-IP rate limiting and `/predict` caching exist (above), but add authentication, and a trusted-proxy setting for the client IP, before any public deploy (`plan.md` §8).
