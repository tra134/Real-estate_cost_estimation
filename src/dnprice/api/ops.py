"""`GET /ops/summary`: what the ops dashboard shows (plan 7.3, 8). Read-only and cheap: it
reads the score partitions, the latest monitor report, the registry and Silver file sizes."""

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz
from dnprice.lifecycle.score import DEFAULT_SCORES
from dnprice.ops.health import check_health
from dnprice.ops.monitor import (
    DEFAULT_MODELS,
    DEFAULT_MONITOR,
    champion_info,
    daily_series,
    health_to_dict,
    latest_report,
)

SCORES_ENV = "DNPRICE_SCORES"
MONITOR_ENV = "DNPRICE_MONITOR"
MODELS_ENV = "DNPRICE_MODELS_DIR"
LOGS_ENV = "DNPRICE_LOGS"
BRONZE_ENV = "DNPRICE_BRONZE"
SERIES_DAYS = 30
SILVER_TABLES = ("listings_current", "listing_versions", "property_clusters")

_count_cache: dict[tuple[str, int, int], int] = {}


@dataclass(frozen=True)
class OpsPaths:
    silver: Path
    scores: Path
    monitor: Path
    models: Path
    logs: Path
    bronze: Path

    @classmethod
    def from_env(cls, silver: Path) -> "OpsPaths":
        def pick(name: str, default: Path) -> Path:
            return Path(os.environ.get(name) or default)

        return cls(
            silver=silver,
            scores=pick(SCORES_ENV, DEFAULT_SCORES),
            monitor=pick(MONITOR_ENV, DEFAULT_MONITOR),
            models=pick(MODELS_ENV, DEFAULT_MODELS),
            logs=pick(LOGS_ENV, Path("data/logs")),
            bronze=pick(BRONZE_ENV, Path("data/bronze")),
        )


def _count_rows(path: Path) -> int | None:
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in _count_cache:
        _count_cache[key] = sum(1 for _ in read_jsonl_gz(path))
    return _count_cache[key]


def silver_summary(silver: Path) -> dict[str, Any]:
    rows = {t: _count_rows(silver / t / "part.jsonl.gz") for t in SILVER_TABLES}
    manifests = sorted((silver / "_manifests").glob("dt=*.json"))
    last_ds: str | None = None
    last_built: str | None = None
    if manifests:
        last_ds = manifests[-1].stem.removeprefix("dt=")
        mtime = manifests[-1].stat().st_mtime
        last_built = datetime.fromtimestamp(mtime, UTC).isoformat(timespec="seconds")
    return {"rows": rows, "last_build_ds": last_ds, "last_built_at": last_built}


def champion_summary(models: Path) -> dict[str, Any] | None:
    info = champion_info(models)
    if info is None:
        return None
    meta = info["meta"]

    def num(key: str) -> float | None:
        v = meta.get(key)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    return {
        "version": info["version"],
        "mdape": num("mdape"),
        "ppe20": num("ppe20"),
        "coverage90": num("coverage90"),
    }


def ops_summary(paths: OpsPaths) -> dict[str, Any]:
    report = latest_report(paths.monitor)
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "crawl": health_to_dict(check_health(paths.logs, paths.bronze, 7)),
        "live_error": daily_series(paths.scores, SERIES_DAYS),
        "monitor": None
        if report is None
        else {
            "ds": report["ds"],
            "alerts": report["alerts"],
            "retrain_requested": report["retrain_requested"],
        },
        "champion": champion_summary(paths.models),
        "silver": silver_summary(paths.silver),
    }
