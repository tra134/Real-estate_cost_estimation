"""`dn gate`, `dn promote`, `dn rollback`, `dn models`: the manual side of the model loop.

Standard library only. The policy lives here, the bookkeeping in `registry`, the statistics in
`gate`. Plain-language walkthrough: docs/model-loop.md.
"""

import argparse
import statistics
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz
from dnprice.lifecycle import gate, registry
from dnprice.lifecycle.score import DEFAULT_SCORES
from dnprice.lifecycle.served import served_predictions

SHADOW_DAYS = 7
MANUAL_PROMOTIONS = 3  # the first promotions need --approve


def add_parsers(commands: Any) -> None:
    models_help = "models directory (default: $DNPRICE_MODELS_DIR or data/models)"
    g = commands.add_parser("gate", help="run the promotion gate on a challenger")
    g.add_argument("--challenger", required=True, metavar="VERSION")
    g.add_argument("--predictions", type=Path, help="gate predictions (default: from the version)")
    g.add_argument("--models", type=Path, default=None, help=models_help)
    g.add_argument(
        "--silver", type=Path, default=Path("data/silver"), help="Silver for beats_served"
    )
    p = commands.add_parser("promote", help="make a gated model the champion")
    p.add_argument("version")
    p.add_argument("--approve", action="store_true", help="owner sign-off (needed for the first 3)")
    p.add_argument("--skip-shadow", action="store_true", help="ignore the 7-day shadow period")
    p.add_argument("--scores", type=Path, default=DEFAULT_SCORES)
    p.add_argument("--models", type=Path, default=None, help=models_help)
    r = commands.add_parser("rollback", help="move the champion back to the model it replaced")
    r.add_argument("--models", type=Path, default=None, help=models_help)
    m = commands.add_parser("models", help="list model versions and which is champion")
    m.add_argument("--models", type=Path, default=None, help=models_help)


def run(args: argparse.Namespace) -> int:
    root = registry.models_dir(args.models)
    today = datetime.now(UTC).date()
    try:
        if args.command == "gate":
            return run_gate(root, args.challenger, args.predictions, today, args.silver)
        if args.command == "promote":
            return run_promote(
                root, args.version, args.approve, args.skip_shadow, args.scores, today
            )
        if args.command == "rollback":
            return run_rollback(root)
        return run_models(root)
    except (registry.RegistryError, ValueError, OSError) as exc:
        print(f"error: {exc}")
        return 1


def run_gate(
    root: Path,
    version: str,
    predictions: Path | None,
    today: date,
    silver: Path | None = None,
) -> int:
    registry.read_meta(root, version)
    path = predictions or root / version / registry.GATE_FILE
    if not path.exists():
        raise registry.RegistryError(f"no gate predictions at {path}")
    rows = list(read_jsonl_gz(path))
    served = None
    if silver is not None and not any(r.get("champion_pred") is not None for r in rows):
        served = served_predictions(rows, silver)
    decision = gate.evaluate(rows, served=served)
    registry.record_gate(root, version, decision, today.isoformat())
    print(gate.format_decision(version, decision))
    if decision["passed"]:
        print(f"shadow stage started {today} ({SHADOW_DAYS} days); then `dn promote {version}`")
        return 0
    return 1


def live_shadow_check(scores: Path, version: str, since: date) -> tuple[bool, str]:
    """Compare live MdAPE of the shadowing challenger and the champion since `since`.

    `dn score` writes `challenger_pred_price_vnd` + `challenger_version` while a challenger
    shadows, next to the served (champion or comparables) price `served_pred_price_vnd`; rows
    from before that carry only the baseline `pred_price_vnd`, used as the fallback. Without
    shadow rows the check reports "no live data" and passes with a warning; it only blocks
    when the data exists and the challenger loses.
    """
    champ: list[float] = []
    chall: list[float] = []
    for part in sorted(scores.glob("dt=*/part.jsonl.gz")):
        if date.fromisoformat(part.parent.name.removeprefix("dt=")) < since:
            continue
        for r in read_jsonl_gz(part):
            if r.get("is_backlog") or r.get("challenger_pred_price_vnd") is None:
                continue
            if r.get("challenger_version", version) != version:
                continue
            ask = float(r["ask_price_vnd"])
            served = r.get("served_pred_price_vnd", r["pred_price_vnd"])
            champ.append(abs(float(served) - ask) / ask)
            chall.append(abs(float(r["challenger_pred_price_vnd"]) - ask) / ask)
    if not champ:
        return True, "no live shadow scores found (warning: live check skipped)"
    a, b = statistics.median(champ), statistics.median(chall)
    return b <= a, f"live MdAPE challenger {b:.4f} vs champion {a:.4f} on {len(champ)} rows"


def run_promote(
    root: Path, version: str, approve: bool, skip_shadow: bool, scores: Path, today: date
) -> int:
    registry.read_meta(root, version)
    reg = registry.load(root)
    gate_rec = registry.last_gate(reg, version)
    if gate_rec is None or not gate_rec["passed"]:
        print(f"refused: {version} has not passed the gate (run `dn gate --challenger {version}`)")
        return 1
    note: dict[str, Any] = {"approved": approve}
    if not skip_shadow:
        shadow = reg["shadow"]
        if not shadow or shadow["version"] != version:
            print(f"refused: {version} is not in the shadow stage (rerun `dn gate`)")
            return 1
        started = date.fromisoformat(shadow["started"])
        if (today - started).days < SHADOW_DAYS:
            print(f"refused: shadow started {started}, needs {SHADOW_DAYS} days (--skip-shadow)")
            return 1
        ok, detail = live_shadow_check(scores, version, started)
        note["shadow_check"] = detail
        print(f"shadow check: {detail}")
        if not ok:
            print("refused: the challenger loses to the champion on live data")
            return 1
    else:
        note["shadow_check"] = "skipped"
    done = len(registry.promotions(reg))
    if done < MANUAL_PROMOTIONS and not approve:
        print(
            f"refused: promotion {done + 1} of the first {MANUAL_PROMOTIONS} needs the owner's "
            f"sign-off; rerun with --approve"
        )
        return 1
    note["gate_evidence"] = gate_rec["evidence"]
    registry.promote(root, version, note)
    print(f"champion is now {version} (previous: {reg['champion']})")
    return 0


def run_rollback(root: Path) -> int:
    reg = registry.rollback(root)
    print(f"champion is now {reg['champion']}")
    return 0


def run_models(root: Path) -> int:
    reg = registry.load(root)
    print(f"champion: {reg['champion']}  challenger: {reg['challenger']}")
    shadow = reg["shadow"]
    if shadow:
        print(f"shadow: {shadow['version']} since {shadow['started']}")
    rows = registry.list_versions(root)
    if not rows:
        print(f"no model versions under {root}")
        return 0
    for r in rows:
        mdape = f"{r['mdape']:.4f}" if r["mdape"] is not None else "-"
        cov = f"{r['coverage90']:.3f}" if r["coverage90"] is not None else "-"
        print(f"{r['version']:34s} {r['role']:18s} MdAPE {mdape}  cov90 {cov}  {r['trained_at']}")
    return 0
