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
