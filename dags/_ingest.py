"""Builds one `ingest_<source>` DAG: crawl, then the PII audit that gates the Bronze asset."""

from _common import MAX_FETCH, MAX_PAGES, MUABAN_MAX_FETCH, PROJECT_DIR, RETRY_ARGS
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Asset
from airflow.timetables.trigger import CronTriggerTimetable


def build_ingest_dag(source: str, asset: Asset) -> DAG:
    with DAG(
        dag_id=f"ingest_{source}",
        # 21:00 Vietnam time (UTC+7), like the systemd timer.
        schedule=CronTriggerTimetable("0 14 * * *", timezone="UTC"),
        # A crawl only sees today's site: a missed day cannot be replayed, so never catch up.
        catchup=False,
        max_active_runs=1,
        default_args=RETRY_ARGS,
        tags=["ingest", source],
    ) as dag:
        fetch_cap = MUABAN_MAX_FETCH if source == "muaban" else MAX_FETCH
        crawl = BashOperator(
            task_id="crawl",
            bash_command=(
                # No --ds: crawl labels Bronze with today's UTC date, like daily-crawl.sh.
                f"dn crawl --source {source} --max-pages {MAX_PAGES} --max-fetch {fetch_cap}"
            ),
            cwd=PROJECT_DIR,
        )
        # A PII hit is a stop, not a retry: the data would be the same next time.
        audit = BashOperator(
            task_id="audit_pii",
            # Same UTC date the crawl just wrote (runs at 14:00 UTC, far from midnight).
            bash_command=f"dn audit-pii --ds $(date -u +%F) --source {source}",
            cwd=PROJECT_DIR,
            retries=0,
            outlets=[asset],
        )
        crawl >> audit
    return dag
