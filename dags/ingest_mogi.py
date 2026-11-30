"""Daily Mogi crawl + PII audit as an Airflow DAG. Thin: see _ingest.py.

The words "airflow" and "dag" must stay in this file: Airflow's safe mode skips DAG files
without them.
"""

from _common import BRONZE_MOGI
from _ingest import build_ingest_dag

dag = build_ingest_dag("mogi", BRONZE_MOGI)
