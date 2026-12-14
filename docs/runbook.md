# Runbook

## The compose stack (phase 2 skeleton)

Postgres + PostGIS (databases `airflow`, `mlflow`, `serving`), an MLflow tracking server, and Airflow 3 (api-server, scheduler, dag-processor, LocalExecutor). Defined in `docker-compose.yml`; the DAGs in `dags/` only call `dn ...` (plan.md §5.1).

### Before the first start

Nothing has been pulled or built yet. Starting the stack downloads images, so check free disk first (`df -h /`) and ask yourself whether the laptop can spare it.

Estimated disk use (approximate, unverified; check with `docker system df` after the build):

| Item | Size |
|---|---|
| `postgis/postgis:16-3.5` | ~0.6 GB |
| `apache/airflow:3.0.6-python3.12` + our layer (`dnprice-airflow`) | ~1.5 GB |
| `python:3.12.8-slim` + MLflow (`dnprice-mlflow`) | ~1.0 GB |
| Build cache and layers | ~1 GB |
| Volumes at the start (Postgres, Airflow logs, MLflow artifacts) | < 0.5 GB, growing |
| **Total** | **about 4-5 GB** |

Memory limits (set in the compose file): Postgres 1 GB, MLflow 1 GB, api-server 2 GB, scheduler 1.5 GB, dag-processor 1 GB, one-off init 1 GB. About 7 GB in the worst case, usually 3-4 GB in use. Close heavy apps while it runs, and train in Colab, not here.

### First start (2026-11-30)

Started once and checked: all five services healthy, the four DAGs parsed (paused), no import errors, about 2.2 GB RAM in use. Fixes found on the first start:

- `airflow-init` must keep the image's entrypoint (`command: ["db", "migrate"]`): it registers the arbitrary `AIRFLOW_UID` as a user; bypassing it fails with `getpwuid(): uid not found`
- MLflow 3.4 imports `FallbackAsyncAdaptedQueuePool`, which SQLAlchemy 2.1 removed, so the MLflow image pins `sqlalchemy<2.1`
- Airflow's safe mode skips files without the words "airflow" and "dag", so each DAG file says both in its docstring; `dags/` is on `PYTHONPATH` for the shared helpers, and `dags/.airflowignore` keeps the helpers (`_*.py`) from being parsed as DAGs

No DAG has been triggered yet: the systemd timer is still the scheduler (see the switch below).

### Start

1. `cp .env.example .env`, then replace every `CHANGE_ME` (commands to generate the values are in the file). Set `AIRFLOW_UID` to the output of `id -u`.
2. `make up` (builds the two small images, starts everything).
3. Airflow: http://localhost:8080, user `admin`. The password is generated on first start: `docker compose exec airflow-apiserver cat /opt/airflow/simple_auth_manager_passwords.json.generated`.
4. MLflow: http://localhost:5000.
5. `make logs` to follow the logs, `make down` to stop (data stays in the named volumes; `docker compose down -v` deletes it).

All ports are bound to `127.0.0.1` only.

### Switch scheduling from the systemd timer to Airflow

The timer and Airflow must never crawl on the same day: the SQLite frontier and the daily Bronze partition are shared. Do the switch in this order:

1. Stop the timer: `systemctl --user disable --now dnprice-crawl.timer`. The backup timer (`dnprice-backup.timer`) stays on.
2. Make sure no run is in progress: `systemctl --user status dnprice-crawl.service`.
3. In the Airflow UI, unpause `ingest_mogi`, `ingest_muaban`, `silver_daily`, `gold_daily` and `score_daily`. Leave `train_weekly` paused until the laptop can afford training (otherwise train in Colab); it only trains and runs `dn gate`, never promotes: `dn promote --approve` stays manual for the first three models.
4. Trigger `ingest_mogi` by hand once with a small `DNPRICE_MAX_FETCH` and check Bronze, the PII audit and the Silver run.
5. To go back: pause the DAGs you unpaused, then `systemctl --user enable --now dnprice-crawl.timer`.

Differences from the timer script to know about: DAGs do not catch up (a crawl cannot replay a missed day), Airflow only runs while the stack is up (the timer's `Persistent=true` catch-up at boot does not exist, so a day with the stack down is a missed day), and the schedule is 14:00 UTC (21:00 Vietnam), the same as the timer.

### Run the whole loop for one day without Airflow

`make loop DS=2026-12-14` (or `infra/daily/run-loop.sh 2026-12-14`; default date is today, UTC) runs crawl, audit-pii, silver, gold-export, score, backtest-report and monitor in order and stops at the first failing step, so a PII hit never reaches Silver. `make loop DS=... SKIP_CRAWL=1` reuses the Bronze already on disk (no network). `dn crawl` labels Bronze with today's date, so a real crawl only fits `DS` = today. `monitor` is skipped while that subcommand does not exist.

The systemd script (`daily-crawl.sh`) runs the same steps after Silver. Status rules: a failed `score` makes the run status 1 (a missing day breaks the live-backtest series); a failed `backtest-report` or `monitor` is only logged.

## Reading the monitor report

`dn monitor [--ds D] [--strict] [--max-mdape 0.30]` (plan 7.3) writes `data/monitor/dt=<ds>.json`, prints a summary, and shows the same data in the web "Vận hành" tab (`GET /ops/summary`). Run it after `dn score`.

- `gate`: where the limit came from. `registry` means the champion in `data/models/registry.json` (its `meta.json` `mdape`, `ppe20`, `coverage90`); the MdAPE alert limit is that value plus 15%. `fallback` means no registry, and `--max-mdape` is the limit itself.
- `live.rolling_7d`: MdAPE, PPE10 and PPE20 pooled over the last 7 days of live listings (backlog excluded). Fewer than `--min-n` (default 20) listings gives an `insufficient_data` info alert and no judgement.
- `live.coverage_28d`: share of live listings whose asking price fell inside the predicted interval. `null` while score rows carry no interval bounds (the baseline writes none).
- `alerts` severities: `retrain` (7-day MdAPE over the limit, or PPE20 more than 15% under the gate) also writes `data/monitor/retrain_requested` (contains the date; the retrain job deletes it); `warning` (coverage outside 85-95%) needs a recalibration, not a retrain; `info` is a note.
- `crawl`: the `dn crawl-health` result for the last 7 days (ok, failed, incomplete, missed).
- Exit code is 0 unless `--strict` is given and a warning or retrain alert fired.
