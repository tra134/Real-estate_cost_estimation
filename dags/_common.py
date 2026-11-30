"""Shared constants for the DAGs. No business logic: every task is a `dn` command (plan.md §5.1).

SCHEDULING: the systemd timer (`dnprice-crawl.timer`) stays the real scheduler until the owner
switches over. The compose stack creates DAGs paused, and they must stay paused until the timer
is disabled, or both would crawl the same day. See docs/runbook.md, "Switch to Airflow".
"""

from datetime import timedelta

from airflow.sdk import Asset

# `dn` reads and writes relative paths (data/bronze, data/state/...), so tasks run here.
PROJECT_DIR = "/opt/dnprice"

# One Asset per source: `silver_daily` waits for both (AND), so a half-crawled day never
# reaches Silver. The URI is only a name; nothing reads it.
BRONZE_MOGI = Asset("bronze://mogi")
BRONZE_MUABAN = Asset("bronze://muaban")
SILVER = Asset("silver://listings")

# Crawl pages and detail fetches per run, same defaults as infra/daily/daily-crawl.sh.
MAX_PAGES = "${DNPRICE_MAX_PAGES:-10}"
MAX_FETCH = "${DNPRICE_MAX_FETCH:-200}"
MUABAN_MAX_FETCH = "${DNPRICE_MUABAN_MAX_FETCH:-600}"  # three category feeds

# Retries with exponential backoff (5 min, 10 min, ...), capped at 1 hour.
RETRY_ARGS = {
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(hours=1),
}

# Asset-triggered runs have no logical date (`ds` is undefined), so use the run's own date.
# UTC, like daily-crawl.sh: the 21:00 Vietnam crawl is 14:00 UTC, the same calendar day.
RUN_DS = "{{ dag_run.run_after | ds }}"
