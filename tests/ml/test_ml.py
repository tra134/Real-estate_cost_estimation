import json
from pathlib import Path

import pytest

pytest.importorskip("sklearn")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from dnprice.ml import metrics  # noqa: E402
from dnprice.ml.baselines import GlobalMedianBaseline, RidgeHedonic  # noqa: E402
from dnprice.ml.schema import SchemaError, validate_frame  # noqa: E402
from dnprice.ml.splits import InsufficientHistoryError, grouped_kfold, walk_forward  # noqa: E402
from dnprice.ml.synthetic import make_synthetic  # noqa: E402
from dnprice.ml.train import main  # noqa: E402


def test_metrics_hand_computed() -> None:
    y = [100.0, 200.0, 400.0, 1000.0]
    p = [110.0, 160.0, 400.0, 1500.0]  # errors: 10%, 20%, 0%, 50%
    assert metrics.mdape(y, p) == pytest.approx(0.15)
    assert metrics.ppe10(y, p) == pytest.approx(0.5)  # 10% and 0% count
    assert metrics.ppe20(y, p) == pytest.approx(0.75)
    assert metrics.mae(y, p) == pytest.approx((10 + 40 + 0 + 500) / 4)
    assert metrics.r2([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == pytest.approx(1.0)
    assert metrics.r2([1.0, 2.0, 3.0], [2.0, 2.0, 2.0]) == pytest.approx(0.0)


def test_metrics_reject_bad_shapes() -> None:
    with pytest.raises(ValueError):
        metrics.mdape([1.0, 2.0], [1.0])


def test_synthetic_is_deterministic_and_valid() -> None:
    a = make_synthetic(500, seed=3)
    b = make_synthetic(500, seed=3)
    pd.testing.assert_frame_equal(a, b)
    assert not a.equals(make_synthetic(500, seed=4))
    validate_frame(a)
    assert a["cluster_id"].nunique() < len(a)  # some reposts


def test_validate_frame_errors() -> None:
    df = make_synthetic(50)
    with pytest.raises(SchemaError, match="missing columns"):
        validate_frame(df.drop(columns=["ward_new"]))
    bad = df.copy()
    bad.loc[0, "price_vnd"] = -1
    with pytest.raises(SchemaError, match="price_vnd"):
        validate_frame(bad)


def test_walk_forward_never_leaks() -> None:
    df = make_synthetic(3000, seed=1)
    t = df["first_seen_at"].dt.normalize()
    folds = walk_forward(df, n_folds=4, test_days=14, embargo_days=7)
    assert len(folds) == 4
    for f in folds:
        train, test = df.iloc[f.train], df.iloc[f.test]
        gap = test["first_seen_at"].min().normalize() - train["first_seen_at"].max().normalize()
        assert gap >= pd.Timedelta(days=7)
        assert set(train["cluster_id"]).isdisjoint(test["cluster_id"])
    assert t.max() >= t.min()


def test_walk_forward_short_history_raises() -> None:
    df = make_synthetic(300, seed=1)
    df = df[df["first_seen_at"] < df["first_seen_at"].min() + pd.Timedelta(days=10)]
    with pytest.raises(InsufficientHistoryError):
        walk_forward(df.reset_index(drop=True))


def test_grouped_kfold_keeps_clusters_whole() -> None:
    df = make_synthetic(800, seed=2)
    folds = grouped_kfold(df, n_folds=4, seed=0)
    covered = np.concatenate([f.test for f in folds])
    assert sorted(covered) == list(range(len(df)))
    for f in folds:
        assert set(df.iloc[f.train]["cluster_id"]).isdisjoint(df.iloc[f.test]["cluster_id"])


def test_ridge_beats_trivial_baseline() -> None:
    df = make_synthetic(3000, seed=0)
    folds = grouped_kfold(df, n_folds=4)
    f = folds[0]
    train, test = df.iloc[f.train], df.iloc[f.test]
    trivial = metrics.mdape(test["price_vnd"], GlobalMedianBaseline().fit(train).predict(test))
    ridge = metrics.mdape(test["price_vnd"], RidgeHedonic().fit(train).predict(test))
    assert ridge < trivial


def test_main_writes_report(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main(["--synthetic", "2000", "--out", str(out)]) == 0
    report = json.loads((out / "report.json").read_text())
    assert report["synthetic"] is True
    assert report["split"] in {"walk_forward", "grouped_kfold"}
    assert set(report["models"]) == {
        "global_median",
        "ward_type_median",
        "ridge_hedonic",
        "gbm_l1",
    }
    assert (out / "ridge_hedonic.joblib").exists()


def test_train_columns_match_schema() -> None:
    from dnprice.gold.export import TRAIN_COLUMNS
    from dnprice.ml.schema import COLUMNS

    assert list(TRAIN_COLUMNS) == list(COLUMNS)


def _write_jsonl(df: pd.DataFrame, path: Path) -> None:
    from dnprice.jsonl import write_jsonl_gz

    rows = df.assign(first_seen_at=df["first_seen_at"].dt.strftime("%Y-%m-%dT%H:%M:%S+00:00"))
    write_jsonl_gz(path, rows.astype(object).where(rows.notna(), None).to_dict("records"))


def test_load_frame_jsonl_matches_source(tmp_path: Path) -> None:
    from dnprice.ml.train import load_frame

    df = make_synthetic(300, seed=5)
    path = tmp_path / "train.jsonl.gz"
    _write_jsonl(df, path)
    got = load_frame(path)
    validate_frame(got)
    assert len(got) == len(df)
    assert pd.api.types.is_datetime64_any_dtype(got["first_seen_at"])
    assert got["price_vnd"].dtype == float


def test_main_tiny_single_day_jsonl(tmp_path: Path) -> None:
    df = make_synthetic(60, seed=6)
    df["first_seen_at"] = pd.Timestamp("2026-05-01 03:00")
    df["cluster_id"] = df["listing_id"]
    df.loc[:5, "bedrooms"] = np.nan
    path = tmp_path / "t.jsonl.gz"
    _write_jsonl(df, path)
    out = tmp_path / "out"
    assert main(["--data", str(path), "--out", str(out)]) == 0
    report = json.loads((out / "report.json").read_text())
    assert report["provisional"] is True and report["split"] == "grouped_kfold"
