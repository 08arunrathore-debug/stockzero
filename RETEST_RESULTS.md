# Formula fixes and controlled workbook reruns

Date: 6 December 2026. Baseline: commit `2a60e57`. All costs in this report are simulated losses under supplied or assumed economics, not realized savings. UCI/M5 do not expose uncensored demand or the historical inventory, receipt and cost records needed to establish real replenishment profit.

<!-- RESULTS_START -->
## Results

**All 16 original and 16 revised runs passed process, workbook and cost-reconciliation checks.** Raw revised TabICL beat the four-week normal safety-stock baseline in 12/16 scenarios, but the matched empirical baseline in only 3/16. Correct formula implementation has not made the neural model consistently superior.

| Scenario group | Currency | Scenarios | Raw model beats 4-week baseline | Optional prior policy beats 4-week baseline |
|---|---|---:|---:|---:|
| synthetic | USD | 1 | 1/1 | 1/1 |
| UCI | GBP | 3 | 2/3 | 3/3 |
| M5 expanded (20 SKUs) | USD | 9 | 7/9 | 9/9 |
| M5 regional (10 SKUs) | USD | 3 | 2/3 | 2/3 |

The optional selector lowered weekly target loss versus raw revised TabICL on 10 scenarios, tied on four, and raised it on two. It beat the four-week baseline on 15/16, but still lost on the original regional TX sample (USD133.15 versus USD114.74). It chose empirical weekly targets for the synthetic fixture and TX early window, where the raw model was better. Live protection-horizon choices can differ from the weekly choice; they have separate recorded prior scores.

### Exact workbook comparison

Each row uses its listed currency. Original UCI values used rounded economics; **old, same economics** is the precision-only control and is the valid comparator for revised UCI forecasting. Lower numbers mean lower simulated one-week target loss. The historical column uses the same censoring information as the revised model.

| Workbook / scenario | Currency | Original model | Old, same economics | Revised raw model | Historical quantile | Optional prior policy |
|---|---|---:|---:|---:|---:|---:|
| data/messy_sales_export.xlsx | USD | 5,555.93 | 5,555.93 | 4,853.96 | 6,085.31 | 6,085.31 |
| data/uci_window_00.xlsx | GBP | 5,414.37 | 6,306.16 | 7,848.58 | 2,727.10 | 2,727.10 |
| data/uci_window_08.xlsx | GBP | 9,251.73 | 9,990.47 | 11,300.61 | 4,698.51 | 4,698.51 |
| data/uci_window_16.xlsx | GBP | 6,339.10 | 6,688.04 | 7,820.03 | 2,773.25 | 2,773.25 |
| output/m5_expanded/CA_1_2015-12-28.xlsx | USD | 496.87 | 496.87 | 459.05 | 338.03 | 338.03 |
| output/m5_expanded/CA_1_2016-02-22.xlsx | USD | 628.92 | 628.92 | 842.83 | 286.46 | 286.46 |
| output/m5_expanded/CA_1_2016-05-16.xlsx | USD | 332.90 | 332.90 | 432.54 | 257.27 | 257.27 |
| output/m5_expanded/TX_1_2015-12-28.xlsx | USD | 208.84 | 208.84 | 208.94 | 227.61 | 227.61 |
| output/m5_expanded/TX_1_2016-02-22.xlsx | USD | 341.05 | 341.05 | 375.92 | 293.72 | 293.72 |
| output/m5_expanded/TX_1_2016-05-16.xlsx | USD | 246.99 | 246.99 | 406.43 | 217.92 | 217.92 |
| output/m5_expanded/WI_1_2015-12-28.xlsx | USD | 190.30 | 190.30 | 183.35 | 174.11 | 183.35 |
| output/m5_expanded/WI_1_2016-02-22.xlsx | USD | 198.15 | 198.15 | 256.50 | 170.78 | 170.78 |
| output/m5_expanded/WI_1_2016-05-16.xlsx | USD | 149.57 | 149.57 | 155.06 | 178.64 | 155.06 |
| outputs/stockzero_regional_samples/m5_CA_1.xlsx | USD | 194.04 | 194.04 | 258.82 | 155.08 | 258.82 |
| outputs/stockzero_regional_samples/m5_TX_1.xlsx | USD | 140.91 | 140.91 | 189.00 | 133.15 | 133.15 |
| outputs/stockzero_regional_samples/m5_WI_1.xlsx | USD | 65.70 | 65.70 | 73.28 | 40.10 | 73.28 |

Synthetic median MAE fell from 11.48 to 9.53 units; M5 20-SKU median MAE fell from 26.40 to 23.52 units. These point-forecast improvements coexist with worse neural tail costs on many real-data windows. A P99 target and a median are different decisions.

### Partial-stockout stress

One positive-sales week per synthetic SKU was reduced to 35% of true demand and flagged; original stockout annotations were retained. This creates 193 supplied flags, including 40 positive-sales partial stockouts. Both engines matched all supplied annotations to truth; this validates flag plumbing, **not automatic stockout detection**. True demand remained test-only and unchanged.

| Same generated stress input | Simulated weekly cost USD | Runtime seconds | Sampled peak RSS MiB |
|---|---:|---:|---:|
| baseline | 5,655.31 | 56.49 | 1,161.20 |
| revised_all | 5,890.98 | 277.07 | 1,157.50 |

The revised stress model cost **4.17% more** than the old model (USD5,890.98 versus USD5,655.31), despite passing integration checks. It still beat the four-week baseline (USD7,012.60) and matched historical quantile (USD6,082.27). This is an unresolved predictive limitation, not a formula pass presented as a model win.

### Runtime and verification

| Phase | Workbooks | Runtime seconds, sum of runs | Maximum sampled RSS MiB |
|---|---:|---:|---:|
| baseline | 16 | 489.05 | 1,182.30 |
| precision_only | 3 | 123.59 | 1,163.50 |
| revised_all | 16 | 953.67 | 1,119.40 |
| selected_policy | 16 | 514.67 | 963.20 |

The selector timing is additional to the revised model run: it reuses immutable raw forecasts and fits only the earlier-window comparison models. Extra direct-horizon models explain much of the longer revised runtime. No concurrent neural jobs were run.

- Latest deterministic suite: **99 tests passed**; syntax compilation and `git diff --check` also passed.
- Original baseline versus saved historical metrics differed by at most 0.000261 currency units; saved artifacts lacked full input/code provenance, so fresh frozen controls are authoritative.
- LibreOffice selected_policy: 16 workbooks, 740 recalculated quantity/value formulas; 0 errors. Checks compare cached outputs independently with inventory-position arithmetic. Insignificant decimal serialization drift is reported separately.
- LibreOffice historical: 23 workbooks, 1200 recalculated quantity/value formulas; 0 errors. Checks compare cached outputs independently with inventory-position arithmetic. Insignificant decimal serialization drift is reported separately.

### Revised closed-loop synthetic diagnostic

| Policy | Proxy cost USD | Immediate fill rate | Lost units | Ending stock | Outstanding units |
|---|---:|---:|---:|---:|---:|
| lead_only | 98,943.39 | 80.25% | 4,698.00 | 5,363.00 | 4,199.00 |
| lead_plus_review | 83,689.55 | 86.98% | 3,098.00 | 10,743.00 | 3,936.00 |
| baseline_review | 79,675.21 | 86.85% | 3,129.00 | 5,406.00 | 6,161.00 |

Here `baseline_review` uses historical cumulative-demand quantiles with the same lead-plus-review horizon. The neural review policy achieved only 0.13 percentage points more immediate fill while costing USD4,014.34 more under this proxy objective and ending with substantially more stock. Its better synthetic weekly target score therefore did not translate into a better closed-loop cost. Terminal state is unvalued, so this remains a short diagnostic rather than a policy-profit conclusion.

Runtime 180.70s; sampled peak RSS 1218.4 MiB. Synthetic true demand; lost sales, no backlog; weekly ordering before current demand, orders arrive at start of t+lead weeks; review protection lead+1; initial on-hand from economics and zero initial pipeline; own fulfilled current sales and known simulated stockout flags feed each policy; models fit before holdout and remain frozen; single-period critical ratio is a policy heuristic, not proven multi-period optimal; shortage proxy charged once per lost unit, ending-stock holding per week, no terminal liquidation.

The representation-cache run was stopped after two horizon cases (269.04s) because repeated prediction was slow; it is recorded as incomplete, with no policy-result claim. The complete full-cache run above stayed below the same 1,400 MiB guard. The app/model default remains cache disabled.

### Final CLI and export integration

The current CLI ran the optional prior policy end to end on the original 10-SKU CA workbook: 36.96s, 733.1 MiB sampled peak RSS, 80 reconciled test rows and 20 valid PO formulas. Its weekly score matched the separately frozen policy-application result. LibreOffice recalculated these extra 20 formulas with no errors. Current engine hash: `f7d993a6d83af3d78c3669f456e31c7d05916d2481df0225349bf682550c297c`.

This run also detected **40/2,000 backtest and 19/250 live cross-horizon quantile crossings** in the separate neural models. Those are now reported in metrics and the UI; probability quantiles within each horizon are monotone. No silent clipping or guaranteed joint uncertainty is claimed. The prior policy chose the empirical three-week live target for this case. General cross-horizon reconciliation remains a forecasting limitation for Phase 2, not a passed coherence guarantee.
<!-- RESULTS_END -->

## What was tested

The frozen inventory contains **40 existing Excel files**: 16 canonical engine inputs, 23 historical purchase orders and one raw UCI transaction workbook. The raw workbook was processed through the corrected adapter; generated purchase orders were audited as outputs, not incorrectly fed into the demand engine.

The 16 scenarios are one 40-SKU synthetic workbook, three 40-SKU UCI windows, nine 20-SKU M5 region/window scenarios and three earlier 10-SKU M5 regional samples. M5 cohorts overlap; windows share products and periods. These are not 16 independent datasets, and USD/GBP costs must not be combined. Each engine phase scores 2,960 SKU-weeks and exports 370 SKU orders with 740 quantity/value formulas.

1. **Original baseline:** original workbook snapshots and frozen old code; reproduces earlier results before comparing changes.
2. **Precision-only UCI control:** frozen old engine on corrected economics, with identical sales, SKUs, names, lead times and on-hand stock. This separates the accounting correction from modeling changes.
3. **Revised engine:** corrected UCI inputs, retained unverified zeros, causal SKU-local features, direct cumulative horizon models and weekly-review protection.
4. **Optional prior selector:** reuse immutable revised predictions and fit additional models only on an earlier calibration window. One method per horizon is selected before holdout, then held fixed. These scenarios were already inspected during development: even a leakage-free implementation is not an independent, untouched validation of the selector design.

## Implemented corrections

| Problem | Correction and check |
|---|---|
| UCI holding costs rounded to zero | Preserve internal price, margin and holding-cost precision. The three corrected inputs have zero zero-holding-cost products, replacing 19/17/15 respectively. Excel display rounding does not change evaluation inputs. |
| Ambiguous zeros became large pooled inputs | Unverified zeros remain sales by default; the zero-run heuristic is opt-in. Known full/partial stockouts mask training labels and history. Missing features use only that SKU's past values with raw-sales and missingness indicators. Future perturbation tests check causality. |
| Unsupported square-root demand scaling | Live orders and migrated diagnostics use models of complete consecutive cumulative demand over `H = lead + review`. The default review interval is one week. Label ends precede fit cutoffs; censored blocks are excluded without joining calendar gaps. |
| Weak four-observation normal comparator | Keep it for historical comparison and add a 52-week empirical cumulative-demand quantile with identical availability information. The inverse ECDF minimizes empirical linear shortage/overage loss; it does not guarantee future service. |
| Median accuracy confused with tail/policy performance | Report point MAE/WAPE/bias separately from quantile pinball loss, strict/inclusive coverage and target-cost components. Coverage of overlapping cumulative origins is not fill rate. |
| Model tails used automatically despite weak evidence | Offer explicit model/empirical target choices and an optional earlier-window selector. Preserve original neural predictions and selected targets in Excel. The selector remains experimental and is not the default. |
| Invalid outputs could enter formulas | Reject non-finite/crossing probability quantiles and overflowing costs; zero shortage penalty selects zero. Report unsupported probability endpoints and cross-horizon inconsistencies rather than silently claiming calibrated demand. |
| Backlog shipments contaminated demand feedback | Closed-loop diagnostic now uses its own current fulfilled sales and known simulated shortage flags in explicit lost-sales mode. Separate backlog/lost-sales behavior and ledger costs have deterministic tests. |

The original next-week PO alignment and pre-holdout UCI SKU/price selection remain covered by regression tests. Historical results were preserved in `output/retest_20261205/inputs_original`, `baseline` and `saved_metrics`; revised/control results have separate directories.

## Research and the Phase 2 file

[Bruzda's multistep quantile study](https://link.springer.com/article/10.1007/s10100-018-0591-2) defines protection demand as a sum of consecutive periods over lead plus review, and identifies Gaussianity, stationarity and independence assumptions behind square-root scaling. This supports direct cumulative labels and historical demand blocks. Its single-period critical-ratio derivation does not prove an optimal multi-period lost-sales policy.

[Forecasting: Principles and Practice](https://otexts.com/fpp3/toolbox.html) supports simple benchmarks and chronological evaluation. StockZero therefore compares the model with empirical quantiles and restricts selector fits/decisions to the period before test. Parameters were not tuned to make these reused holdouts win; new external data is still needed.

Reviewed `/home/arun/Downloads/StockZero_Phase_2_Implementation_Plan.md`. Its useful recommendations align with the changes above: explicit data semantics, censored positive sales, direct horizons, prior validation and feature flags. Its repository baseline describes remote Phase 1 code and must not be mistaken for the current uncommitted implementation. Its supplier MOQ/pack/UOM constraints, dated PO/receipt ledger, forecast-only ingestion, multiple locations, terminal accounting, budget optimization and pilot gates remain a separate Phase 2 scope; this task does not implement or certify them.

The plan's native `TabICLForecaster` proposal is a research candidate. Version 2.2.0 contains that interface, but its optional `statsmodels`/`matplotlib` dependencies are not installed in this locked environment. [The official tutorial](https://tabicl.readthedocs.io/en/latest/tutorials/time_series_forecasting.html) also says its newer interface has not been evaluated on a large public benchmark. No dependency upgrade or untested model replacement was made.

## Remaining limits

- Forecasting remains unreliable for some products and periods, especially extreme tails. More than 99% requested coverage with roughly 52 historical weeks has little independent tail evidence. The shared 100:1 shortage/holding ratio in UCI/M5 is an assumption, explaining their nearly identical P99.01 targets.
- Known stockout flags indicate censoring, not the amount of lost demand. Without availability records, real-data scores evaluate observed sales. Excluding censored targets cannot reconstruct missing demand.
- The weekly objective is `cu * max(demand-target, 0) + co * max(target-demand, 0)`. It assumes each target is available that week; it is not the exported PO's realized profit. Direct cumulative coverage is a separate diagnostic.
- Sample inventory is hypothetical/stale; aggregate open orders have no arrival dates. Live quantity arithmetic assumes current stock and all counted orders arrive in time. Supplier constraints, taxes, freight and hard capacity are not enforced by Phase 1.
- Closed-loop simulations still use hypothetical initialization, fixed weekly lead times and proxy costs. Ending stock/pipeline are reported but not economically settled; there is no real operational savings claim.
- New methods remain reviewable options. The simple prior selector can lose after a shift and must not be promoted merely because its pooled public-data costs improve.

## Reproduction and artifacts

All model runs use CPU PyTorch 2.15.0+cpu, TabICL 2.2.0, NumPy 2.5.5, pandas 3.1.1, openpyxl 3.1.5, DuckDB 2.0.1, scikit-learn 1.9.1 and psutil 7.2.2 with four estimators, cache disabled, batch size one and one computation thread. Python is 3.14.4. Checkpoint: `tabicl-regressor-v2-20260212.ckpt`, SHA-256 `0db9cb538f114e79026bf08f45f41ad8dd7ad2de2aaca9a5ca8cd3bd9748ae7a`.

Per-process monitors stop at 1,400 MiB RSS or below 250 MiB machine-available memory. Observed peaks are workload-specific, not an 8 GB capacity guarantee. The original baseline engine hash is `6441ed4d8a750b0d7fcaeb4a4ba6730f7ac4053b2f1e0ba8d72f77aada54a2fa`; the raw revised engine is frozen as `0800904041c408ad501513c6b6869dfcd27cee4b4771ece1a6488b5b53b4d2c5`. Subsequent UI/policy-selection/validation guards are separately tested and snapshotted; the main raw forecast table refers to that frozen revised engine.

- [Full generated comparison](output/retest_20261205/COMPARISON.md), [machine-readable table](output/retest_20261205/comparison.csv).
- Phase `runs.json` manifests include frozen code, input, truth-sidecar, checkpoint and artifact hashes plus package/runtime/RSS evidence.
- [Rerun harness](tools/retest_workbooks.py), [prior-policy evaluation](tools/apply_validated_policy.py), [partial-stockout stress](tools/test_partial_stockouts.py), [LibreOffice verification](tools/verify_excel_recalculation.py).

Commands (study inputs/checkpoint must exist locally):

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/python tools/summarize_retests.py
.venv/bin/python tools/apply_validated_policy.py --phase selected_policy_followup
.venv/bin/python tools/test_partial_stockouts.py --run
.venv/bin/python tools/verify_excel_recalculation.py --phase selected_policy
```

Large datasets, generated orders, checkpoints and `.venv` remain ignored by Git. The report and code contain no bundled model weights or virtual environment.
