# Forecast candidate benchmark — Phase4 continuation

Original requirement: research lightweight candidates, earlier-only classification/selection and multi-metric rolling validation without promoting exposed-data winners. Branch `feat/forecast-accuracy-improvements`, base fetched main2dc4980. Previous methods and empirical default remain available.

## Implemented

Fixed-parameter Holt additive trend, damped trend and equal-weight last/mean4/SES combination use the existing complete fixed-origin H-step residual scenario engine. Holt/damped require complete uncensored calendars; no zero-filling of missing demand. Holt level update is `l=a*y+(1-a)*(l_previous+phi*b_previous)`, trend `b=.1*(l-l_previous)+.9*phi*b_previous`, forecast `l+b*sum(phi^i)`; phi1 for Holt and0.9 damped. The caller's existing smoothing alpha is used, not fitted against final labels. No automatic ETS parameter-search dependency was introduced.

Descriptive earlier-only ADI/CV² classification exposes smooth/erratic/intermittent/lumpy/short/censored/zero history; incomplete timing never gets an interarrival estimate. Fixed4-versus12-period median/MAD review flags describe prior changes, not future-change probabilities. These diagnostics do not silently route purchasing. Explicit `selection_methods` permits chronological prior selection among a declared candidate list; the original default selection set is unchanged. RMSE supplements existing MAE/WAPE/MASE/bias.

Changed: baselines/interface/diagnostics, CLI/UI, point metrics, five independent tests and the benchmark harness. Full suite **358 passed in88.472s**, zero failures/skips. Tests verify exact linear trend, damped horizon shape, combination algebra, censored diagnostics, future-label perturbation and coherent cumulative paths.

## Frozen evaluation

New seed2026121204;9 exposed general regime designs,4 independently generated320-week histories each, five H4 final origins300/304/308/312/316. Each method has80 point labels per regime (720 overall) and20 H4 targets per regime. Repeated origins inside each replicate are dependent. Config/methods/generators were fixed before outcomes; all99 method/regime results are retained in [aggregate evidence](validation/implementation_20261212/forecast_candidates.json), including P50/P75/P90/P95/P99 and errors/exclusions. Source/package protocol and raw result hash are retained. This is synthetic forecast evidence, not new public/customer policy acceptance.

MAE; lower is better:

| Regime | empirical | last | mean4 | ses | adaptive | holt | damped | ensemble | sba | tsb | seasonal |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| stable | 5.592 | 7.112 | 5.419 | 5.268 | 5.495 | 5.399 | 5.306 | 5.617 | 5.780 | 5.268 | 6.713 |
| seasonal | 18.267 | 22.000 | 26.387 | 19.744 | 22.750 | 21.019 | 20.795 | 21.617 | 20.027 | 19.744 | 7.525 |
| intermittent | 12.471 | 11.588 | 12.256 | 12.582 | 12.460 | 13.178 | 12.519 | 12.142 | 12.814 | 12.493 | 11.875 |
| erratic | 19.103 | 23.825 | 20.306 | 19.369 | 19.146 | 20.011 | 19.699 | 19.757 | 19.159 | 19.369 | 31.200 |
| lumpy | 12.391 | 16.262 | 14.650 | 13.850 | 15.044 | 14.977 | 14.251 | 14.831 | 12.690 | 13.726 | 16.312 |
| declining | 7.605 | 4.188 | 3.100 | 4.076 | 3.489 | 3.063 | 3.320 | 3.452 | 3.422 | 4.076 | 5.175 |
| increase | 27.755 | 11.338 | 9.650 | 8.967 | 9.397 | 17.756 | 9.546 | 9.414 | 10.839 | 8.967 | 11.750 |
| decrease | 13.823 | 3.688 | 3.050 | 3.299 | 3.063 | 8.714 | 3.232 | 3.059 | 3.164 | 3.299 | 3.788 |
| persistent | 11.067 | 8.025 | 7.769 | 7.691 | 8.114 | 8.957 | 7.669 | 7.194 | 7.407 | 7.691 | 13.113 |

No universal winner. Seasonal naive is strongest for the declared13-period seasonal pattern; Holt helps the smooth declining generator; ensemble is strongest on this persistent-state sample; empirical remains competitive for lumpy/erratic cases. These results do not imply that demand labels automatically determine the best real-world method. All losses remain in the aggregate. No candidate is promoted: inventory cost/fill/stability, independent public performance and adequate tail calibration remain required.

Research: [Holt/damped equations](https://otexts.com/fpp3/exponential-smoothing.html), [forecast combinations](https://otexts.com/fpp3/practical.html), [original classification](https://www.tandfonline.com/doi/abs/10.1057/palgrave.jors.2601841), [classification limitations/refinement](https://robjhyndman.com/papers/idcat.pdf). This is a bounded implementation of those ideas, not a claim of optimal ETS or publication benchmark replication.

PR/CI pending publication. Report phase completion is five locally accepted calculation/causality tests plus the frozen candidate experiment; public superiority, promotion and every requested model family are not marked complete.
