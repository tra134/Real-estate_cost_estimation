"""Daily Muaban crawl + PII audit. Thin: see _ingest.py."""

from _common import BRONZE_MUABAN
from _ingest import build_ingest_dag

dag = build_ingest_dag("muaban", BRONZE_MUABAN)
