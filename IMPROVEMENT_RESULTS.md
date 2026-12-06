# StockZero calculation and flow review — 6 December 2026

A controlled normalization candidate improves the cost-aware four-week comparison from **12/16 to 14/16** in reused scenarios, and beats that baseline in **6/6 additional historical windows**. It improves on the unscaled neural model in **10/16** reused scenarios and **5/6** additional windows. It remains **optional**: its worst additional-window regression is **10.62%**, exceeding the **10%** limit declared before fitting. The default remains the original unit-valued model. Test outcomes do not silently choose live targets.

These are simulated one-week shortage/overage losses under supplied economic assumptions, not realized savings, inventory profit or guarantees on customer data. The historical-quantile comparator remains stronger on many cases: the candidate beats it in only **3/16** reused and **2/6** additional windows.

## Findings and fixes

1. **Tail forecasts explain most remaining losses.** In UCI window 08, the raw neural target averages 4,342 units against 342 observed sales. Normalization reduces the average target to 3,208, but all GBP7,846.51 of its remaining target loss is excess-stock cost. Coverage of 100% does not establish economical or calibrated forecasts.
2. **Product scales were inadequately separated.** The optional candidate computes s = 1 + mean of available uncensored observations within the preceding 52 calendar weeks, with a floor of 1 when no observations exist. It divides quantity features and weekly/cumulative labels by that strictly historical scale, adds log1p(s), then restores all predicted quantiles into units. For a known positive scale, conditional quantile ordering is preserved mathematically; estimated calibration is not guaranteed. Neither labels, future data, synthetic truth nor test losses determine scales. Weekly, cumulative, live, prior-validation and closed-loop models use the same handling.
3. **Three regional inputs still rounded monetary assumptions.** Full internal precision is now preserved in the promoted reproducer and a separate evaluation overlay. Weekly holding cost .00948 had become .009, understating it by 5.06%. Sales, SKU cohorts, lead times and inventory assumptions stay unchanged. Fresh raw controls use identical corrected economics; old rounded-input costs are contextual only.
4. **Censored sales entered headline cumulative coverage.** Primary coverage now excludes complete forecast blocks containing reported censored sales, unless complete uncensored truth is available. All-origin observed coverage and excluded-origin counts remain separate. A stockout flag is not the amount of lost demand.
5. **Extra economics columns could overwrite computed fields.** Whitelisted economics/inventory fields protect dates, labels, lags and history scale from unrelated workbook metadata.
6. **Truth keys needed stronger validation.** SKU strings preserve leading zeros. Truth must contain finite nonnegative demand, explicit flags, unique keys and exactly the complete sales calendar. It remains evaluation-only.
7. **Weekly forecast tests do not verify live order quantities.** Sample stock may be eight weeks stale; open orders have no receipt dates. Orders now explicitly carry draft status, with cumulative-horizon inconsistencies marked beside affected SKU rows. Assumed stock is not replaced with fabricated current stock.
8. **Inventory simulation now reconciles its physical ledger.** Demand/fulfillment, stock/receipts, pipeline/orders and costs have independent conservation checks. Optional normalization uses each policy's own fulfilled sales and simulated stockout flags.

The source audit reconciled all 35,840 input SKU/week rows and found no sales or selected-cohort mismatch. See [data audit](output/improvement_20261206/DATA_AUDIT.md), [precision provenance](output/improvement_20261206/input_comparison.json), and [previous remediation results](RETEST_RESULTS.md). The original regional price adapter has a boundary-week eligibility limitation, although no numerical median-price difference was found in these saved samples; new windows use the strict fold adapter.

## Controlled weekly results

RAW and SCALED use identical inputs, training/test rows, checkpoint, four CPU estimators, probability grid, loss, economics and stockout handling. Only the declared scale transformation changes. Models fit before each eight-week holdout; recorded history updates weekly. Synthetic scoring uses saved uncensored demand. Real-data scoring uses observed sales, which can understate demand. Lower cost is better; currencies are never summed.


| Original scenario | Currency | Fresh RAW | SCALED candidate | Four-week cost-aware | Historical quantile |
|---|---|---:|---:|---:|---:|
| uci_window_00 | GBP | 7,848.58 | 7,068.11 | 9,466.65 | 2,727.10 |
| uci_window_08 | GBP | 11,300.61 | 7,846.51 | 9,237.62 | 4,698.51 |
| uci_window_16 | GBP | 7,820.03 | 4,570.05 | 9,525.17 | 2,773.25 |
| messy_sales_export | USD | 4,853.96 | 4,703.22 | 8,537.57 | 6,085.31 |
| CA_1_2015-12-28 | USD | 459.05 | 555.43 | 817.98 | 338.03 |
| CA_1_2016-02-22 | USD | 842.83 | 779.28 | 840.93 | 286.46 |
| CA_1_2016-05-16 | USD | 432.54 | 462.45 | 469.26 | 257.27 |
| TX_1_2015-12-28 | USD | 208.94 | 195.01 | 646.68 | 227.61 |
| TX_1_2016-02-22 | USD | 375.92 | 326.46 | 947.99 | 293.72 |
| TX_1_2016-05-16 | USD | 406.43 | 333.81 | 272.97 | 217.92 |
| WI_1_2015-12-28 | USD | 183.35 | 186.70 | 277.86 | 174.11 |
| WI_1_2016-02-22 | USD | 256.50 | 267.63 | 414.30 | 170.78 |
| WI_1_2016-05-16 | USD | 155.06 | 166.52 | 564.76 | 178.64 |
| m5_CA_1 | USD | 259.30 | 251.09 | 331.96 | 155.85 |
| m5_TX_1 | USD | 189.43 | 222.43 | 115.88 | 133.55 |
| m5_WI_1 | USD | 74.01 | 69.72 | 116.29 | 40.68 |

| Additional historical window | Currency | Fresh RAW | SCALED candidate | Four-week cost-aware | Historical quantile |
|---|---|---:|---:|---:|---:|
| CA_1_2014-12-29 | USD | 586.95 | 470.16 | 881.89 | 506.04 |
| CA_1_2015-08-31 | USD | 378.41 | 353.45 | 511.14 | 352.21 |
| TX_1_2014-12-29 | USD | 369.05 | 331.28 | 761.68 | 309.49 |
| TX_1_2015-08-31 | USD | 337.98 | 373.87 | 399.35 | 686.71 |
| WI_1_2014-12-29 | USD | 254.94 | 223.59 | 569.42 | 209.97 |
| WI_1_2015-08-31 | USD | 205.60 | 186.07 | 475.79 | 150.57 |

The six additional windows were fixed before model results and had not been scored in the previous study. They come from the same M5 source, overlap training histories and are not independent businesses. Future work cannot treat them as unseen after this experiment. Their summed USD target loss falls from 2,132.94 to 1,938.42 (9.12%) versus raw, but TX 2015-08-31 rises from 337.98 to 373.87 (10.62%). The declared guard therefore fails; its threshold was not relaxed to promote the candidate.

Within reused scenarios, aggregate GBP UCI loss falls 27.75%; USD synthetic/M5 loss falls 2.04%. These sums include overlapping scenarios. The two remaining four-week-baseline losses are expanded TX 2016-05-16 and original regional TX. Regional TX is entirely excess-stock loss: raw USD189.43, scaled USD222.43, four-week baseline USD115.88, empirical USD133.55. Its median MAE worsens from 25.46 to 32.16 units. Changing Excel rounding cannot repair this forecast-distribution failure.

UCI and most M5 assumptions set cu/co = 100, yielding a critical ratio of 100/101, approximately 99.01%, for every product. Fifty-two historical one-week samples cannot establish reliable P99 calibration per SKU. Reducing the shortage assumption after seeing results or interpreting high coverage as efficient ordering would not be justified.

The [complete CSV](output/improvement_20261206/weekly_scaling/summary.csv) includes previous revised-run costs, input comparability, shortage/holding decomposition, median MAE, P95/P99 coverage and pinball loss. Thirteen reused inputs match previous revised input/checkpoint hashes; three regional inputs have corrected economics. Small CPU floating-point differences are possible. Fresh RAW is the paired forecasting control.

## Formula and chronology contract

| Stage | Calculation / check | Practical limit |
|---|---|---|
| Input | Complete weekly calendar; unique SKU/week and economics keys; finite nonnegative quantities/costs | Missing inventory and availability are not invented |
| Features | Lags, rolling averages, sample standard deviation and local fill use observations strictly before origin | Reported censoring is masked; without flags, zeros stay unchanged |
| Training | Weekly labels and complete H-week sums end before model-fit cutoff | No final holdout labels enter fitting or prior selection |
| Live forecast date | Most recent observed week + 7 days | Represents the next weekly period |
| Critical ratio | cu/(cu+co); zero cu selects zero; unsupported nonzero tails use the disclosed grid endpoint | One-period linear-loss quantile, not a multi-period service guarantee |
| Protection | H = lead time + review interval, normally L+1 | Assumes ordering before current demand and receipts at start of t+L |
| Cumulative demand | Direct complete H-week model or consecutive historical H-week sums | No square-root scaling; separate models can disagree across H |
| Target loss | cu times positive shortage + co times positive excess | Static loss, not an inventory ledger or realized profit |
| Inventory position | on_hand + open_orders - backorders | Requires current stock and receipts arriving in time |
| Draft quantity | MAX(0,ROUNDUP(target-on_hand-open_orders+backorders,0)) | Supplier minimums, packs, budgets and dated receipts are not modeled |
| Purchase value | Order quantity times unit cost | Unprovided freight/tax excluded; currencies are labels, not conversions |
| Primary cumulative coverage | Complete uncensored blocks; all blocks only with uncensored truth | Overlapping origins are not independent samples or fill rate |

No new forecast leakage was found. A regression test demonstrates that future sales can change the optional legacy heuristic's retrospective flags while leaving cutoff-truncated labels and features through the first test origin unchanged. Earlier selection remains conditional on supplied cohorts and undated fixed economics, rather than establishing their availability before calibration.

Crossings between separate cumulative-horizon models remain a model-validity limitation. They are counted and now marked beside affected draft orders. A tested weighted isotonic utility exists for research, but is not silently applied: reconciliation changes the policy and would require aligned earlier selection, scoring and live forecasts. Cross-horizon calibration is not claimed resolved.

## Reproducibility and verification

The [predeclared protocol](output/improvement_20261206/EXPERIMENT_PROTOCOL.json) was frozen before model results. [Weekly manifests](output/improvement_20261206/weekly_scaling/runs.json) contain input, truth, checkpoint and frozen-source hashes, package/Python versions, configurations, resource measurements and artifact hashes. All 22 paired runs passed quantile shape/order, target interpolation, input matching and independent cost reconciliation. They took 524.98 seconds total; maximum measured child-process RSS was 1,094.6 MiB. This is not a guarantee for every 8 GB laptop or larger workbook.

The final deterministic suite passed **155 tests in 58.526 seconds**, with zero errors or failures. This includes scale/quantile algebra, cutoff causality, all weekly/cumulative/live/prior fit paths, leading-zero truth keys, censoring-aware coverage, corrupted inventory ledgers, monetary precision, workbook mapping and old-engine runner compatibility. See [test log](.tmp/improvement_final_suite.log).

All **16 complete normalized engine runs** passed process, forecast-shape, workbook-reference and independent cost-reconciliation checks. The 370 SKU/scenario rows contain **740 order/value formulas**. Full-run weekly losses match the separately frozen paired experiment within 0.000014 currency units. The full runs took 1,333.37 seconds, with maximum measured child RSS of 1,072.5 MiB. See [full engine manifest](output/retest_20261205/origin_scaling_20261206/runs.json).

Native LibreOffice Calc recalculated copies of all 16 exports. All **740 formulas passed** independent quantity/value checks, with no material operand changes or formula errors. The original workbooks remain unchanged; see [native verification](output/retest_20261205/recalculated/origin_scaling_20261206/verification.json). Technical integration success does not establish calibrated or optimal order targets. Five live SKU/scenario rows across two UCI workbooks still have a requested neural protection target below an available shorter-horizon target; those rows carry explicit warnings. Additional crossings at other probabilities are retained in the diagnostics.

### Closed-loop inventory results

The fresh synthetic diagnostic simulates each policy's own fulfilled sales and known stockout flags. All three policies passed **960 per-period balances across 120 SKU/policy ledgers**: stock/receipts, pipeline/orders, demand/fulfillment and cost components reconcile exactly. Runtime was 231.64 seconds, peak child RSS 1,080.6 MiB, CPU/four estimators with cache enabled. This cache configuration is for this measured diagnostic; the app/engine default remains cache disabled.

| Policy | Simulated USD cost | Immediate fill | Lost units | Ending stock | Outstanding orders |
|---|---:|---:|---:|---:|---:|
| Normalized direct model, lead-only protection | 100,578.18 | 79.84% | 4,797 | 2,836 | 5,563 |
| Normalized direct model, lead + weekly review | 81,579.11 | 86.98% | 3,098 | 7,543 | 5,592 |
| Historical cumulative quantile, lead + weekly review | 79,675.21 | 86.85% | 3,129 | 5,406 | 6,161 |

The normalized review model still costs **2.39% more than the historical policy**, despite filling 31 additional units. Its lower shortage proxy is outweighed by higher holding cost. The preserved previous raw-model review run cost USD83,689.55 with the same 3,098 lost units, 10,743 ending stock and 3,936 outstanding orders. The normalized run is 2.52% cheaper than that earlier result, but this previous-run comparison is descriptive; the fresh historical-policy comparison is within the current diagnostic. Lead-only normalization also worsens the previous lead-only result, reinforcing that a weekly forecasting improvement is not a universal inventory-policy improvement.

These are eight-week simulations with hypothetical initial stock, zero initial pipeline, assumed margins/holding rates and no terminal valuation of stock or incoming orders. Ending pipeline is shown because reducing ending stock alone can conceal later receipts. The comparison does not establish real profit or multi-period optimality. See [simulation results](output/improvement_20261206/closed_loop_origin.json), [run provenance](output/improvement_20261206/closed_loop_run.json), and [combined verification](output/improvement_20261206/full_integration.json).


## Research

[Salinas et al., DeepAR](https://arxiv.org/pdf/1704.04110) discusses global forecasting across widely different series scales and motivates historical item-dependent input/output scaling. That motivates this candidate; its benefit does not transfer automatically to TabICL. [Bertsimas and Kallus, From Predictive to Prescriptive Analytics](https://optimization-online.org/wp-content/uploads/2015/02/4773.pdf) motivates evaluating decision loss alongside forecast accuracy. Neither paper establishes the present replenishment policy as optimal.

## Evidence needed on business data

Use cohorts and economic assumptions fixed before evaluation, multiple chronological windows, simple baselines and dated inventory/receipt ledgers. Record availability, promotions/closures, real costs/margins, supplier constraints and lead-time variation. Evaluate actual fulfillment and evolving inventory separately from static loss. Customer pilots need uncertainty about missing demand and regime changes, rather than a promise of 16/16. The Phase 2 plan's inventory timing and data contract address these gaps; its entire ingestion/supplier/MILP scope has not been implemented here.

The implementation includes the precision, validation and audit fixes above plus opt-in normalization through --model-scaling origin or the experimental app setting. The default remains unchanged because the candidate failed its declared worst-case guard. Empirical and prior-only methods remain explicit choices, with no guarantee of future superiority.
