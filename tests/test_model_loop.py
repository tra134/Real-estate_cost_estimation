import json
import random
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from dnprice.cli import main
from dnprice.jsonl import write_jsonl_gz
from dnprice.lifecycle import champion, gate, modelcli, registry


def _rows(
    n: int = 200, gain: float = 0.3, seed: int = 1, with_champion: bool = True, half: float = 0.25
) -> list[dict[str, Any]]:
    """Gate rows: the reference is off by ~20%, the challenger by ~20% * (1 - gain)."""
    rng = random.Random(seed)
    out = []
    for i in range(n):
        y = 1e9 * (1 + rng.random())
        ref = y * (1 + rng.gauss(0, 0.2))
        new = y * (1 + rng.gauss(0, 0.2 * (1 - gain)))
        out.append(
            {
                "listing_id": f"l{i}",
                "property_type": "house" if i % 2 else "land",
                "y_true": y,
                "challenger_pred": new,
                "low": new * (1 - half),
                "high": new * (1 + half),
                "champion_pred": ref if with_champion else None,
                "baseline_pred": ref,
            }
        )
    return out


def _make_version(root: Path, version: str, rows: list[dict[str, Any]] | None = None) -> None:
    (root / version).mkdir(parents=True)
    meta = {"model_version": version, "trained_at": f"2026-12-0{len(version)}", "mdape": 0.1}
    (root / version / registry.META_FILE).write_text(json.dumps(meta))
    write_jsonl_gz(root / version / registry.GATE_FILE, rows if rows is not None else _rows())


def test_gate_passes_clear_improvement() -> None:
    d = gate.evaluate(_rows())
    assert d["passed"], d["checks"]
    assert d["reference"] == "champion"
    assert d["evidence"]["bootstrap_ci_95"][0] > 0


def test_gate_fails_when_no_better() -> None:
    d = gate.evaluate(_rows(gain=0.0))
    assert not d["passed"]
    names = {c["name"] for c in d["checks"] if not c["passed"]}
    assert "mdape_improvement" in names or "bootstrap_ci" in names


def test_gate_coverage_guardrail() -> None:
    d = gate.evaluate(_rows(half=0.01))
    failed = {c["name"] for c in d["checks"] if not c["passed"]}
    assert failed == {"coverage"}


def test_gate_slice_guardrail() -> None:
    rows = _rows(n=400, gain=0.5)
    for r in rows:  # make the challenger bad on one type only
        if r["property_type"] == "land":
            r["challenger_pred"] = r["y_true"] * 1.6
            r["low"], r["high"] = r["challenger_pred"] * 0.6, r["challenger_pred"] * 1.6
    d = gate.evaluate(rows)
    assert "slice_guardrail" in {c["name"] for c in d["checks"] if not c["passed"]}


def test_gate_uses_baseline_without_champion() -> None:
    d = gate.evaluate(_rows(with_champion=False))
    assert d["reference"] == "baseline"


def test_gate_rejects_empty() -> None:
    with pytest.raises(ValueError):
        gate.evaluate([])


def test_registry_promote_and_rollback(tmp_path: Path) -> None:
    for v in ("v1", "v2", "v3"):
        _make_version(tmp_path, v)
    assert registry.load(tmp_path)["champion"] is None
    registry.register_challenger(tmp_path, "v1")
    registry.promote(tmp_path, "v1")
    registry.promote(tmp_path, "v2")
    registry.promote(tmp_path, "v3")
    assert registry.load(tmp_path)["champion"] == "v3"
    assert registry.rollback(tmp_path)["champion"] == "v2"
    assert registry.rollback(tmp_path)["champion"] == "v1"
    assert registry.rollback(tmp_path)["champion"] is None
    with pytest.raises(registry.RegistryError):
        registry.rollback(tmp_path)
    with pytest.raises(registry.RegistryError):
        registry.promote(tmp_path, "nope")


def test_promote_requires_gate_shadow_and_approval(tmp_path: Path, capsys: Any) -> None:
    _make_version(tmp_path, "v1")
    day0, day8 = date(2026, 12, 1), date(2026, 12, 9)
    scores = tmp_path / "scores"

    assert modelcli.run_promote(tmp_path, "v1", True, True, scores, day8) == 1  # not gated
    assert modelcli.run_gate(tmp_path, "v1", None, day0) == 0
    assert modelcli.run_promote(tmp_path, "v1", True, False, scores, date(2026, 12, 3)) == 1
    assert "needs 7 days" in capsys.readouterr().out
    assert modelcli.run_promote(tmp_path, "v1", False, False, scores, day8) == 1
    assert "--approve" in capsys.readouterr().out
    assert registry.load(tmp_path)["champion"] is None
    assert modelcli.run_promote(tmp_path, "v1", True, False, scores, day8) == 0
    reg = registry.load(tmp_path)
    assert reg["champion"] == "v1" and reg["shadow"] is None
    actions = [r["action"] for r in reg["history"]]
    assert actions == ["gate", "promote"]
    assert reg["history"][0]["evidence"]["reference_mdape"] > 0


def test_fourth_promotion_needs_no_approval(tmp_path: Path) -> None:
    today = date(2026, 12, 1)
    for i in range(4):
        v = f"v{i}"
        _make_version(tmp_path, v)
        assert modelcli.run_gate(tmp_path, v, None, today) == 0
        ok = modelcli.run_promote(tmp_path, v, i < 3, True, tmp_path, today)
        assert ok == 0, i
    assert registry.load(tmp_path)["champion"] == "v3"


def test_failed_gate_blocks_promotion(tmp_path: Path) -> None:
    _make_version(tmp_path, "v1", _rows(gain=0.0))
    assert modelcli.run_gate(tmp_path, "v1", None, date(2026, 12, 1)) == 1
    assert modelcli.run_promote(tmp_path, "v1", True, True, tmp_path, date(2026, 12, 1)) == 1
    assert registry.load(tmp_path)["shadow"] is None


def test_live_shadow_check(tmp_path: Path) -> None:
    assert modelcli.live_shadow_check(tmp_path, "v1", date(2026, 12, 1))[0]  # no data: pass
    rows = [
        {
            "is_backlog": False,
            "ask_price_vnd": 100.0,
            "pred_price_vnd": 120.0,
            "challenger_pred_price_vnd": 140.0,
        }
    ]
    write_jsonl_gz(tmp_path / "dt=2026-12-02" / "part.jsonl.gz", rows)
    ok, detail = modelcli.live_shadow_check(tmp_path, "v1", date(2026, 12, 1))
    assert not ok and "live MdAPE" in detail
    # the served price (as `dn score` writes it) is the champion side when present
    rows[0].update(served_pred_price_vnd=105.0, challenger_version="v1")
    write_jsonl_gz(tmp_path / "dt=2026-12-02" / "part.jsonl.gz", rows)
    rows[0]["challenger_pred_price_vnd"] = 102.0
    write_jsonl_gz(tmp_path / "dt=2026-12-02" / "part.jsonl.gz", rows)
    assert modelcli.live_shadow_check(tmp_path, "v1", date(2026, 12, 1))[0]
    assert modelcli.live_shadow_check(tmp_path, "other", date(2026, 12, 1))[0]  # other version


def test_cli_commands(tmp_path: Path, capsys: Any) -> None:
    _make_version(tmp_path, "v1")
    m = ["--models", str(tmp_path)]
    assert main(["gate", "--challenger", "v1", *m]) == 0
    assert main(["models", *m]) == 0
    assert "v1" in capsys.readouterr().out
    assert main(["promote", "v1", "--skip-shadow", *m]) == 1  # first promotions need --approve
    assert main(["promote", "v1", "--skip-shadow", "--approve", *m]) == 0
    assert main(["rollback", *m]) == 0
    assert registry.load(tmp_path)["champion"] is None
    assert main(["rollback", *m]) == 1
    assert main(["gate", "--challenger", "missing", *m]) == 1


def test_models_dir_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry.ENV_VAR, str(tmp_path))
    assert registry.models_dir() == tmp_path


def test_load_champion_none_without_registry_or_model_file(tmp_path: Path) -> None:
    assert champion.load_champion(tmp_path) is None
    _make_version(tmp_path, "v1")  # meta only, no model.joblib
    registry.promote(tmp_path, "v1")
    assert champion.load_champion(tmp_path) is None


def _served_fixture(
    n: int = 40, challenger_err: float = 0.05
) -> tuple[list[Any], list[dict[str, Any]]]:
    """Silver docs (one day of 60 older houses, then n later ones) and matching gate rows."""
    from dnprice.rag.store import ListingDoc

    def doc(lid: str, area: float, day: str) -> ListingDoc:
        return ListingDoc(
            listing_id=lid, title=lid, ward="Hải Châu", street=None, property_type="house",
            price_vnd=area * 1e8, area_m2=area, price_per_m2_vnd=1e8, bedrooms=None,
            floors=None, road_width_m=None, legal_status=None, source_urls=(),
            first_seen_at=f"{day}T00:00:00+00:00", description_excerpt="", search_text=lid,
        )  # fmt: skip

    old = [doc(f"o{i}", 50.0 + i, "2026-11-01") for i in range(60)]
    new = [doc(f"n{i}", 60.0 + i, "2026-12-01") for i in range(n)]
    rows = []
    for d in new:
        y = d.price_vnd * 1.3  # the ask is 30% above what comparables say
        p = y * (1 + challenger_err)
        rows.append(
            {
                "listing_id": d.listing_id, "property_type": "house", "y_true": y,
                "challenger_pred": p, "low": p * 0.7, "high": p * 1.3,
                "champion_pred": None, "baseline_pred": y * 1.5,
            }
        )  # fmt: skip
    return old + new, rows


def test_served_comparables_predictions_are_out_of_time() -> None:
    from dnprice.lifecycle.served import comparables_predictions

    docs, rows = _served_fixture()
    preds = comparables_predictions(rows, docs)
    assert set(preds) == {r["listing_id"] for r in rows}  # all priced from the older pool


def test_gate_beats_served_pass_fail_and_skip() -> None:
    docs, rows = _served_fixture()
    from dnprice.lifecycle.served import comparables_predictions

    served = comparables_predictions(rows, docs)
    d = gate.evaluate(rows, served=served)
    check = next(c for c in d["checks"] if c["name"] == "beats_served")
    assert check["passed"] and d["evidence"]["served"]["n_matched"] == 40
    worse = [{**r, "challenger_pred": r["y_true"] * 3} for r in rows]
    d = gate.evaluate(worse, served=served)
    assert not next(c for c in d["checks"] if c["name"] == "beats_served")["passed"]
    assert not d["passed"]
    d = gate.evaluate(rows, served=None)  # no Silver: skipped, not failed
    assert all(c["name"] != "beats_served" for c in d["checks"])
    assert "skipped" in gate.format_decision("v1", d)
    few = {k: served[k] for k in list(served)[:5]}
    assert "only 5 rows" in gate.evaluate(rows, served=few)["evidence"]["served"]["warning"]
    champ = [{**r, "champion_pred": r["baseline_pred"]} for r in rows]
    assert gate.evaluate(champ, served=served)["evidence"]["served"] is None


def test_run_gate_reads_silver(tmp_path: Path, capsys: Any) -> None:
    docs, rows = _served_fixture()
    _make_version(tmp_path, "v1", rows)
    silver = tmp_path / "silver"
    silver.mkdir()
    import dnprice.lifecycle.served as served_mod

    served_mod.build_documents = lambda _p: docs  # type: ignore[assignment]
    try:
        modelcli.run_gate(tmp_path, "v1", None, date(2026, 12, 14), silver)
    finally:
        from dnprice.rag.store import build_documents

        served_mod.build_documents = build_documents  # type: ignore[assignment]
    assert "beats_served" in capsys.readouterr().out
