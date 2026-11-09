"""Command line entry point: `dn <step> --ds <date>`."""

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dnprice.ingest.client import PoliteClient
from dnprice.ingest.counter import connect, count_source
from dnprice.ingest.sources import SOURCES

LOCAL_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
DEFAULT_DB = Path("data/state/listing_counts.db")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dn")
    commands = parser.add_subparsers(dest="command", required=True)
    count = commands.add_parser("count", help="count new listings per source for one day")
    count.add_argument("--ds", help="date as YYYY-MM-DD (default: today in Vietnam)")
    count.add_argument("--max-pages", type=int, default=10)
    count.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args(argv)

    ds = args.ds or datetime.now(LOCAL_TZ).date().isoformat()
    return _run_count(ds, args.max_pages, args.db)


def _run_count(ds: str, max_pages: int, db_path: Path) -> int:
    conn = connect(db_path)
    client = PoliteClient()
    all_ok = True
    try:
        for source in SOURCES:
            result = count_source(conn, client, source, ds, max_pages)
            all_ok = all_ok and result.status == "ok"
            notes = [
                label
                for label, active in (
                    ("baseline", result.is_baseline),
                    ("truncated", result.is_truncated),
                )
                if active
            ]
            print(
                f"{ds} {source.name}: {result.status} pages={result.pages} "
                f"ids={result.ids_seen} new={result.new_ids}"
                + (f" [{', '.join(notes)}]" if notes else "")
                + (f" error={result.error}" if result.error else "")
            )
    finally:
        client.close()
        conn.close()
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
