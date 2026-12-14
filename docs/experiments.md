# Experiments log

One entry per training run that informs a decision (plan.md §6.4). Metrics only: the data
stays in Google Drive and is identified by its hash.

## 001: first baselines on real data (2026-11-10), PROVISIONAL

- **Data:** 353 listings (Mogi 176, Muaban 177) from one crawl day, `train.jsonl.gz`,
  data hash `b5cb6b12…c9f7d5`. 8 of 361 dropped by validity rules (4 no price, 2 price out of
  range, 2 price/m² out of range)
- **Code:** `main` @ `7a5a83a`, run in Google Colab (0.2 s on CPU)
- **Split:** grouped 4-fold. Provisional: one day of history; walk-forward needs ~8 weeks

| Model | MdAPE | PPE10 | PPE20 |
|---|---|---|---|
| Global median price/m² × area | 0.296 | 0.170 | 0.323 |
| **Ward × type median** (the baseline to beat, §6.5) | **0.220** | **0.286** | **0.484** |
| Ridge hedonic | 0.250 | 0.195 | 0.405 |

MdAPE by type (ward × type median / Ridge): apartment 0.129 / 0.162, house 0.265 / 0.243,
land 0.160 / 0.525, villa 0.165 / 0.344 (13 rows). One "other" row is ignored.

**Reading:** Ridge does not beat the ward × type median yet, except on houses. Likely causes,
in the order to fix them:

1. Ward names come in two schemes (Mogi pre-merger, Muaban post-merger), so the same area is
   split into two groups. Needs the old ↔ new ward map (§3.3)
2. `road_width_m` is empty for every row, and `floors` for all Mogi rows (not on the page;
   could be mined from descriptions)
3. No dedup: `cluster_id = listing_id`, so a property posted on both sites can sit in train
   and test at once, which flatters every model equally
4. 353 rows is small for 60+ ward levels. More crawl days will help most

## 002: old → new ward map (2026-11-10), PROVISIONAL

- **Hypothesis:** splitting one area across two ward-naming schemes starves the ward medians
  of data. Mapping old names to the 2025 wards (PR #19) should lower MdAPE for the models that
  use wards, and leave the global median unchanged
- **Change:** only `ward_new` (62 labels → 18; 156 from the source, 194 mapped, 3 unmapped).
  Same 353 listings, same folds (grouped 4-fold, seed 0), data hash `cc1165df…aa31aa`

| Model | 001 MdAPE | **002 MdAPE** | 002 PPE10 | 002 PPE20 |
|---|---|---|---|---|
| Global median (control) | 0.296 | 0.296 | 0.170 | 0.323 |
| Ward × type median | 0.220 | **0.200** | 0.283 | 0.504 |
| Ridge hedonic | 0.250 | **0.224** | 0.252 | 0.462 |

Per fold, ward × type 0.185–0.225 and Ridge 0.214–0.237: both improved in every fold.
By type (ward × type / Ridge): apartment 0.158 / 0.185, house 0.219 / 0.222, land 0.160 / 0.407,
villa 0.214 / 0.273.

**Reading:** confirmed. The control didn't move and both ward models improved, Ridge most
(−0.026). The ward × type median is still the best model; Ridge is now level with it on houses
(0.222 vs 0.219), the largest group. Ridge is weakest on land (27 rows), where one model for all
types fits poorly. This is O2 (per-type models) territory once there is more data. With 4
folds of ~88 rows, differences under ~0.02 are within noise; the noise-floor check (5 seeds,
§6.3) comes with more data.

## 005: nearest comparables for /predict (2026-12-13), PROVISIONAL

Numbered after the planned #003/#004 (Gold re-export runs), which are still to do.

- **Hypothesis:** a valuer prices a home from the few listings most like it, not from every
  listing in the ward. Taking the similarity-weighted median price/m² of the K most similar
  listings of the same type should beat the ward × type median
- **Change:** `/predict` (`src/dnprice/api/predict.py`, `comparables-knn-v1`). Distance =
  |log area ratio| + 0.7 if another ward − 0.3 if the same street + 0.1 per bedroom/floor of
  difference (cap 3); weight 1/(0.1 + distance); K = 10. The interval keeps the width of the
  ward × type pool, re-centred on the new estimate. The same hand-set adjustments as before
- **Data:** live Silver on 2026-12-13, 871 listings (one per property cluster, real wards,
  house 389, land 266, apartment 203, villa 13)
- **Split:** leave-one-out: each listing priced from all the others, with the fields a user
  enters (type, ward, area, street, bedrooms, floors, road width, legal status) as far as the
  listing has them. Cross-sectional only; walk-forward waits for ~8 weeks of history.
  Reproduce: `uv run python -m dnprice.ml.loo_eval --silver data/silver` (~2 min, no `ml` group)

| Model | MdAPE | PPE10 | PPE20 |
|---|---|---|---|
| Ward × type median (old `/predict`) | 0.241 | 0.206 | 0.420 |
| **Nearest comparables, K = 10** | **0.206** | **0.295** | **0.493** |

By type (ward × type / comparables): apartment 0.160 / 0.130, house 0.248 / 0.216, land
0.282 / 0.238, villa (13 rows) 0.371 / 0.299. A first prototype also tried K = 5 (0.216) and
K = 20 (0.220), so K = 10 was kept.

**Reading:** better for every type, and PPE10 up by 9 points. Most of the gain needs the
optional fields: with only type, ward and area the comparables estimator is level with the
baseline (0.240), so the street, bedrooms and floors carry the signal. The weights are hand
set on the same data they are scored on, so the gain is a little optimistic; a fitted model
must beat 0.206, not 0.241, to be promoted (§7.1).

## 006: out-of-time check of /predict and a calibrated 80% range (2026-12-14), PROVISIONAL

- **Question:** #005 lets later listings be comparables. Does the estimator also price *new*
  listings from older ones only, which is what it faces after a deploy? And does its "80%"
  range hold 80% of asking prices?
- **Change:** no change to the estimate. The range now comes from
  `src/dnprice/reference/comparables_intervals.json`: per type, the 10th and 90th percentiles
  of ask / estimate from this backtest (pooled `_all` for types under 30 rows). It is used only
  with ≥ 5 comparables and only while its `model_version` matches the estimator
- **Data:** Silver on 2026-12-14. Targets: listings first seen 2026-11-22 to 2026-12-11, each
  priced from listings first seen on an earlier day. A target is skipped while its type has
  under 50 earlier listings (cold start: Muaban land was first crawled on 2026-11-30)
- Reproduce: `uv run python -m dnprice.ml.oot_eval` (~30 s, no `ml` group); `--check-split
  DATE` calibrates before DATE and tests after; `--write` rewrites the JSON

| Out-of-time, 357 listings | MdAPE | PPE10 | PPE20 |
|---|---|---|---|
| Ward × type median | 0.274 | 0.213 | 0.381 |
| **Nearest comparables** | **0.232** | **0.286** | **0.451** |

By type (ward × type / comparables): apartment 0.218 / 0.207 (153), house 0.273 / 0.233 (146),
land 0.304 / 0.293 (58). Villas are too few to report.

Range coverage (target 80%): the old pool-spread range held 76% of asks with a median width of
1.09 × the estimate (69% counting the cold-start day). The calibrated range, checked honestly
by calibrating on days before 2026-12-06 and testing on the 107 rows after: house 83%,
apartment 90%, land 53%. Land had under 30 rows before the split, so it used the pooled band;
the shipped file has its own land band (0.43–2.10 × the estimate, from 58 rows), which is not
yet checked on later data. Shipped bands: house 0.59–1.46, apartment 0.52–1.24.

**Reading:** the estimator does predict new listings: 4 points better than the baseline
out of time (vs 3.5 leave-one-out), best for houses, level with the baseline for land.
Errors are against asking prices, which are themselves noisy. Re-run `--check-split` once
land has more history, and recalibrate after big data changes (such as the deep Mogi crawl of
2026-12-14).

## 007: deep Mogi crawl, recalibrated /predict range, first GBM on real data (2026-12-14), PROVISIONAL

- **Data:** a one-off deep Mogi crawl on 2026-12-14 (all 32 Da Nang list pages, about 480
  listings) took Silver from 876 to 1181 listings. Those ~300 extra listings are old ads seen
  for the first time today, not new supply.
- **Out-of-time check of /predict** (`dnprice.ml.oot_eval`, same method as #006), 542 targets:

| Targets | n | MdAPE comparables | MdAPE ward × type | 80% range coverage (old bands) |
|---|---|---|---|---|
| Daily new listings, 2026-11-22 to 12-13 | 357 | **0.231** | 0.274 | 79% |
| Deep-crawl batch, 2026-12-14 | 185 | 0.341 | — | 69% (house 60%, land 81%) |
| All | 542 | 0.260 | 0.306 | 80% after recalibration |

  Old listings from deep pages are harder to price (likely stale, overpriced ads), and the old
  bands were too narrow for them. **Change:** the range bands were recalibrated on all 542 rows
  (`--write`): house 0.49–1.57, apartment 0.53–1.29, land 0.47–2.20 × the estimate. Slightly
  wider, honest on both groups.
- **First GBM challenger on real data** (`python -m dnprice.ml.fit`, HistGradientBoosting, run
  on the laptop in 4.4 s): windows train/cal/gate 819/70/263; the gate window (2026-12-08 to
  12-14) is mostly the deep-crawl batch.

| Gate window, 245 rows matched | All | Apartment (46) | House (110) | Land (80) |
|---|---|---|---|---|
| GBM challenger | 0.345 | 0.274 | **0.331** | 0.442 |
| **Nearest comparables (served)** | **0.330** | **0.196** | 0.362 | 0.349 |
| Ward × type median | 0.376 | 0.287 | 0.453 | **0.294** |

  `dn gate` (vs the baseline, the only registered reference): **FAIL** on the land slice
  guardrail (+53% worse); MdAPE +9.2% vs baseline, bootstrap CI excludes 0, 90% coverage 89.7%.
- **Reading:** the GBM does not beat the comparables estimator that `/predict` serves (0.345 vs
  0.330), so nothing is promoted. It is better for houses only. With about 1,000 training rows
  a fitted model has little to learn beyond the comparables; retry after more weeks of crawl.
  Note that `dn gate` compares against the ward × type median, not the comparables estimator,
  so a pass there would not be enough on its own: compare against comparables too.
