# Phase 1 synthetic validation

A single 40-SKU, 104-week synthetic dataset was evaluated on an eight-week rolling one-week holdout. The model was fit at the split and predictions used only sales available before each forecast. Demand scoring used the generator's uncensored test-only ground truth. These figures are simulations on one synthetic fixture, not demonstrated business savings.

- Offline checkpoint: `tabicl-regressor-v2-20260212.ckpt`; SHA-256 `0db9cb538f114e79026bf08f45f41ad8dd7ad2de2aaca9a5ca8cd3bd9748ae7a`.
- Python 3.14.4; exact package versions are in [requirements-lock.txt](requirements-lock.txt). CPU, four estimators, one computation thread; time includes input processing, backtest, live refit, and export.
- No cache: 58.5 s, 1,106 MiB peak process RSS. Representation cache: 40.9 s, 1,160 MiB. Full cache: 43.5 s, 1,321 MiB. Runs were stopped if process RSS exceeded 1,400 MiB or system available memory fell below 300 MiB; results are hardware and workload specific and do not establish a general 8 GB guarantee.
- Retrospective stockout detection: 153 true positives, zero false positives and zero false negatives. This favorable result reflects the generator's simple two-or-more-week stockouts; forecast features only use information available at each origin.
- Nominal 50% quantile coverage was 65.9%; nominal 95% coverage was 98.8%, across 320 SKU-weeks. The forecast quantiles over-covered in this sample and need further calibration testing.
- The approximate cumulative lead-time target covered 264 of 265 complete holdout horizons (99.6%) versus a mean target service level of 98.0%; mean absolute deviation was 66.0 units. This checks demand coverage only. It does not simulate replenishment, review intervals, stock evolution, open orders, or backorders.
- Simulated weekly costs under synthetic economics were USD 33,704.59 for a plain four-week average, USD 8,537.57 for the cost-aware four-week safety-stock baseline, and USD 5,555.93 for TabICL. These are not validated savings.

LibreOffice headless opened the exported workbook and recalculated order quantities and totals. The model, training inputs, and generated outputs remain local and are excluded from Git.

# UCI Online Retail II evaluation

The data contains transaction records, not verified inventory availability, supplier lead times, or actual margins. The adapter used three non-overlapping eight-week windows and selected SKUs and median prices independently before each window's holdout. It assumed 40% cost of goods, 60% margin, a weekly holding charge, and generated lead times and stock. Excluded boundary weeks may still contain incomplete trading data due to holidays. Results are simulated costs in GBP on observed sales, not verified savings:

| Holdout start | Plain average | Cost-aware average | TabICL |
| --- | ---: | ---: | ---: |
| 2011-06-20 | 23,144.24 | 9,190.33 | 6,339.10 |
| 2011-08-15 | 23,383.51 | 8,941.13 | 9,251.73 |
| 2011-10-10 | 24,438.83 | 9,460.68 | 5,414.37 |

When suspected stockout weeks were excluded, the totals rounded to the same values in all three windows. TabICL was more expensive than the cost-aware baseline in the August window. These results do not establish savings or justify an outreach claim.
