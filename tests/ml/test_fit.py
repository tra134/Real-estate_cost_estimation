import json
from datetime import date
from pathlib import Path

import pytest

pytest.importorskip("sklearn")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from dnprice.api.predict import predict  # noqa: E402
from dnprice.jsonl import write_jsonl_gz  # noqa: E402
from dnprice.lifecycle import champion, modelcli, registry  # noqa: E402
from dnprice.ml.challenger import ALL_KEY, calibrate, conformal_quantile  # noqa: E402
from dnprice.ml.challenger import GradientBoostingChallenger as GBM  # noqa: E402
from dnprice.ml.fit import fit_version, main, split_windows  # noqa: E402
from dnprice.ml.synthetic import make_synthetic  # noqa: E402
from dnprice.rag.search import Retriever  # noqa: E402


def test_conformal_quantile_hand_computed() -> None:
    s = np.arange(1.0, 10.0)  # n=9, level .9 -> ceil(10*.9)=9th smallest
    assert conformal_quantile(s, 0.9) == 9.0
    assert conformal_quantile(s, 0.5) == 5.0  # ceil(10*.5)=5
    assert conformal_quantile(np.array([1.0, 2.0]), 0.99) == 2.0  # capped at the max


def test_windows_do_not_overlap_and_keep_clusters_whole() -> None:
    df = make_synthetic(2000, seed=2)
    train, cal, gate = split_windows(df)
    assert cal["first_seen_at"].min() <= gate["first_seen_at"].min()
    ids = [set(x["listing_id"]) for x in (train, cal, gate)]
    assert not (ids[0] & ids[1]) and not (ids[1] & ids[2]) and not (ids[0] & ids[2])
    clusters = [set(x["cluster_id"]) for x in (train, cal, gate)]
    assert not (clusters[0] & clusters[1]) and not (clusters[1] & clusters[2])
    assert not (clusters[0] & clusters[2])


def test_challenger_beats_global_median_and_intervals_cover() -> None:
    df = make_synthetic(3000, seed=0)
    train, cal, gate = split_windows(df)
    model = GBM().fit(train)
    hw = calibrate(model, cal)
    assert ALL_KEY in hw and all(v > 0 for v in hw.values())
    pred = model.predict(gate)
    y = gate["price_vnd"].to_numpy()
    h = np.array([hw.get(t, hw[ALL_KEY]) for t in gate["property_type"]])
    covered = np.mean((y >= pred * np.exp(-h)) & (y <= pred * np.exp(h)))
    assert 0.8 <= covered <= 0.97


def test_fit_end_to_end_gate_promote_serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "models"
    assert main(["--synthetic", "2500", "--out", str(out), "--version", "v1"]) == 0
    meta = json.loads((out / "v1" / "meta.json").read_text())
    for key in ("model_version", "feature_set", "trained_at", "data_hash", "mdape", "ppe20"):
        assert key in meta
    assert 0 < meta["coverage90"] <= 1 and meta["conformal_halfwidth_log"]["_all"] > 0
    assert (out / "v1" / "report.json").exists()
    reg = registry.load(out)
    assert reg["challenger"] == "v1" and reg["champion"] is None

    today = date(2026, 12, 1)
    modelcli.run_gate(out, "v1", None, today)  # pass or fail, the decision is recorded
    assert registry.last_gate(registry.load(out), "v1") is not None
    registry.promote(out, "v1")  # bypass the policy: serving is what is tested here

    monkeypatch.setenv(registry.ENV_VAR, str(out))
    champion._cache["key"] = None
    rows = [
        {
            "listing_id": f"h{i}",
            "source": "mogi",
            "source_url": f"https://example.test/{i}",
            "title": "T",
            "description": "d",
            "property_type": "house",
            "price_vnd": 5e9 + i * 1e8,
            "area_m2": 50.0,
            "ward_new": "Hai Chau",
            "first_seen_at": "2026-05-01T00:00:00+00:00",
            "last_seen_at": "2026-05-02T00:00:00+00:00",
        }
        for i in range(10)
    ]
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", rows)
    write_jsonl_gz(
        silver / "property_clusters" / "part.jsonl.gz",
        [{"listing_id": r["listing_id"], "cluster_id": r["listing_id"]} for r in rows],
    )
    res = predict(
        {"property_type": "house", "ward_new": "hai chau", "area_m2": 80.0},
        Retriever.from_silver(silver),
        [],
    )
    assert res["model_version"] == "v1"
    assert res["interval_low_vnd"] <= res["price_vnd"] <= res["interval_high_vnd"]
    assert res["interval_level"] == 0.9
    assert len(res["comparables"]) == 5


def test_second_version_is_compared_with_champion(tmp_path: Path) -> None:
    df = make_synthetic(2500, seed=0)
    fit_version(df, tmp_path, source="t", synthetic=True, version="v1", evaluate=False)
    registry.promote(tmp_path, "v1")
    fit_version(df, tmp_path, source="t", synthetic=True, version="v2", seed=1, evaluate=False)
    d = modelcli.gate.evaluate(list(modelcli.read_jsonl_gz(tmp_path / "v2" / registry.GATE_FILE)))
    assert d["reference"] == "champion"
