# The model loop in plain language

The loop has five steps. Training needs numpy and scikit-learn, so it runs in Colab (or any
machine with `uv sync --group ml`). Everything after it uses only the standard library, so it
runs on the laptop.

1. **Train** (Colab):
   `python -m dnprice.ml.fit --data gold.parquet --out models` (or `train.jsonl.gz`;
   `--synthetic 3000` for a dry run). Time is cut into three windows: older rows train the
   model, the next 14 days calibrate the 90% interval, and the newest 14 days are the *gate
   window* that nothing has seen. A reposted property stays in the window where it first
   appeared. The command writes `models/<version>/` and registers it as the *challenger*.
   The version name is a timestamp plus the first 8 characters of the data hash.
2. **Copy** `models/<version>/` into `data/models/` on the laptop (it is gitignored). If
   `data/models/registry.json` already exists, leave it alone; `dn` updates it.
   Then run `dn models` to see it listed. (If you trained straight into `data/models`, the
   challenger is already registered.)
3. **Gate**: `dn gate --challenger <version>`. It reads
   `<version>/gate_predictions.jsonl.gz` (one row per gate-window listing: `listing_id`,
   `property_type`, `y_true`, `challenger_pred`, `low`, `high`, `champion_pred`,
   `baseline_pred`) and checks, against the champion (or against the ward x type median
   baseline when there is no champion yet):
   - median error (MdAPE) is at least 1% better, relative;
   - a paired bootstrap 95% interval on the error difference excludes 0 (not luck);
   - no property type with 30+ rows gets more than 5% worse;
   - the 90% interval really covers 87-93% of true prices.
   - with no champion, `beats_served`: on the gate rows that the served comparables estimator
     (what `/predict` answers with before any champion exists) can price from older Silver
     listings, the model's MdAPE must also be at least 1% better than the comparables'. Needs
     Silver (`--silver`, default `data/silver`); with no Silver or fewer than 30 matched rows
     it is skipped with a warning, not failed.
   The decision and its numbers are written to `history` in `registry.json`. A pass starts the
   **shadow** stage with today's date; a fail leaves everything as it was.
4. **Promote**: `dn promote <version> --approve`. It refuses unless the gate passed and the
   shadow stage has lasted 7 days (`--skip-shadow` overrides, for the first models). The first
   3 promotions always need `--approve`, which is you checking the gate's judgment; after that
   `dn promote <version>` is enough. The shadow check compares live MdAPE in `data/scores/`
   using the `challenger_pred_price_vnd` / `challenger_version` fields that `dn score` writes
   while the challenger is in the shadow stage (against `served_pred_price_vnd`, what
   `/predict` answered). With no shadow rows yet the check prints a warning and passes.
   Promotion only moves the `champion` name.
   `dn score` also writes `served_model_version`, `interval_low_vnd`, `interval_high_vnd` and
   `interval_level` (champion if registered and loadable, else comparables at 0.8); the
   monitor judges interval coverage against each row's level +/- 3 points. The baseline
   fields stay as they were, so `backtest-report` is comparable over time.
5. **Serve**: `/predict` uses the champion when `registry.json` names one and scikit-learn and
   joblib can be imported (price, 90% interval, `model_version` = the version). The
   comparables list is still returned. Otherwise it keeps the nearest-comparables estimate.
   The API reads the registry when it changes, but its `/predict` cache lives until the next
   Silver reload; restart the API after a promotion.

**Undo**: `dn rollback` moves the champion back to the model it replaced (repeatable).

## Files

```
data/models/registry.json     {"champion", "challenger", "shadow", "history": [...]}
data/models/<version>/model.joblib, meta.json, gate_predictions.jsonl.gz, report.json
```

`meta.json` keys: `model_version`, `feature_set`, `trained_at`, `git_sha`, `data_hash`,
`data_source`, `synthetic`, `n_train`, `n_calibration`, `n_gate`, `gate_window`, `mdape`,
`ppe20`, `coverage90`, `baseline_mdape`, `conformal_level`, `conformal_halfwidth_log`
(per property type plus `_all`; the interval is `pred * exp(-hw)` to `pred * exp(+hw)`).
`DNPRICE_MODELS_DIR` moves the whole directory (the API and every `dn` command honour it;
`--models` overrides it per command).

## Caveats

- The champion's gate-window predictions come from a model that may have trained on those
  rows, which favours the champion, so the gate is stricter than it looks. Train the
  challenger on data up to the same cut-off to compare like with like.
- Until about 8 weeks of crawls exist, the windows are short; treat every gate result as
  provisional (plan section 6.3).
- Intervals assume the newest window looks like the near future. Watch live coverage.
