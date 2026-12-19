# Advanced StockZero implementation and evidence

Updated 19 December 2026. This report concerns the advanced expansion requested after the original release. Main remains `d75a22c52e40089dec7e6939bd845cf9193b4f15`; original completion, new candidate implementation, customer acceptance and commercial readiness are separate.

## What changed

- Intake: explicit target/locale/header-depth/table-bound context, stronger exact aliases, bounded opt-in ragged CSV padding, profile semantics and cautious abstention. See [intake evidence](validation/advanced/INTAKE.md).
- Forecasting: optional `robust_ses` and `causal_blend`, prefix-only validation, stored weights and completed-label bounds. Existing default stays empirical. See [forecast trials](validation/advanced/FORECAST.md).
- Uncertainty: cumulative coverage diagnostics, dependence/tail warnings and persisted purchasing review reasons. See [uncertainty evidence](validation/advanced/UNCERTAINTY.md) and [regime coverage](validation/advanced/quantile_regime_coverage.json).
- Suppliers: exact bounded alternatives, capacity, packs/MOQ, price tiers, freight, minimum spend, budgets, emergency permission, dated calendars and explicit joint lead/disruption/partial-arrival scenarios. An optional historical adapter requires at least 20 completed observations per exact cohort and explicit selection/independence assumptions; it does not calibrate population cancellation or late-delivery probabilities.
- Inventory: confirmed continuous review, configurable ABC/XYZ and segment targets, period-confirmed marginal cost ratios, FEFO with terminal expiry and shelf-life order caps, and transit/cost/capacity transfer proposals. Existing periodic-review planning remains intact.
- Local experience: optional decision tools, configuration-bound stale-result invalidation, reviewed proposal records, strict advanced-request CLI, pseudonymous shadow comparisons, history and private local backup/restore for new records. All outputs remain local proposals.

## Forecast outcomes and default decision

The second synthetic trial froze new seeds and development/calibration/final origins before evaluation. Results below are final-origin means. The cost is a single protection-period shortage/overage proxy with explicit 9:1 penalties, not rolling total operating cost.

| Method | MAE | RMSE | Cost proxy | P90 observed coverage | Promoted |
|---|---:|---:|---:|---:|---|
| Empirical | 6.363 | 10.870 | 84.30 | 87.65% | Existing default |
| Mean4 | 9.482 | 19.545 | 133.82 | 86.42% | No |
| Equal ensemble | 9.812 | 24.276 | 135.03 | 81.48% | No |
| TSB | 7.235 | 12.811 | 115.69 | 79.01% | No |
| Damped | 8.028 | 13.794 | 137.90 | 82.72% | No |
| Robust SES | 4.594 | 10.676 | 96.76 | 81.48% | No |
| Causal blend | 6.877 | 12.872 | 120.55 | 77.78% | No |

Better point accuracy did not establish better purchasing. Every new candidate failed the predeclared cost/accuracy/regime promotion gate. Both independent trials and failed regimes are retained. No universal winner is claimed. Forecast metrics include MAE/RMSE/WAPE/MASE/bias/pinball; rolling purchase stability belongs to the operational study.

The separate licensed public test uses UCI Bike Sharing, Fanaee-T (2013), DOI 10.24432/C5W894, [CC BY 4.0 as listed by UCI](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset). It validates recorded daily rental counts, not unconstrained requests. Two predetermined series, separate chronological partitions and five final origins each were used. Final average MAE: seasonal 715.23, empirical 764.76, robust SES 807.42, causal blend 809.19, mean4 835.18. It has no procurement/stock/cost facts; no inventory savings can be inferred. Source and protocol hashes are retained.

## Mapping outcome and limits

The original exposed corpus had 180/216 correct selected fields, 36 abstentions, zero incorrect assignments. The independent 200-case structural corpus selected 660/660 required fields correctly, with zero incorrect assignments or abstentions and exact reconciliation in all cases, conditional on supplied target, locale and header context. This is not unrestricted customer automation accuracy.

Initial header selection was 184/200. A second table contaminated typed evidence. Restricting suggestions to an explicitly confirmed range fixed the exposed regression to 200/200. Both outcomes are retained; the corrected rerun is not another independent holdout. Ambiguous dates and duplicate aliases continue to abstain. No identity fuzzy merging or currency conversion is inferred.

## Matched operational studies

The expanded study contains 117 runs: 13 declared regimes × three synthetic replications × three policies. It includes actual high-value acquisition prices, launch dates with no invented pre-launch demand history, shocks, disruption, delays, partial receipts, budgets, expiry, substitution and low-margin penalties. Each policy consumes only completed past demand and its own stock/pipeline. Future receipt shortfalls cannot change earlier orders.

| Policy | Runs | Mean assumed cash/penalty cost | Mean fill rate |
|---|---:|---:|---:|
| Periodic single supplier | 39 | 995.536 | 48.69% |
| Continuous single supplier | 39 | 1257.874 | 31.06% |
| Bounded multi-supplier | 39 | 493.251 | 87.71% |

These deliberately constrained fixtures expose weak policies as well as advantages. The continuous comparator blocks full orders that cannot satisfy its cap; it is not a universally tuned policy. Backup capacity, prices and lead times are synthetic assumptions. No default promotion or customer saving is established.

Every run passed an independent saved-ledger audit: per-step/lifetime inventory balances, demand reconciliation, procurement sums, total cash/penalty arithmetic and identical demand across matched policy groups. Metrics retain procurement, holding, shortage, expiry writeoff, service/fill, forecast error, turnover, working capital, order frequency and daily purchase variation. Expiry loss is a memo component of procurement and is not added twice to total cash cost.

Six additional matched two-location runs validate transit delays, no double allocation and network conservation. Transfer proposals improved these intentionally imbalanced opening-stock examples; this does not establish global flow optimality or customer savings. Initial trials remain retained alongside the expanded study.

## Release and operational limits

The optional advanced proposals and the existing dated purchase-order workflow are explicit, separate decisions. A reviewed proposal is not an automatically issued order or proof that all choices jointly minimize a global multi-period objective. Financial/currency conversions, customer assumptions, source ownership and purchasing authority are not inferred.

Native LibreOffice reopened and saved the synthetic production purchase export. Purchase cells, quantity and new uncertainty reasons were preserved and no Excel error cells were found. This is a native recalculation/readback check, not a visual-layout or Windows/macOS application certification.

Linux and Windows CI succeeded for the first three advanced branches. The forecast branch subsequently passed Linux, Windows and macOS after retry. Initial macOS cancellations on the other branches are retained; these are not evidence of successful execution. Final candidate CI and source identity are recorded separately as observed.

Customer-dependent gates remain: genuine pseudonymized operational records, reconciled opening inventory and supplier terms, prospective mature shadow cycles, buyer scope-specific acceptance, service calibration and financial evidence. Native Windows/macOS application and assistive-technology checks require those environments. No records, interviews, acceptance or savings have been invented.

See the [requirement matrix](STOCKZERO_ADVANCED_REQUIREMENTS.md), [CI observations](validation/advanced/ci_observed.json), and source/test/evaluation records in [validation/advanced](validation/advanced/).

## Source and test map

| Phase | Main implementation | Added regression coverage | Evidence |
|---|---|---|---|
| Intake | [readers](stockzero/ingestion/readers.py), [mapping](stockzero/ingestion/pipeline.py), [profiles](stockzero/ingestion/profiles.py) | [structural mapping](tests/test_advanced_mapping.py), [confirmed reader UI](tests/test_advanced_mapping_ui.py) | [intake](validation/advanced/INTAKE.md) |
| Forecast | [robust candidates](stockzero/forecasting/robust.py), [dispatch](stockzero/forecasting/interface.py) | [causal candidates](tests/test_advanced_forecast.py) | [frozen trials](validation/advanced/FORECAST.md) |
| Uncertainty | [evidence gates](stockzero/forecasting/reliability.py), [purchasing](stockzero/replenishment/policy.py) | [future/support guards](tests/test_advanced_uncertainty_gate.py) | [regime coverage](validation/advanced/quantile_regime_coverage.json) |
| Suppliers | [selection](stockzero/replenishment/supplier_selection.py) | [cost/calendar/history/whole-unit checks](tests/test_supplier_selection.py) | [supplier scope](validation/advanced/SUPPLIERS.md) |
| Policies | [advanced policies](stockzero/replenishment/advanced.py), [segments](stockzero/replenishment/diagnostics.py) | [hand-verifiable policies](tests/test_advanced_operations.py) | [policy scope](validation/advanced/OPERATIONS.md) |
| Business tests | [simulation](stockzero/advanced_simulation.py), [independent audit](tools/audit_advanced_business.py) | [causality/conservation](tests/test_advanced_simulation.py) | [expanded ledger audit](validation/advanced/business_expanded_independent_audit.json) |
| UX/pilot | [UI](stockzero/advanced_ui.py), [requests](stockzero/advanced_requests.py), [shadow records](stockzero/shadow.py), [backup](stockzero/backup.py) | [UI](tests/test_advanced_ui.py), [requests](tests/test_advanced_requests.py), [shadow](tests/test_shadow_cycle.py) | [causal browser proof](validation/advanced/browser_causal_fresh.json), [native readback](validation/advanced/native_reopen.json) |

See [usage and explicit input gates](STOCKZERO_ADVANCED_USAGE.md). No virtual environment, checkpoint, source workbook or private customer records are included in these changes.

## Final integrated local validation

The frozen combined source passed **432/432 tests**, retaining the original 390 tests, with no failures, errors or skips. See [machine-readable suite](validation/advanced/integration_full_suite.json) and [source hashes](validation/advanced/integration_source_manifest.json). Compilation, dependency consistency, whitespace checks and AST source checks passed (zero findings). The last regressions cover confirmed Windows-encoded CSV SKU identity and whole-quantum partial receipts.

Separate phase draft PRs are [12](https://github.com/08arunrathore-debug/stockzero/pull/12), [13](https://github.com/08arunrathore-debug/stockzero/pull/13), [14](https://github.com/08arunrathore-debug/stockzero/pull/14), [15](https://github.com/08arunrathore-debug/stockzero/pull/15), [16](https://github.com/08arunrathore-debug/stockzero/pull/16), and [17](https://github.com/08arunrathore-debug/stockzero/pull/17). The combined integration branch includes their functionality plus UI/pilot controls and integration fixes; merging it and then blindly merging all phase branches would duplicate work. No new remote merge was performed. Combined-head remote CI is pending publication, distinct from the accepted local suite and forecast-branch three-platform CI.
