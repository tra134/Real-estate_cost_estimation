"""Live backtest after each Silver run: score the day, update the report, run the monitor.

Same order as infra/daily/daily-crawl.sh. The report and monitor do not block each other:
a failed report must not hide a monitor alert.
"""

from _common import PROJECT_DIR, RETRY_ARGS, RUN_DS, SILVER
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

with DAG(
    dag_id="score_daily",
    schedule=[SILVER],
    catchup=False,
    max_active_runs=1,
    default_args=RETRY_ARGS,
    tags=["score", "monitor"],
) as dag:
    score = BashOperator(task_id="score", bash_command=f"dn score --ds {RUN_DS}", cwd=PROJECT_DIR)
    report = BashOperator(
        task_id="backtest_report", bash_command="dn backtest-report", cwd=PROJECT_DIR
    )
    monitor = BashOperator(
        task_id="monitor", bash_command=f"dn monitor --ds {RUN_DS}", cwd=PROJECT_DIR
    )
    score >> [report, monitor]
