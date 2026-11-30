"""Build Silver once both Bronze assets have been updated (plan.md §5.5)."""

from _common import BRONZE_MOGI, BRONZE_MUABAN, PROJECT_DIR, RETRY_ARGS, RUN_DS, SILVER
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

with DAG(
    dag_id="silver_daily",
    schedule=[BRONZE_MOGI, BRONZE_MUABAN],
    catchup=False,
    max_active_runs=1,
    default_args=RETRY_ARGS,
    tags=["silver"],
) as dag:
    BashOperator(
        task_id="silver",
        bash_command=f"dn silver --ds {RUN_DS}",
        cwd=PROJECT_DIR,
        outlets=[SILVER],
    )
