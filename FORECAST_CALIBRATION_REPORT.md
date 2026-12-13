# Forecast uncertainty and calibration validation

Updated 8 December 2026. Calibration is **not established** for an arbitrary production demand distribution. Monitoring and evidence checks are implemented; this is separate from promoting a forecast method. [The model comparison](FORECAST_MODEL_COMPARISON.md), [historical model evidence](validation/phase2_completion/summary.json) and [monitoring stress evidence](validation/phase2_finish/summary.json) retain their distinct protocols and results.

## Completed monitoring acceptance

The [monitoring module](stockzero/monitoring.py) freezes forecast content/configuration/metadata, rejects archives containing later training or calibration information, and scores only matured, covered, uncensored observations. It separates exact series/configurations and marginal/cumulative targets. Nonoverlapping-origin selection, descriptive serial-dependence effective counts, tail-event support checks, bias, coverage, residual/demand shifts and model/source/supplier-age triggers request human review. No automatic promotion or recalibration occurs. An integrity hash is not independent evidence of a historical issue timestamp; retrospective archives retain that limitation.

The fixed-seed [monitoring reproducer](tools/validate_phase2_monitoring.py) passed on Linux, Windows and macOS in the [8 December CI run](https://github.com/08arunrathore-debug/stockzero/actions/runs/48077360029). Each synthetic cohort has 2,400 nonoverlapping one-day origins and a frozen uniform-reference forecast. The IID cohort's P99 coverage was 0.9879, with about 22 descriptive expected tail events after the adjustment. The persistent cohort was correctly marked for serial-dependence review, with only about 0.75 descriptive expected P99 tail events; the shifted cohort triggered distribution and residual review. These complete the bounded monitoring-behavior acceptance. They do not validate neural calibration, arbitrary distribution shift, customer service or a 99% operational promise.

## Implemented safeguards

Forecasts retain finite nonnegative paths, ordered marginal quantiles and nondecreasing cumulative quantiles. Cumulative distributions come from sums along joint paths, never square-root lead scaling or independent marginal-quantile paths. Neural paths apply historical block rank dependence to model marginal quantiles. Ties are seeded explicitly; marginal interpolation uses quantile-grid endpoints outside the supplied grid and discloses its grid-bounded tails. This does not identify the true extreme-tail distribution. Direct cumulative regression retains raw/reconciled outputs and is blocked from inventory planning because it cannot supply temporal paths.

Optional empirical marginal residual adjustment fits only a declared calibration partition, one exact series, one method/frequency, at least the configured count per horizon/alpha. Artifacts contain known-by timestamps, config fingerprints, exact series binding and integrity hashes. Applying future labels, altered settings, another series or tampered offsets fails. Final outcomes never refit the artifact. Updated marginal ranks reuse the original joint rank template; this is not a general conformal algorithm.

[Sequential Predictive Conformal Inference](https://proceedings.mlr.press/v202/xu23r/xu23r.pdf) addresses serial dependence with additional assumptions and algorithms. A simple residual adjustment does not inherit those guarantees. Overlapping origins and changing demand invalidate an automatic IID/exchangeability coverage claim.

## Historical forecast experiments — 7 December

The six-pattern experiment uses 20 calibration origins per SKU, H4, with overlapping labels and a separate later diagnostic final set. P99 has only0.2 expected tail observations per horizon before dependence; it cannot validate a1% tail.

| Diagnostic on corrected synthetic final folds | Empirical | Adjusted empirical |
|---|---:|---:|
| Point MAE, 48 observations | 5.2469 | 5.2270 |
| H4 P90 coverage, 12 targets | 1.0000 | 0.9167 |
| H4 P90 pinball | 3.2583 | 3.1345 |
| H4 P90 absolute coverage error | 0.1000 | 0.0167 |

The candidate's aggregate MAE ratio is0.9962; worst per-pattern ratio is1.2249 (seasonal), compared with predeclared1.05 aggregate/1.25 pattern guards. The P90 coverage-error bound0.10 is met numerically. These small-sample diagnostic guards do **not** satisfy independent policy-cost/service, shift robustness or tail-support gates. The candidate remains **NOT_PROMOTED**. The initial run exposed a point-contract defect, so the corrected synthetic run is explicitly treated as regression evidence after development exposure.

Neural H4 P90 coverage is1.000 for regression/native and0.9167 for direct on only12 targets. High coverage can accompany expensive excessive inventory; it is not evidence of useful calibration. FreshRetail has only7 eligible empirical cumulative H3 labels and6 neural joint-path labels. H3 P90 coverage1.0 on these counts cannot validate90% coverage. No public calibration is fitted, and no latent demand accuracy or stockout detection sensitivity is claimed from observed-sales labels.

## Metrics and remaining model-acceptance gates

Evaluation now records MAE, WAPE with zero-denominator reasons, training-only MASE, bias, marginal/cumulative pinball, strict/non-strict coverage, interval width/coverage and cumulative point error by method, product/location and horizon. Censored/incomplete cumulative labels stop cumulative scoring while later valid marginal labels can still be scored. These diagnostics do not measure inventory fill rate. The separate simulator reports scenario fill/cost under explicit operational assumptions.

Remaining for model promotion: independent calibration/final periods with adequate real-demand tail labels; customer-confirmed availability and demand definitions; matched policy-cost/service comparisons; demonstrated robustness to the intended operational dependence and shift conditions. Synthetic dependence/shift monitoring has been tested, but it does not supply those external distribution facts. No arbitrary demand cap, oracle choice or default model replacement was added to disguise failed results.

## Independent continuation — 9 December 2026

The [independent validation](INDEPENDENT_POLICY_VALIDATION.md) adds 2,048 stable and256-per-regime synthetic H4 targets, matched closed-loop policies and100 previously unused public product/store pairs. Public undercoverage and synthetic abrupt-shift failures are retained. These executed experiments strengthen evidence and reject a universal calibration/superiority claim; they do not close customer-specific model acceptance.

## Later 9 December corrections

[The new research and validation record](ADAPTIVE_FORECAST_FIXES.md) documents fixed-origin multi-step error vectors, additional seasonal residual history, opt-in adaptive lower-bound updates and coherent cumulative upper-target correction from disjoint past calibration windows. The new40-series/20-store public cohort retains undercoverage and adaptive point-error regression; no model or coverage guarantee is promoted. Earlier reported reference-method results describe their historical implementation.

## Phase5 continuation — 12 December2026

Branch`feat/probabilistic-demand-calibration`, base fetched main2dc4980. A new`uncertainty-report` CLI and`stockzero/forecasting/evidence.py` report method/horizon/declared-regime target coverage, actual/strict coverage, gaps, counts, nominal smaller-tail counts and explicit evidence status. Only available alpha labels are reported; absent quantiles are not fabricated. P50/P75/P90/P95/P99 require an appropriate forecast grid and sufficient labels.

Ordinary temporal/public labels receive **no IID/binomial interval**. A separate programmatic independent-replicate construction requires both explicit confirmation and unique replicate IDs before reporting pointwise Wilson95% intervals. Duplicate labels, invalid values and reused/missing replicate IDs fail. At least20 nominal smaller-tail events only establishes descriptive support, not calibration; every result retains`calibration_status: NOT_ESTABLISHED` and`coverage_guarantee: false`. The public CLI deliberately provides no casual independence flag. Earlier cumulative correction/path coherence remain unchanged.

Four new tests verify dependent-label behavior, independent hand-calculated Wilson intervals, duplicate/replicate rejection, exact support-boundary arithmetic and real CLI serialization. Full branch suite: **357 passed in201.542s**, zero failures/skips, under concurrent local workloads. No model/default/offset was changed and no final cohort was reused to tune an algorithm. Independent adequate-tail prospective validation remains open. PR/CI pending publication; no overall completion percentage is inferred from these tools.
