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
3. In the Airflow UI, unpause `ingest_mogi`, `ingest_muaban`, `silver_daily` and `gold_daily`.
4. Trigger `ingest_mogi` by hand once with a small `DNPRICE_MAX_FETCH` and check Bronze, the PII audit and the Silver run.
5. To go back: pause the four DAGs, then `systemctl --user enable --now dnprice-crawl.timer`.

Differences from the timer script to know about: DAGs do not catch up (a crawl cannot replay a missed day), Airflow only runs while the stack is up (the timer's `Persistent=true` catch-up at boot does not exist, so a day with the stack down is a missed day), and the schedule is 14:00 UTC (21:00 Vietnam), the same as the timer.
