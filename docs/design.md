# Design

How the Da Nang property price estimator is put together. The short overview and the live demo
are in the [README](../README.md); this page holds the diagrams and the reasoning behind them.

Related docs: [model loop](model-loop.md), [API](api.md), [deploy](deploy.md),
[runbook](runbook.md), [experiments](experiments.md), [sources](sources.md), [later](later.md).
The full plan is [`plan.md`](../plan.md).

## Contents

- [How it works (pipeline)](#how-it-works-pipeline)
- [Architecture](#architecture)
  - [Where things run](#where-things-run)
  - [One daily crawl, one listing](#one-daily-crawl-one-listing)
  - [Life of a frontier row](#life-of-a-frontier-row)
- [Web](#web)
- [Project layout](#project-layout)

## How it works (pipeline)

```mermaid
flowchart LR
    A["Crawl<br/>Mogi + Muaban"]:::built --> B["Scrub<br/>remove contacts"]:::built
    B --> C[("Bronze<br/>raw, scrubbed")]:::built
    C --> D["Silver<br/>audit then publish"]:::built
    D --> E[("Gold<br/>features")]:::built
    E --> F["Train<br/>GBM challenger"]:::partial
    F --> G{"Gate<br/>beats the served model?"}:::built
    G --> H["Score<br/>new listings daily"]:::built
    H --> I["Monitor<br/>live error, coverage"]:::built
    D --> S["Serve<br/>/predict (comparables), web, chat"]:::built
    C -. "PII audit" .-> J["dn audit-pii"]:::built
    classDef built fill:#d4edda,stroke:#28a745,color:#000
    classDef partial fill:#fff3cd,stroke:#e0a800,color:#000
    classDef planned fill:#f1f1f1,stroke:#999,stroke-dasharray: 4 3,color:#000
```

Legend: green = built and running; yellow = built but not yet serving: the first GBM trained on real data (2026-12-14) failed the gate, so `/predict` still serves the nearest-comparables estimator.

## Architecture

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

Restart `npm run dev` after changing `web/.env`. Details: [`api.md`](api.md).

## Project layout

```
src/dnprice/
  cli.py            dn crawl, dn audit-pii, dn silver, ...
  ingest/           client, pii, bronze, frontier, crawl loop, mogi, muaban
  audit/pii.py      Bronze privacy scan
  ml/               baselines, metrics, splits, synthetic data, train
notebooks/          Colab training notebook and setup guide
docs/               design, api, deploy, runbook, model-loop, ...
tests/              unit tests and scrubbed parser fixtures
.github/workflows/  ci.yml, ml-smoke.yml
plan.md             full project plan
```
