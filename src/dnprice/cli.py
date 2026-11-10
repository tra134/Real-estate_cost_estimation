"""Command line entry point: `dn <step> --ds <date>`."""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dnprice.audit.pii import audit_bronze
from dnprice.ingest.client import PoliteClient
from dnprice.ingest.counter import connect, count_source
from dnprice.ingest.crawl import DetailSource, run_crawl
from dnprice.ingest.frontier import Frontier
from dnprice.ingest.mogi import MogiSource
from dnprice.ingest.muaban import MuabanSource
from dnprice.ingest.sources import SOURCES

LOCAL_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
DEFAULT_DB = Path("data/state/listing_counts.db")
DEFAULT_BRONZE = Path("data/bronze")
DEFAULT_FRONTIER = Path("data/state/frontier.db")
# Sources that can be crawled page by page. Add a source here once its class exists.
DETAIL_SOURCES: dict[str, DetailSource] = {"mogi": MogiSource(), "muaban": MuabanSource()}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dn")
    commands = parser.add_subparsers(dest="command", required=True)
    count = commands.add_parser("count", help="count new listings per source for one day")
    count.add_argument("--ds", help="date as YYYY-MM-DD (default: today in Vietnam)")
    count.add_argument("--max-pages", type=int, default=10)
    count.add_argument("--db", type=Path, default=DEFAULT_DB)
    crawl = commands.add_parser("crawl", help="fetch listing detail pages into Bronze")
    crawl.add_argument("--source", required=True, choices=sorted(DETAIL_SOURCES))
    crawl.add_argument("--ds", help="label date as YYYY-MM-DD; only for backfilling tests")
    crawl.add_argument("--max-pages", type=int, default=2)
    crawl.add_argument("--max-fetch", type=int, default=20)
    crawl.add_argument("--root", type=Path, default=DEFAULT_BRONZE)
    crawl.add_argument("--frontier", type=Path, default=DEFAULT_FRONTIER)
    audit = commands.add_parser("audit-pii", help="fail if Bronze holds phone numbers or emails")
    audit.add_argument("--ds", help="only this partition date, YYYY-MM-DD")
    audit.add_argument("--source", help="only this source")
    audit.add_argument("--root", type=Path, default=DEFAULT_BRONZE)
    audit.add_argument("--sample", type=int, help="scan a random sample of N files")
    args = parser.parse_args(argv)

    if args.command == "audit-pii":
        return _run_audit_pii(args.root, args.ds, args.source, args.sample)

    if args.command == "crawl":
        return _run_crawl(args)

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


def _run_crawl(args: argparse.Namespace) -> int:
    now = datetime.now(UTC)
    if args.ds:
        now = datetime.combine(date.fromisoformat(args.ds), now.timetz())
    frontier = Frontier.open(args.frontier)
    client = PoliteClient()
    try:
        report = run_crawl(
            DETAIL_SOURCES[args.source], client, frontier, args.root, now,
            args.max_pages, args.max_fetch,
        )  # fmt: skip
    finally:
        client.close()
        frontier.close()
    print(report.format())
    return 0 if report.ok else 1


def _run_audit_pii(root: Path, ds: str | None, source: str | None, sample: int | None) -> int:
    result = audit_bronze(root, dt=ds, source=source, sample=sample)
    if result.files_scanned == 0 and not result.unreadable:
        print(f"WARNING: no Bronze files found under {root}; nothing was checked")
    for hit in result.hits:
        print(f"HIT {hit.path} {hit.field_path}: {hit.excerpt}")
    for path in result.unreadable:
        print(f"UNREADABLE {path}")
    print(
        f"audit-pii: scanned={result.files_scanned} files_with_hits={result.files_with_hits} "
        f"unreadable={len(result.unreadable)} -> {'OK' if result.ok else 'FAIL'}"
    )
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
