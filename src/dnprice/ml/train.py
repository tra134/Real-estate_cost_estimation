"""Evaluate the baselines on walk-forward (or provisional grouped) folds and write a report.

Usage: python -m dnprice.ml.train (--data train.jsonl.gz|gold.parquet | --synthetic N) --out DIR
Runs on a CPU in seconds, so it works in free Colab and in CI.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import joblib
import numpy as np
import pandas as pd

from dnprice.ml.baselines import GlobalMedianBaseline, RidgeHedonic, WardTypeMedianBaseline
from dnprice.ml.challenger import GradientBoostingChallenger
from dnprice.ml.metrics import all_metrics
from dnprice.ml.schema import validate_frame
from dnprice.ml.splits import Fold, InsufficientHistoryError, grouped_kfold, walk_forward
from dnprice.ml.synthetic import make_synthetic


class Model(Protocol):
    def fit(self, df: pd.DataFrame) -> Any: ...
    def predict(self, df: pd.DataFrame) -> np.ndarray: ...


MODELS: dict[str, Callable[[], Model]] = {
    "global_median": GlobalMedianBaseline,
    "ward_type_median": WardTypeMedianBaseline,
    "ridge_hedonic": RidgeHedonic,
    "gbm_l1": GradientBoostingChallenger,
}


@dataclass(frozen=True)
class TrainConfig:
    split: str = "auto"  # auto | walk_forward | grouped_kfold
    n_folds: int = 4
    test_days: int = 14
    embargo_days: int = 7
    seed: int = 0


def data_hash(df: pd.DataFrame) -> str:
    """sha256 of the content, independent of row order and column order."""
    d = df.sort_values("listing_id").reset_index(drop=True)
    d = d[sorted(d.columns)]
    h = pd.util.hash_pandas_object(d, index=False).to_numpy()
    return hashlib.sha256(h.tobytes()).hexdigest()


def load_frame(path: Path) -> pd.DataFrame:
    """Read a Gold file: parquet, or the laptop's gzip JSON Lines (`.jsonl`, `.jsonl.gz`)."""
    if path.suffix == ".parquet":
        return pd.read_parquet(path)
    # dtype=False: keep ids as text and leave dates alone, so conversion is explicit below
    df = pd.read_json(path, lines=True, dtype=False)
    df["first_seen_at"] = pd.to_datetime(df["first_seen_at"], utc=True).dt.tz_localize(None)
    for col in ("area_m2", "price_vnd", "bedrooms", "floors", "frontage_m", "road_width_m"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    return df


def git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _folds(df: pd.DataFrame, cfg: TrainConfig) -> tuple[list[Fold], str, bool]:
    if cfg.split in ("auto", "walk_forward"):
        try:
            folds = walk_forward(df, cfg.n_folds, cfg.test_days, cfg.embargo_days)
            return folds, "walk_forward", False
        except InsufficientHistoryError:
            if cfg.split == "walk_forward":
                raise
    return grouped_kfold(df, cfg.n_folds, cfg.seed), "grouped_kfold", True


def run(df: pd.DataFrame, config: TrainConfig | None = None) -> dict[str, Any]:
    """Return the report dict. ``provisional`` is true when grouped K-fold was used."""
    cfg = config or TrainConfig()
    validate_frame(df)
    df = df.sort_values(["first_seen_at", "listing_id"]).reset_index(drop=True)
    folds, split_name, provisional = _folds(df, cfg)

    models: dict[str, Any] = {}
    for name, make in MODELS.items():
        per_fold: list[dict[str, float]] = []
        preds: list[np.ndarray] = []
        for fold in folds:
            test = df.iloc[fold.test]
            pred = make().fit(df.iloc[fold.train]).predict(test)
            per_fold.append(all_metrics(test["price_vnd"], pred))
            preds.append(pred)
        pooled = df.iloc[np.concatenate([f.test for f in folds])]
        pred_all = np.concatenate(preds)
        by_type = {
            str(t): all_metrics(pooled["price_vnd"][mask], pred_all[mask.to_numpy()])
            for t in sorted(pooled["property_type"].unique())
            for mask in [pooled["property_type"] == t]
        }
        models[name] = {
            "per_fold": per_fold,
            "mean": {k: float(np.mean([f[k] for f in per_fold])) for k in per_fold[0]},
            "by_property_type": by_type,
        }
    return {
        "provisional": provisional,
        "split": split_name,
        "config": asdict(cfg),
        "n_rows": len(df),
        "n_clusters": int(df["cluster_id"].nunique()),
        "n_folds": len(folds),
        "data_hash": data_hash(df),
        "git_sha": git_sha(),
        "models": models,
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dnprice.ml.train", description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--data", type=Path, help="Gold file: .parquet, .jsonl.gz or .jsonl")
    src.add_argument("--synthetic", type=int, metavar="N", help="use N synthetic rows")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--split", choices=["auto", "walk_forward", "grouped_kfold"], default="auto")
    args = ap.parse_args(argv)

    if args.data is not None:
        df = load_frame(args.data)
        source = str(args.data)
    else:
        print("WARNING: using SYNTHETIC data; these numbers say nothing about real prices.")
        df = make_synthetic(args.synthetic, args.seed)
        source = f"synthetic(n={args.synthetic}, seed={args.seed})"

    report = run(df, TrainConfig(split=args.split, seed=args.seed))
    report["source"] = source
    report["synthetic"] = args.data is None
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True))
    ordered = df.sort_values(["first_seen_at", "listing_id"]).reset_index(drop=True)
    joblib.dump(RidgeHedonic().fit(ordered), args.out / "ridge_hedonic.joblib")

    tag = " (PROVISIONAL)" if report["provisional"] else ""
    print(f"split: {report['split']}{tag}, rows: {report['n_rows']}")
    for name, res in report["models"].items():
        m = res["mean"]
        print(f"{name:18s} MdAPE {m['mdape']:.3f}  PPE10 {m['ppe10']:.3f}  PPE20 {m['ppe20']:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
