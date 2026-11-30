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

### `POST /predict`

Request:

```json
{"property_type": "house", "ward_new": "Hải Châu", "area_m2": 80, "road_width_m": 5, "floors": 3, "legal_status": "so_hong"}
```

Response (shape abridged): the estimate, an 80% range, the model name `baseline-ward-type-median-v1`, and 5 comparables.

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

There is no authentication and no rate limiting. Add both (and `/predict` caching) before any public deploy (`plan.md` §8).
