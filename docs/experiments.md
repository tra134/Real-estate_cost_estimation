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
