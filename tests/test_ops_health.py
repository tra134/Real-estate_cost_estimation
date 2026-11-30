import os
import time
from datetime import date
from pathlib import Path

from dnprice.cli import main
from dnprice.ops.health import (
    FAILED,
    INCOMPLETE,
    MISSED,
    OK,
    PENDING,
    RUNNING,
    check_health,
    parse_log,
)

START = "== 2026-11-26T21:04:30+07:00 daily run ds=2026-11-26\n"
COUNTS = (
    "mogi: pages=10 discovered=150 new=1 fetched=150 changed=0 failed=0 dead=0\n"
    "muaban: pages=10 discovered=200 new=12 fetched=200 changed=130 failed=0 dead=0\n"
)


def _log(logs: Path, ds: str, body: str) -> Path:
    logs.mkdir(parents=True, exist_ok=True)
    p = logs / f"crawl-{ds}.log"
    p.write_text(body)
    return p


def _bronze(root: Path, ds: str, sources: tuple[str, ...] = ("mogi", "muaban")) -> None:
    for s in sources:
        d = root / f"source={s}" / f"dt={ds}"
        d.mkdir(parents=True)
        (d / "1.json.gz").write_bytes(b"x")


def _full(ds: str, status: int = 0) -> str:
    return f"== t daily run ds={ds}\n{COUNTS}== t done status={status}\n"


def test_parse_log_counts_and_status():
    status, sources = parse_log(_full("2026-11-27"))
    assert status == 0
    assert sources["mogi"].new == 1 and sources["muaban"].fetched == 200


def test_parse_log_ignores_silver_lines():
    _, sources = parse_log("  mogi: published records=150 parsed=150\n")
    assert sources == {}


def test_states_for_every_kind_of_day(tmp_path):
    logs, bronze = tmp_path / "logs", tmp_path / "bronze"
    _log(logs, "2026-11-24", _full("2026-11-24"))
    _bronze(bronze, "2026-11-24")
    _log(logs, "2026-11-25", _full("2026-11-25", status=1))
    _log(logs, "2026-11-26", START)  # the real incomplete case: only the start line
    # 2026-11-27 has no log at all
    _log(logs, "2026-11-28", _full("2026-11-28"))
    _bronze(bronze, "2026-11-28")
    rep = check_health(logs, bronze, days=5, today=date(2026, 11, 28))
    states = {d.ds: d.state for d in rep.days}
    assert states == {
        "2026-11-24": OK,
        "2026-11-25": FAILED,
        "2026-11-26": INCOMPLETE,
        "2026-11-27": MISSED,
        "2026-11-28": OK,
    }
    assert rep.exit_code == 0  # latest day is fine even though earlier days were not
    assert "INCOMPLETE" in rep.format()


def test_incomplete_latest_day_exits_nonzero(tmp_path):
    logs, bronze = tmp_path / "logs", tmp_path / "bronze"
    _log(logs, "2026-11-26", START)
    rep = check_health(logs, bronze, days=3, today=date(2026, 11, 27))
    # today has no log yet: pending, so the latest expected day is the 26th
    assert rep.days[-1].state == PENDING
    assert rep.latest is not None and rep.latest.ds == "2026-11-26"
    assert rep.exit_code == 1
    assert "PROBLEM: latest day 2026-11-26 is incomplete" in rep.format()


def test_fresh_unfinished_log_today_is_running(tmp_path):
    logs = tmp_path / "logs"
    p = _log(logs, "2026-11-27", START)
    now = time.time()
    os.utime(p, (now, now))
    rep = check_health(logs, tmp_path / "bronze", days=1, today=date(2026, 11, 27), now=now)
    assert rep.days[0].state == RUNNING and rep.exit_code == 0
    old = check_health(
        logs, tmp_path / "bronze", days=1, today=date(2026, 11, 27), now=now + 4 * 3600
    )
    assert old.days[0].state == INCOMPLETE and old.exit_code == 1


def test_ok_log_but_missing_bronze_for_a_source_is_a_problem(tmp_path):
    logs, bronze = tmp_path / "logs", tmp_path / "bronze"
    _bronze(bronze, "2026-11-24")
    _log(logs, "2026-11-25", _full("2026-11-25"))
    _bronze(bronze, "2026-11-25", sources=("mogi",))  # muaban Bronze absent that day
    rep = check_health(logs, bronze, days=1, today=date(2026, 11, 25))
    assert rep.days[0].bronze_missing == ["muaban"]
    assert rep.exit_code == 1


def test_low_new_listings_warns_but_does_not_fail(tmp_path):
    logs, bronze = tmp_path / "logs", tmp_path / "bronze"
    quiet = "mogi: pages=10 discovered=150 new=0 fetched=150 changed=0 failed=0 dead=0\n"
    for n in range(20, 27):
        _log(logs, f"2026-11-{n}", f"== t daily run\n{quiet}== t done status=0\n")
    rep = check_health(logs, bronze, days=7, today=date(2026, 11, 26), min_new_week=5)
    assert rep.new_last_7 == 0
    assert any("only 0 new" in w for w in rep.warnings)
    assert rep.exit_code == 0
    ok = check_health(logs, bronze, days=7, today=date(2026, 11, 26), min_new_week=0)
    assert ok.warnings == []


def test_cli_prints_report(tmp_path, capsys):
    args = ["crawl-health", "--days", "1", "--logs", str(tmp_path), "--bronze", str(tmp_path)]
    # one day, no log: it is "today", so still pending and not a failure
    assert main(args) == 0
    assert "new listings, last 7 days" in capsys.readouterr().out
