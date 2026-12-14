"""Train the challenger, calibrate its intervals, write a model version and register it.

Usage: python -m dnprice.ml.fit (--data gold.parquet|train.jsonl.gz | --synthetic N)
       --out data/models

Time is cut into three consecutive windows (plan 6.3 and 6.4 O8), and a cluster (the same
property reposted) belongs to the window of its FIRST appearance:

    train (everything older)  |  calibration (newer)  |  gate window (newest, untouched)

The model is fitted on train, the conformal half-widths on calibration, and the gate metrics
come from the gate window. The ward x type median baseline and, if a champion exists in
`--out`, the champion are scored on the same gate rows, so `dn gate` can compare them.
After this, the final model is NOT refitted on calibration or gate rows: what was measured
is what ships.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from dnprice.jsonl import write_jsonl_gz
from dnprice.lifecycle import registry
from dnprice.ml.baselines import WardTypeMedianBaseline
from dnprice.ml.challenger import (
    FEATURE_SET,
    LEVEL,
    GradientBoostingChallenger,
    ModelBundle,
    calibrate,
)
from dnprice.ml.metrics import mdape, ppe20
from dnprice.ml.schema import validate_frame
from dnprice.ml.synthetic import make_synthetic
from dnprice.ml.train import TrainConfig, data_hash, git_sha, load_frame, run


def split_windows(
    df: pd.DataFrame, gate_days: int = 14, cal_days: int = 14, embargo_days: int = 0
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(train, calibration, gate) frames. Windows shrink if the data spans fewer days."""
    t = pd.to_datetime(df["first_seen_at"]).dt.normalize()
    first = t.groupby(df["cluster_id"]).transform("min")
    span = int((t.max() - t.min()).days) + 1
    gate_days = max(1, min(gate_days, span // 5))
    cal_days = max(1, min(cal_days, span // 5))
    end = t.max() + pd.Timedelta(days=1)
    gate_start = end - pd.Timedelta(days=gate_days)
    cal_start = gate_start - pd.Timedelta(days=cal_days)
    train_end = cal_start - pd.Timedelta(days=embargo_days)
    train = df[(t < train_end) & (first < train_end)]
    cal = df[(t >= cal_start) & (t < gate_start) & (first >= cal_start)]
    gate = df[(t >= gate_start) & (first >= gate_start)]
    if min(len(train), len(cal), len(gate)) == 0:
        raise ValueError(
            f"not enough history: {len(train)} train, {len(cal)} calibration, {len(gate)} gate rows"
        )
    return train, cal, gate


def new_version(dhash: str) -> str:
    return f"v{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}-{dhash[:8]}"


def fit_version(
    df: pd.DataFrame,
    out: Path,
    *,
    source: str,
    synthetic: bool,
    seed: int = 0,
    version: str | None = None,
    evaluate: bool = True,
    register: bool = True,
) -> dict[str, Any]:
    """Train and write `out/<version>/`; return its meta dict."""
    validate_frame(df)
    df = df.sort_values(["first_seen_at", "listing_id"]).reset_index(drop=True)
    train, cal, gate = split_windows(df)
    model = GradientBoostingChallenger(seed=seed).fit(train)
    halfwidths = calibrate(model, cal)
    bundle = ModelBundle(model, halfwidths)

    pred, low, high = bundle.predict_interval(gate)
    y = gate["price_vnd"].to_numpy(dtype=float)
    baseline = WardTypeMedianBaseline().fit(train).predict(gate)

    version = version or new_version(data_hash(df))
    vdir = out / version
    vdir.mkdir(parents=True, exist_ok=True)

    champion_pred: np.ndarray | None = None
    reg = registry.load(out)
    if reg["champion"] and reg["champion"] != version:
        champion_pred = _champion_predictions(out, reg["champion"], gate)

    rows = [
        {
            "listing_id": str(lid),
            "property_type": str(pt),
            "y_true": float(yt),
            "challenger_pred": float(p),
            "low": float(lo),
            "high": float(hi),
            "champion_pred": float(champion_pred[i]) if champion_pred is not None else None,
            "baseline_pred": float(b),
        }
        for i, (lid, pt, yt, p, lo, hi, b) in enumerate(
            zip(
                gate["listing_id"], gate["property_type"], y, pred, low, high, baseline, strict=True
            )
        )
    ]
    write_jsonl_gz(vdir / registry.GATE_FILE, rows)
    joblib.dump(bundle, vdir / registry.MODEL_FILE)

    meta: dict[str, Any] = {
        "model_version": version,
        "feature_set": FEATURE_SET,
        "trained_at": registry.now_iso(),
        "git_sha": git_sha(),
        "data_hash": data_hash(df),
        "data_source": source,
        "synthetic": synthetic,
        "seed": seed,
        "n_train": len(train),
        "n_calibration": len(cal),
        "n_gate": len(gate),
        "gate_window": {
            "start": str(pd.to_datetime(gate["first_seen_at"]).min().date()),
            "end": str(pd.to_datetime(gate["first_seen_at"]).max().date()),
        },
        "mdape": mdape(y, pred),
        "ppe20": ppe20(y, pred),
        "coverage90": float(np.mean((y >= low) & (y <= high))),
        "baseline_mdape": mdape(y, baseline),
        "conformal_level": LEVEL,
        "conformal_halfwidth_log": halfwidths,
    }
    (vdir / registry.META_FILE).write_text(json.dumps(meta, indent=2, sort_keys=True))
    if evaluate:
        report = run(df, TrainConfig(seed=seed))
        (vdir / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True))
    if register:
        registry.register_challenger(out, version)
    return meta


def _champion_predictions(out: Path, champion: str, gate: pd.DataFrame) -> np.ndarray | None:
    try:
        bundle = joblib.load(out / champion / registry.MODEL_FILE)
        return np.asarray(bundle.model.predict(gate), dtype=float)
    except (OSError, KeyError, AttributeError, ValueError) as exc:
        print(f"WARNING: could not score the champion {champion} ({exc}); gate uses the baseline")
        return None


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dnprice.ml.fit", description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--data", type=Path, help="Gold file: .parquet, .jsonl.gz or .jsonl")
    src.add_argument("--synthetic", type=int, metavar="N", help="use N synthetic rows")
    ap.add_argument("--out", type=Path, default=registry.DEFAULT_MODELS)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--version", help="version name (default: timestamp + data hash)")
    ap.add_argument("--no-eval", action="store_true", help="skip the walk-forward report")
    args = ap.parse_args(argv)

    if args.data is not None:
        df, source = load_frame(args.data), str(args.data)
    else:
        print("WARNING: using SYNTHETIC data; these numbers say nothing about real prices.")
        df = make_synthetic(args.synthetic, args.seed)
        source = f"synthetic(n={args.synthetic}, seed={args.seed})"
    meta = fit_version(
        df,
        args.out,
        source=source,
        synthetic=args.data is None,
        seed=args.seed,
        version=args.version,
        evaluate=not args.no_eval,
    )
    print(
        f"{meta['model_version']}: gate MdAPE {meta['mdape']:.3f} (baseline "
        f"{meta['baseline_mdape']:.3f}), PPE20 {meta['ppe20']:.3f}, coverage90 "
        f"{meta['coverage90']:.3f}; rows train/cal/gate "
        f"{meta['n_train']}/{meta['n_calibration']}/{meta['n_gate']}"
    )
    print(f"registered as challenger; next: dn gate --challenger {meta['model_version']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
