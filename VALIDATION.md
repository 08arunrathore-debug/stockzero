# Phase 1 synthetic validation

The [6 December investigation](IMPROVEMENT_RESULTS.md) adds a controlled scale-normalization experiment and current validation fixes. Its candidate remains optional; historical figures below are preserved.

**Historical results:** the figures below describe earlier code and assumptions. The December formula audit found premature rounding of UCI holding costs and unsupported square-root horizon aggregation. Current code preserves UCI cost precision, defaults to weekly review, uses direct cumulative-demand models, and retains unverified zeros. Earlier UCI costs and old simulation tables must not be used as current corrected results. See [the formula audit](FORMULA_AUDIT.md) and [controlled workbook reruns](RETEST_RESULTS.md) when evaluating the revised implementation. The original outputs were preserved for comparison.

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

# Periodic-review simulation and calibration investigation

The diagnostic can be reproduced with `python validate_policies.py` using the synthetic workbook and local checkpoint. It holds out three non-overlapping eight-week windows, fits TabICL before a preceding eight-week calibration period, and estimates a pooled additive residual correction using only that calibration period. The corrected quantiles are evaluated on the following holdout, and are not used automatically in the product. The UCI results below are unadjusted observed-sales checks; UCI has no uncensored demand ground truth.

| Holdout start | Synthetic raw median coverage | Synthetic adjusted median coverage | UCI raw median coverage (separate windows) |
| --- | ---: | ---: | ---: |
| Earlier | 72.2% | 69.7% | 60.9% |
| Middle | 82.5% | 67.8% | 66.6% |
| Latest | 75.3% | 56.2% | 65.0% |

The additive adjustment moved median coverage closer to 50% in these synthetic windows, but it remained high. Raw UCI 90% coverage was 97.5%, 98.8%, and 98.8%. These are descriptive results, not proof of reliable calibration or a guarantee for a particular SKU. Calibration windows and test observations are correlated across SKUs; future work should evaluate more independent datasets, per-SKU behavior, and distribution shifts before adopting a correction.

The simulator reviews inventory weekly, receives open orders after each SKU's fixed supplier lead time, fills existing backorders before new demand, and orders to an inventory-position target (on hand + open orders − backorders). It starts each holdout with synthetic on-hand stock and zero backlog and pipeline. Newly unmet demand incurs the assumed unit-margin cost once, and end-of-week on-hand incurs holding cost. It does not include a terminal inventory/pipeline value, variable lead times, supplier constraints, or a warm-up; the assumed shortage cost is a proxy and not necessarily the economic cost of a backorder. Demand is synthetic uncensored truth. Historical sales features are replayed and do not change when the simulation produces a stockout, so this is not a closed-loop proof of the product policy.

| Synthetic holdout | Lead-only target: simulated cost / immediate fill | Lead + one-week review: cost / fill | 4-week baseline with lead + review: cost / fill |
| --- | ---: | ---: | ---: |
| 2026-05-18 | $149,077 / 71.2% | $89,533 / 85.0% | $95,535 / 83.0% |
| 2026-07-13 | $135,176 / 71.7% | $79,482 / 86.1% | $79,825 / 84.5% |
| 2026-09-07 | $103,492 / 76.6% | $75,695 / 87.0% | $80,392 / 84.1% |

The lead-plus-review target was better under these specific assumptions, while ending inventory was also higher. The sample is short and does not justify changing the live reorder formula or claiming operational savings. The exported workbook defaults to the documented lead-only approximation; it can optionally include a weekly review period and paired open orders/backorders.

# Closed-loop synthetic inventory diagnostic

`validate_closed_loop.py --offset 0`, `--offset 8`, and `--offset 16` evaluate three separate eight-week periods. The TabICL model is trained once on sales prior to each holdout. For each policy and SKU, the next week's features use that policy's own fulfilled sales and shipments of prior backorders, so simulated shortages affect later forecasts. Weekly orders arrive after the fixed lead time; open orders and backorders enter inventory position. Initial on-hand is the synthetic economics value, with no initial pipeline or backlog. Assumptions, cost accounting, and other limitations match the preceding simulation.

| Synthetic holdout start | Lead-only cost / immediate fill | Lead plus review cost / immediate fill | Cost-aware baseline with review cost / immediate fill |
| --- | ---: | ---: | ---: |
| 2026-05-18 | $224,976 / 57.3% | $94,122 / 83.8% | $100,072 / 83.1% |
| 2026-07-13 | $209,164 / 55.5% | $84,559 / 84.6% | $84,156 / 84.3% |
| 2026-09-07 | $171,897 / 61.3% | $76,252 / 86.2% | $84,673 / 84.4% |

Each model-based policy uses its own simulated sales history; the baseline uses its own simulated four-week sales history. The lead-plus-review policy improves immediate fill in all three windows compared with the lead-only model policy, but the baseline has slightly lower simulated cost in July. All policies had substantial orders outstanding at the end of the windows (roughly 9,000–11,000 units across SKUs), and no terminal valuation was applied, so costs cannot be treated as complete economic outcomes. Fixed demand is not affected by lost customers or other policy actions; initialization does not represent a real business; and the test involves one synthetic generator. The live workbook defaults to a lead-only approximation; an optional review week and paired open orders/backorders can be supplied. These diagnostics do not establish that either setting is suitable for production. Real closed-loop validation requires actual inventory positions, supplier receipts, and demand/stockout records that UCI does not contain.

# Additional calibration check using observed sales

`calibration_validation.py` fits the model before an eight-week calibration period, estimates pooled residual adjustments from the earlier recorded sales (excluding suspected censored observations using data available by the calibration cutoff), then evaluates the following eight weeks against known synthetic demand. No holdout demand is used to fit the correction. A separate oracle adjustment is shown only as an upper-information comparison; uncensored demand is not routinely available. Full per-quantile results, per-SKU ranges and descriptive week-cluster bootstrap intervals are in the local `output/calibration_validation.json`.

| Synthetic holdout start | Raw median coverage | Prior-sales-adjusted median coverage | Raw median pinball loss | Adjusted median pinball loss |
| --- | ---: | ---: | ---: | ---: |
| 2026-05-18 | 72.2% | 66.6% | 6.06 | 5.76 |
| 2026-07-13 | 82.5% | 66.9% | 7.41 | 6.29 |
| 2026-09-07 | 75.3% | 56.2% | 5.95 | 5.16 |

The adjusted 90% quantile still covered 98.1%, 95.3%, and 96.6%, respectively. The adjustment is not applied to live forecasts. The periods share data and represent one synthetic generator; eight weeks and pooled SKUs are insufficient to establish tail reliability or calibration across businesses. The weekly cluster-bootstrap intervals are descriptive, not evidence of independent datasets or deployment readiness.

# Independent stockout annotation stress test

[Dingdong-Inc FreshRetailNet-50K](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K) (CC BY 4.0; Wang et al., 2025) contains normalized daily sales and recorded out-of-stock hours for fresh retail. `evaluate_stockout_annotations.py` retrieved 50 fixed, evenly spaced 90-row blocks from the public training split and retained complete Monday–Sunday weeks: 50 store–product series and 600 weeks. Dataset revision at retrieval was `c374e85975c82816c495acfa904cc55ab14a47d3`; the row service may change in future, so these fixed offsets do not guarantee an immutable sample. The complete result and sampling offsets are in local `output/fresh_retail_stockout_diagnostic.json`.

There were 534 weeks with at least one recorded out-of-stock hour; the current detector flagged zero weeks. None of the 534 annotated weeks had zero total recorded sales, so this does **not** measure the detector's recall for full-week zero-sales stockouts. The detector only flags consecutive zero-sales weeks after a mean of at least 10, whereas the source uses normalized sales and annotations can describe part of a day. The sample is systematic rather than representative, spans roughly 13 weeks per series, and cannot test this engine's 53-week training requirement or validate lead times, purchase orders, unmet demand, or real savings. It demonstrates why the heuristic should not be interpreted as a comprehensive stockout detector.
