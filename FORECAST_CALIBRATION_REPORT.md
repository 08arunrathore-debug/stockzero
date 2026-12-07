# Forecast uncertainty and calibration validation

7 December 2026. Calibration is **not established** for a production demand distribution. [The model comparison](FORECAST_MODEL_COMPARISON.md) and [machine-readable evidence](validation/phase2_completion/summary.json) retain the observed results and declared partitions.

## Implemented safeguards

Forecasts retain finite nonnegative paths, ordered marginal quantiles and nondecreasing cumulative quantiles. Cumulative distributions come from sums along joint paths, never square-root lead scaling or independent marginal-quantile paths. Neural paths apply historical block rank dependence to model marginal quantiles. Ties are seeded explicitly; marginal interpolation uses quantile-grid endpoints outside the supplied grid and discloses its grid-bounded tails. This does not identify the true extreme-tail distribution. Direct cumulative regression retains raw/reconciled outputs and is blocked from inventory planning because it cannot supply temporal paths.

Optional empirical marginal residual adjustment fits only a declared calibration partition, one exact series, one method/frequency, at least the configured count per horizon/alpha. Artifacts contain known-by timestamps, config fingerprints, exact series binding and integrity hashes. Applying future labels, altered settings, another series or tampered offsets fails. Final outcomes never refit the artifact. Updated marginal ranks reuse the original joint rank template; this is not a general conformal algorithm.

[Sequential Predictive Conformal Inference](https://proceedings.mlr.press/v202/xu23r/xu23r.pdf) addresses serial dependence with additional assumptions and algorithms. A simple residual adjustment does not inherit those guarantees. Overlapping origins and changing demand invalidate an automatic IID/exchangeability coverage claim.

## Observed results

The six-pattern experiment uses 20 calibration origins per SKU, H4, with overlapping labels and a separate later diagnostic final set. P99 has only0.2 expected tail observations per horizon before dependence; it cannot validate a1% tail.

| Diagnostic on corrected synthetic final folds | Empirical | Adjusted empirical |
|---|---:|---:|
| Point MAE, 48 observations | 5.2469 | 5.2270 |
| H4 P90 coverage, 12 targets | 1.0000 | 0.9167 |
| H4 P90 pinball | 3.2583 | 3.1345 |
| H4 P90 absolute coverage error | 0.1000 | 0.0167 |

The candidate's aggregate MAE ratio is0.9962; worst per-pattern ratio is1.2249 (seasonal), compared with predeclared1.05 aggregate/1.25 pattern guards. The P90 coverage-error bound0.10 is met numerically. These small-sample diagnostic guards do **not** satisfy independent policy-cost/service, shift robustness or tail-support gates. The candidate remains **NOT_PROMOTED**. The initial run exposed a point-contract defect, so the corrected synthetic run is explicitly treated as regression evidence after development exposure.

Neural H4 P90 coverage is1.000 for regression/native and0.9167 for direct on only12 targets. High coverage can accompany expensive excessive inventory; it is not evidence of useful calibration. FreshRetail has only7 eligible empirical cumulative H3 labels and6 neural joint-path labels. H3 P90 coverage1.0 on these counts cannot validate90% coverage. No public calibration is fitted, and no latent demand accuracy or stockout detection sensitivity is claimed from observed-sales labels.

## Metrics and remaining gates

Evaluation now records MAE, WAPE with zero-denominator reasons, training-only MASE, bias, marginal/cumulative pinball, strict/non-strict coverage, interval width/coverage and cumulative point error by method, product/location and horizon. Censored/incomplete cumulative labels stop cumulative scoring while later valid marginal labels can still be scored. These diagnostics do not measure inventory fill rate. The separate simulator reports scenario fill/cost under explicit operational assumptions.

Remaining: additional independent calibration/final periods with adequate tail labels; customer-confirmed availability and demand definitions; policy-cost/service comparisons; dependence and distribution-shift validation; robustness of any promoted model selection. No arbitrary demand cap, oracle choice or default model replacement was added to disguise failed results.
