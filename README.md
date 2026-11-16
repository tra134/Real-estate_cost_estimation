# Da Nang Property Price Estimator

[![CI](https://github.com/tra134/Real-estate_cost_estimation/actions/workflows/ci.yml/badge.svg)](https://github.com/tra134/Real-estate_cost_estimation/actions/workflows/ci.yml)
[![ML smoke](https://github.com/tra134/Real-estate_cost_estimation/actions/workflows/ml-smoke.yml/badge.svg)](https://github.com/tra134/Real-estate_cost_estimation/actions/workflows/ml-smoke.yml)

An automated pipeline that collects public property listings in Da Nang, cleans them, trains a
price model, checks the model before using it, and keeps measuring its error every day. The
pipeline and the model are the product. An API or UI would come last.

> **Disclaimer.** The model estimates the **asking price** of a listing. It is not an appraisal
> and not financial advice.

## How it works

```mermaid
flowchart LR
    A["Crawl<br/>Mogi + Muaban"]:::built --> B["Scrub<br/>remove contacts"]:::built
    B --> C[("Bronze<br/>raw, scrubbed")]:::built
    C --> D["Silver<br/>audit then publish"]:::planned
    D --> E[("Gold<br/>features")]:::planned
    E --> F["Train<br/>in Colab"]:::partial
    F --> G{"Gate<br/>better than champion?"}:::planned
    G --> H["Score<br/>new listings"]:::planned
    H --> I["Monitor<br/>daily backtest"]:::planned
    C -. "PII audit" .-> J["dn audit-pii"]:::built
    classDef built fill:#d4edda,stroke:#28a745,color:#000
    classDef partial fill:#fff3cd,stroke:#e0a800,color:#000
    classDef planned fill:#f1f1f1,stroke:#999,stroke-dasharray: 4 3,color:#000
```

Legend: green = built, yellow = baselines built (Colab notebook, synthetic data), grey dashed = planned.

## Status

| State | What |
|---|---|
| Built | Polite HTTP client (robots.txt, pacing, retries), contact scrubber, Bronze writer, SQLite crawl frontier, Mogi and Muaban crawlers (`dn crawl`), daily listing counter (`dn count`), Bronze privacy audit (`dn audit-pii`), ML baselines with metrics and walk-forward splits, Colab training notebook, CI and ML smoke workflows |
| Next | Phase 0 check (a manual run for both sources, re-run idempotency, PII audit), then phase 1: parsers and normalizers |
| Planned | Parsers and normalizers, Silver tables with write-audit-publish, Gold features, promotion gate and model registry, daily scoring, live backtest monitoring, daily scheduling and backups (`docs/later.md`), API and UI |

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                    # install
uv run pytest              # run tests
uv run dn count            # count today's new listings per source (small, polite crawl)
uv run dn crawl --source mogi --max-pages 1 --max-fetch 5   # fetch a few listings into data/bronze
uv run dn audit-pii        # fail if stored Bronze data holds a phone number or email

# ML baselines on synthetic data (no real data needed)
uv sync --group ml
uv run python -m dnprice.ml.train --synthetic 3000 --out /tmp/out
```

Training on real data happens in Google Colab: see [`notebooks/README.md`](notebooks/README.md).

## Web

```bash
cd web && npm install && npm run dev
```

Without a backend the app uses mock data. To use the real API, start it from the repo root, then point the app at it:

```bash
uv sync --extra api --extra rag
uv run dn serve                      # http://127.0.0.1:8000
echo 'VITE_API_URL=http://127.0.0.1:8000' > web/.env
```

Restart `npm run dev` after changing `web/.env`. Details: [`docs/api.md`](docs/api.md).

## Design

### Where things run

```mermaid
flowchart TB
    subgraph L["Laptop (always light)"]
        CR["Crawler"] --> FR[("SQLite frontier")]
        CR --> BR[("Bronze files")]
    end
    subgraph G["GitHub"]
        CODE["Code"] --> CI["CI checks"]
    end
    subgraph D["Google Drive"]
        GOLD[("Gold and run reports")]
    end
    subgraph C["Google Colab"]
        TR["Training notebook"]
    end
    CODE -- "clone, read-only token" --> TR
    GOLD --> TR
    TR --> GOLD
```

Why: the laptop only crawls and stores small files, so it stays responsive. Heavy training runs
in Colab, which reads code from GitHub and data from your own Drive. SQLite needs no database
server; its columns match the Postgres table planned for later.

### One daily crawl, one listing

```mermaid
sequenceDiagram
    participant L as Crawl loop
    participant F as Frontier
    participant P as PoliteClient
    participant S as Site
    participant B as Bronze
    L->>F: discover(listing key, url)
    L->>F: due(source)
    F-->>L: pending rows
    L->>P: get(url)
    P->>S: robots.txt check, then wait for pacing
    S-->>P: page
    P-->>L: html
    L->>L: scrub contacts
    L->>B: write_record
    alt record still contains PII
        B-->>L: PiiError, nothing written
        L->>F: mark_failed
    else stored
        L->>F: mark_fetched(content hash)
    end
```

Why: the client obeys `robots.txt` and spaces out requests so the sites are not hurt. Contacts
are removed **before** anything is written, and the writer refuses a record that still has any.
Bronze is written on every fetch, even if the page is unchanged, so price history is kept.

### Life of a frontier row

```mermaid
stateDiagram-v2
    [*] --> pending: discovered
    pending --> fetched: mark_fetched
    pending --> failed: mark_failed
    failed --> pending: backoff elapsed
    failed --> dead: too many attempts
    fetched --> pending: next UTC day
    dead --> [*]: needs a human
```

Why: failures are retried with a growing delay instead of hammering a site, and listings that
keep failing are parked as `dead` for review. A fetched listing returns to `pending` the next
day so each day records one observation while it stays online.

## Data and privacy rules

- No contact details are stored: phone numbers (including partly hidden or encrypted ones),
  emails, and seller names and accounts. Text is scrubbed before Bronze is written, and
  `dn audit-pii` re-checks what is on disk.
- Crawled data (`data/`) and secrets (`.env`) are never committed to git.
- Only sources approved in [`docs/sources.md`](docs/sources.md) are crawled (currently Mogi and
  Muaban), and only paths allowed by each site's `robots.txt`.

## Project layout

```
src/dnprice/
  cli.py            dn count, dn crawl, dn audit-pii
  ingest/           client, pii, bronze, frontier, crawl loop, mogi, muaban, counter
  audit/pii.py      Bronze privacy scan
  ml/               baselines, metrics, splits, synthetic data, train
notebooks/          Colab training notebook and setup guide
docs/               sources.md, later.md
tests/              unit tests and scrubbed parser fixtures
.github/workflows/  ci.yml, ml-smoke.yml
plan.md             full project plan
```

## Contributing

- Branch from an up-to-date `main`, named `<type>/<what>`: `feat/`, `fix/`, `refactor/`,
  `test/`, `docs/`, `chore/`, `ci/`, `data/`, `ml/` (for example `fix/price-parser-ty-unit`).
- One branch, one purpose. Open a pull request to `main`; CI must be green before merging.

## More

- [`plan.md`](plan.md): the full plan, decisions and roadmap
- [`docs/sources.md`](docs/sources.md): which sites are used and why
- [`docs/later.md`](docs/later.md): setup postponed until the code is done
- [`notebooks/README.md`](notebooks/README.md): training in Colab
