

# 🏠 DaNang Property Price Predictor — Project Plan

> Web dự đoán giá bất động sản Đà Nẵng: pipeline tự động (crawl → data lake → clean → train → predict → serve), RAG tư vấn theo ngân sách, deploy cloud.

---

## 0. Tổng quan & mục tiêu

| Hạng mục | Quyết định |
|---|---|
| Bài toán ML | Regression trên tabular + spatial data (dự đoán `price_per_m2` hoặc `log(price)`) |
| Data | Tin rao bán/cho thuê crawl hằng ngày (nhà phố, căn hộ, đất) |
| Lake | Medallion architecture (Bronze/Silver/Gold) trên S3/MinIO + Parquet |
| Orchestration | Airflow (hoặc Prefect/Dagster nếu muốn nhẹ hơn) — chạy 1 lần/ngày |
| Backend | **Python FastAPI** (cùng ngôn ngữ với ML, tránh phải bridge Node ↔ Python) |
| Frontend | React + Vite + TypeScript + Leaflet/MapLibre |
| DB | PostgreSQL + **PostGIS** (geo) + **pgvector** (RAG) — 1 DB làm 3 việc |
| MLOps | MLflow (tracking + registry), Evidently (drift), DVC (optional) |
| CI/CD | GitHub Actions + Docker + Terraform |
| Cloud | AWS (đề xuất) — có bảng mapping sang Azure/GCP ở mục 9 |
| RAG | Hybrid: structured filter (SQL) + vector search + LLM giải thích |

### Tiêu chí thành công (Definition of Done)
- [ ] Pipeline tự chạy mỗi ngày, có retry + alert khi fail
- [ ] Model beat baseline (median theo phường) ít nhất 20–30% MAE
- [ ] UI có nút **Fetch/Refresh** → trigger job → UI cập nhật real-time (SSE)
- [ ] RAG trả lời được: *"Tôi có 3 tỷ, muốn nhà gần biển Sơn Trà, 2 phòng ngủ — nên mua căn nào?"*
- [ ] Deploy public trên cloud với HTTPS, CI/CD tự động

---

## 1. ⚠️ Lưu ý quan trọng trước khi bắt đầu

1. **Pháp lý crawl**: đọc `robots.txt` + Terms of Service của từng nguồn (batdongsan.com.vn, chotot.com/nha-dat, alonhadat.com.vn, mogi.vn...). Rate-limit nhẹ, cache, không crawl dữ liệu cá nhân (SĐT, tên chủ nhà → **drop ở tầng Bronze→Silver**). Đây là project học tập/phi thương mại → ghi rõ trong README. Ưu tiên API công khai nếu có.
2. **Giá rao ≠ giá giao dịch**: giá niêm yết thường cao hơn giá chốt. Model của bạn thực chất dự đoán *"giá rao hợp lý của thị trường"*. Ghi rõ trên UI để tránh hiểu nhầm.
3. **Sáp nhập hành chính (từ 07/2025)**: Đà Nẵng đã hợp nhất với Quảng Nam và bỏ cấp quận/huyện (mô hình 2 cấp). Tin đăng cũ vẫn dùng "Quận Hải Châu, Sơn Trà…", tin mới dùng tên phường/xã mới. → Cần bảng **address mapping cũ ↔ mới** (xem `data/reference/`). Hãy verify lại quy định hiện hành trước khi code phần chuẩn hóa địa chỉ.
4. **Dữ liệu ít & nhiễu** (khoảng vài chục nghìn tin sau dedup là thực tế) → ưu tiên tree-based models + feature engineering hơn deep learning.
5. **Không dùng random split** — dùng time-based split và spatial CV (xem mục 5).
6. **Disclaimer** trên UI: kết quả chỉ mang tính tham khảo, không phải tư vấn đầu tư/thẩm định giá.

---

## 2. Kiến trúc hệ thống

```
┌────────────┐   ┌─────────────────────────────────────────────────────────┐
│ Scheduler  │   │                     DATA PLATFORM                       │
│ (Airflow / │──▶│  Crawler ─▶ BRONZE (raw HTML/JSON, S3)                  │
│ EventBridge)│  │                │                                        │
└────────────┘   │                ▼  parse + dedup + PII drop              │
       ▲         │            SILVER (clean Parquet, geocoded, validated)  │
       │         │                │                                        │
       │         │                ▼  dbt / pandas / feature store          │
       │         │            GOLD (features, training set, aggregates)    │
       │         └────────┬───────────────────────────┬────────────────────┘
       │                  ▼                           ▼
       │          ┌──────────────┐           ┌─────────────────┐
       │          │ Train/Eval   │           │ Batch Predict   │
       │          │ MLflow       │──model───▶│ (daily)         │
       │          └──────────────┘           └───────┬─────────┘
       │                                             ▼
       │  trigger (POST /refresh)         ┌──────────────────────┐
       │                                  │ PostgreSQL           │
┌──────┴──────┐   REST / SSE              │ PostGIS + pgvector   │
│  React UI   │◀─────────────────────────▶│ listings, predictions│
│ map, forms, │        FastAPI            │ embeddings, jobs     │
│ chat (RAG)  │◀──────────────────────────┤                      │
└─────────────┘                           └──────────────────────┘
                                           ▲
                                           └─ RAG: retrieve (SQL filter + vector) → LLM
```

### Luồng "client bấm Fetch → UI tự cập nhật"
1. UI gọi `POST /api/v1/refresh` → backend tạo `job_id`, trả về ngay (HTTP 202).
2. Backend trigger DAG (Airflow REST API) hoặc worker (Celery/RQ/Arq) chạy *incremental fetch* + re-predict.
3. UI mở `GET /api/v1/jobs/{id}/events` (**Server-Sent Events**) hoặc polling 2–3s → nhận trạng thái `queued → crawling → cleaning → predicting → done`.
4. Khi `done`, UI invalidate cache (TanStack Query) → tự load lại dữ liệu mới.
5. **Guardrails**: cooldown (vd: 1 lần/giờ/toàn hệ thống), lock để tránh nhiều client cùng trigger, nút disable + hiển thị "last updated at".

> 💡 Gợi ý: "daily full pipeline" và "on-demand refresh" nên là 2 mức: daily = crawl + retrain (nếu cần) + predict toàn bộ; on-demand = chỉ crawl incremental + predict tin mới (dùng model hiện có). Không retrain khi user bấm nút.

---

## 3. Cấu trúc thư mục (tree-dir)

```
danang-property-predictor/
├── README.md
├── plan.md
├── Makefile                      # make up / test / lint / train
├── docker-compose.yml            # local dev: pg, minio, airflow, mlflow, api, web
├── docker-compose.prod.yml
├── .env.example
├── .pre-commit-config.yaml       # ruff, black, mypy, sqlfluff
├── pyproject.toml                # uv/poetry
│
├── .github/
│   └── workflows/
│       ├── ci.yml                # lint + unit test + build (PR)
│       ├── ml-eval.yml           # chạy eval trên sample, fail nếu metric tụt
│       ├── cd-staging.yml        # build & push image, deploy staging
│       └── cd-prod.yml           # manual approval → prod
│
├── infra/
│   ├── terraform/
│   │   ├── modules/{network,rds,ecs,s3,ecr,iam,cloudfront}/
│   │   └── envs/{staging,prod}/
│   └── docker/
│       ├── api.Dockerfile
│       ├── web.Dockerfile
│       ├── airflow.Dockerfile
│       └── mlflow.Dockerfile
│
├── data/                         # chỉ dùng local; prod nằm trên S3
│   ├── reference/
│   │   ├── danang_wards_geojson/       # ranh giới phường/xã
│   │   ├── address_mapping_old_new.csv # mapping quận/phường cũ → mới
│   │   └── pois.parquet                # biển, sân bay, trường, bệnh viện, chợ…
│   └── sample/                         # data mẫu cho CI test
│
├── pipelines/                    # ETL / orchestration
│   ├── dags/
│   │   ├── daily_pipeline.py           # crawl → clean → feature → predict
│   │   ├── weekly_retrain.py
│   │   └── rag_index.py                # embed tin mới → pgvector
│   ├── crawlers/
│   │   ├── base.py                     # retry, backoff, user-agent, rate limit
│   │   ├── chotot.py
│   │   ├── batdongsan.py
│   │   └── alonhadat.py
│   ├── parsers/                        # HTML/JSON → schema thống nhất
│   ├── transforms/
│   │   ├── bronze_to_silver.py
│   │   ├── address_normalizer.py
│   │   ├── geocoder.py                 # Nominatim/Goong/Google + cache
│   │   ├── dedup.py                    # fuzzy + hash + geo-distance
│   │   └── outlier.py
│   ├── dbt/                            # (optional) silver → gold bằng SQL
│   │   ├── models/{staging,marts}/
│   │   └── tests/
│   └── quality/
│       └── expectations/               # Great Expectations / Pandera schemas
│
├── ml/
│   ├── configs/                  # hydra/yaml: model, features, cv
│   ├── notebooks/
│   │   ├── 01_eda.ipynb
│   │   ├── 02_baseline.ipynb
│   │   ├── 03_feature_experiments.ipynb
│   │   └── 04_error_analysis.ipynb
│   ├── src/
│   │   ├── features/
│   │   │   ├── geo_features.py         # H3, khoảng cách POI, kNN price
│   │   │   ├── text_features.py        # regex + TF-IDF + embedding
│   │   │   └── pipeline.py             # sklearn Pipeline / ColumnTransformer
│   │   ├── models/
│   │   │   ├── baseline.py             # median theo phường × loại nhà
│   │   │   ├── gbdt.py                 # LightGBM / CatBoost / XGBoost
│   │   │   ├── quantile.py             # prediction interval
│   │   │   ├── conformal.py
│   │   │   └── ensemble.py             # stacking
│   │   ├── train.py
│   │   ├── tune.py                     # Optuna
│   │   ├── evaluate.py                 # metrics + spatial/time CV + slice eval
│   │   ├── explain.py                  # SHAP
│   │   ├── predict.py                  # batch + single
│   │   └── monitor.py                  # Evidently drift
│   └── tests/
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/{config.py,security.py,logging.py}
│   │   ├── api/v1/
│   │   │   ├── predict.py              # POST /predict
│   │   │   ├── listings.py             # GET /listings (filter, bbox)
│   │   │   ├── market.py               # GET /market/trends, /heatmap
│   │   │   ├── refresh.py              # POST /refresh + SSE
│   │   │   └── chat.py                 # POST /chat (RAG)
│   │   ├── db/{models.py,session.py}
│   │   ├── schemas/                    # pydantic
│   │   ├── services/
│   │   │   ├── model_registry.py       # load model từ MLflow
│   │   │   ├── job_service.py
│   │   │   └── rag/
│   │   │       ├── retriever.py        # hybrid SQL + vector
│   │   │       ├── prompts.py
│   │   │       ├── tools.py            # function-calling: search_listings(...)
│   │   │       └── guardrails.py
│   │   └── workers/                    # Celery/Arq
│   ├── alembic/                        # migrations
│   └── tests/{unit,integration}/
│
├── frontend/
│   ├── src/
│   │   ├── pages/{Home,Predict,Explore,Trends,Advisor}.tsx
│   │   ├── components/{Map,PriceForm,ListingCard,Chart,ChatBox,RefreshButton}.tsx
│   │   ├── hooks/{useJob.ts,useSSE.ts}
│   │   ├── api/                        # openapi-generated client
│   │   └── lib/
│   ├── package.json
│   └── vite.config.ts
│
├── rag/
│   ├── eval/
│   │   ├── golden_questions.jsonl      # 50–100 câu hỏi + đáp án kỳ vọng
│   │   └── run_ragas.py
│   └── indexing/embed_listings.py
│
├── docs/
│   ├── architecture.md
│   ├── data_dictionary.md
│   ├── model_card.md
│   ├── runbook.md
│   └── adr/                            # Architecture Decision Records
│
└── scripts/{seed_db.py,backfill.py,export_sample.py}
```

---

## 4. Data Lake & Data Model

### 4.1 Medallion layers
| Layer | Nội dung | Format | Ghi chú |
|---|---|---|---|
| **Bronze** | Raw HTML/JSON, bất biến, partition theo `source/date` | `.json.gz` / `.html.gz` | Giữ để replay/re-parse khi parser đổi |
| **Silver** | Đã parse, chuẩn hóa đơn vị (tỷ/triệu → VND, m²), dedup, geocode, bỏ PII | Parquet (partition `dt=`) | Validate bằng Pandera/Great Expectations |
| **Gold** | Feature table, training snapshot, aggregates theo phường/tháng | Parquet + Postgres | Version snapshot theo `train_run_id` để reproducible |

Công cụ: **MinIO** (local) ↔ **S3** (prod), đọc bằng **DuckDB/Polars** (nhanh, không cần Spark). Với quy mô này **không cần Spark/Delta Lake** — nhưng có thể thử **Apache Iceberg/Delta** như phần học thêm.

### 4.2 Schema thống nhất (Silver)
```
listing_id (hash source+id), source, url, scraped_at, posted_at,
title, description, property_type (nhà phố/căn hộ/đất/biệt thự),
price_vnd, area_m2, price_per_m2, frontage_m, road_width_m,
bedrooms, bathrooms, floors, direction, legal_status (sổ đỏ/sổ hồng/HĐMB…),
furniture, ward, district_old, address_raw, lat, lon, h3_r9,
image_count, is_active, dedup_cluster_id
```

### 4.3 Data quality / cleaning checklist
- Chuẩn hóa giá ("3 tỷ 200", "45 triệu/m²", "thỏa thuận" → null/drop)
- Loại outlier: giá/m² ngoài [P1, P99] theo nhóm loại nhà+khu vực, lỗi nhập (nhà 50 m² giá 500 tỷ)
- **Dedup**: một căn đăng nhiều lần/nhiều nguồn → cluster bằng (giá, diện tích, geo-distance, text similarity MinHash/embedding)
- Geocode + cache, kiểm tra điểm nằm trong polygon Đà Nẵng
- Trích feature từ text: "mặt tiền", "kiệt/hẻm", "gần biển", "sổ hồng", "view sông Hàn" (regex + keyword → boolean)
- Xử lý missing: không impute vội với GBDT, thêm cờ `is_missing_x`

---

## 5. Machine Learning

### 5.1 Target & baseline
- Target: `log1p(price_per_m2)` (hoặc `log(price)`), nhớ inverse transform khi report.
- **Baseline bắt buộc**: median `price_per_m2` theo (phường × loại BĐS) × diện tích. Mọi model phải thắng baseline.

### 5.2 Algorithms (theo thứ tự thử)
| # | Model | Vì sao |
|---|---|---|
| 1 | Linear/Ridge/Lasso (hedonic) | Baseline diễn giải được, hiểu từng feature ảnh hưởng thế nào |
| 2 | Random Forest | Baseline phi tuyến, ít cần tune |
| 3 | **LightGBM** | Nhanh, tốt cho tabular, hỗ trợ categorical native |
| 4 | **CatBoost** | Xử lý categorical (phường, hướng…) rất tốt, ít overfit với data nhỏ |
| 5 | XGBoost | Đối chứng |
| 6 | **Stacking/Blending** (LGBM + CatBoost + Ridge) | Thường +vài % |
| 7 | Quantile GBDT / Conformal | Khoảng dự đoán (vd. "4.2–5.1 tỷ") — rất đáng có trên UI |
| 8 | (Nâng cao) TabPFN / FT-Transformer / TabNet | Thử cho vui + so sánh; kỳ vọng tree vẫn thắng |
| 9 | (Nâng cao) GWR / Kriging / kNN-spatial | Bắt quan hệ không gian |
| 10 | (Nâng cao) Multimodal: thêm text embedding (PhoBERT / BGE-M3) và ảnh | Cải thiện từ mô tả tin |

### 5.3 Feature engineering (phần quyết định chất lượng nhất)
- **Geo**: lat/lon, **H3 cell** (res 8–9), khoảng cách tới biển, sông Hàn, trung tâm, sân bay, cầu Rồng, bệnh viện, trường, chợ, đường lớn (từ OSM qua `osmnx`)
- **Neighborhood price**: median/mean giá k láng giềng gần nhất (**phải tính out-of-fold** để tránh leakage!)
- **Structure**: tỷ lệ mặt tiền/chiều sâu, diện tích/tầng, số phòng/diện tích, độ rộng đường
- **Text**: flag từ khóa, TF-IDF → SVD, embedding
- **Time**: tháng, quý, "index giá thị trường" (rolling median theo phường)
- Target encoding (có smoothing + OOF) cho ward nếu không dùng CatBoost

### 5.4 Validation — tránh các cái bẫy phổ biến
| Bẫy | Cách xử lý |
|---|---|
| Random split gây leakage (tin trùng lặp) | **Dedup trước split**, group theo `dedup_cluster_id` |
| Dự đoán tương lai bằng quá khứ | **Time-based split / TimeSeriesSplit** (train quá khứ, test tháng gần nhất) |
| Model "nhớ" khu vực | **Spatial CV** (GroupKFold theo H3/phường) để đo khả năng tổng quát hoá |
| Metric đẹp nhưng sai ở phân khúc đắt | Eval theo slice: loại nhà, phường, khoảng giá |

### 5.5 Metrics
- **MAE, RMSE** (trên VND), **MAPE / MdAPE**, R² (trên log)
- **PPE10 / PPE20**: % dự đoán sai lệch ≤ 10% / 20% (chuẩn ngành AVM)
- **COD** (Coefficient of Dispersion) và **PRD** (Price-Related Differential) — chuẩn IAAO cho automated valuation
- Calibration của prediction interval (coverage thực tế ≈ 90% nếu đặt 90%)
- Error analysis: residual map trên bản đồ (khu nào model sai nhiều)

### 5.6 Tuning & explainability
- **Optuna** (TPE sampler + pruner), CV bên trong, log vào MLflow
- **SHAP** — global (feature importance) + local (vì sao căn này giá X) → hiển thị trên UI
- Model card (`docs/model_card.md`): data, giới hạn, bias, metric theo slice

### 5.7 MLOps loop
- Daily: predict toàn bộ tin mới bằng model `Production` trong MLflow Registry
- Weekly/monthly: retrain → so sánh với champion → **chỉ promote nếu tốt hơn** (champion/challenger)
- Evidently: data drift (phân phối giá, diện tích), prediction drift, target drift khi có data mới → alert

---

## 6. RAG — Tư vấn theo ngân sách

> Ví dụ: *"Mình có 3 tỷ, vợ chồng + 1 con, muốn gần trường, ít ngập, ở Hải Châu hoặc Cẩm Lệ"*

### 6.1 Thiết kế: **Hybrid RAG + tool calling** (không chỉ vector search)
Câu hỏi về tiền/diện tích/quận là **structured** → vector search làm rất tệ. Dùng:

1. **Query understanding** (LLM): trích `budget`, `district/ward`, `bedrooms`, `type`, `must-have`, `nice-to-have` thành JSON.
2. **Structured retrieval**: SQL + PostGIS lọc cứng (giá ≤ budget × 1.05, đúng khu vực, bán kính tới POI…).
3. **Semantic retrieval**: pgvector trên `description` để khớp các tiêu chí mềm ("yên tĩnh", "hướng Đông Nam", "gần biển").
4. **Re-rank**: kết hợp `deal_score`, mức khớp, cross-encoder reranker (bge-reranker).
5. **Generate**: LLM giải thích top-K, **chỉ được dùng dữ liệu đã retrieve**, bắt buộc kèm `listing_id/url`.
6. **Trả thêm**: `predicted_price`, `listing_price`, `deal_score = (pred − asking) / pred`, khoảng giá ước lượng.

### 6.2 Công nghệ gợi ý
- Embedding đa ngôn ngữ/tiếng Việt: `BAAI/bge-m3`, `intfloat/multilingual-e5`, hoặc `vietnamese-bi-encoder`
- Vector store: **pgvector** (HNSW index) — không cần thêm hạ tầng
- LLM: Claude API (tool use / function calling) hoặc model open-source qua vLLM/Ollama
- Framework: tự viết mỏng bằng function-calling (dễ debug) — LangChain/LlamaIndex chỉ nếu cần

### 6.3 Guardrails & Evaluation
- Không bịa listing: validate mọi `listing_id` trong câu trả lời tồn tại trong kết quả retrieve
- Từ chối/disclaimer với câu hỏi tư vấn tài chính/pháp lý
- Eval với **RAGAS** (faithfulness, answer relevancy, context precision/recall) + bộ golden questions 50–100 câu tự viết
- Log câu hỏi/kết quả → cải thiện prompt theo thời gian
- Tính tiền khả thi: thêm **mortgage calculator** (vay bao nhiêu, trả góp/tháng) vào tool

---

## 7. Backend & Frontend

### 7.1 API (FastAPI)
| Endpoint | Mô tả |
|---|---|
| `POST /api/v1/predict` | Nhập thuộc tính → giá dự đoán + interval + SHAP top features |
| `GET /api/v1/listings` | Filter, phân trang, bbox cho map |
| `GET /api/v1/market/trends` | Giá trung bình/median theo phường/tháng |
| `GET /api/v1/market/heatmap` | Giá/m² theo H3 cell |
| `POST /api/v1/refresh` | Trigger job (202 + job_id) |
| `GET /api/v1/jobs/{id}/events` | SSE trạng thái job |
| `POST /api/v1/chat` | RAG advisor (stream token) |
| `GET /healthz`, `/metrics` | Health + Prometheus |

Lưu ý: Auth (JWT/OAuth) chỉ cần cho `/refresh` nếu muốn tránh abuse; rate-limit bằng `slowapi`/Redis.

> **Chọn Python hay Node?** Khuyến nghị **FastAPI** vì load model/SHAP/embedding ngay trong process và chung hệ sinh thái với pipeline. Node chỉ hợp lý nếu bạn muốn tách API gateway (BFF) — với project này là dư thừa.

### 7.2 Frontend (React + TS)
- **Pages**: Predict (form + kết quả + SHAP waterfall), Explore (map + filter), Trends (chart), Advisor (chat RAG), Admin/Status (job history)
- Thư viện: Vite, TanStack Query, Zustand, MapLibre GL / react-leaflet, Recharts/ECharts, Tailwind + shadcn/ui
- Client tự sinh từ OpenAPI (`openapi-typescript`)
- Hiển thị: "Cập nhật lần cuối: …", badge "Rẻ hơn thị trường 8%", interval dạng thanh range
- i18n Vi/En

### 7.3 Database (PostgreSQL)
Bảng chính: `listings`, `listing_features`, `predictions` (listing_id, model_version, price_pred, lo, hi, created_at), `model_runs`, `jobs`, `market_stats`, `listing_embeddings (vector)`, `chat_logs`.
Extensions: `postgis`, `pgvector`, `pg_trgm`. Migration: Alembic. Index: GiST (geom), HNSW (vector), B-tree (ward, price, posted_at).

---

## 8. CI/CD (GitHub Actions) & Docker

### 8.1 Workflows
| Workflow | Trigger | Việc làm |
|---|---|---|
| `ci.yml` | PR / push | ruff + black + mypy → pytest (unit + integration với service container Postgres) → eslint/tsc/vitest → build Docker → Trivy scan |
| `ml-eval.yml` | PR đụng `ml/` | Train nhanh trên `data/sample`, **fail nếu MAE/PPE10 tụt quá ngưỡng** |
| `cd-staging.yml` | merge `main` | Build/push ECR → Terraform apply → deploy ECS → smoke test |
| `cd-prod.yml` | tag `v*` + manual approval | Deploy prod, rollback tự động nếu healthcheck fail |
| `schedule` (optional) | cron | Dependabot, nightly full-test |

Dùng **OIDC** giữa GitHub ↔ AWS (không lưu access key dài hạn), cache pip/npm/docker layers.

### 8.2 Docker
- Multi-stage build, non-root user, `.dockerignore`
- `docker-compose.yml` local: `postgres(postgis+pgvector)`, `minio`, `airflow`, `mlflow`, `api`, `web`, `redis`
- Image riêng cho api / web / pipeline (tránh nhồi cả torch vào API nếu không cần)

### 8.3 Testing pyramid
- **Unit**: parsers (fixture HTML), normalizer, feature fn
- **Data tests**: Pandera/GE schema, dbt tests
- **ML tests**: không leak, shape, determinism, metric threshold, inference latency
- **API**: pytest + httpx, contract test OpenAPI
- **E2E**: Playwright (bấm Refresh → thấy cập nhật)

---

## 9. Deploy Cloud

### 9.1 Đề xuất AWS (rẻ, đơn giản cho solo project)
| Thành phần | AWS service |
|---|---|
| Data lake | **S3** (+ Glue Catalog/Athena nếu muốn query SQL) |
| Pipeline schedule | **EventBridge Scheduler** → ECS RunTask (nhẹ) *hoặc* Airflow trên EC2/ECS (đúng bài "học Airflow") |
| API | **ECS Fargate** (hoặc App Runner cho đơn giản) + ALB |
| Frontend | **S3 + CloudFront** |
| DB | **RDS PostgreSQL** (bật PostGIS + pgvector) |
| Model registry | MLflow trên ECS + S3 artifact (hoặc SageMaker Model Registry) |
| Secrets | Secrets Manager / SSM Parameter Store |
| Observability | CloudWatch + Grafana/Prometheus, Sentry |
| IaC | **Terraform** |

### 9.2 Mapping sang cloud khác
| | AWS | Azure | GCP |
|---|---|---|---|
| Object storage | S3 | Blob / ADLS Gen2 | GCS |
| Container | ECS Fargate | Container Apps | Cloud Run |
| Postgres | RDS | Azure DB for PostgreSQL | Cloud SQL / AlloyDB |
| Scheduler | EventBridge | Logic Apps / Data Factory | Cloud Scheduler / Composer |
| CDN | CloudFront | Front Door | Cloud CDN |
| ML | SageMaker | Azure ML | Vertex AI |

> 💰 **Tiết kiệm chi phí**: dùng free tier/credit, Fargate Spot cho job batch, tắt RDS/Airflow khi không dùng (staging), đặt budget alert ngay ngày đầu. Alternative rẻ nhất: 1 VPS + docker compose + Cloudflare — rồi mới "nâng cấp" lên ECS khi muốn học cloud.

---

## 10. Roadmap (≈ 10–12 tuần, part-time)

| Tuần | Mục tiêu | Output |
|---|---|---|
| 1 | Setup repo, docker-compose, chọn nguồn data, viết crawler #1 | Bronze có data |
| 2 | Parser + Silver + dedup + geocode + data quality | Silver Parquet sạch (≥ 10k tin nếu có thể) |
| 3 | EDA + baseline + feature geo/POI | Notebook + baseline MAE |
| 4 | GBDT + CV đúng cách + Optuna + SHAP | Model v1 + MLflow |
| 5 | Quantile/conformal + error analysis + ensembling | Model v2 + model card |
| 6 | FastAPI + Postgres/PostGIS + `/predict` + `/listings` | API chạy local |
| 7 | React UI: Predict + Map + Trends | UI v1 |
| 8 | Airflow DAG daily + `/refresh` + SSE + cập nhật UI | End-to-end pipeline |
| 9 | RAG: embedding, hybrid retrieval, chat UI, RAGAS eval | Advisor |
| 10 | GitHub Actions CI/CD + test coverage + monitoring (Evidently) | CI xanh |
| 11 | Terraform + deploy AWS + HTTPS + domain | Public URL |
| 12 | Polish: docs, demo video, load test, blog post | Portfolio-ready |

---

## 11. Những thứ cần học (theo mức ưu tiên)

### 🔴 Must-have
- **Python data stack**: pandas/Polars, DuckDB, scikit-learn Pipelines, Parquet
- **GBDT**: LightGBM/CatBoost + cách tune, early stopping, categorical handling
- **Validation cho data có thời gian & không gian** (time split, GroupKFold, spatial CV)
- **SQL nâng cao + PostGIS** (ST_DWithin, ST_Distance, GiST index)
- **FastAPI**, Pydantic, SQLAlchemy 2.0, Alembic, async
- **Docker/compose**, GitHub Actions
- **React + TypeScript + TanStack Query**, SSE
- **Web scraping**: httpx, Playwright, BeautifulSoup/selectolax, anti-ban etiquette, robots.txt
- **Airflow** (hoặc Prefect/Dagster): DAG, retries, sensors, backfill, idempotency

### 🟡 Should-have
- Geospatial: GeoPandas, **H3**, OSMnx, Shapely
- MLflow (tracking/registry), Optuna, SHAP, Evidently
- Conformal prediction / quantile regression
- Embeddings, vector search (HNSW), reranker, function calling, RAGAS
- Terraform, IAM/VPC cơ bản, ECS/Fargate
- Data quality: Pandera / Great Expectations, dbt

### 🟢 Nice-to-have
- Iceberg/Delta, Feature store (Feast), Kubernetes, OpenTelemetry
- Multimodal (ảnh + text), time-series market index (Prophet/ETS), Bayesian hierarchical models

---

## 12. Tài liệu & papers tham khảo

> Hãy tự verify tên/năm/link khi đọc — mình liệt kê theo hiểu biết, ưu tiên tìm bản gốc trên arXiv / Google Scholar.

### 12.1 Papers — ML cho tabular & tối ưu
| Chủ đề | Paper |
|---|---|
| XGBoost | Chen & Guestrin (2016), *XGBoost: A Scalable Tree Boosting System* |
| LightGBM | Ke et al. (2017), *LightGBM: A Highly Efficient Gradient Boosting Decision Tree* |
| CatBoost | Prokhorenkova et al. (2018), *CatBoost: unbiased boosting with categorical features* |
| Tree vs DL | Grinsztajn, Oyallon, Varoquaux (2022), *Why do tree-based models still outperform deep learning on typical tabular data?* |
| Tree vs DL | Shwartz-Ziv & Armon (2021), *Tabular Data: Deep Learning is Not All You Need* |
| Deep tabular | Gorishniy et al. (2021), *Revisiting Deep Learning Models for Tabular Data* (FT-Transformer) |
| TabNet | Arik & Pfister (2019), *TabNet: Attentive Interpretable Tabular Learning* |
| TabPFN | Hollmann et al., *TabPFN* (ICLR 2023; bản v2 trên Nature 2025) |
| Hyperparam tuning | Akiba et al. (2019), *Optuna: A Next-generation Hyperparameter Optimization Framework* |
| Bayesian opt | Bergstra et al. (2011), *Algorithms for Hyper-Parameter Optimization* (TPE) |
| Explainability | Lundberg & Lee (2017), *A Unified Approach to Interpreting Model Predictions* (SHAP) |
| Uncertainty | Meinshausen (2006), *Quantile Regression Forests* |
| Uncertainty | Angelopoulos & Bates (2021), *A Gentle Introduction to Conformal Prediction and Distribution-Free UQ* |
| Uncertainty | Romano, Patterson, Candès (2019), *Conformalized Quantile Regression* |
| Stacking | Wolpert (1992), *Stacked Generalization* |
| Target leakage | Kaufman et al. (2012), *Leakage in Data Mining* |
| Spatial CV | Roberts et al. (2017), *Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure* |
| MLOps | Sculley et al. (2015), *Hidden Technical Debt in Machine Learning Systems* |
| Drift | Lu et al. (2018), *Learning under Concept Drift: A Review* |

### 12.2 Papers/lý thuyết — Định giá BĐS
- Rosen (1974), *Hedonic Prices and Implicit Markets* — nền tảng hedonic pricing
- Fotheringham, Brunsdon, Charlton — **Geographically Weighted Regression (GWR)**
- Tìm thêm: "automated valuation model (AVM) machine learning", "house price prediction gradient boosting spatial features", "hedonic pricing with machine learning"
- Tiêu chuẩn: **IAAO Standard on Ratio Studies** (COD, PRD, PRB)
- Kaggle: *House Prices — Advanced Regression Techniques* (học feature engineering), Zillow Prize (kaggle) — đọc các write-up của top solution

### 12.3 NLP / RAG
- Lewis et al. (2020), *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*
- Karpukhin et al. (2020), *Dense Passage Retrieval*
- Chen et al. (2024), *BGE M3-Embedding*
- Nguyen & Nguyen (2020), *PhoBERT: Pre-trained language models for Vietnamese*
- Asai et al. (2023), *Self-RAG* · Gao et al. (2024), *RAG for LLMs: A Survey*
- Es et al. (2023), *RAGAS: Automated Evaluation of RAG*
- Malkov & Yashunin (2016), *HNSW* — thuật toán sau pgvector index
- Schick et al. (2023), *Toolformer* / tài liệu function-calling của nhà cung cấp LLM

### 12.4 Sách / khoá / tài liệu
- *Designing Machine Learning Systems* — Chip Huyen
- *Fundamentals of Data Engineering* — Reis & Housley
- *Designing Data-Intensive Applications* — Kleppmann (chọn đọc các chương liên quan)
- *Feature Engineering for Machine Learning* — Zheng & Casari
- *Interpretable Machine Learning* — Molnar (miễn phí online)
- Docs: LightGBM, CatBoost, scikit-learn (cross-validation), FastAPI, PostGIS, pgvector, Airflow, MLflow, Evidently, Terraform AWS provider, H3
- Data-engineering-zoomcamp & MLOps-zoomcamp (DataTalks.Club) — miễn phí, rất hợp roadmap này

---

## 13. 💡 Ý tưởng cải thiện thêm (mình đề xuất)

1. **Deal score & alert**: tin nào rao thấp hơn giá dự đoán ≥ X% → highlight + gửi email/Telegram bot (user đăng ký tiêu chí).
2. **Price index theo phường** (kiểu Case-Shiller đơn giản/repeat-listing hoặc hedonic time-dummy) → biểu đồ xu hướng đáng tin hơn median thô.
3. **Prediction interval** thay vì 1 con số — người dùng được biết mức độ chắc chắn.
4. **Explain bằng ngôn ngữ tự nhiên**: SHAP → LLM → "Giá cao hơn trung bình khu vực chủ yếu do mặt tiền đường 7.5m và cách biển 400m."
5. **Gần-tương-đương (comparables)**: hiển thị 5 căn tương tự (kNN) đã dùng để so sánh — đúng cách thẩm định viên làm.
6. **Heatmap giá/m² bằng H3** + lớp POI, layer "dự án quy hoạch" nếu có data.
7. **Mortgage / affordability calculator** gắn với RAG (thu nhập, lãi suất, thời gian vay).
8. **Image features**: CNN/CLIP embedding từ ảnh tin đăng (chất lượng nội thất, tình trạng nhà) — thường cải thiện được với căn hộ.
9. **Active data quality**: dashboard theo dõi số tin crawl/ngày, tỷ lệ parse lỗi, tỷ lệ geocode thành công; alert khi crawler "chết lặng lẽ" (website đổi layout).
10. **Feedback loop**: cho user báo "giá này sai" / nhập giá giao dịch thật → dữ liệu quý để cải thiện.
11. **Shadow deployment / A/B model**: chạy challenger song song, so sánh trước khi promote.
12. **Cost guard**: giới hạn token/câu hỏi RAG, cache embeddings, cache kết quả `/predict` cho input giống nhau.
13. **Tính mùa vụ & sự kiện** của Đà Nẵng (du lịch, đường mới, cầu mới, quy hoạch ven biển) như feature thời gian/khu vực.
14. **Rental yield**: nếu crawl thêm tin cho thuê → ước tính tỷ suất cho thuê (góc nhìn nhà đầu tư).
15. **Open-source & blog**: viết case study → tốt cho CV.

---

## 14. Rủi ro & cách giảm thiểu

| Rủi ro | Giảm thiểu |
|---|---|
| Website chặn/đổi layout | Lưu Bronze raw để re-parse; nhiều nguồn; monitor parse-rate; Playwright fallback |
| Ít data / data bẩn | Ưu tiên cleaning & dedup; học từ baseline; thêm nguồn; augment bằng POI features |
| Giá rao ảo / nhiễu | Robust loss (Huber), outlier rule, quantile model |
| Leakage làm metric "đẹp giả" | Group + time + spatial split; OOF features |
| Concept drift (thị trường đổi) | Retrain định kỳ, drift monitoring, rolling window |
| LLM hallucination | Tool-calling + citation bắt buộc + validate ID + RAGAS |
| Chi phí cloud vượt | Budget alert, Fargate Spot, tắt staging, free tier |
| Pháp lý data | Tuân thủ ToS/robots, bỏ PII, ghi nguồn, không redistribute raw data |

---

## 15. Checklist khởi động (làm trong tuần 1)

- [ ] Tạo repo + `docker-compose` (postgres+postgis+pgvector, minio)
- [ ] Chọn 2 nguồn data, đọc robots.txt/ToS, viết crawler đầu tiên lưu Bronze
- [ ] Tải ranh giới hành chính ĐN + bảng mapping địa chỉ cũ/mới
- [ ] Tạo `docs/data_dictionary.md` + schema Silver
- [ ] Setup pre-commit + CI cơ bản (lint + test)
- [ ] Khởi tạo MLflow local
- [ ] Viết ADR đầu tiên: *"Vì sao FastAPI + pgvector + Medallion"*





# Reference
- References: https://hackmd.io/@jjleeblogger/S1bNfUkjR