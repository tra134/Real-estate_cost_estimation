"""Silver layer: parse one Bronze day into `listing_observations`, then derive `listings_current`.

Plan sections 5.3 and 5.4, minimal form. Layout under `silver_root`:

- `listing_observations/dt=<ds>/part.jsonl.gz`  parsed rows, sorted by listing_id
- `listings_current/part.jsonl.gz`              one row per listing, rebuilt from all partitions
- `_quarantine/dt=<ds>/<source>.jsonl.gz`       records that failed to parse, with the error
- `_manifests/dt=<ds>.json`                     what was read, written and published

Write-audit-publish: everything is written under `_staging` first and moved into place with
`os.replace`. The audit is per source: if fewer than `min_parse_rate` of its records parse,
that source is halted (its rows are not published) but other sources still are. The parse
rate is checked on the whole source rather than per row because a broken parser usually
fails on most rows at once, and a handful of bad pages is normal.
"""

import hashlib
import json
import os
import shutil
import subprocess
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dnprice.geo.match import geo_fields, load_geocoder
from dnprice.ingest.bronze import BronzeRecord, iter_records
from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.parse.registry import Parser
from dnprice.silver import audits as aud

DEFAULT_SILVER = Path("data/silver")
MIN_PARSE_RATE = 0.95


@dataclass
class SourceReport:
    source: str
    records: int = 0
    parsed: int = 0
    quarantined: int = 0
    invalid: int = 0
    published: bool = False
    audits: list[aud.AuditResult] = field(default_factory=list)
    null_rates: dict[str, float] = field(default_factory=dict)
    median_ppm2: dict[str, float] = field(default_factory=dict)

    @property
    def parse_rate(self) -> float:
        return self.parsed / self.records if self.records else 1.0


@dataclass
class SilverReport:
    ds: str
    sources: dict[str, SourceReport] = field(default_factory=dict)
    manifest_path: Path | None = None

    @property
    def halted(self) -> list[str]:
        return sorted(s for s, r in self.sources.items() if not r.published)

    @property
    def ok(self) -> bool:
        return not self.halted

    def format(self) -> str:
        lines = [f"silver {self.ds}: {'OK' if self.ok else 'HALTED ' + ','.join(self.halted)}"]
        for name, r in sorted(self.sources.items()):
            state = "published" if r.published else "HALTED"
            lines.append(
                f"  {name}: {state} records={r.records} parsed={r.parsed} "
                f"quarantined={r.quarantined} invalid={r.invalid} parse_rate={r.parse_rate:.1%}"
            )
            for a in r.audits:
                if a.status == aud.SKIPPED:
                    shown = f"skipped ({a.detail})" if a.detail else "skipped"
                else:
                    shown = f"{a.status.upper()} value={a.value} threshold={a.threshold}"
                lines.append(f"    audit {a.name}: {shown}")
        return "\n".join(lines)


def build_silver(
    bronze_root: Path,
    silver_root: Path,
    ds: str,
    parsers: Mapping[str, Parser],
    min_parse_rate: float = MIN_PARSE_RATE,
    geo_table: Path | None = None,
) -> SilverReport:
    """`geo_table`: street-centroid CSV. If the file exists, rows get lat, lon, geo_precision
    and h3_r9 (None when the street is not in the table); otherwise rows are unchanged."""
    report = SilverReport(ds)
    geocoder = load_geocoder(geo_table)
    rows_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    failures: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in iter_records(bronze_root, dt=ds):
        source = record["source"]
        sr = report.sources.setdefault(source, SourceReport(source))
        sr.records += 1
        try:
            parser = parsers.get(source)
            if parser is None:
                raise LookupError(f"no parser registered for source {source!r}")
            row = parser(record).to_dict()
            if geocoder is not None:
                row.update(geo_fields(geocoder, row))
            rows_by_source[source].append(row)
            sr.parsed += 1
        except Exception as exc:  # any parser bug must quarantine the row, not stop the run
            failures[source].append(_failure_row(record, exc))
            sr.quarantined += 1

    history = aud.load_history(silver_root, ds)
    for source, sr in report.sources.items():
        valid, invalid = aud.split_valid(rows_by_source[source])
        rows_by_source[source] = valid
        failures[source].extend(invalid)
        sr.invalid = len(invalid)
        sr.null_rates = aud.null_rates(valid)
        sr.median_ppm2 = aud.median_ppm2_by_type(valid)
        sr.audits = [
            aud.audit_volume(sr.records, history, source),
            *aud.audit_null_rates(sr.null_rates, history, source),
            *aud.audit_price_shift(sr.median_ppm2, history, source),
        ]

    staging = silver_root / "_staging" / f"dt={ds}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        published_rows: list[dict[str, Any]] = []
        for source, sr in report.sources.items():
            sr.published = (
                sr.records > 0
                and sr.parse_rate >= min_parse_rate
                and not any(a.status == aud.HALT for a in sr.audits)
            )
            if sr.published:
                published_rows.extend(rows_by_source[source])
            q_final = silver_root / "_quarantine" / f"dt={ds}" / f"{source}.jsonl.gz"
            if failures[source]:
                write_jsonl_gz(staging / f"q_{source}.jsonl.gz", failures[source])
                q_final.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staging / f"q_{source}.jsonl.gz", q_final)
            else:
                q_final.unlink(missing_ok=True)
        if published_rows:
            published_rows.sort(key=lambda r: str(r["listing_id"]))
            write_jsonl_gz(staging / "part.jsonl.gz", published_rows)
            final = silver_root / "listing_observations" / f"dt={ds}" / "part.jsonl.gz"
            final.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging / "part.jsonl.gz", final)
        manifest = _manifest(bronze_root, ds, report, rows_by_source, parsers, min_parse_rate)
        manifest_path = silver_root / "_manifests" / f"dt={ds}.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
        )
        os.replace(staging / "manifest.json", manifest_path)  # publishing the manifest = commit
        report.manifest_path = manifest_path
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return report


def build_current(silver_root: Path) -> Path:
    """Rebuild `listings_current` from every published observation partition."""
    latest: dict[str, dict[str, Any]] = {}
    latest_at: dict[str, str] = {}
    seen: dict[str, set[str]] = defaultdict(set)
    first: dict[str, str] = {}
    last: dict[str, str] = {}
    parts = sorted((silver_root / "listing_observations").glob("dt=*/part.jsonl.gz"))
    for part in parts:
        for row in read_jsonl_gz(part):
            lid = str(row["listing_id"])
            at = _utc_iso(str(row["observed_at"]))
            seen[lid].add(part.parent.name)
            if lid not in latest or at >= latest_at[lid]:
                latest[lid], latest_at[lid] = row, at
            if lid not in first or at < first[lid]:
                first[lid] = at
            if lid not in last or at > last[lid]:
                last[lid] = at
    rows = [
        {**latest[lid], "first_seen_at": first[lid], "last_seen_at": last[lid],
         "days_observed": len(seen[lid])}
        for lid in sorted(latest)
    ]  # fmt: skip
    out = silver_root / "listings_current" / "part.jsonl.gz"
    write_jsonl_gz(out, rows)
    return out


def _utc_iso(value: str) -> str:
    """Normalise to a UTC ISO string so string comparison equals time comparison."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat()


def _failure_row(record: BronzeRecord, exc: Exception) -> dict[str, Any]:
    return {
        "listing_id": f"{record['source']}:{record['listing_key']}",
        "source": record["source"],
        "error": f"{type(exc).__name__}: {exc}",
    }


def _manifest(
    bronze_root: Path,
    ds: str,
    report: SilverReport,
    rows_by_source: dict[str, list[dict[str, Any]]],
    parsers: Mapping[str, Parser],
    min_parse_rate: float,
) -> dict[str, Any]:
    sources: dict[str, Any] = {}
    for source, sr in sorted(report.sources.items()):
        files = sorted((bronze_root / f"source={source}" / f"dt={ds}").glob("*.json.gz"))
        digests = [hashlib.sha256(f.read_bytes()).hexdigest() for f in files]
        versions = sorted({str(r["parser_version"]) for r in rows_by_source[source]})
        sources[source] = {
            "status": "published" if sr.published else "halted",
            "input_files": len(files),
            "input_sha256": hashlib.sha256("".join(digests).encode()).hexdigest(),
            "records": sr.records,
            "rows": len(rows_by_source[source]) if sr.published else 0,
            "quarantined": sr.quarantined,
            "invalid_rows": sr.invalid,
            "null_rates": sr.null_rates,
            "median_ppm2": sr.median_ppm2,
            "audits": [a.to_dict() for a in sr.audits],
            "parse_rate": round(sr.parse_rate, 6),
            "parser_versions": versions,
            "has_parser": source in parsers,
        }
    return {
        "ds": ds,
        "min_parse_rate": min_parse_rate,
        "git_sha": _git_sha(),
        "sources": sources,
    }


def _git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None
