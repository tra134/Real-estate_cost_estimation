"""PLACEHOLDER for plan.md §5.5 `gold_daily`: today it only exports the training file.

Feature sources and Feast materialization arrive in phase 3. `dn gold-export` rewrites the
whole file from Silver, so it takes no date.
"""

from _common import PROJECT_DIR, RETRY_ARGS, SILVER
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

with DAG(
    dag_id="gold_daily",
    schedule=[SILVER],
    catchup=False,
    max_active_runs=1,
    default_args=RETRY_ARGS,
    tags=["gold", "placeholder"],
) as dag:
    BashOperator(task_id="gold_export", bash_command="dn gold-export", cwd=PROJECT_DIR)
