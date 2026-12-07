# Forecast comparison and integration evidence

7 December 2026. The canonical forecast interface now exposes statistical methods and three explicit local CPU neural methods. No model default is promoted by this experiment. The original weekly engine remains supported. Results describe recorded sales or synthetic demand, not actual customer savings.

## Common contract and eligibility

`tabicl_regression` pools strictly historical native-horizon regression rows with origin-specific scaling. `tabicl_native` uses the installed TabICL 2.2.0 `TabICLForecaster`. Both provide model marginal forecasts plus an explicitly experimental historical rank dependence template for planning. `tabicl_direct` predicts cumulative totals and reconciles their nondecreasing envelope; it has no identified joint paths and is **diagnostic only**, blocked by the planner. Manual, last, mean4, SES, SBA, TSB, seasonal, empirical and prior-selection modes remain available. Ineligibility never silently changes the selected method; an explicit statistical fallback is optional.

Forecast-only use needs no invented economics. D/W/MS native calendars, exact product/location keys, missing/censored masks, future origins, explicit local checkpoint metadata, sequential model lifetimes, CPU settings and resource guards use the shared interface. Monthly/native missingness contracts are deterministic adapter tests; they are not evidence of broad monthly neural accuracy.

Checkpoint: `tabicl-regressor-v2-20260212.ckpt`, SHA256 `0db9cb538f114e79026bf08f45f41ad8dd7ad2de2aaca9a5ca8cd3bd9748ae7a`; TabICL 2.2.0, torch 2.15.0+cpu. Regression training is bounded to 512 rows by default, four estimators, one job/batch, cache disabled. Models never auto-download in the canonical workflow. The native extras are pinned separately in [requirements-forecast-lock.txt](requirements-forecast-lock.txt).

[The official tutorial](https://tabicl.readthedocs.io/en/latest/tutorials/time_series_forecasting.html) describes the native interface as newer, without broad public benchmark validation. We verified the installed API rather than assuming API availability established better accuracy. [The original Schaake-shuffle paper](https://journals.ametsoc.org/view/journals/hydr/5/1/1525-7541_2004_005_0243_tssamf_2_0_co_2.xml) motivates historical rank dependence; adapting it to retail is an experimental modeling assumption, not a retail service guarantee.

## Six-pattern chronological regression experiment

Six independent seeded generators: stable, seasonal, intermittent, declining, spikes and persistent regimes; 240 weekly observations each. Development origins 112/116, empirical-only calibration origins 160..198 step2, validation 212/216, final origins 232/236, H=4. Methods and settings were frozen, with no winner selection. A displayed-point defect and excessive training work were discovered during the first run; corrected results were rerun. Consequently this is **regression evidence after development exposure**, not an untouched promotion test.

All methods scored the same 48 point rows. Coverage/pinball below use 12 cumulative H4 targets at P90. Synthetic cost units in the raw output are a one-period newsvendor proxy with cu9/co1; they do not measure purchase-policy profit. Runtime includes all 12 series-origin calls per method in the common process.

| Method | MAE | WAPE | MASE | Bias | H4 P90 coverage | H4 P90 pinball | Seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| empirical | 5.247 | 0.478 | 0.934 | 2.039 | 1.000 | 3.258 | 0.29 |
| last | 4.021 | 0.366 | 0.727 | 0.771 | 1.000 | 1.850 | 0.29 |
| mean4 | 5.552 | 0.506 | 0.976 | 3.417 | 1.000 | 3.327 | 0.31 |
| ses | 5.917 | 0.539 | 1.039 | 3.323 | 1.000 | 3.910 | 0.36 |
| sba | 5.684 | 0.518 | 0.998 | 2.583 | 1.000 | 3.902 | 0.32 |
| tsb | 5.935 | 0.541 | 1.042 | 3.337 | 1.000 | 3.905 | 0.34 |
| seasonal | 5.917 | 0.539 | 1.046 | 2.500 | 0.583 | 5.417 | 0.28 |
| auto | 6.113 | 0.557 | 1.062 | 3.814 | 0.833 | 5.019 | 1.92 |
| tabicl_regression | 4.117 | 0.375 | 0.736 | 1.759 | 1.000 | 2.403 | 75.46 |
| tabicl_native | 4.749 | 0.433 | 0.828 | 1.589 | 1.000 | 2.742 | 38.20 |
| tabicl_direct | 4.148 | 0.378 | 0.736 | 1.827 | 0.917 | 2.495 | 66.66 |
| empirical_adjusted | 5.227 | 0.476 | 0.913 | 1.700 | 0.917 | 3.135 | 0.67 |

Per-pattern MAE over two origins and four horizons:

| Pattern | Empirical | Last | Mean4 | Regression | Native | Direct diagnostic |
|---|---:|---:|---:|---:|---:|---:|
| stable | 3.089 | 2.750 | 2.750 | 2.839 | 4.003 | 2.683 |
| seasonal | 4.604 | 5.750 | 8.125 | 6.115 | 3.919 | 5.397 |
| intermittent | 4.067 | 5.000 | 4.562 | 4.402 | 4.017 | 4.407 |
| declining | 2.676 | 1.375 | 1.438 | 1.138 | 1.231 | 1.210 |
| spikes | 3.647 | 3.625 | 3.312 | 3.397 | 3.618 | 3.453 |
| persistent | 13.399 | 5.625 | 13.125 | 6.808 | 11.706 | 7.738 |

## New public-data holdout

Source: [Dingdong-Inc FreshRetailNet-50K](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K), CC BY 4.0, [paper](https://arxiv.org/abs/2505.16319). Pinned source revision `c374e85`, train parquet SHA256 `6706832db892bbae4969c19d87e07975d2543d2ba7d7d4756360654785de5a3d`. A protocol was saved before evaluating: first ten store/product pairs in file order, first60 days development, next15 calibration, last15 final, H3. No outcome-based product selection or final-test tuning. Final origins June11/17/23, 2024. The 900 daily rows contain 551 stockout-annotated days, conservatively masked in their entirety. These annotations are availability evidence, not known lost demand.

Published quantities are globally normalized sales. Multiplication by10 converts the supplied one-decimal values to exact integer **normalized quanta**; these are not physical purchasing units. No inventory, prices, costs, supplier terms or savings were invented. Only complete uncensored target observations are scored. Five calibration origins cannot establish extreme-tail support, so no public calibration was fitted.

Eligibility differs: neural joint paths require eight complete historical dependence blocks and at least24 usable observations; SBA/TSB need a complete uncensored timing calendar, and seasonal needs two complete seasonal cycles. Compare each method against empirical on its own **paired intersecting rows**, not different cohort averages.

| Method | Paired point rows | Method MAE | Empirical MAE on same rows | Ineligible series-origins |
|---|---:|---:|---:|---:|
| empirical | 46 | 6.116 | 6.116 | 0 |
| last | 46 | 9.457 | 6.116 | 0 |
| mean4 | 46 | 6.757 | 6.116 | 0 |
| ses | 46 | 6.747 | 6.116 | 0 |
| sba | 0 | undefined | undefined | 30 |
| tsb | 0 | undefined | undefined | 30 |
| seasonal | 0 | undefined | undefined | 30 |
| auto | 46 | 5.951 | 6.116 | 0 |
| tabicl_regression | 26 | 9.518 | 7.511 | 20 |
| tabicl_native | 26 | 9.237 | 7.511 | 20 |
| tabicl_direct | 39 | 6.382 | 6.009 | 9 |

The neural methods lose to empirical on their comparable public rows. This small, heavily censored fixed-prefix cohort cannot identify a universally best forecaster. Auto-selection remains experimental despite its lower sample MAE. Per-SKU/horizon counts, MASE, intervals and exclusions are retained in [machine-readable evidence](validation/phase2_completion/forecast_series_horizons.csv); [aggregate metrics](validation/phase2_completion/forecast_methods.csv) retain method-specific eligibility.

The 22 earlier saved inputs were also rerun: quantities and empirical calibration metrics were unchanged in all22. They remain exposed regression cases, not fresh model validation.

## Reproduce

```bash
.venv/bin/python tools/evaluate_completion_forecasts.py --checkpoint models/tabicl-regressor-v2-20260212.ckpt --output output/reproduce_synthetic
.venv/bin/python tools/prepare_freshretail_completion.py --help
.venv/bin/python tools/evaluate_completion_public.py output/phase2_completion/freshretail/dataset.json --manifest output/phase2_completion/freshretail/prepared_manifest.json --checkpoint models/tabicl-regressor-v2-20260212.ckpt --output output/reproduce_public
.venv/bin/python tools/validate_completion_neural_flow.py --checkpoint models/tabicl-regressor-v2-20260212.ckpt
```

Fresh output directories are required for frozen protocols. Public source download and model installation are explicit setup operations; customer processing stays local. Larger/fresh datasets, more independent tail labels, joint policy comparisons and customer acceptance remain unresolved promotion gates.
