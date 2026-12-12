# Forecast adaptation and uncertainty corrections

9 December 2026. These changes address the audited weaknesses in shift response, stockout information loss, fixed-origin uncertainty and policy-objective comparisons. Earlier validation reports remain historical evidence. No model is automatically promoted from an exposed cohort.

## Research and implementation choice

[Forecasting: Principles and Practice](https://otexts.com/fpp3/exponential-smoothing.html) describes exponential weighting and the role of the smoothing rate; its [forecasting toolbox](https://otexts.com/fpp3/toolbox.html) distinguishes training residuals from rolling-origin multi-step forecast errors. StockZero now provides an `adaptive` level method with four predeclared gains (0.1, 0.3, 0.5, 0.8). At every origin it selects a gain by exponentially weighted absolute errors from earlier exact observations, using at most 24 calendar periods and a fixed 8-period half-life. Fewer than 8 scoring observations use the declared 0.3 initial gain. Every historical residual origin makes its own earlier-only selection. No final labels select a gain. The lower-bound level update is a conservative heuristic: a bound on historical realized demand is not a bound on the next period's mean.

The new method is a local-level model, not a full trend, seasonal or covariate model. It does not predict an unannounced change before receiving information about that change. An explicit `adaptive_alpha` can instead fix the gain. The default historical method and original weekly engine remain available; the new method is labelled experimental in the UI.

Research on censored demand, including [demand forecasting under lost-sales policies](https://www.sciencedirect.com/science/article/pii/S0169207023000961), motivates retaining partial information rather than treating stockouts as zeros or exact demand. Recorded sales during a covered stockout are now available to the adaptive filter as **lower bounds**. Its level becomes at least that observed bound; it never inserts an invented lost-sales label or scores a censored row as an exact residual. Missing/unknown coverage has no bound update. Later exact sales can lower the level normally. Forecast metadata and purchasing warnings retain partial-identification and stale-history status.

[Kaplan–Meier support in SciPy](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ecdf.html) handles right-censored samples, but a survival estimator alone does not identify unseen upper tails or justify conditional stockout recovery under arbitrary changing demand/inventory. We therefore do not automatically impute latent demand from a stockout flag, divide sales by availability hours, or adopt a stationary survival model without its assumptions.

## Fixed-origin scenario errors

Previously, non-empirical statistical paths joined consecutive **one-step** errors and added them to a current multi-step point forecast. Those errors had benefited from intermediate actual observations that a fixed-origin forecast does not possess. Mean4, SES, last, seasonal and intermittent reference methods now construct each complete H-step error vector against a forecast made **once at that earlier origin**. A missing/censored target invalidates that whole vector. This is a change to their uncertainty calculations; earlier reference-method metrics are not silently rewritten.

The residual lookback now limits scored origins while retaining the full training prefix available at each origin. Truncating that prefix had also reset mean4/SES initialization. Seasonal origins retain their two-cycle training context plus a later scored target; the earlier two-cycle-only buffer could never provide both. The corrected calculation uses the same information convention as a real historical forecast.

Adaptive paths add these complete fixed-origin residual vectors to the current filtered level and retain nonnegative demand. They do not independently shuffle horizons. Sampling/bounding does not create additional independent observations. Fewer than 8 complete vectors leaves a point forecast available but blocks service-target purchasing with `INSUFFICIENT_MULTISTEP_UNCERTAINTY_SUPPORT`. Source rows, exact-label masks and cumulative path coherence remain intact.

## Cumulative upper-target calibration

[Sequential conformal research](https://proceedings.mlr.press/v202/xu23r.html) and [adaptive conformal inference](https://proceedings.neurips.cc/paper_files/paper/2021/file/0d441de75945e5acbc865406fc9a2559-Paper.pdf) emphasize temporal dependence and distribution shifts. The implementation here is **not** SPCI or ACI and claims neither algorithm's guarantees.

A separate `calibration` partition can fit a conservative coherent upper-target offset. For each selected alpha and horizon H, calibration scores are `(actual cumulative demand − forecast upper target) / H`. Only disjoint complete full-horizon windows from one exact series/method/frequency are used. The finite-sample order-statistic rank is `ceil((n+1) * alpha)`; insufficient count or an unattainable finite rank rejects the artifact. The maximum nonnegative offset across horizons is then added to every period of every path. Each H-step path sum shifts by exactly H times that offset, preserving nonnegative, coherent joint paths. It is not a separate marginal correction followed by an assumed cumulative guarantee.

Artifacts bind model configuration, quantile grid, horizon, series, partition and label-known time; altered/future/cross-series artifacts fail. Final labels cannot fit the correction. Nonoverlap does not prove independence; tail counts and coverage remain unverified until separate final evaluation. The correction can increase inventory costs, so coverage improvement must be assessed alongside policy costs and service.

## Usage

Select `adaptive` under **Forecast method** in the Phase 2 UI, or use the CLI. The UI explains the experimental and partial-information scope. JSON forecast exports and reviewed workbook manifests retain adaptive diagnostics.

```bash
.venv/bin/python -m stockzero forecast dataset.json --as-of 2026-12-07 --horizon 4 --method adaptive --output forecast.json
.venv/bin/python -m stockzero evaluate dataset.json --origins earlier_origins.json --horizon 4 --config adaptive_config.json --partition calibration --output calibration_evaluation.json
.venv/bin/python -m stockzero calibrate-cumulative calibration_evaluation.json --alpha 0.9 --output calibration_artifact.json
.venv/bin/python -m stockzero forecast dataset.json --as-of 2026-12-07 --horizon 4 --method adaptive --calibration calibration_artifact.json --output corrected_forecast.json
```

The calibration evaluation and live run must use identical base settings. `adaptive_config.json` can contain `{"method":"adaptive"}`. Keep later test origins separate; never relabel exposed final data as calibration and advertise it as an untouched test.

## Delivery and purchasing assumptions

Reusable ETA-delay cases are now available through confirmed policy settings:

```json
{
  "pipeline_delay_scenarios_days": [0, 7],
  "pipeline_delays_confirmed": true,
  "pipeline_delay_reason": "State the actual basis for a possible one-week ETA delay",
  "pipeline_delay_known_at": "2026-12-07T00:00:00Z"
}
```

At each plan these build explicit forecast/current-pipeline-bound receipt cases. They do not access actual future receipts or estimate delay probabilities. Existing overdue/undated ETAs require a corrected anchor or separately specified receipt cases; the helper does not silently move them to today. Joint demand/lead scenarios remain available for a supplied dependence assumption. The existing exact lot, currency budget and capacity checks still apply.

Cycle service, immediate unit fill and expected finite-scenario cost remain separate objectives. The new validator compares these explicitly instead of claiming that a single-period critical ratio optimizes a multiperiod purchasing policy.

## Validation protocol

[The post-fix reproducer](tools/validate_adaptive_fixes.py) freezes source/package/checkpoint hashes and settings before outcomes. It compares empirical, corrected mean4 and adaptive under a new seed across all six existing stress designs; these designs are already exposed and remain development stresses. It separately selects 40 previously unused product/store pairs across 20 stores by IDs only, excluding exposed store 1, before evaluating their demand outcomes. The final cohort additionally excludes every store in the initial40-series development check; those earlier losses remain published separately. It uses immutable FreshRetail source hashes, conservative stockout-label exclusion and original normalized-unit metrics; it does not invent inventory benefits from public sales.

The protocol also evaluates disjoint synthetic calibration/final partitions, matched objective/delay ablations and an actual offline CPU TabICL checkpoint on a small complete-data diagnostic. No final-result parameter search, cohort filtering or automatic default promotion is permitted. Earlier aborted protocol folders are preserved: one corrected JSON tuple/list normalization, another added CLI-only access, and another stopped before completing a comparison to apply the independently justified fixed-origin reference correction. A final reference-training-context correction prompted another source-bound run and an additional unexposed-store cohort; the adaptive method and its parameters did not change after its public outcomes. The initial public-data failure is retained in [its aggregate record](validation/adaptive_fixes/initial_public.json).

The frozen run completed; all outcomes follow. No settings were changed after inspecting this final cohort.


## Executed results

**353 local tests passed** in 71.602s with no skips. All 22 saved empirical workbook input hashes, imported quantities and calibration metrics match the preceding release. Native LibreOffice preserved 7sheets, 12 units, the INR 6 total and literal formula-like text. The new fail-before checks independently reproduce the earlier H3 error increments 0.5/0.5 (corrected to 1/1) and zero seasonal residual support (corrected to 7 vectors). The final experiment ran 89.931s with 689.477MiB process peak RSS under concurrent validation load, including the real CPU checkpoint. This is not total system memory or an isolated hardware benchmark.

### Closed-loop development stresses

Four new-seed 16-week replicates per regime compare the same cycle-service objective, constraints, initial state and uncensored synthetic scoring demand. All 72 policy runs conserved inventory and retained causal feedback, with no blocked decisions. Costs below are **mean simulated USD costs under declared assumptions**, not verified business savings.

| Regime | Empirical cost | Corrected mean4 cost | Adaptive cost | Empirical fill | Adaptive fill |
|---|---:|---:|---:|---:|---:|
| stable | 164.750 | 210.350 | 208.800 | 0.9895 | 0.9921 |
| seasonal | 335.925 | 391.500 | 339.025 | 0.9871 | 0.9922 |
| intermittent | 342.975 | 459.850 | 454.850 | 0.8232 | 0.9146 |
| level_shift | 1253.000 | 903.500 | 370.400 | 0.6413 | 0.9409 |
| persistent | 499.200 | 942.450 | 603.050 | 0.9366 | 0.9030 |
| dependent_lead | 705.075 | 659.575 | 540.625 | 0.9611 | 0.9416 |

Adaptive has lower cost than the corrected mean4 reference in all six development regimes, but lower cost than empirical in only **two**: level shift and dependent lead. Stable/seasonal/intermittent/persistent cost regressions against empirical are retained. The gain on abrupt shifts is useful evidence of adaptation; it is not universal superiority or an independent new stress design.

### Previously unused public stores

The ID-only cohort contains 40series across 20 previously unused stores, 3,600 daily rows and 1,178 stockout-masked days. The same 480 eligible marginal labels and 120 complete H3 targets are scored for each method. Metrics are in original globally normalized sales units; they do not represent physical purchase quantities or latent lost demand.

| Method | MAE (lower better) | Bias | H3P90 coverage | H3P90 mean pinball |
|---|---:|---:|---:|---:|
| adaptive | 0.779867 | 0.286294 | 0.866667 | 0.389097 |
| empirical | 0.583320 | -0.091117 | 0.825000 | 0.336417 |
| mean4 | 0.630799 | 0.034618 | 0.841667 | 0.381403 |
| ses | 0.584814 | -0.064178 | 0.850000 | 0.393069 |

**Adaptive fails the public point-accuracy comparison on both new cohorts.** The initial40-series/20-store cohort also had adaptive MAE0.775559 versus empirical0.592294; [all initial public outcomes](validation/adaptive_fixes/initial_public.json) are retained. The final cohort excludes those stores and adaptive code/parameters are unchanged. Its positive bias is consistent with its conservative lower-bound level updates overreacting to some stockout sales. Those bounds constrain historical realized demand; they do not identify the next period's mean. There is no claim that this filter recovers latent demand. All compared H3P90 coverages remain below 0.90, and the 120 targets share stores/calendar effects. These final outcomes are not reused to tune a gain, censoring rule or default. The historical default is retained; adaptive remains opt-in.

### Separate calibration and objectives

The cumulative correction used 36 disjoint past calibration windows per synthetic generator. Stable final H4P90 coverage changed from 8/9 to 9/9; persistent coverage stayed 8/9. With only 9 final targets per generator these are functionality checks, not calibrated-service evidence. The declared low-tail-support warning remains active. The helper rejects unsupported P99 finite ranks instead of pretending a small calibration sample estimates that tail.

The objective/delay ablation contains 14 short matched scenarios. For the stable mean4 case, cycle-service cost 102.5/fill1.0 changed to finite-candidate expected-cost 74.5/fill1.0; immediate-fill targeting cost 76.2/fill0.9697. Adaptive stable cost 94.5/fill1.0 changed to expected-cost 82.3/fill0.9798. These small examples show the objectives make different tradeoffs; finite-window expected cost is not a global multiperiod optimum. Explicit ETA-delay cases also executed with no blocked decisions. Every ablation, including losses/tradeoffs, remains in [aggregate evidence](validation/adaptive_fixes/summary.json).

### Actual TabICL diagnostic

The existing local TabICLRegressor checkpoint ran offline on CPU with one estimator, cache disabled and at most 128 training rows. Four actual fits across two regimes/two origins completed without model failures; source/package/checkpoint hashes are recorded. There are only 8 point labels per regime, with complete synthetic historical demand, so this is a real integration/diagnostic comparison—not a new neural promotion study.

| Regime | Empirical MAE | Corrected mean4 MAE | Adaptive MAE | TabICL MAE |
|---|---:|---:|---:|---:|
| stable | 2.6097 | 2.7500 | 2.7427 | 2.7844 |
| level_shift | 9.5179 | 4.2500 | 5.7215 | 5.8891 |

TabICL ran successfully but did not win either tiny diagnostic. No checkpoint was downloaded, no virtual environment/weights/raw source rows were committed, and no model was selected using these final outcomes.

## Acceptance

The fixed-origin residual and seasonal-support calculation corrections are implemented, and the adaptive/cumulative-calibration/delay workflows are available with explicit limits. **Broad model acceptance is still open:** public accuracy and coverage regressions, empirical-versus-adaptive cost tradeoffs, sparse tail support and genuine customer shadow validation remain. Keep these methods advisory and evaluate the appropriate objective on the customer's data before adoption.

## Cross-platform verification

Implementation `7b48e7dfe4ae515eb0e2d5c499dc1d7db41771a2` passed all 353 tests on Linux, Windows and macOS in [GitHub Actions](https://github.com/08arunrathore-debug/stockzero/actions/runs/48342737445). Linux additionally passed native LibreOffice export validation and dependency advisory checks. [Recorded job evidence](validation/adaptive_fixes/ci.json) includes the observed test counts and timings. Neural checkpoint and public-data experiments were local, separate from CI.

The local Chromium UI automation completed one nine-state/viewport flow, but its adaptive selection was not confirmed in server-rendered state. A stronger repeat found the selector still set to empirical and stopped before forecasting. Therefore this is **not accepted as end-to-end adaptive browser verification**; the adaptive CLI and engine tests passed, while reliable browser selection verification remains open. No default was changed on the basis of this UI check.

## 12 December browser closure — separate Phase2 branch

Branch `fix/adaptive-browser-workflow` rejects conflicting advanced JSON method/fallback/widget settings, displays server-derived requested/actual methods and exports both identities. All356 tests passed in72.023s, zero failures/skips (353existing plus3new method-contract tests). The real isolated Chrome157 audit selected adaptive and downloaded a forecast whose config and actual series method were adaptive; server results, actual downloaded Excel forecast rows and manifest independently matched. All9 state/viewport checks passed. [Proof](validation/implementation_20261212/adaptive_browser.json) includes downloaded hashes.

Earlier failed attempts remain on disk: the stronger original audit did not commit selection; this continuation's first attempts missed action clicks during Streamlit reruns/open dropdowns. The harness now waits for idle, closes menus explicitly and retries only idempotent forecast/plan actions when no running/completed marker appears. This is not evidence of a forecast-engine failure. No model/default/accuracy change is claimed. Native Windows/macOS spreadsheets and complete assistive-technology certification remain unverified. This branch starts at fetched main2dc4980 independently of the unmerged CI phase.
