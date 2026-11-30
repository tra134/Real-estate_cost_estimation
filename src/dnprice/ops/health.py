"""Crawl health: did each day's run finish, and did it bring in new listings?

Reads the daily logs (`data/logs/crawl-<date>.log`, written by
`infra/daily/daily-crawl.sh`) and the Bronze partitions. Standard library only.
"""

import re
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

OK = "ok"
FAILED = "failed"  # a done line with status != 0
INCOMPLETE = "incomplete"  # a log with no done line (laptop slept, crash, kill)
MISSED = "missed"  # no log at all
RUNNING = "running"  # today's log, no done line yet, and still fresh
PENDING = "pending"  # today, nothing logged yet

_DONE = re.compile(r"^== \S+ done status=(\d+)")
_COUNTS = re.compile(r"^(\w+): pages=(\d+) discovered=(\d+) new=(\d+) fetched=(\d+)")
_PROBLEM_STATES = {FAILED, INCOMPLETE, MISSED}


@dataclass(frozen=True)
class SourceCounts:
    discovered: int
    new: int
    fetched: int


@dataclass
class DayHealth:
    ds: str
    state: str
    status: int | None = None
    sources: dict[str, SourceCounts] = field(default_factory=dict)
    bronze_missing: list[str] = field(default_factory=list)

    @property
    def new_total(self) -> int:
        return sum(c.new for c in self.sources.values())

    @property
    def problem(self) -> bool:
        return self.state in _PROBLEM_STATES or bool(self.bronze_missing)


@dataclass
class HealthReport:
    days: list[DayHealth]
    new_last_7: int
    min_new_week: int
    warnings: list[str]

    @property
    def latest(self) -> DayHealth | None:
        """The latest day whose run should be finished (today only once it has started)."""
        for day in reversed(self.days):
            if day.state != PENDING:
                return day
        return None

    @property
    def exit_code(self) -> int:
        latest = self.latest
        return 1 if latest is not None and latest.problem else 0

    def format(self) -> str:
        lines = []
        for day in self.days:
            parts = [f"{day.ds}  {day.state.upper():<10}"]
            if day.status:
                parts.append(f"status={day.status}")
            for name, c in sorted(day.sources.items()):
                parts.append(f"{name}: new={c.new} fetched={c.fetched}")
            if day.bronze_missing:
                parts.append("no bronze: " + ", ".join(day.bronze_missing))
            lines.append("  ".join(parts))
        lines.append(f"new listings, last 7 days: {self.new_last_7}")
        lines.extend(f"WARNING: {w}" for w in self.warnings)
        latest = self.latest
        if latest is not None and latest.problem:
            reason = latest.state if latest.state in _PROBLEM_STATES else "missing Bronze"
            lines.append(f"PROBLEM: latest day {latest.ds} is {reason}")
        return "\n".join(lines)


def parse_log(text: str) -> tuple[int | None, dict[str, SourceCounts]]:
    """Return (done status or None if no done line, per-source counts)."""
    status: int | None = None
    sources: dict[str, SourceCounts] = {}
    for line in text.splitlines():
        done = _DONE.match(line)
        if done:
            status = int(done.group(1))
            continue
        m = _COUNTS.match(line)
        if m:
            sources[m.group(1)] = SourceCounts(
                discovered=int(m.group(3)), new=int(m.group(4)), fetched=int(m.group(5))
            )
    return status, sources


def bronze_sources_by_day(bronze: Path) -> dict[str, set[str]]:
    """Map day -> sources that have a Bronze partition with at least one file."""
    out: dict[str, set[str]] = {}
    if not bronze.is_dir():
        return out
    for src_dir in bronze.glob("source=*"):
        source = src_dir.name.removeprefix("source=")
        for part in src_dir.glob("dt=*"):
            if part.is_dir() and any(part.iterdir()):
                out.setdefault(part.name.removeprefix("dt="), set()).add(source)
    return out


def check_health(
    logs: Path,
    bronze: Path,
    days: int = 7,
    today: date | None = None,
    min_new_week: int = 5,
    running_minutes: int = 180,
    now: float | None = None,
) -> HealthReport:
    today = today or datetime.now(UTC).date()
    now = time.time() if now is None else now
    by_day = bronze_sources_by_day(bronze)
    expected: set[str] = set().union(*by_day.values()) if by_day else set()
    results: list[DayHealth] = []
    for offset in range(days - 1, -1, -1):
        d = today - timedelta(days=offset)
        ds = d.isoformat()
        log = logs / f"crawl-{ds}.log"
        if not log.is_file():
            results.append(DayHealth(ds, PENDING if d == today else MISSED))
            continue
        status, sources = parse_log(log.read_text(encoding="utf-8", errors="replace"))
        if status is None:
            fresh = d == today and (now - log.stat().st_mtime) < running_minutes * 60
            state = RUNNING if fresh else INCOMPLETE
        else:
            state = OK if status == 0 else FAILED
        day = DayHealth(ds, state, status, sources)
        if state == OK:
            day.bronze_missing = sorted(expected - by_day.get(ds, set()))
        results.append(day)
    new_total = sum(d.new_total for d in results)
    warnings = []
    # Judge volume only over a full week; a shorter window is not evidence.
    if days >= 7 and new_total < min_new_week:
        warnings.append(
            f"only {new_total} new listings in the last 7 days (threshold {min_new_week}); "
            "the sites may have changed or the crawl is blocked"
        )
    return HealthReport(results, new_total, min_new_week, warnings)
