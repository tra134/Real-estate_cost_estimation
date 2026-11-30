"""Daily Mogi crawl + PII audit. Thin: see _ingest.py."""

from _common import BRONZE_MOGI
from _ingest import build_ingest_dag

dag = build_ingest_dag("mogi", BRONZE_MOGI)
