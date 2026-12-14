# DaNang Property Price Predictor: Project Plan (v2)

> An automated, self-evaluating valuation pipeline for Da Nang listings:
> crawl → lake → features → train → gate → score → monitor, running unattended every day.
>
> The pipeline and the model are the product. The API, UI and RAG advisor are consumers of it. The UI and a first RAG advisor were built early at the owner's request (2026-11-17); both stay thin until the model is trustworthy.
> The previous plan is kept in `plan_v1.md`, including its full reading list and idea backlog.

---

## Current status and next steps (start here)

**For any agent picking up this work.** Last updated 2026-12-14 (evening). Follow `.claude/CLAUDE.md`, and update this section when a step is finished.

**The owner's current goal is to finish the codebase first.** Since 2026-11-22 the daily crawl (21:00) and the nightly Drive backup (23:30) run on `systemd` user timers (`docs/later.md`). Do not set up accounts unless the owner asks. Training runs in Google Colab, or on the laptop while the data is small (owner, 2026-12-14: a fit takes seconds and under 1 GB RAM; §3.5).

### Done

- `main` has the plan, `docs/sources.md`, a README with design diagrams, and CI (`ci.yml`, plus `ml-smoke.yml` for ML code)
- Crawl foundation: `PoliteClient`, contact scrubber, daily counter (PR #2, removed 2026-11-22: the daily crawl log has the counts)
- Frontier (§5.6) in SQLite with retry and dead-letter states, and the Bronze writer. Bronze is written on every fetch, so daily history is kept (PR #4)
- PII audit `dn audit-pii` (PR #3). The scrubber also removes encrypted (`data-phone-enc`) and partly hidden phone numbers (PR #6)
- `dn crawl --source mogi|muaban` with a shared crawl loop (PRs #7, #8). Stored payloads are reduced to the listing itself, and seller names are removed
- Parser fixtures: 20 Mogi and 22 Muaban scrubbed samples in `tests/fixtures/`
- ML baselines (ward × type median, Ridge), walk-forward split, Colab notebook, verified in a Colab runtime on synthetic data (PR #5)
- **Phase 0 check, adapted (2026-11-10):** a manual run wrote scrubbed Bronze for both sources, a re-run left existing files byte-identical with no duplicates, and the audit passed (20 files, 0 hits). Daily growth and restore wait for `docs/later.md`
- Finding: neither source gives listing coordinates, so geocoding (§3.4) is the main location risk
- Phase 1 start: shared normalizers, Mogi and Muaban parsers, `dn silver` (parse + minimal write-audit-publish + current state) and `dn gold-export` (PRs #13–#17)
- First real crawl: 361 listings (Mogi 180, Muaban 181), 100% parsed, PII audit clean
- **First baselines on real data, run in Colab** (`docs/experiments.md` #001, provisional): ward × type median MdAPE 0.220, Ridge 0.250. Training data and run summary are in Google Drive `dnprice/`
- Old ↔ new ward map (§3.3, PR #19): `src/dnprice/reference/ward_map_danang.csv`, matching every pair seen on Muaban. Run #002: ward × type median 0.200, Ridge 0.224 (both better, control unchanged)
- Dedup clusters across sources (§5.3): `src/dnprice/silver/clusters.py` builds `property_clusters` with incremental, stable IDs, so a property listed on both sites stays in one split side (PR #21). On the 361 real listings: 26 joined (17 text, 9 structured), 21 multi-listing clusters, 7 spanning both sites
- Road width and floors mined from listing text (PR #22): `src/dnprice/parse/text_features.py`, page fields win, None when unsure; parsers v2. On the 361 real listings road_width_m 0 → 113 rows, Mogi floors 0 → 70, Muaban floors 155 → 171; hand-check ≈95% road width, no wrong floors in 19
- `listing_versions` (PR #23): new row when price, area or text changes, rebuilt by `dn silver`
- Geocoding groundwork (PR #24): `docs/geocoding.md` recommends an offline street-centroid table from an OSM Da Nang extract (street + ward is the ceiling; free, no network), Goong as a later fallback once its caching terms are confirmed; `src/dnprice/geo/geocode.py` has a cached, provider-agnostic geocoder. No provider is wired in yet
- §5.4 audits (PR #25): volume, null-rate, row validity, price/m² shift, with a fault-injection test; they report `skipped (insufficient_history)` until 3 days of manifests exist. Scope-polygon audit waits for geocoding
- Web frontend with mock data (PR #27): `web/`, views Định giá and Thị trường, contract in `web/src/api/types.ts`, CI `web.yml`
- RAG advisor v1 (PR #28): retrieval + LLM tool loop + offline mode (Claude at first; switched to Gemini `gemini-3.8-flash` on 2026-11-30, branch `feat/rag-gemini`); offline mode answers on the real Silver data; LLM mode not yet run against the API (needs a key)
- FastAPI service and Hỏi đáp tab (PR #29): `src/dnprice/api/`, `dn serve`; `/healthz`, `/wards`, `/market/wards`, `/market/trends`, `/predict` (baseline only), `/chat`; see `docs/api.md`
- Offline geocoding code (PR #30): `dn build-street-table`, `dn geo-match`, `dn silver --geo-table`, offline street provider; Silver fills lat/lon/geo_precision/h3_r9 when `data/reference/street_centroids.csv` exists. The table is not built yet, `h3` is not installed, and the scope-polygon audit waits for ward polygons
- Old district names in questions (PR #31) now expand to their new wards (`rag/query_parse.py`); 35 golden questions in `tests/golden/questions.jsonl` check the parser offline (LLM mode still not run)
- Query parser (PR #35): bare "nhà" sets the house filter only in a search question or with a house qualifier; "nhà đất" is generic. 44 golden questions
- Listing order check (PR #36): both sources already list newest first, so the low daily `new=` count (~5/day on 22–29/11) is real supply, not a ranking problem (`docs/sources.md`)
- Crawl run alerts (PR #37): `dn crawl-health` classifies recent days as ok/failed/incomplete/missed from logs and Bronze and warns on low volume; `daily-crawl.sh` logs it at start, always writes a done line, pings an optional `DNPRICE_HEARTBEAT_URL` and uses `notify-send` on failure. Found because the 2026-11-26 run stopped half-way unnoticed. Heartbeat not enabled (`docs/later.md`)
- Live backtest (§7.2, PR #38): `dn score --ds` scores each day's first-seen listings with the ward × type median fitted only on earlier listings outside their cluster, as-of prices from `listing_versions`; `dn backtest-report` gives daily and rolling MdAPE/PPE10/PPE20. Real Silver 22–29/11: rolling MdAPE 28.4% on 120 listings (provisional). Not yet in the daily script
- Phase-2 skeleton as code (PR #39): `docker-compose.yml` (PostGIS, MLflow 3.4.0, Airflow 3.0.6 LocalExecutor), thin DAGs (`ingest_mogi`, `ingest_muaban`, asset-triggered `silver_daily`, `gold_daily` placeholder), `Makefile`, `docs/runbook.md`, static DAG test. First started 2026-11-30 at the owner's go-ahead: all services healthy, the four DAGs parse (paused), ~2.2 GB RAM; three first-start fixes are in `docs/runbook.md`. No DAG triggered yet; the systemd timer stays the scheduler
- Frontier fetches never-seen listings first (PR #40), so a daily fetch cap can't starve new listings
- Muaban crawls three Da Nang sale categories (PR #41): houses/villas, apartments, land; sources have `feeds`, `--max-pages` per feed; Muaban fetch cap 600/day (`DNPRICE_MUABAN_MAX_FETCH`), ~630 requests at the same 5 s rate
- Serving hardening: per-IP token-bucket rate limiting (`/chat` 10/min, others 120/min, `/healthz` exempt, 429 + `Retry-After`; `DNPRICE_RATE_LIMIT_CHAT`/`_DEFAULT`, 0 disables), a 1024-entry LRU `/predict` cache (`X-Cache`, cleared on Silver reload), `/predict` returns 422/404 instead of 500 for an unknown ward or no comparables, and k6 scripts in `tests/load/` (p95 `/predict` 28 ms at 20 VUs). Trusted-proxy client IP added for the demo deploy (`DNPRICE_CLIENT_IP_HEADER`); auth is still open
- Web redesign (2026-11-30): bright white theme with light/dark mode, sticky header, "Tin rao mới" listing grid from the new `GET /listings` (one card per cluster, filters, paging), floating "AI tư vấn, hỗ trợ" chat widget replacing the Hỏi đáp tab. The crawler now keeps listing photo URLs only (never files; at most 8 per listing, avatars excluded; parsers v3), shown hotlinked in the local UI with a link to the original; review before any public deploy (`docs/sources.md`)
- Market trend and listing preview (2026-11-30): `GET /market/trend` (weekly/daily median asking price/m² per ward and type with a city comparison line; points flagged `low_data` (<5 listings), `partial` (period not finished) and `backlog` (first bulk crawl), all excluded from the ±% change; Vietnamese caveat note; price-change counts from `listing_versions`) and `GET /listings/{id}` (price history, ward-median comparison, other sources of the same cluster; no description or contact fields). UI: "Xu hướng giá theo khu vực" in Thị trường (ward picker, ±% tiles muted when data is thin, SVG chart) and an in-site listing preview (photo gallery, facts, price history, `?listing=` deep link), also opened from chat citations. First real crawl with the Muaban categories (2026-11-30): 353 new listings, 830 in Silver, 666 with photo URLs
- Trend ranges (2026-11-30): `/market/trend` also takes `interval=month` (calendar months) and up to 366 periods; the UI picks a range (1 tháng, 3 tháng, 6 tháng, 1 năm) and a granularity (Ngày, Tuần, Tháng), disabling combinations that make no sense (one monthly point, or crowded daily points past 3 months). With data only since 2026-11-10, monthly views show one point until December
- `/predict` uses nearest comparables (2026-12-13, PR #50): the similarity-weighted median price/m² of the 10 most similar listings of the same type (area, ward, street, bedrooms, floors), with a similarity score per comparable shown in the UI. Leave-one-out on 871 listings: MdAPE 0.206 vs 0.241 for the ward × type median, better for every type (`docs/experiments.md` #005, `dnprice.ml.loo_eval`). This is the new bar a fitted model must beat
- Demo deploy prep (2026-12-13, `chore/deploy-demo`): one Docker image (Node builds `web/dist`, Python slim + uv with the `api` and `rag` extras) that serves the web app and the API on the same origin, with `data/silver` copied in at build time (never on GitHub). Target Fly.io (`fly.toml`, region `sin`, one 512 MB machine); on 2026-12-14 switched to Render's free web service with a private GHCR image, to go live the same day at no cost (sleeps after 15 min idle). Public settings: API docs off, photos hidden, rate limit keyed on `Fly-Client-IP`, `/chat` offline unless a Gemini key is set as a secret. Steps in `docs/deploy.md`

- Model loop (2026-12-14, PR #52): `python -m dnprice.ml.fit` trains a HistGradientBoosting challenger (L1 on log price, ml group) with split-conformal 90% intervals per type and registers it in `data/models/`; stdlib `dn gate` (§7.1: ≥1% MdAPE gain, paired bootstrap CI, slice guardrails, coverage 87–93%), `dn promote --approve` (manual for the first 3, 7-day shadow), `dn rollback`, `dn models`; `/predict` serves the champion when one exists, else comparables. See `docs/model-loop.md`. No model trained on real data yet
- Monitoring and ops dashboard (2026-12-14, PR #53): `dn monitor` (§7.3: 7-day MdAPE/PPE20, 28-day coverage, retrain flag `data/monitor/retrain_requested`, crawl health), `GET /ops/summary` and the web "Vận hành" tab with live error per day. This replaces Grafana/Metabase in §8 for now (no Postgres needed)
- Whole loop scheduled (2026-12-14, PR #54): the daily script runs score, backtest-report and monitor after Silver; DAGs `gold_daily`, `score_daily`, `train_weekly` (skips under 200 new listings unless a retrain is requested; never promotes); `make loop DS=... [SKIP_CRAWL=1]`. **Phase 2 exit check (2026-12-14):** `make loop DS=2026-12-11 SKIP_CRAWL=1` ran audit → Silver → Gold → score → backtest → monitor on a real day; on 2026-12-13 the volume audit correctly halted publish (4 Muaban records). Live backtest backfilled for all Silver days: 7-day MdAPE 28.4% on 116 listings, rolling 28-day 37.0% (provisional)

- Demo live on Render (2026-12-14, PR #57): free web service from a private GHCR image, https://dnprice-demo-latest.onrender.com. Deep Mogi crawl the same day: Silver 876 → 1181 listings. Range recalibrated on 542 out-of-time rows; first GBM on real data failed the gate (`docs/experiments.md` #007)

### Do next, in order

1. Keep the daily crawl healthy: 2026-12-09 missed, 12-10 and 12-12 had no network at 21:00 (DNS failure), 12-13 Mogi failed on SSL and Silver failed because the disk was full (now 34 GB free; Docker images use ~16 GB, 8 GB reclaimable). Check `dn crawl-health` and the "Vận hành" tab daily
2. Retrain after a few more weeks of crawl (`python -m dnprice.ml.fit` on the laptop or in Colab, then `dn gate`; first promotions need `dn promote --approve`). First run 2026-12-14 (#007): the GBM failed the gate and lost to comparables (0.345 vs 0.330). `dn gate` also checks `beats_served` against the comparables estimator (2026-12-14)
3. ~~Live interval bounds and shadow predictions in `dn score`~~ done 2026-12-14: score rows carry the served estimator's price, its interval and level, and the shadow challenger's price; the monitor judges coverage against each row's level
4. Advisor LLM mode, tried 2026-12-14 with the owner's key: `gemini-3.8-flash` and `3.7-flash` returned 503 (overloaded), `gemini-3.5-flash-lite` answered 11 golden questions in ~4 s each with valid citations and no wrong ward or type, then the key hit its quota (429). The advisor now falls back to 3.5-flash-lite and then offline (PR #62). Still to do: finish the 44 golden questions when quota allows; before putting the key on the public demo, set a spending cap and `DNPRICE_RAG_MODEL=gemini-3.5-flash-lite`
5. ~~Street table~~ done 2026-12-14 on the laptop (`docs/geocoding.md`): 81% of listings with a street geocoded, `h3` as the `geo` extra. Still open: the scope-polygon audit once ward polygons exist, and using lat/lon in `/predict` and the model
6. Switch scheduling from the systemd timer to Airflow (`docs/runbook.md`), and enable the healthchecks.io heartbeat once the owner has the ping URL (`docs/later.md`)
7. Let the daily crawl run so walk-forward validation and the history-based audits become possible, then the O1–O4 experiments (§6.4)

Keep real crawls small while developing, and show the owner the evidence for each exit criterion before moving on.

### Known issues

- The guard reads the branch when a command starts, so create a branch in a separate command before committing
- Muaban re-dates old listings every night, so `posted_at` is unreliable there; use `first_seen_at` (§5.3)
- For Muaban apartments `street` falls back to the project name when the address has no street
- The 2026-11-26 run stopped half-way (Muaban has no Bronze that day)
- Live backtest 2026-11-30 (346 listings, MdAPE 61.7%) is the first crawl of the new Muaban categories, really a backlog, but only the first observation date is flagged `is_backlog`; it inflates the rolling 28-day error until it leaves the window
- The `/predict` cache is not keyed on model version: restart the API after a promotion

---

## 1. What changed from v1, and why

| # | v1 | v2 | Why |
|---|---|---|---|
| 1 | Crawl work is spread over weeks 1–2, automation arrives in week 8 | **A daily crawler runs from week 1 on the laptop** | Listing history cannot be backfilled. Listings stay online for a while, so a missed day or two costs little, but weeks not crawled are lost validation data |
| 2 | Notebooks and models first, pipeline later | **Walking skeleton first**: a baseline model runs end-to-end through the DAG by week 4 | Avoids rewriting notebooks into pipelines; every later improvement ships through a working loop |
| 3 | One row per listing in Silver | **Append-only observations, plus derived versions and current state** | Price changes, time on market and disappearance are signal, and point-in-time features need history |
| 4 | Drift monitoring is the main health signal | **Daily live backtest** (§7.2) | Asking prices are known at posting, so labels arrive immediately. Real error can be measured daily |
| 5 | `deal_score` computed for all listings | **Only from a model trained before the listing was first seen** | A model that trained on a listing's own price shrinks its residual, so the score is biased |
| 6 | kNN price features "out-of-fold" | **As-of features**: only earlier listings, never the same dedup cluster | OOF alone still lets future prices leak into past rows |
| 7 | Time split *and* spatial CV, no primary | **One primary protocol**: walk-forward. Spatial CV is a secondary diagnostic | Promotion decisions need one unambiguous number |
| 8 | 10-model ladder | **Ordered optimization program** (§6.4): data → target → features → model → tuning | Most of the gain is expected before the choice of algorithm. Exotic models move to the backlog |
| 9 | MLflow `Production` stage | **Registry aliases**: `@champion`, `@challenger` | Stages are deprecated in favour of aliases |
| 10 | PII dropped at Bronze → Silver | **Scrubbed before Bronze is written** | v1 keeps phone numbers and names indefinitely in the "immutable" raw layer |
| 11 | Terraform, ECS, RDS, ALB, CloudFront | **Laptop + docker compose + off-laptop backup** (§3.5) | A solo daily batch doesn't need it, it costs nothing, and the effort belongs in the pipeline |
| 12 | User-facing Refresh button with SSE | **Dropped from core.** Operators trigger DAGs from Airflow | Lets anonymous clicks drive a crawler, which conflicts with polite crawling, and costs a lot of plumbing |
| 13 | "Airflow or Prefect/Dagster", "optional" dbt, DVC, GE, Iceberg | **Decided, see §2** | Open tool choices stall work |

### What v2 takes from BKPrice

Reviewed: the [HackMD note](https://hackmd.io/@jjleeblogger/S1bNfUkjR) (PDF copy), the [demo video](https://www.youtube.com/watch?v=n0p-MyRImiQ), and the author's public repos (`datn-prepare-data`, `feast-manage-feature-pipeline`, `airflow-etl-train-test-pipeline`). The thesis itself was not available.

BKPrice covers Hanoi (60%) and HCMC (40%), about 270k clean listings and about 1,000 new per day. It has no Da Nang data, and Da Nang volume should be expected to be much lower.

**Adopted**

| BKPrice idea | How v2 uses it |
|---|---|
| Ordered stages: crawl → clean → store → build dataset → trigger training | Idempotent CLI steps sequenced by Airflow (§5.1, §5.5) |
| URL pool, seen-URL dedup, content checksum, retry service, dead-letter queue | Same behaviour, in one Postgres table instead of Kafka and Redis (§5.6) |
| Per-stage reports to Discord (counts, source, time range) | Per-stage summary after each DAG (§5.5) |
| Cronitor job monitoring | Dead-man's switch (§5.5) |
| Airflow + MLflow, charts and feature importance logged per run | Adopted (§7.1) |
| Feast, versioned feature sets (v0–v5) | Adopted as reusable views combined into versions (§6.2) |
| Facility counts at 500/1000/2000 m, distance to landmarks, nearest listings, population and density | Added to the feature plan (§6.2) |
| GMM and PCA features | Kept as one measured experiment, fitted inside folds (O3) |
| "Batch size ≥ 1000" gate before training | Minimum-new-data condition on retraining (§7.1) |
| Train many models, compare in MLflow | Kept as a bounded comparison in O4 |
| Function-calling chatbot that drives the pipeline | Optional ops tool, after core (§8) |

**Deliberately different**

| Observed in BKPrice | v2 instead | Why |
|---|---|---|
| Kafka (3 brokers), Redis, Debezium, Elasticsearch | Postgres frontier + batch | About 90 s of work per day at their volume, and less for Da Nang |
| Proxy layer in the crawl architecture | No proxies for access | Conflicts with §3.1 |
| Up to 132 model × version × city runs, twice daily, about 3–4 hours per pipeline | One weekly retrain; broad comparison only during O4 | Most of that compute re-confirms known results |
| Target is raw price in million VND/m², model selected on RMSE | Log-scale target, MdAPE (§6.1) | RMSE on raw prices is dominated by expensive listings |
| `GridSearchCV(cv=5)`: no time ordering or duplicate grouping | Walk-forward with cluster grouping (§6.3) | Reposts can land in both train and validation folds |
| Holdout is a fixed row offset (`iloc[35000:]`) of the saved dataset | Most recent 14 days, untouched by training | The window doesn't move with new data and may overlap training rows |
| Incremental update: pretrained model + small new batch, blend weight searched over ±0.001 | Full refit on a rolling window | In the two published run screenshots this reached mean test R² of −0.21 and −0.41 |
| Best run chosen by CV score, no baseline comparison found | Baseline, slices, shadow, then promote (§7.1) | No check that the "best" model is good |
| Contact details remain in stored descriptions | Scrubbed before storage (§5.2) | A phone number is visible in a sample dataset row |
| One view per version per city (72 views) with a short TTL | Reusable feature groups, TTL set deliberately (§6.2) | Avoids duplicated definitions and silently dropped features |

The screenshots are only two update runs and don't establish BKPrice's overall accuracy. Treat its architecture as the useful part, and don't borrow its accuracy claims or thresholds.

---

## 2. Goals and decisions

**Problem:** estimate a *fair asking price* for a Da Nang property, with an honest prediction interval. Asking price is not transaction price, and the outputs must say so.

**Definition of done**

- [ ] The pipeline runs on schedule for 14 consecutive days, catching up by itself after the laptop was off, with retries, alerts and no manual repair
- [ ] A broken source is stopped by an audit before it reaches Silver (proven with a fault-injection test)
- [ ] Any historical training set can be rebuilt byte-for-byte from a manifest hash
- [ ] Champion beats the ward × type median baseline on MdAPE by ≥ 25% on walk-forward folds
- [ ] 90% intervals cover 87–93% of out-of-time listings, overall and per property type
- [ ] A new model is trained, gated, shadowed and promoted (or rejected) with no human step
- [ ] Live error per day is visible on a dashboard

| Area | Decision | Not using (for now) |
|---|---|---|
| Orchestration | **Airflow 3**, LocalExecutor, asset-triggered DAGs | Prefect, Dagster, Celery |
| Lake | Parquet on local disk (via `fsspec`, so moving to S3-compatible storage is a config change), backed up nightly | MinIO, Iceberg, Delta, Spark |
| Transforms | Phases 0-1: **stdlib Python writing gzip JSONL** (no pandas on the laptop); from phase 2 **DuckDB SQL + Polars** | dbt (revisit if SQL models exceed ~20) |
| Crawl state | **SQLite frontier file** in phases 0-1, Postgres table from phase 2 (§5.6) | Kafka, Redis, Debezium |
| Data quality | **Pandera** + custom volume/parse audits | Great Expectations |
| Data versioning | Immutable partitions + manifest hash logged to MLflow | DVC |
| Feature store | **Feast**: DuckDB offline, Postgres online | Custom feature store |
| Experiments and registry | **MLflow** with aliases | SageMaker |
| Modeling | LightGBM, CatBoost, Ridge, Optuna, SHAP, conformal | see backlog §6.6 |
| Database | One Postgres instance + PostGIS: separate DBs for Airflow, MLflow, serving | Managed RDS |
| Hosting | **Laptop** + compose, nightly backup off the laptop (§3.5) | VPS until a public demo is needed; ECS, Terraform |

---

## 3. Before writing pipeline code

### 3.1 Source spike (week 1): pass or drop

Candidates: Meeyland, Mogi, Muaban, Batdongsan (all crawled by BKPrice in 2024, which says nothing about whether they permit it today), Chotot, Alonhadat. A source qualifies only if **all** hold:

1. `robots.txt` allows the paths, and the Terms of Service do not forbid collection. Record this in `docs/sources.md` with the date checked
2. Reachable at low request rates with no anti-bot circumvention. **If a source blocks automated access, drop it. Do not evade.**
3. Exposes price, area, property type and a location at ward level or better
4. Enough Da Nang volume to matter (measure new listings per day)
5. Exposes a stable listing ID and ideally coordinates

Target two qualifying sources. If only one qualifies, proceed with one.

### 3.2 Legal and data handling

- Vietnam's Personal Data Protection Law (91/2025/QH15) has applied since 1 Jan 2026. Whether public listings are exempt could not be confirmed, so **assume contact details are personal data and never store them.** Get real legal advice before any commercial use
- "Non-commercial" does not override a site's Terms of Service
- The public demo shows predictions and aggregates. It does **not** republish listing text, photos or contact details
- Every output carries a disclaimer: an estimate of asking price, not an appraisal or investment advice

### 3.3 Geographic scope

Since 1 July 2025 Da Nang includes former Quảng Nam: 94 commune-level units (23 wards, 70 communes, 1 special zone), with no district tier.

- **v1 scope: the former Da Nang urban area.** Former Quảng Nam is a different market with sparse data. Add it later as a measured expansion
- Keep `ward_new` and `ward_old` plus an old ↔ new mapping table, since listings use both naming schemes. Build it from Resolution 1659/NQ-UBTVQH15 and spot-check it

### 3.4 Geocoding reality

Many listings give only a street or ward. Store `geo_precision` (`exact | street | ward`) and use it as a feature and an evaluation slice. Prefer source-provided coordinates. The public Nominatim service has a strict usage policy and is unsuited to bulk use, so evaluate Goong or a self-hosted instance, and always cache.

### 3.5 Hosting: the laptop is the server

Measured on 2026-11-09: 20 CPU threads, 15 GB RAM, **9.2 GB free disk (94% full)**.

- **Free at least 30 GB before phase 2.** Airflow, Postgres and MLflow images plus Python ML packages won't fit otherwise
- **Phases 0–1 need almost nothing:** the crawler is a small script on a `systemd` user timer. `Persistent=true` runs a missed job at next boot, and `loginctl enable-linger` keeps timers running when logged out
- **Phase 2 onward:** start the compose stack only when needed. It should fit in RAM, but close heavy apps while training
- **Coverage:** keep the laptop on during the scheduled hour when possible. Record every missed day in the daily summary, and judge freshness in days covered, not perfection
- **Backup is mandatory:** one disk failure would lose irreplaceable history. Chosen: Google Drive. `infra/backup/backup-to-drive.sh` puts everything under one folder, `gdrive:dnprice/data/` (Bronze copied and never deleted, Silver/Gold/logs mirrored, SQLite as consistent snapshots), run nightly by `dnprice-backup.timer` (enabled 2026-11-22). One restore tested: 368 files identical
- **Training runs in Google Colab** to spare the laptop, or on the laptop while the data is small (owner, 2026-12-14) (`notebooks/train_colab.ipynb`). ML libraries are the optional `ml` dependency group and are not installed by a plain `uv sync`. Data reaches Colab through Google Drive, never GitHub
- **Oracle Always Free:** not recommended for a first project. Its limits were reportedly halved in 2026, idle instances can be reclaimed, and capacity is often unavailable
- **When to move:** only when a public demo must stay online, or the laptop misses too many days. A small paid VPS or a free demo host can then run the thin UI

---

## 4. Architecture

```
                         Airflow 3 (schedule, retries, assets, backfill)
                                         │  calls idempotent CLI steps
 ┌───────────────────────────────────────┼──────────────────────────────────────┐
 │ INGEST            Sources ─▶ polite fetch ─▶ PII scrub                        │
 │                                 │                                            │
 │ BRONZE            raw .json.gz / .html.gz   source=/dt=      immutable       │
 │                                 │  parse                                     │
 │ SILVER (WAP)      _staging ─▶ AUDIT ─▶ publish manifest                       │
 │                       │         └─ fail: quarantine + alert, downstream halts│
 │                       ▼                                                      │
 │                   observations ─▶ versions ─▶ current ─▶ property clusters    │
 │                                 │                                            │
 │ GOLD              Feast sources: listing, geo, market (as-of)                │
 └─────────────────────────────────┼────────────────────────────────────────────┘
                                   │ point-in-time join
             ┌─────────────────────┴───────────────┐
             ▼ weekly                              ▼ daily
     ┌───────────────┐   @challenger       ┌────────────────────┐
     │ Train + eval  │────────────────────▶│ Score new listings │
     │ MLflow        │                     │ champion + shadow  │
     └───────┬───────┘                     └─────────┬──────────┘
             ▲                                       ▼
             │ gate: offline + shadow      ┌────────────────────┐
             │ promote or reject @champion │ Live backtest,     │
             └─────────────────────────────│ drift, alerts      │
                                           └─────────┬──────────┘
                                                     ▼
                                     Postgres/PostGIS ─▶ FastAPI ─▶ thin UI
                                                     (later: RAG advisor)
```

---

## 5. Data pipeline

### 5.1 Step contract (applies to every stage)

- A CLI command: `dn silver --ds 2026-11-09`. Airflow calls it and holds no business logic
- **Idempotent**: re-running a date replaces that partition's output and creates no duplicates
- **Deterministic from inputs**: reads only published partitions, writes a manifest (input hashes, row counts, git SHA, schema version)
- Runnable and testable without Airflow

### 5.2 Layers

| Layer | Contents | Notes |
|---|---|---|
| **Bronze** | Scrubbed raw payloads, partitioned `source=/dt=` | Immutable, so a parser fix can replay history. Includes fetch metadata (URL, time, status) |
| **Silver** | Typed, normalized, geocoded data | Published only through write-audit-publish |
| **Gold** | Feature sources and training snapshots | Rebuildable from Silver at any time |

**PII scrub:** drop contact fields by denylist on JSON payloads, remove contact nodes and mask phone patterns on HTML and **inside free-text descriptions**, *before* the first write. A daily audit samples Bronze for phone-number patterns and fails on any hit.

### 5.3 Silver tables

| Table | Grain | Purpose |
|---|---|---|
| `listing_observations` | listing × crawl day, append-only | Source of truth for everything below |
| `listing_versions` | new row when price, area or text changes | Price history, point-in-time reads |
| `listings_current` | listing | First/last seen, active flag, days observed |
| `property_clusters` | listing → stable `cluster_id` | The same property across reposts and sources |

Core fields: `listing_id, source, source_url, first_seen_at, last_seen_at, posted_at, property_type, price_vnd, area_m2, price_per_m2, frontage_m, road_width_m, alley_flag, bedrooms, bathrooms, floors, direction, legal_status, furniture, title, description, ward_new, ward_old, address_raw, lat, lon, geo_precision, h3_r9, image_count, cluster_id, parser_version`.

Derived tables are pure functions of observations and are rebuilt, which is why no table format is needed.

**Phases 0-1 storage:** Silver and Gold are gzip JSON Lines (`.jsonl.gz`, deterministic bytes) written with the standard library, so the laptop needs no pandas or pyarrow; `dnprice.ml.train` reads them (and parquet) in Colab/CI. `listing_observations`, `listings_current`, `listing_versions` and `property_clusters` exist so far. `property_clusters` is built by `dn silver` after `listings_current`, and Gold takes `cluster_id` from it, so reposts are grouped in splits.

**Dedup:** block on ward + type + area bucket, then match on price, geo distance and text similarity. Assign new listings to existing clusters incrementally. Reclustering from scratch changes IDs and silently corrupts group splits.

**Dedup, current version:** there are no coordinates yet, so matching blocks on type + area (±2%) + price (±5%), then accepts a pair on text similarity (3-word shingle Jaccard ≥ 0.5) or on a structured rule (same ward + street, area ±1%, price ±2%, not for apartments). A new listing that bridges two clusters does not merge them. Add geo distance once geocoding (§3.4) lands.

**`posted_at` caution:** listings get bumped and reposted. Treat `first_seen_at` as the event time. The first crawl's `first_seen_at` is left-censored, so mark those rows as backlog.

### 5.4 Write-audit-publish gates

Silver writes to `_staging`. Publishing the manifest is the atomic commit, and downstream reads only through manifests.

| Audit | Starting threshold | On failure |
|---|---|---|
| Fetched volume vs 7-day median | ≥ 50% | Halt source, alert |
| Parse success | ≥ 95% | Halt source, alert, quarantine |
| Required-field null rate vs trailing mean | within +10 pts | Halt source, alert |
| Pandera schema and ranges | 100% of published rows | Quarantine rows |
| Point falls inside scope polygon | ≥ 90% of geocoded rows | Warn |
| Median price/m² shift by type vs 28-day | within ±25% | Warn: likely a unit or parser bug |
| PII pattern scan | 0 hits | Halt source, alert |

A halted source does not block other sources. Thresholds are starting points and should be recalibrated after 30 days of data.

**Outliers:** hard validity rules (impossible values, unit errors) run in Silver. Statistical trimming belongs in the training config, is fitted on training folds only, and is *never* applied to evaluation rows beyond the validity rules. Report the share removed.

### 5.5 DAGs

| DAG | Trigger | Tasks |
|---|---|---|
| `ingest_<source>` | Daily | discover → fetch (dynamic task mapping) → write Bronze → volume audit |
| `silver_daily` | Asset: Bronze | parse → normalize → geocode → dedup → audit → publish |
| `gold_daily` | Asset: Silver | build feature sources → Feast materialize |
| `score_daily` | Asset: Gold | score new listings (champion + challenger) → live backtest → monitor → publish |
| `retrain_weekly` | Weekly | snapshot → train → evaluate → offline gate → register `@challenger` |
| `promote_daily` | Daily | if a challenger has completed its shadow window → final gate → move alias or reject |
| `tune_monthly` | Monthly | Optuna study → write new params to config for the next retrain |
| `reparse_backfill` | Manual | Replay Bronze through a new parser version |

Reliability: `catchup` per DAG is explicit, tasks retry with backoff, failures alert via Telegram or email, and a **dead-man's switch** (an external heartbeat such as healthchecks.io or Cronitor) catches the case where the scheduler itself dies and cannot alert. Each stage posts a one-message summary to Discord or Telegram: source, rows in/out, rejected rows, time range, duration.

### 5.6 Crawl frontier, retries and dead letters

One table, `crawl_frontier`, gives the behaviour of BKPrice's URL pool, dedup services, checksum DB, retry service and DLQ at this project's scale:

`source, listing_key, url, first_seen_at, last_seen_at, content_hash, status (pending | fetched | failed | dead), attempts, next_retry_at, last_error` (plus `last_fetched_at`, used to re-queue a listing on each new crawl day)

**Storage:** a SQLite file (`data/state/frontier.db`) in phases 0-1, because the laptop then needs no database server. It moves to Postgres in phase 2 with the same columns, so the change is mechanical. SQLite means a single crawl process; the Postgres version adds `SKIP LOCKED` for parallel tasks.

- **Discover** upserts listing keys, so a seen URL is never queued twice, and updates `last_seen_at`
- **Fetch** takes pending rows (phases 0-1: one process; Postgres: `SELECT … FOR UPDATE SKIP LOCKED` so parallel tasks don't collide), so an interrupted run resumes where it stopped. Each new crawl day, `discover` returns already-fetched listings still online to `pending`, so every day gets an observation
- **Every fetch writes Bronze**, even when the content hash is unchanged. The frontier keeps only the latest sighting, so the one-file-per-listing-per-day Bronze partition is what records each daily observation for `listing_observations`. A small gzip file per listing per day is cheap at Da Nang volume. `mark_fetched` still reports whether the content changed, for the daily summary
- **Failures** retry with exponential backoff, become `dead` after N attempts, and appear in the daily summary and a manual replay DAG
- Never clear this state between runs. Bronze and the frontier are the replay guarantee

If volume ever makes this the bottleneck, introduce a queue then, with the measurement that justifies it.

---

## 6. Model optimization

### 6.1 Target and metrics

- **Prediction target:** total price (log) vs price per m² (log) is experiment O1. Price per m² puts area on both sides of the relationship, so don't assume it wins
- **Primary metric: MdAPE on total price**, because MAE in VND is dominated by luxury listings. Train with L1 on log scale, which aligns with it
- **Guardrails:** PPE10, PPE20, interval coverage, and bias by slice
- **Slices:** property type, ward, price band, `geo_precision`, source
- **Reported, not gated:** MAE, RMSE, R², COD and PRD. COD and PRD are ratio-study measures designed for sale prices, so treat them as indicative here
- If a mean-scale VND estimate is ever reported, correct for retransformation bias (smearing). Plain `exp()` gives approximately a median

### 6.2 Features, with point-in-time correctness

Every feature row is keyed by entity and `event_timestamp = first_seen_at`. Training uses Feast's point-in-time join.

| Feature view | Entity | Examples |
|---|---|---|
| `listing_attrs` | `listing_id` | area, frontage, road width, alley, floors, legal status, geo precision |
| `listing_text` | `listing_id` | keyword flags, later embeddings |
| `geo_distance` | `h3_r10` | distance to beach, Hàn river, center, airport, major roads, named landmarks |
| `geo_facility` | `h3_r10` | counts within 500/1000/2000 m per amenity: school, kindergarten, university, hospital, market, restaurant, cafe, bank, ATM, fuel, parking, police, worship (from a local OSM extract, cached per cell) |
| `area_population` | `ward_new` | population, density (log-scaled) |
| `area_market` | `h3_r8`, `property_type` | lagged rolling median price/m², listing count, trend |
| `ward_market` | `ward_new`, `property_type` | same, as a fallback for sparse cells |

- **Why spatial entities:** `/predict` on a hypothetical property has no `listing_id`, so a single-entity design cannot serve it
- **Sparse cells:** shrink market features down the hierarchy H3 r9 → r8 → ward → city (empirical Bayes), and include the sample count as a feature
- **Feature-set versions:** define reusable views once and express each version as a Feast `FeatureService` (`fs_v0_attrs`, `fs_v1_geo`, …). The version name is logged with every run
- **TTL:** a Feast view's TTL silently drops values older than the window in a point-in-time join. Static views get a long TTL, market views one that matches their update rate, and a test asserts expected non-null rates
- **Comparables:** k nearest listings strictly earlier than the row, excluding its own cluster
- **Never available at first sight, so never a feature:** days on market, later price drops, last-seen date
- **Request-time transforms** (ratios, H3 lookup) live in one Python module used by both training and serving, guarded by a parity test

### 6.3 Evaluation protocol

| Component | Definition |
|---|---|
| **Primary** | Walk-forward: train to T, 7-day embargo, test the next 14 days, at least 4 folds |
| **Grouping** | A `cluster_id` belongs to one side only, assigned by its first appearance |
| **Gate window** | The most recent 14 days, untouched by training and tuning |
| **Secondary** | Spatial block CV by H3 r6/ward: "how well does this generalize to an area with no data?" |
| **Noise floor** | Repeat the reference config with 5 seeds. An improvement smaller than this spread is not an improvement |

Honest limitation: walk-forward needs about 8 weeks of daily crawls to mean much. Before that, use grouped CV and label results **provisional**.

### 6.4 Optimization program (run in this order)

Each experiment changes one thing, states a hypothesis first, is config-driven, and logs the manifest hash, git SHA and config to MLflow. Keep a change only if it beats the noise floor.

| Step | Question | Experiments |
|---|---|---|
| **O0 Data** | How much is cleaning worth? | Ablate dedup, outlier rules, `geo_precision` filtering |
| **O1 Target and loss** | What should be optimized? | log total vs log per-m²; L1 vs Huber vs L2 |
| **O2 Segmentation** | One model or several? | Global with type feature vs per-type (land, house, apartment) |
| **O3 Features** | Which groups earn their cost? | Add in order: attrs → distance → facility counts → population → market → comparables → text flags → GMM/PCA → embeddings |
| **O4 Family** | Which learner? | One bounded sweep on the best feature set: Ridge, kNN, RF, XGBoost, LightGBM, CatBoost, MLP. Carry forward the top 2 |
| **O5 Training window** | How much history helps? | Rolling window length, recency weighting |
| **O6 Tuning** | What is left in hyperparameters? | Optuna TPE with pruning, walk-forward objective, bounded at ~100 trials |
| **O7 Blend** | Is a blend worth the complexity? | Weighted average of the top 2 only. Keep only if it beats the noise floor by a clear margin |
| **O8 Uncertainty** | Are intervals honest? | Conformalized quantile regression, calibrated on the newest window, per segment (see below) |
| **O9 Pruning** | Can the model get cheaper? | Drop low-value features via permutation/SHAP; check latency and size budgets |

GMM/PCA: facility counts are visibly multimodal, so GMM component labels may help linear models. Scale inputs before PCA and fit both inside each fold. Don't assume a gain on GBDTs, since trees can already split on those modes.

Refit policy: always retrain fully on the rolling window. Incremental updates on small batches are only worth revisiting if full refits become too slow, which is unlikely at this data size.

Intervals: conformal guarantees assume exchangeability, which time drift weakens. Calibrate on a window later than the training data, recalibrate every retrain, and track live coverage.

### 6.5 Baselines

Every report includes: (1) ward × type median price/m² × area, (2) Ridge hedonic. A model that can't beat (1) doesn't ship.

### 6.6 Backlog (only after O0–O9 plateau)

TabPFN, FT-Transformer, GWR/kriging, image embeddings, pooling other cities' data if Da Nang volume is too low (measure on Da Nang-only folds), the official state land-price table as a feature, a hedonic time-dummy price index, a final-ask vs first-ask target (asking-price discount proxy).

---

## 7. Automation loop (continuous training)

### 7.1 Promotion gate

Weekly retrain, monthly tuning. The weekly run is skipped if too little new data has arrived (start at 200 new deduplicated listings and recalibrate). An out-of-cycle retrain is triggered when live error breaches its threshold.

| Stage | Condition (starting values) |
|---|---|
| **Offline** | Challenger MdAPE improves by ≥ 1% relative on the gate window, and a paired bootstrap 95% CI on the error difference excludes 0 |
| **Guardrails** | No major slice worsens by > 5%; 90% interval coverage in 87–93% |
| **Shadow** | Challenger scores alongside champion for 7 days and doesn't lose on live MdAPE |
| **Promote** | Move `@champion` alias. Serving reloads it. Rollback is moving the alias back |

Manually approve the first 3 promotions to check the gate's judgment, then make it automatic. Every promote or reject decision and its evidence is written to MLflow.

### 7.2 Live backtest

Each day, listings first seen that day are scored by a model frozen *before* they appeared, then compared with their asking price. This gives a true out-of-time error series with no label delay.

`deal_score = (pred − ask) / pred` is only valid from these predictions. Large positive scores also select for undisclosed defects and data-entry errors, so treat them as "worth checking", not "bargain".

### 7.3 Monitoring

| Signal | Source | Alert |
|---|---|---|
| Live MdAPE, PPE20 (7-day rolling) | Live backtest | Worse than the gate value by > 15%: trigger retrain |
| Interval coverage (28-day) | Live backtest | Outside 85–95% |
| Crawl volume, parse rate, geocode rate | Audits | §5.4 thresholds |
| Feature drift | Evidently | Investigative only; informs but doesn't trigger retraining |
| Pipeline freshness | Dead-man's switch | Missed heartbeat |

---

## 8. Serving (deliberately thin)

- **FastAPI:** `POST /predict` (price, interval, top SHAP factors, comparables), `GET /wards`, `GET /market/wards`, `GET /market/trends`, `GET /healthz` (a `/market/heatmap` follows geocoding)
- **Status (2026-11-17):** the FastAPI service exists in `src/dnprice/api/` (`dn serve`, details in `docs/api.md`) with `/healthz`, `/wards`, `/market/wards`, `/market/trends`, `/predict` and `/chat`, loading Silver once at startup. `/predict` is an honest baseline (`baseline-ward-type-median-v1`, median of same-ward comparables with small heuristic adjustments), not a trained model, until a model is promoted. `/market/heatmap` waits for geocoding. No auth or rate limiting yet; localhost only
- **UI (decided 2026-11-17: built now, before the backend, on mock data):** React (Vite + TypeScript) in `web/`, plain flat design (no gradients, no decorative icons, no long intro text). Two views: Định giá (form → estimate, interval, factors, comparables) and Thị trường (ward table + weekly trend; the H3 heatmap waits for geocoding). The API contract lives in `web/src/api/types.ts`; endpoints: `POST /predict`, `GET /wards`, `GET /market/wards`, `GET /market/trends`, `GET /healthz`. Without `VITE_API_URL` the app uses synthetic mock data; the FastAPI endpoints connect later
- **Ops dashboard:** the web "Vận hành" tab over `GET /ops/summary` (decided 2026-12-14, no Postgres needed); Grafana or Metabase over Postgres only if it outgrows that
- Rate limiting and `/predict` caching from the first public deploy

### Post-core extensions (from v1, unchanged in spirit)

Pick up only after the definition of done is met.

1. **RAG budget advisor** with v1's §6 design: LLM parses the query, SQL/PostGIS filters hard constraints, pgvector handles soft ones, generated answers are validated against retrieved IDs. Works over the data you are allowed to use, per §3.2. **A first version exists (decided 2026-11-17; `src/dnprice/rag/`, `docs/rag.md`):** stdlib BM25 + hard filters over Silver with one document per dedup cluster, a Gemini function-calling loop (`gemini-3.8-flash` since 2026-11-30, first Claude; configurable via `DNPRICE_RAG_MODEL`, optional `rag` dependency group) with citation validation against tool-returned IDs, and an offline rule-based mode when no API key is set. Still missing from the v1 design: PostGIS/pgvector (no coordinates yet), an eval set of golden questions, and a `/chat` endpoint + UI tab
2. Full React app with map explore and SHAP waterfall
3. Natural-language explanations, mortgage calculator, deal alerts
4. Managed cloud with Terraform, as a separate learning exercise
5. Function-calling ops chatbot, in the style of BKPrice: "what failed last night?", "compare the last two runs". Read-only tools first; actions limited to an allowlist of existing DAG triggers, with confirmation

---

## 9. Repository layout

```
├── pyproject.toml  Makefile  docker-compose.yml  .env.example
├── .github/workflows/{ci.yml, ml-smoke.yml, deploy.yml}
├── web/                       # React (Vite + TypeScript) frontend, mock data until the API exists
├── dags/                      # thin: schedules and dependencies only
├── src/dnprice/
│   ├── cli.py                 # `dn <step> --ds <date>`
│   ├── contracts/             # Pandera schemas, manifest format
│   ├── ingest/                # base client (rate limit, retry, cache), per-source, pii.py
│   ├── parse/                 # payload → common schema, versioned
│   ├── silver/                # normalize, address, geocode, dedup, state tables
│   ├── audit/                 # write-audit-publish checks
│   ├── features/              # transforms (shared train/serve), geo, market, comparables
│   ├── ml/                    # dataset, splits, baselines, train, tune, evaluate, conformal
│   ├── lifecycle/             # score, live backtest, gate, promote, monitor
│   └── serve/                 # FastAPI
├── feature_repo/              # Feast definitions
├── configs/                   # data, features, model, experiment YAML
├── sql/                       # DuckDB transforms
├── reference/                 # ward polygons, old↔new map, POIs
├── tests/{unit,data,ml,integration,fixtures}/
├── notebooks/                 # exploration only; nothing imports from here
├── infra/{docker,deploy}/
└── docs/{sources.md, data_dictionary.md, model_card.md, runbook.md, experiments.md, adr/}
```

---

## 10. Testing and CI

| Layer | What |
|---|---|
| Unit | Parsers against saved fixtures, price and address normalizers, PII scrubber |
| Data | Pandera contracts, audit logic |
| **Leakage** | Features use no data after `event_timestamp`; no cluster crosses a split; comparables exclude own cluster |
| **Idempotency** | Running a step twice gives identical output |
| **Fault injection** | Corrupt fixture (layout change, unit shift, volume collapse) must halt publish |
| **Parity** | Training and serving feature code give identical values |
| ML smoke | Fixed sample: pipeline runs, deterministic, beats a trivial baseline. Catches regressions only; it says nothing about real accuracy |
| Integration | Fixture day through the full DAG in compose |

CI: `ruff`, `mypy`, pytest on PR, `ml-smoke` on changes to `src/dnprice/{features,ml}`. The `ml-smoke` workflow (`.github/workflows/ml-smoke.yml`) exists: it installs the `ml` group, type-checks `src/dnprice/ml`, runs `tests/ml` and a synthetic training run, and uploads `report.json`. Deploy on the laptop: `git pull` on `main`, `docker compose up -d --build`, smoke test. A VPS deploy workflow waits until a VPS exists. The `web.yml` workflow runs `npm ci`, lint and build on changes under `web/**`.

Git workflow: all work happens on `fix/<part>` or `feat/<function>` branches and reaches `main` by PR once CI passes.

---

## 11. Roadmap (≈ 12 weeks part-time)

| Phase | Weeks | Work | Exit criterion |
|---|---|---|---|
| **0. Start the clock** | 1 | Source spike, `docs/sources.md`, crawler + PII scrub, daily `systemd` timer on the laptop, nightly backup | Bronze grows daily without intervention and a restore works |
| **1. Trustworthy Silver** | 2–3 | Parser, normalizers, address map, geocode, state tables, dedup, WAP audits, fixtures | Fault-injection test halts publish |
| **2. Walking skeleton** | 3–4 | Free 30+ GB of disk, Airflow + compose, gold v0, ward median baseline + Ridge in MLflow, score_daily, Postgres | One command runs the whole loop on a real day |
| **3. Closed loop** | 5–6 | Feast with as-of features, walk-forward, live backtest, gate, shadow, alias promotion, alerts | Baseline is retrained and promoted by the system |
| **4. Optimization** | 7–10 | O0–O9, SHAP, conformal, error maps, model card | Accuracy and coverage targets met on walk-forward |
| **5. Serve and harden** | 11–12 | FastAPI, thin UI, ops dashboard, 14-day scheduled run on the laptop, optional public demo, runbook | All definition-of-done boxes ticked |
| **Later** | | RAG advisor and other extensions (§8) | Separate milestone |

Once the daily schedule is on (deferred for now, see `docs/later.md`), the crawler keeps collecting throughout, so history reaches the roughly 8 weeks walk-forward needs about 8 weeks after that date. Results before that point are provisional.

---

## 12. Risks

| Risk | Mitigation |
|---|---|
| Too little history for time-based validation | Crawl from week 1; label early results provisional |
| Source blocks access or forbids collection | Drop it, per §3.1. Two sources, Bronze replay. Accept lower volume over evasion |
| Silent parser breakage | Write-audit-publish, parse-rate and shift audits |
| Leakage inflates metrics | Point-in-time joins, dedicated leakage tests, as-of features |
| Asking prices are inflated or stale | State the target's meaning clearly; L1 loss; backlog final-ask proxy |
| Sparse areas give unreliable predictions | Hierarchical shrinkage, wider intervals, secondary spatial CV |
| Auto-promotion ships a bad model | Offline gate + shadow + manual first 3 + alias rollback |
| Feast adds more friction than value | Contained in `feature_repo/` and the dataset builder. A DuckDB `ASOF JOIN` is the fallback |
| Scope creep into UI and RAG | Both were started early by owner decision (2026-11-17); keep them thin (no new features) until the walk-forward model meets its targets |
| Laptop is off, full or fails | `Persistent` timers catch up, frontier resumes interrupted runs, nightly off-laptop backup, disk-space audit |

---

## 13. Week-1 checklist

- [ ] Set up the laptop per §3.5: backup target chosen, timer test run, one restore tested
- [ ] Run the source spike and write `docs/sources.md`
- [ ] Repo scaffold: `pyproject.toml` (uv), ruff, mypy, pre-commit, CI
- [ ] Polite HTTP client: rate limit, retry with backoff, conditional requests, identifying User-Agent
- [ ] PII scrubber with tests, in place **before** the first stored crawl
- [ ] First crawler writing Bronze, on a daily timer (Airflow takes over in phase 2)
- [ ] Heartbeat + failure alert
- [ ] Save 20+ raw payloads per source as parser fixtures
- [ ] ADR-001: decisions in §2

---

## 14. Core reading

The full list is in `plan_v1.md` §12. The most relevant to this version:

- Kaufman et al. (2012), *Leakage in Data Mining*
- Roberts et al. (2017), *Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure*
- Romano, Patterson, Candès (2019), *Conformalized Quantile Regression*
- Grinsztajn et al. (2022), *Why do tree-based models still outperform deep learning on typical tabular data?*
- Sculley et al. (2015), *Hidden Technical Debt in Machine Learning Systems*
- Rosen (1974), *Hedonic Prices and Implicit Markets*
- IAAO, *Standard on Ratio Studies*
- Chip Huyen, *Designing Machine Learning Systems*; Reis & Housley, *Fundamentals of Data Engineering*
- Docs: Airflow, Feast, MLflow (aliases), DuckDB, Pandera, H3
