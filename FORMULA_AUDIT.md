# StockZero flow and formula audit

Historical audit: the findings below describe commit `2a60e57` before remediation. See [RETEST_RESULTS.md](RETEST_RESULTS.md) for corrections, controlled reruns, and failures that remain. The old flow, defaults and UCI costs below are not current results.

Audit date: 2026-12-05. Reviewed commit `2a60e57` and the installed TabICL package. This is a diagnostic review; no forecasting, adapter, or purchase-order implementation was changed. The existing 39 tests pass. Independent checks reconciled all 1,440 saved M5 product-weeks and 360 exported order/value formulas from nine workbooks. Passing those checks establishes arithmetic consistency, not the validity of the forecasting or inventory assumptions.

## Current flow

```mermaid
flowchart TD
    A[Weekly workbook or prepared sample] --> B[Map sheets and columns in app]
    B --> C[Validate dates, weekly grid, SKU keys and economics]
    C --> D[Mask known or suspected stockouts]
    D --> E[Build causal lags and rolling statistics]
    E --> F[Fit pooled TabICL before holdout]
    F --> G[Predict one-week holdout quantiles]
    G --> H[Select cost-ratio quantile and score weekly targets]
    E --> I[Refit using all available historical weeks]
    I --> J[Predict latest historical week plus seven days]
    J --> K[Approximate multi-week stock target]
    K --> L[Subtract inventory position and round order up]
    L --> M[Export purchase order and backtest sheets]
```

The command-line engine reads the canonical sheets directly. The app first maps an uploaded workbook into those sheets. The backtest is a fixed-cutoff model with weekly features updated from recorded history; it is not refitted after every holdout week. A separate model is fitted to all historical data for the live next-week prediction. The old in-sample purchase-order date bug is fixed: next rows are dated latest week plus seven days.

## Formula inventory

Let `D` be weekly scoring demand, `S` a stock target, `cu` the shortage penalty per unit and `co` the weekly excess-unit cost. `q(a)` is the model quantile at probability `a`, `L` lead time, `R` review interval, and `H=L+R` the protection period for the weekly order-up-to timing used by the simulator.

| Calculation | Implementation | Audit result |
|---|---|---|
| Weekly aggregation | Sum cleaned daily/transaction units into complete Monday–Sunday weeks | M5/UCI aggregation and pre-holdout selection inspected; zeros do not establish availability. |
| Lag k | Historical masked sales at `t-k`, using only history before t | Correct chronological alignment. |
| Four/twelve-week average | Mean of the available unmasked values in the last 4/12 calendar observations | Correct arithmetic; masking changes the denominator and may erase a genuine demand decline. |
| Twelve-week standard deviation | Sample standard deviation, denominator `n-1`, of unmasked values | Correct arithmetic; NaN if insufficient values. |
| Calendar seasonality | `sin(2*pi*ISO_week/52)`, `cos(2*pi*ISO_week/52)` | Useful approximation; ISO week 53 wraps onto week 1. Not the main demonstrated failure. |
| Critical ratio | `a=cu/(cu+co)`, clipped to `[.001,.999]` | Correct minimizer quantile for the stated one-period linear loss; depends entirely on cost assumptions. |
| Model target | Linear interpolation of predicted quantiles at `a` | Correct quantile selection; the median index is explicitly found from the grid. |
| Simple baseline | `max(0,mean(last4)+Phi_inverse(a)*sample_std(last4))` | Correct plug-in normal expression; four samples give a weak tail estimate and stockout processing differs from the model. |
| Weekly cost | `cu*max(D-S,0)+co*max(S-D,0)` | Correct asymmetric one-period loss; it does not model deliveries or stock evolution. |
| Reported coverage | Fraction of `D<=q(a)` | Correct empirical count; not fill rate. Discrete ties can make correct quantiles cover more than their nominal probability. |
| Multi-week target | `max(0,H*q(.5)+sqrt(H)*(q(a)-q(.5)))` | Exact at H=1; generally unsupported for skewed, intermittent, changing or dependent multi-week demand. |
| Inventory position | `on_hand+open_orders-backorders` | Correct algebra if inventory inputs are current and open orders arrive when needed. No arrival dates are accepted. |
| Excel order quantity | `MAX(0,ROUNDUP(target-on_hand-open_orders+backorders,0))` | Correct nonnegative integer order-up-to calculation. |
| Excel purchase value | `order_quantity*unit_cost` | Correct; excludes taxes, freight, pack sizes and other unprovided constraints. |
| Currency | Display labels and number formats | Does not convert amounts; correctly disclosed. |
| Synthetic calibration offset | Calibration-period quantile of `actual-predicted_q(a)` | Arithmetic correct; pooled additive adjustment is exploratory, not guaranteed time-series calibration. |
| Pinball loss in calibration diagnostic | Mean of `max(a*error,(a-1)*error)` | Correct quantile loss. The main engine reports coverage but does not report this diagnostic. |

Implementation: [engine](2_stockzero_engine.py), [workbook mapper](workbook_import.py), [date parser](date_parsing.py), [currencies](currencies.py), [calibration diagnostic](calibration_validation.py).

## Confirmed issues and causes

### 1. UCI rounds small holding costs to zero

[The UCI adapter](3_prepare_uci_retail.py) computes `round(price*.40*.015,2)` before evaluation. For a selling price of GBP0.50, assumed weekly holding cost is GBP0.003; rounding makes it zero. A positive shortage penalty and zero overage cost produce a raw critical ratio of one, capped by the engine to .999. Overstock then incurs no holding penalty in the reported objective.

| Existing workbook | Products | Zero holding costs / capped critical ratios |
|---|---:|---:|
| Latest UCI window | 40 | 19 |
| Offset eight weeks | 40 | 17 |
| Offset sixteen weeks | 40 | 15 |

This is an actual calculation bug. Preserve internal cost precision, use Excel number formats for display rounding, regenerate the UCI samples, and rerun their results. Previously reported UCI costs are not evidence for the corrected economics. The independent M5 results do not have this rounding bug.

### 2. M5 assumptions request approximately P99 for every product

[M5 sample economics](tools/prepare_m5_folds.py) set `cu=.60*price` and `co=.40*.015*price=.006*price`. Therefore:

`a=.60/(.60+.006)=.990099`, and `cu/co=100`.

Selling price cancels. The same 99.01% quantile is selected for every product, irrespective of its actual inventory economics. This is a consequence of the assumptions, not an incorrect division or clipping error.

The saved California example `FOODS_3_702`, holdout beginning 2016-01-04, demonstrates where the large target originates:

| Eight-week mean | Units |
|---|---:|
| Recorded sales | 48.75 |
| Model median | 61.11 |
| Model selected upper target | 463.47 |
| Cost-aware baseline target | 84.94 |

The 463 figure is a tail stock target, not the median forecast. This product's model cost was USD59.32, entirely excess-stock cost, against USD5.18 for the baseline. The model's median was somewhat high, but the extreme selected tail accounts for most of the gap. Do not describe this as a 463-unit point forecast.

The nine M5 folds reconcile as follows:

| Simulated loss component (USD) | Baseline | StockZero |
|---|---:|---:|
| Shortage penalties | 4,226.56 | 152.39 |
| Excess-stock penalties | 1,026.18 | 2,641.20 |
| Total | 5,252.74 | 2,793.59 |

The aggregate improvement trades USD4,074.16 fewer shortage penalties for USD1,615.01 more excess-stock penalties under a 100:1 cost ratio. The model loses 99 of 180 product-fold comparisons and wins 81; there are no ties within the audit tolerance. These results do not establish actual savings or that StockZero is preferable under different economics.

Point-forecast diagnostics from those same 1,440 rows give a different view:

| Observed-sales diagnostic | StockZero median | Raw causal four-week average |
|---|---:|---:|
| Mean absolute error, units | 26.40 | 27.85 |
| WAPE, sum of absolute error / sum of recorded demand | 20.51% | 21.64% |
| Mean prediction minus actual, units | +5.33 | -0.39 |

The median's approximately 5.2% lower MAE is distinct from the 46.8% lower simulated inventory loss. The cost result must not be described as 46.8% better forecasting accuracy.

### 3. Stockout masking feeds pooled mean imputation

Without supplied flags, [the heuristic](2_stockzero_engine.py) masks zeros when they occur next to another zero and the preceding eight-week mean is at least ten. That can be appropriate for censored sales but can also erase genuine low demand, product exits or missing reporting. M5 has no availability record to resolve the ambiguity.

For CA product `FOODS_3_541` before the 2015-11-09 origin, the last four observed values were `[0,0,0,0]`. Several masked lags and the four-week mean became NaN. The installed TabICL numeric encoder uses a training-wide `SimpleImputer(strategy='mean',add_indicator=False)`. Its imputed lag-one and four-week-mean inputs for this product were approximately 187.23 and 186.13, pooled across all products. The saved prediction at that origin was a median of about 115.31 and selected target of 391.60.

Those transformed input values were verified by fitting and applying the actual installed numeric encoder without fitting a neural model. They demonstrate an input representation problem: unavailable recent history can look like a large typical pooled value with no explicit missingness feature. They do not by themselves quantify how much of the neural prediction is attributable to imputation.

The encoder source is installed locally under `tabicl/_sklearn/preprocessing.py` (imputer construction near line104), and the pooled target scaler is in `tabicl/_sklearn/regressor.py` near line418. Global target scaling is not a formula bug, but may interact with very different product scales. Test SKU-local, training-only scaling/imputation and explicit raw-sales, censoring, missing-count and recency features through chronological ablations. Do not replace ambiguous zeros with invented demand.

### 4. Multi-week aggregation is not generally a demand quantile

[The protection target](2_stockzero_engine.py) uses the next week's median as if it were each future week's mean and scales its one-week tail distance by square root of the horizon. Independence alone does not justify this expression. It additionally needs Normal-like distribution shape, stable location/variability, median approximately equal to mean, and no cross-week covariance.

An exact counterexample uses independent weekly demand with probability .9 of zero and .1 of 100. Both the median and lower 90th quantile are zero. For four weeks the implemented formula returns target zero, whose actual cumulative coverage is `.9**4=.6561`, far below 90%. The correct four-week 90th quantile is 100. A deterministic future sequence `[10,20,30]` similarly has cumulative demand60; repeating next week's median10 produces a target30.

For a Normal model with potentially different weekly means and known covariances, the relevant form is `sum(mu_k)+z(a)*sqrt(sum(variances)+2*sum(pairwise_covariances))`. For skewed/intermittent data, direct horizon-specific quantiles or joint future-demand paths are preferable candidates. They need their own chronological validation.

### 5. Default horizon does not match weekly order-up-to timing

The app's weekly-review checkbox is off by default; the engine defaults to `R=0` and `H=L`. The actual [inventory simulator](inventory_simulation.py) reviews/orders before weekly demand and receives an order at the start of week `t+L`. For this weekly periodic-review ordering policy, protection is over `L+1` weeks, as explained in [MIT's supply-chain course summary](https://ocw.mit.edu/courses/15-763j-manufacturing-system-and-supply-chain-design-spring-2005/e1800430fdccaf618b22bd551fc00fac_summary.pdf).

Verified deterministic case: demand10 per week, lead1, initial stock10, six weeks, shortage penalty5/unit, zero holding cost:

| Target convention | Target | Immediately fulfilled across six weeks | Ending backlog | Proxy cost |
|---|---:|---|---:|---:|
| Current default H=L | 10 | 10,0,0,0,0,0 | 10 | 250 |
| Weekly-review H=L+1 | 20 | 10,10,10,10,10,10 | 0 | 0 |

With a target10 the model replenishes too late to clear the previous backlog and fulfill the new demand immediately. This is a policy-timing fault independent of forecast error. It affects operational order simulations, not the existing one-week stock-target cost totals. A continuous-review reorder-point policy would need a distinct trigger and order-size definition; it is not interchangeable with the current periodic order-up-to calculation.

The cumulative diagnostic also always uses `L`, even when the exported PO uses `L+1`. Its coverage can therefore describe a different target from the one exported. Align forecast horizon, decision timing, diagnostic horizon, and UI setting.

### 6. The reported score is not a test of the exported order

The weekly loss treats each forecast stock target as freely available that week. It does not subtract current inventory, simulate replenishment arrival, carry excess stock, maintain a pipeline or apply the exported integer order rounding. The Excel order formula is correct, but the main backtest does not validate its resulting orders.

Sample economics also do not provide a current operational snapshot. M5 on-hand is assumed from the four weeks before the holdout, yet the live sample PO is dated after eight holdout weeks. UCI on-hand and lead time are randomly assumed. These choices do not affect the weekly target score but make the sample PO hypothetical.

### 7. Baseline comparison is limited

The model masks censored history while the baseline uses raw last-four sales. Supplied stockout flags therefore do not benefit both methods equally. Keep the raw spreadsheet comparator if useful, but add simple baselines with the same censoring inputs and evaluate them with the same loss and horizons.

Only four observations estimate a normal tail. In the M5 experiment the nominal 99.01% target achieved approximately 90.69% coverage for the baseline and 99.58% for the model, so their actual operating points differ. This is not proof that either is calibrated for true demand. Competitive simple baselines need longer/selected windows and parameter-uncertainty handling selected before final evaluation. Do not tune them using these already inspected holdouts.

The 52-week feature warm-up also leaves only 36 potential training targets per product from the 88-week pre-holdout histories, fewer after masking. Supporting P99 decisions with such limited per-product target history deserves separate testing.

### 8. Operational diagnostics use proxy economics and shipment histories

The simulator correctly conserves its on-hand inventory, pipeline and backlog, but every unfilled unit becomes a backorder while its margin is charged once as a penalty. If the customer later receives it, that penalty is not literally lost profit; it must be an explicit delay/goodwill cost. Separate lost-sales and backorder cases before interpreting financial results.

[The closed-loop diagnostic](validate_closed_loop.py) appends `fulfilled+filled_backorders` to future features. For request demand `[10,0]`, zero starting stock, lead1, and target20, this produces shipment history `[0,10]`. That can represent shipments, but cannot be interpreted as contemporaneous order demand. Catch-up deliveries can create artificial demand spikes. Known simulated stockout flags should be passed to feature construction rather than relying only on zero-run detection.

The short simulations start with arbitrary stock and no warmed-up pipeline and do not economically settle final inventory, backlog and open orders. They are diagnostic, not a complete business profit calculation.

### 9. Validation gaps and coverage interpretation

- The synthetic generator only starts artificial stockouts well before the end. Its default final-eight-week holdout has zero injected stockouts; the preceding two eight-week windows have one and seven. A clean tail holdout cannot demonstrate holdout stockout robustness.
- The saved FreshRetail diagnostic contains 534 annotated partial-stockout weeks out of 600, all with positive weekly sales, and zero heuristic detections. Its sales are normalized, not original units; this is a structural limitation demonstration, not a representative detector accuracy estimate.
- Coverage alone does not establish quantile bias with discrete demand. A correct median of zero for demand having probability .7 at zero can have 70% `D<=median` coverage. Add `D<q`, ties and pinball loss, with temporal/product breakdowns.
- The app uploads only a workbook to a temporary canonical filename. Unlike a CLI run beside the named synthetic ground-truth sidecar, it cannot automatically score that workbook against uncensored synthetic truth. Its observed-sales caption is appropriate; those two execution paths should not be compared as the same evaluation target.
- The separate policy-validation residual correction uses prior true synthetic demand, an oracle unavailable to real users; those adjusted quantiles are not used by its raw policy targets. The deployable observed-sales calibration experiment remains disabled. Eight calibration weeks cannot establish P99 behavior for an individual product.

## Chronology and arithmetic checks that passed

- Input dates/keys, complete weekly grid, duplicate rejection, and nonnegative finite economics were inspected; ambiguous text dates require an explicit order.
- Features at origin t use only values before t. Training labels are filtered using a separately built pre-cutoff panel. The original future-label leak was not found in the current implementation.
- Installed TabICL source uses training-fitted sklearn transforms and restricts relevant embedding/attention keys to the training context; no cross-test-row future-feature leakage was found by source inspection. No numerical batch-invariance neural experiment was performed.
- Next-week construction uses latest historical date plus seven days.
- All nine M5 backtest workbooks independently reconciled against their economics: worst cost-total numerical difference was below `4e-13` USD.
- All 360 order/value formula expressions across those nine workbooks matched the expected row references. This was a read-only formula audit, not a new native Excel/LibreOffice recalculation or render.
- The existing automated suite passed 39 tests. No full model rerun was performed for this audit; the saved outputs were independently recomputed. Formula counterexamples ran against the actual protection-target and inventory-simulation functions.

## Recommended correction order

1. Preserve cost precision in the UCI adapter; regenerate and rerun its examples before retaining old cost claims.
2. Define actual review cadence, lost-sales/backorder semantics and pipeline timing. Make the PO horizon and cumulative diagnostic match that policy, and date inventory snapshots.
3. Replace the unsupported cumulative-quantile shortcut with a validated horizon-specific method. Retain a clearly labeled approximation only if its limitations are accepted.
4. Add explicit censoring/raw-history features and test training-only local imputation/scaling. Measure behavior around genuine zeros, stockouts and demand shifts separately.
5. Compare equally informed simple baselines across cost ratios, achieved service levels and chronological windows; include pinball loss and SKU-level outcomes.
6. Re-evaluate the resulting order policy with warm-up, dated receipts and terminal accounting on later or independent data. Do not auto-select or calibrate from a window that is also being used as the final test.

The current aggregate result shows that expensive modeled shortages can be reduced by holding more stock. It does not establish consistently accurate per-product tails or a reliable operational purchase-order policy.
