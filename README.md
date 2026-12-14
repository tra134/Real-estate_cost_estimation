# Da Nang Property Price Estimator

[![CI](https://github.com/tra134/Real-estate_cost_estimation/actions/workflows/ci.yml/badge.svg)](https://github.com/tra134/Real-estate_cost_estimation/actions/workflows/ci.yml)
[![ML smoke](https://github.com/tra134/Real-estate_cost_estimation/actions/workflows/ml-smoke.yml/badge.svg)](https://github.com/tra134/Real-estate_cost_estimation/actions/workflows/ml-smoke.yml)

An automated pipeline that collects public property listings in Da Nang, cleans them, trains a
price model, checks the model before using it, and keeps measuring its error every day. The
pipeline and the model are the product; the web app and API sit on top.

> **Disclaimer.** The model estimates the **asking price** of a listing. It is not an appraisal
> and not financial advice.

## Live demo

**https://dnprice-demo-latest.onrender.com** (free tier: the first visit after idle takes about
a minute to wake up).

| Price estimate with its 80% range | Market trend by ward |
|---|---|
| ![Price estimate](docs/images/demo-predict.png) | ![Market trend](docs/images/demo-market.png) |

## Features

- Polite crawler (robots.txt, pacing, retries) for Mogi and Muaban, with contact details scrubbed before storage
- Bronze, Silver and Gold data layers with a privacy audit (`dn audit-pii`)
- Model training (Colab, or the laptop while data is small), a promotion gate against the served model, and daily live-error monitoring
- Price estimate with a range, and market trends by ward and week
- API (`dn serve`) and web app in Vietnamese

## Design

Diagrams and the reasoning behind them are in **[docs/design.md](docs/design.md)**. More:
[model loop](docs/model-loop.md), [API](docs/api.md), [deploy](docs/deploy.md),
[runbook](docs/runbook.md), [experiments](docs/experiments.md).

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                    # install
uv run pytest              # run tests
uv run dn crawl --source mogi --max-pages 1 --max-fetch 5   # fetch a few listings into data/bronze
uv run dn audit-pii        # fail if stored Bronze data holds a phone number or email

uv sync --extra api --extra rag && uv run dn serve   # API on http://127.0.0.1:8000
cd web && npm install && npm run dev                 # web app (mock data without the API)
```

Training: `uv sync --group ml && uv run python -m dnprice.ml.fit --data data/gold/train.jsonl.gz --out data/models`, then `dn gate` ([model loop](docs/model-loop.md)); Colab: [`notebooks/README.md`](notebooks/README.md).

## Status

- On new listings the median error is about 23%, and about 46% of estimates fall within
  +/-20% of the asking price.
- It is a reference estimate on asking prices, not a valuation.
- The roadmap and decisions are in [`plan.md`](plan.md).

## Data and privacy

- No contact details are stored (phones, emails, seller names and accounts); text is scrubbed
  before Bronze is written and `dn audit-pii` re-checks what is on disk.
- Crawled data (`data/`) and secrets (`.env`) are never committed to git.
- Only sources approved in [`docs/sources.md`](docs/sources.md) are crawled, and only paths
  allowed by each site's `robots.txt`.

## Contributing

Branch from an up-to-date `main`, named `<type>/<what>` (`feat/`, `fix/`, `docs/`, ...), one
purpose per branch. Open a pull request to `main`; CI must be green before merging.
More: [`plan.md`](plan.md), [`docs/later.md`](docs/later.md).
