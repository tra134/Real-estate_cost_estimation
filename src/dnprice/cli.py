"""Command line entry point: `dn <step> --ds <date>`."""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

from dnprice.audit.pii import audit_bronze
from dnprice.geo.match import report_from_silver
from dnprice.geo.streets import DEFAULT_TABLE, build_street_table
from dnprice.gold.export import DEFAULT_OUT, export_training
from dnprice.ingest.client import PoliteClient
from dnprice.ingest.crawl import DetailSource, run_crawl
from dnprice.ingest.frontier import Frontier
from dnprice.ingest.mogi import MogiSource
from dnprice.ingest.muaban import MuabanSource
from dnprice.lifecycle import modelcli
from dnprice.lifecycle.backtest import backtest_report, format_report
from dnprice.lifecycle.score import DEFAULT_SCORES, score_day
from dnprice.ops.health import check_health
from dnprice.ops.monitor import (
    DEFAULT_MODELS,
    DEFAULT_MONITOR,
    build_report,
    write_report,
)
from dnprice.ops.monitor import format_report as format_monitor
from dnprice.parse.registry import default_parsers
from dnprice.silver.build import DEFAULT_SILVER, build_current, build_silver
from dnprice.silver.clusters import build_clusters
from dnprice.silver.versions import build_versions

DEFAULT_BRONZE = Path("data/bronze")
DEFAULT_FRONTIER = Path("data/state/frontier.db")
# Sources that can be crawled page by page. Add a source here once its class exists.
DETAIL_SOURCES: dict[str, DetailSource] = {"mogi": MogiSource(), "muaban": MuabanSource()}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dn")
    commands = parser.add_subparsers(dest="command", required=True)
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
    health = commands.add_parser(
        "crawl-health", help="report which recent daily runs finished; exit 1 if the latest failed"
    )
    health.add_argument("--days", type=int, default=7)
    health.add_argument("--logs", type=Path, default=Path("data/logs"))
    health.add_argument("--bronze", type=Path, default=DEFAULT_BRONZE)
    health.add_argument(
        "--min-new-week", type=int, default=5, help="warn if fewer new listings in 7 days"
    )
    silver = commands.add_parser("silver", help="parse one Bronze day into Silver tables")
    silver.add_argument("--ds", help="partition date YYYY-MM-DD (default: today, UTC)")
    silver.add_argument("--bronze", type=Path, default=DEFAULT_BRONZE)
    silver.add_argument("--silver", type=Path, default=DEFAULT_SILVER)
    silver.add_argument(
        "--geo-table",
        type=Path,
        default=DEFAULT_TABLE,
        help="street-centroid CSV; geo fields are filled only if this file exists",
    )
    street = commands.add_parser(
        "build-street-table", help="build the street-centroid CSV from an OSM XML extract"
    )
    street.add_argument("osm", type=Path, help=".osm or .osm.gz (convert .pbf first)")
    street.add_argument("--out", type=Path, default=DEFAULT_TABLE)
    match = commands.add_parser(
        "geo-match", help="report how many Silver streets are found in the street table"
    )
    match.add_argument("--silver", type=Path, default=DEFAULT_SILVER)
    match.add_argument("--geo-table", type=Path, default=DEFAULT_TABLE)
    gold = commands.add_parser("gold-export", help="write the training file from Silver")
    gold.add_argument("--silver", type=Path, default=DEFAULT_SILVER)
    gold.add_argument("--out", type=Path, default=DEFAULT_OUT)
    score = commands.add_parser(
        "score", help="score listings first seen on a day with the baseline (live backtest)"
    )
    score.add_argument("--ds", required=True, help="date YYYY-MM-DD")
    score.add_argument("--silver", type=Path, default=DEFAULT_SILVER)
    score.add_argument("--out", type=Path, default=DEFAULT_SCORES)
    score.add_argument("--models", type=Path, default=None, help="models directory")
    backtest = commands.add_parser(
        "backtest-report", help="daily and rolling MdAPE, PPE10, PPE20 from score partitions"
    )
    backtest.add_argument("--days", type=int, default=28)
    backtest.add_argument("--end", help="last day, YYYY-MM-DD (default: latest partition)")
    backtest.add_argument("--scores", type=Path, default=DEFAULT_SCORES)
    monitor = commands.add_parser(
        "monitor", help="live error, interval coverage and crawl health against the gate (7.3)"
    )
    monitor.add_argument("--ds", help="report date YYYY-MM-DD (default: today, UTC)")
    monitor.add_argument("--scores", type=Path, default=DEFAULT_SCORES)
    monitor.add_argument("--models", type=Path, default=DEFAULT_MODELS)
    monitor.add_argument("--out", type=Path, default=DEFAULT_MONITOR)
    monitor.add_argument("--logs", type=Path, default=Path("data/logs"))
    monitor.add_argument("--bronze", type=Path, default=DEFAULT_BRONZE)
    monitor.add_argument(
        "--max-mdape",
        type=float,
        default=0.30,
        help="MdAPE alert limit when there is no model registry",
    )
    monitor.add_argument("--min-n", type=int, default=20, help="fewest scored listings to judge")
    monitor.add_argument("--strict", action="store_true", help="exit 1 when any alert fires")
    rag = commands.add_parser("rag-search", help="search listings (advisor retrieval layer)")
    rag.add_argument("--q", default=None)
    rag.add_argument("--silver", type=Path, default=DEFAULT_SILVER)
    rag.add_argument("--ward", action="append", default=[])
    rag.add_argument("--type", dest="ptype", default=None)
    rag.add_argument("--min-price", type=float, default=None)
    rag.add_argument("--max-price", type=float, default=None)
    rag.add_argument("--k", type=int, default=8)
    serve = commands.add_parser("serve", help="run the FastAPI service (needs the `api` extra)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--silver", type=Path, default=DEFAULT_SILVER)
    modelcli.add_parsers(commands)
    args = parser.parse_args(argv)

    if args.command == "serve":
        return _run_serve(args.host, args.port, args.silver)

    if args.command in ("gate", "promote", "rollback", "models"):
        return modelcli.run(args)

    if args.command == "score":
        return _run_score(args.silver, args.out, args.ds, args.models)

    if args.command == "backtest-report":
        return _run_backtest(args.scores, args.days, args.end)

    if args.command == "monitor":
        return _run_monitor(args)

    if args.command == "rag-search":
        return _run_rag_search(args)

    if args.command == "crawl-health":
        report = check_health(args.logs, args.bronze, args.days, min_new_week=args.min_new_week)
        print(report.format())
        return report.exit_code

    if args.command == "silver":
        return _run_silver(
            args.bronze,
            args.silver,
            args.ds or datetime.now(UTC).date().isoformat(),
            args.geo_table,
        )

    if args.command == "build-street-table":
        print(build_street_table(args.osm, args.out).format())
        print(f"wrote {args.out}")
        return 0

    if args.command == "geo-match":
        print(report_from_silver(args.silver, args.geo_table))
        return 0

    if args.command == "gold-export":
        return _run_gold_export(args.silver, args.out)

    if args.command == "audit-pii":
        return _run_audit_pii(args.root, args.ds, args.source, args.sample)

    return _run_crawl(args)


def _run_serve(host: str, port: int, silver: Path) -> int:
    try:
        import uvicorn

        from dnprice.api.app import create_app
    except ImportError:
        print("The API needs the `api` extra: run `uv sync --extra api`", file=sys.stderr)
        return 1
    app = create_app(silver)
    print(f"serving {len(app.state.dn.retriever)} listings from {silver} on {host}:{port}")
    uvicorn.run(app, host=host, port=port)
    return 0


def _run_rag_search(args: argparse.Namespace) -> int:
    from dnprice.rag.search import Retriever, SearchFilters

    retriever = Retriever.from_silver(args.silver)
    filters = SearchFilters(
        property_type=args.ptype,
        wards=args.ward,
        min_price_vnd=args.min_price,
        max_price_vnd=args.max_price,
    )
    results = retriever.search_listings(args.q, filters, k=args.k)
    print(f"{len(retriever)} documents, {len(results)} results")
    for r in results:
        print(
            f"{r['score']:8.3f}  {r['price_vnd'] / 1e9:6.2f} ty  {r['area_m2']:6.1f} m2  "
            f"{r['ward'] or '?'}  {r['title'][:60]}"
        )
    return 0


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


def _run_silver(bronze: Path, silver: Path, ds: str, geo_table: Path | None = None) -> int:
    report = build_silver(bronze, silver, ds, default_parsers(), geo_table=geo_table)
    print(report.format())
    current = build_current(silver)
    print(f"listings_current: {current}")
    print(build_versions(silver).format())
    print(build_clusters(silver).format())
    return 0 if report.ok else 1


def _run_score(silver: Path, out: Path, ds: str, models: Path | None = None) -> int:
    if not (silver / "listings_current" / "part.jsonl.gz").exists():
        print(f"no listings_current under {silver}; run `dn silver` first")
        return 1
    print(score_day(silver, out, ds, models).format())
    return 0


def _run_backtest(scores: Path, days: int, end: str | None) -> int:
    rows = backtest_report(scores, days, end)
    if not rows:
        print(f"no score partitions under {scores}; run `dn score --ds ...` first")
        return 1
    print(format_report(rows, days))
    return 0


def _run_monitor(args: argparse.Namespace) -> int:
    ds = args.ds or datetime.now(UTC).date().isoformat()
    date.fromisoformat(ds)
    report = build_report(
        ds, args.scores, args.models, args.logs, args.bronze, args.max_mdape, args.min_n
    )
    path = write_report(report, args.out)
    print(format_monitor(report))
    print(f"wrote {path}")
    fired = any(a["severity"] != "info" for a in report["alerts"])
    return 1 if args.strict and fired else 0


def _run_gold_export(silver: Path, out: Path) -> int:
    if not (silver / "listings_current" / "part.jsonl.gz").exists():
        print(f"no listings_current under {silver}; run `dn silver` first")
        return 1
    print(export_training(silver, out).format())
    print(f"wrote {out}")
    return 0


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
