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

Setting any of them to `0` turns that feature off.

- **Limiter:** a token bucket per client IP (the socket peer; `X-Forwarded-For` is not trusted because anyone can forge it, so behind a reverse proxy the proxy must do the limiting or this needs a trusted-proxy setting). The burst equals one minute of allowance. Over the limit the API answers `429` with a `Retry-After` header (seconds) and `{"detail": "Bạn gửi yêu cầu quá nhanh. Vui lòng thử lại sau N giây."}`. `/healthz` is exempt. Idle buckets are swept every minute and at most 10,000 clients are tracked.
- **Cache:** `/predict` responses are keyed by the request body with the ward and street folded (case, accents, spacing) and field order ignored. Responses carry `X-Cache: hit` or `miss`. The cache belongs to the loaded Silver state, so loading Silver again (`reload_silver(app)`, or a restart) empties it. Errors are never cached.
- **Load tests:** all k6 traffic comes from one IP, so run `tests/load/api_smoke.js` with `DNPRICE_RATE_LIMIT_DEFAULT=0 DNPRICE_RATE_LIMIT_CHAT=0 dn serve`. `tests/load/rate_limit.js` (about 15 s) needs the limits on and checks that 429s with `Retry-After` appear while `/healthz` stays 200. Both run with `k6 run -e BASE_URL=http://127.0.0.1:8000 <file>`.

The web app uses the API when `web/.env` contains `VITE_API_URL=http://127.0.0.1:8000`.

## Endpoints

### `GET /healthz`

```json
{"status": "ok"}
```

### `GET /wards`

Wards present in Silver.

### `GET /market/wards`

One row per ward and type: listing count, median price/m², and the 28-day change. The change is given only when both 28-day windows have at least 5 listings; otherwise it is null.

### `GET /market/trends`

Weekly median price/m² and listing count per type, grouped by `first_seen_at`.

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

Response (shape abridged; header `X-Cache: hit|miss`): the estimate, an 80% range, the model name `baseline-ward-type-median-v1`, and 5 comparables.

Errors (never cached): `422` with a Vietnamese `detail` for an invalid body or a ward not in Silver (`"Không tìm thấy phường: ..."`), and `404` (`"Chưa có tin rao so sánh để định giá."`) when Silver holds no listings to compare with.

Caveat: this is not a trained model. It takes the median price/m² of comparables in the same ward and type, backing off to the whole city when there are fewer than 5. The 80% range is the 10th to 90th percentile. Small, documented heuristic adjustments apply for road width, floors and legal status. The 5 comparables are those closest in area. It will be replaced by the promoted model (`plan.md` §7.1, §8).

### `POST /chat`

The RAG advisor (`docs/rag.md`).

```json
{"messages": [{"role": "user", "content": "Giá nhà ở Hải Châu khoảng bao nhiêu?"}]}
```

Without a Gemini key (`GEMINI_API_KEY`) it runs in offline rule-based mode, answering from the loaded Silver data.

## Privacy

Silver is already scrubbed. The API serves no phone numbers or other contact data.

## Not for public use yet

There is no authentication. Per-IP rate limiting and `/predict` caching exist (above), but add authentication, and a trusted-proxy setting for the client IP, before any public deploy (`plan.md` §8).
