# Phase 2 technical completion report

## Current release and acceptance status — 9 December 2026

The [current progress table](PHASE_2_PROGRESS.md) and [local technical release](PHASE_2_RELEASE.md) are authoritative for present implementation status. Recovery/restore, explicit legacy migration, matured-forecast monitoring, historical PO amendments/reversals and paired-transfer reconciliation are implemented. The preceding release passed all **285 deterministic tests on Linux, Windows and macOS** in [observed CI](https://github.com/08arunrathore-debug/stockzero/actions/runs/48077360029); [structured evidence](validation/phase2_finish/ci.json) records the tested source and earlier failures. Linux additionally passed native LibreOffice. All 22 saved-input regressions remained unchanged. The [9 December continuation](PHASE_2_REMAINING_COMPLETION.md) adds inherited-PO counterfactual fixes, fill targeting, explicit operational scenarios and browser/profile fixes, with [separate evidence](validation/phase2_remaining/summary.json). Independent outcomes retain calibration failures and mixed policy results; no model is promoted.

Acceptance remains scoped. Neural models and residual adjustment are experimental and unpromoted; adequate independent real-demand tail calibration and customer operational value have not been established. Native Windows Excel/macOS spreadsheet UI, Windows ACL equivalence and screen-reader certification are outside the executed checks. Genuine customer records, confirmed business assumptions, shadow cycles, purchasing-manager feedback and sign-off remain external requirements. The [calibration](FORECAST_CALIBRATION_REPORT.md), [replenishment](REPLENISHMENT_VALIDATION_REPORT.md) and [platform](PLATFORM_VALIDATION.md) reports distinguish implemented safeguards from these acceptance limits.

## Historical implementation report — 7 December 2026

Everything below this heading is a dated historical record. Its “current” columns, counts and unresolved lists describe 7 December and must not be read as today's status. The 8 December release and current progress table supersede those implementation-gap statements while preserving the original evidence.

On 7 December, StockZero had a shared canonical path from confirmed imports through statistical or local neural forecasts, dated replenishment, supplier/currency constraints, explicit expected-cost candidates, human review and materialized Excel export. Substantial missing implementation was complete and tested within its documented scope; uncertainty promotion, some operational cases, broader platform assurance and real customer validation were then still open.

## Baseline and architecture

Work began from clean main at `7e1283706364dc1c72a3ac3f2255042a8cca273a`; remote state matched. Baseline196 tests passed in58.693s and pip check passed. The22 previously exposed inputs, native seven-sheet export and existing simulation were reproduced. The previous GitHub run47671954954 succeeded and was independently fetched through the GitHub connector. The original numbered weekly engine remains available alongside the opt-in Phase2 workflow.

Reusable contracts/readers feed the same ForecastBundle and shared planner/quantity/projection/optimizer APIs used by CLI, isolated GUI workers, simulation and export. Exact quantities are integer base quanta; money/currency and original purchase-unit denominator are preserved. No automatic purchasing, ERP write-back, invented customer economics or test-specific quantity cap was introduced.

## Historical package-by-package acceptance

Every row names implemented behavior, executed acceptance evidence, remaining limits and external dependencies. "Verified" is scoped to those tests, not a claim of exhaustive real-world coverage.

| Package | Previous → 7 December status | Implemented and relevant file | 7 December acceptance evidence | 7 December remaining / dependency |
|---|---|---|---|---|
| P00 baseline | VERIFIED → VERIFIED | [Baseline196 tests, current remote commit, lock/CI/native and22-case results independently reproduced.](PHASE_2_COMPLETION_AUDIT.md) | Frozen baseline and hashes in completion audit/evidence. | No new customer/value claim. |
| P01 schemas | PARTIAL → VERIFIED_SUPPORTED_SCOPE | [Typed reusable14-table fields, source-aware issues, exact quanta/money, point-in-time versions, references, calendars, partial/cancel balances and explicit unknowns.](stockzero/domain/contracts.py) | Independent optional-type/reference/chronology/identity fixtures and full regression. | Unknown extension fields are preserved; operational conventions require confirmation. Sparse legacy dimensions remain supported. |
| P02 safe readers | VERIFIED → VERIFIED_SUPPORTED_SCOPE | [Existing bounded CSV/XLS/XLSX preserved; merge/hidden metadata retained.](stockzero/ingestion/readers.py) | Real BIFF fixtures, hostile/oversized/cache/formula tests and native export regression. | No arbitrary workbook or malware-parser certification. |
| P03 mapping profiles | PARTIAL → VERIFIED_SUPPORTED_SCOPE | [Multi-table ranges/merged-header GUI, explicit hidden choices, type/unit/currency/semantic drift, reviewed migration, row reconciliation.](stockzero/ingestion/profiles.py) | Generated multilevel/hidden/multi-table/Unicode/wide/repeated/locale fixtures and profile drift tests. | Matching bounded evidence cannot prove unchanged business semantics. Undocumented layouts still require explicit mapping. |
| P04 normalization | VERIFIED → VERIFIED_SUPPORTED_SCOPE | [Sales/returns/linked cancel normalization preserved; explicit per-row coverage and native frequency no longer overwritten by global rules.](stockzero/ingestion/pipeline.py) | Exact source reconciliation, mixed-frequency and false-coverage regression;22 saved inputs unchanged. | Unsupported correction conventions fail; missing periods never silently become zero. |
| P05 import UI | VERIFIED → VERIFIED_SUPPORTED_SCOPE | [Legacy retained; multiple-table mapping, blank templates, hidden-content/rules and quality review.](stockzero/ui.py) | Existing five-file Streamlit AppTest flow and final regression. | Complex options still use confirmed JSON; responsive browser/accessibility audit is incomplete. |
| P06 quantities | VERIFIED → VERIFIED_SUPPORTED_SCOPE | [Shared exact pack/MOQ/multiple/cap/split/partial engine with rational tier costs.](stockzero/replenishment/constraints.py) | 300 original independently enumerated quantity cases plus discount-break budget checks. | Explicit all-units order-total tier basis only. |
| P07 supplier integration | VERIFIED → VERIFIED_SUPPORTED_SCOPE | [Same quantities/prices in planner, optimizer, simulation, overrides and export; separate calendar holidays.](POLICY_GUIDE.md) | Date-shift, selected-tier workbook and purchase-denominator tests. | No automatic supplier messages/orders or undisclosed FX conversion. |
| P08 dated projection | VERIFIED → VERIFIED_SUPPORTED_SCOPE | [Stock/reserved/backlog/pipeline separated; delayed receipt cannot repair earlier lost sales; richer reserve/release events.](stockzero/replenishment/projection.py) | 200 original ledger trials plus100 seeded reserved-state reference cases, hand event ledgers. | Demand-at-start bucket convention; fine timing needs finer data. |
| P09 forecasting integration | PARTIAL → IMPLEMENTED_TESTED_EXPERIMENTAL | [Canonical regression/native/direct TabICL backends, common bundle, CPU/checkpoint metadata, CLI/GUI, explicit eligibility/fallback.](FORECAST_MODEL_COMPARISON.md) | Actual checkpoint all3,40-series throughput, worker→plan→review→export and future-invariance tests. | Direct cumulative is diagnostic only; native extras required. Broad accuracy/default promotion not established. |
| P10 uncertainty | PARTIAL → PARTIAL_EXPERIMENTAL | [Joint historical rank paths, coherent cumulative outputs, frozen calibration artifacts, expanded point/interval/cumulative metrics.](FORECAST_CALIBRATION_REPORT.md) | Six-pattern chronological regression and new FreshRetail fixed-prefix holdout; per-series/horizon evidence. | Adequate extreme-tail, shift, independent policy-cost/service and model-promotion evidence remain unresolved. |
| P11 replenishment | PARTIAL → IMPLEMENTED_TESTED_SUPPORTED_SCOPE | [Empirical linked completed lead scenarios, explicit fallback, demand×lead projection, separate holidays/reviews, shortage warnings.](REPLENISHMENT_VALIDATION_REPORT.md) | Known-at invariance, completed/partial delivery fixtures, timing/variable-review/scheduled-order checks. | Completion selection bias, demand/lead independence, ETA uncertainty and order-crossover optimality unresolved. |
| P12 simulation | PARTIAL → IMPLEMENTED_TESTED_SUPPORTED_SCOPE | [Separate actual operational replay/snapshot reconciliation and own-state counterfactual; exogenous event gates, reservations, cancellations, scheduled proposal queue.](stockzero/simulation.py) | Hand two-week stock/pipeline ledger, altered-snapshot failure, event/reservation/review and randomized conservation checks. | PO quantity amendments/reversals, late within-bucket commitments, full transfer-counterpart/actual monetary reconciliation unresolved. |
| P13 optimization | VERIFIED_WEIGHTED_SCOPE → VERIFIED_SUPPORTED_SCOPE_AND_EXPERIMENTAL_COST | [Weighted coverage retained; explicit finite-candidate expected-cost mode, price discounts, supplier fees, zero order and per-currency verification.](stockzero/replenishment/optimizer.py) | Exhaustive reference tests,20 random3-line cost tables, structured36-line/3-currency instance and original timeout/incumbent tests. | Candidate-restricted optimum only; cost definitions/terminal values require customer confirmation. |
| P14 reporting/integration | VERIFIED → VERIFIED_SUPPORTED_SCOPE | [UI/CLI neural selection, replay/simulation, allocation explanation; exact-content draft approval, provenance/model export and identity binding, local history.](stockzero/reporting.py) | Streamlit flow, CLI worker smoke, real neural integration, INR/tier export, seven-sheet native roundtrip. | Human review remains mandatory; no ERP write-back. JSON/worker bounds apply. |
| P15 validation/platform | PARTIAL → PARTIAL_RELEASE_GATES | [Fresh Linux install, full tests, security/CPU-Torch advisory checks, independent new public data, bounded performance and Windows CI smoke executed successfully.](SECURITY_AUDIT.md) | Exact commands/counts, source hashes, benchmark evidence and actual CI status below. | Full macOS/Windows-native/GUI certification, broad neural scaling, adversarial security assurance remain unverified. |
| P16 customer pilot | BLOCKED → BLOCKED_EXTERNAL_PREPARATION_READY | [Onboarding,14 blank table templates, data checklist, feedback/interpretation and shadow methodology prepared.](PILOT_PROTOCOL.md) | Template ZIP/headers/unconfirmed-fact tests. | Requires genuine customer records, operations, prospective results and sign-off. |

## Before and after

| Area | Before reviewed baseline | After this increment |
|---|---|---|
| Spreadsheet compatibility | Confirmed basic/wide/multilevel profiles; preview/merge and drift gaps | Merge-aware common preview/import, per-table ranges in UI, explicit hidden rules, semantic/type/unit/currency profile evidence and reviewed migration |
| Demand correctness | Global completeness/native defaults could overwrite mapped facts | Row completeness and native grain preserved; unknowns remain unknown |
| Supplier constraints | Exact lots, packs, MOQ, fees, budgets | Added rational all-units tier pricing and discount-aware budget search; selected price exported |
| Forecast architecture | Legacy neural and canonical statistics separate | Canonical regression/native neural forecasts and direct cumulative diagnostic through same bundle/CLI/UI |
| Point formulas | Scenario sampling could change a named method's displayed point | Mean4/last/SES/intermittent/seasonal point formulas retained separately from scenario mean |
| Accuracy | Exposed22-case diagnostics | Same22 cases unchanged; six-pattern corrected regression and new heavily censored Chinese public sample; neural loses on comparable public rows |
| Calibration | Coherent historical paths, no promoted calibration | Separate artifact fitting/applicability checks and full diagnostics; candidate remains NOT_PROMOTED |
| Replenishment | Fixed lead periodic review | Completed-order empirical lead/scenario evidence, demand×lead timing, explicit fallback and separate holidays |
| Simulation | Counterfactual basic events; richer events rejected | Actual replay with snapshot comparison and richer own-state counterfactual events, per-series review, actual-placement queue |
| Optimization | Weighted coverage only | Explicit currency-separated finite-candidate expected-cost objective;20 random exhaustive and36-line structured checks |
| Usability/reporting | Basic five-file review flow | Neural/multi-table/hidden/simulation/objective controls, templates, eligibility/quality/allocation explanations and checkpoint provenance |
| Security/platform | CPU Torch skipped by earlier advisory tool; Linux existing env | OSV exact/upstream CPU queries, offline processing guard, strict GUI JSON, atomic size bounds, fresh Linux install, Windows smoke workflow |
| Performance |1,000SKU matched empirical release workload20.728s |8.224s for same156-week/H16 workload; broader validation raises whole-process peak409.3→541.6MiB |
| Test coverage |196 deterministic tests | Final count and exact run evidence below; independent new fixtures retained |
| Readiness | Experimental decision support | Remains experimental decision support; no customer savings/pilot or universal model superiority |

## Validation evidence

Executed on Linux7.0/glibc2.43, Python3.14.4, two physical/four logical CPUs,7,222.9MiB physical RAM. Locked packages include numpy2.5.5, pandas3.1.1, scipy1.18.1, openpyxl3.1.5, Streamlit1.67.0, TabICL2.2.0 and CPU torch2.15.0+cpu. Native extras were installed from the separate forecast lock. The local model hash is recorded in [model evidence](FORECAST_MODEL_COMPARISON.md).

The final fresh-install regression passed **258 tests in52.506s**, with no failures or skips:196 original tests plus62 new tests. An earlier fresh-install run passed250 tests; additional cost, storage, profile and simulation-accounting checks were then added and the full suite rerun. Publication hashes and observed CI are recorded below. No expectations were removed or weakened to hide failures. The first real-neural integration fixture correctly failed because explicit multiple/MOQ/display price were absent; those synthetic facts were supplied and the shared validation remained strict.

Executed commands:

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python tools/validate_phase2_release.py --output output/phase2_completion/baseline
.venv/bin/python -m venv .tmp/completion-install
.tmp/completion-install/bin/python -m pip install -r requirements-lock.txt --extra-index-url https://download.pytorch.org/whl/cpu
.tmp/completion-install/bin/python -m pip check
.tmp/completion-install/bin/python -m unittest discover -s tests -q
.tmp/completion-install/bin/python tools/smoke_platform.py
.venv/bin/python tools/validate_phase2_release.py --output output/phase2_completion/final
.venv/bin/python tools/validate_completion_neural_flow.py --checkpoint models/tabicl-regressor-v2-20260212.ckpt
.venv/bin/python tools/benchmark_completion.py --output output/phase2_completion/performance.json
.venv/bin/python tools/benchmark_completion_neural.py --checkpoint models/tabicl-regressor-v2-20260212.ckpt --output output/phase2_completion/neural_performance.json
.venv/bin/python tools/evaluate_completion_forecasts.py --checkpoint models/tabicl-regressor-v2-20260212.ckpt --output output/phase2_completion/forecast_comparison_v2
.venv/bin/python tools/prepare_freshretail_completion.py data/freshretail_completion/train.parquet --output output/phase2_completion/freshretail
.venv/bin/python tools/evaluate_completion_public.py output/phase2_completion/freshretail/dataset.json --manifest output/phase2_completion/freshretail/prepared_manifest.json --checkpoint models/tabicl-regressor-v2-20260212.ckpt --output output/phase2_completion/freshretail_evaluation
.venv/bin/python tools/audit_dependencies.py --lock requirements-lock.txt --lock requirements-forecast-lock.txt --output output/phase2_completion/security_osv.json
.venv/bin/python -m compileall -q stockzero tools
.venv/bin/python tools/check_source_safety.py
.venv/bin/python tools/summarize_completion_evidence.py
git diff --check
```

The release reproducer passed22 exposed inputs with unchanged imported quantities and empirical calibration values. It reopened/resaved seven sheets in LibreOffice:12base units,1case and INR6 unchanged; injection strings literal;11constant boolean formulas independently matched. The20-period synthetic simulation conserved stock/pipeline and reported fill0.75419 and INR253.7 assumed total cost, exactly unchanged from baseline. These are scenario values, not a savings comparison.

Real-checkpoint worker→planner→review→export passed regression and native methods; direct cumulative was correctly blocked from planning. Local checkpoints never auto-downloaded. Small aggregate JSON/CSV evidence and measured source hashes are in [validation/phase2_completion](validation/phase2_completion). Full local workbooks/forecasts/source artifacts remain deliberately ignored.

## Explicit unresolved gates

- P10: independent adequate-tail calibration, distribution-shift and dependence tests, broader model/policy acceptance. Existing corrected synthetic folds are regression evidence; the new public cohort has limited uncensored targets and no operational facts. No model promotion or savings claim.
- P11/P12: empirical lead selection bias and independent demand/lead assumption, uncertain existing ETAs, unsupported PO amendments/reversals, coarse within-bucket timing, complete warehouse transfer-counterpart and actual customer monetary reconciliation. Failures remain explicit.
- P15: complete macOS and Windows-native spreadsheet/ACL/GUI certification, exhaustive adversarial security, larger/higher-horizon neural scaling.5,000-series forecasting is rejected, not supported.40neural/H3 and1,000statistical/H8 are measured workloads, not arbitrary dataset guarantees.
- P16 BLOCKED_EXTERNAL: real customer records, source/accounting meanings, real shadow cycles, prospective outcomes, feedback and sign-off. Preparation is ready in [the pilot guide](PILOT_PROTOCOL.md).

No hidden fallback, retrospective oracle model choice, fabricated business record or automatic supplier action closes these gates. The supported increment can be reviewed and tested locally while those requirements remain visibly open.

## Publication and CI

Implementation commits: `c655688` (contracts/import) and `144d20a` (forecasting/planning/simulation). Integration commit `f4416bb91535e9c8edfd89bf816f85474cc87f48` contains the shared UI/CLI, worker security, pilot preparation and evidence and was pushed to main. The working tree and upstream were synchronized. CI run [47843046376](https://github.com/08arunrathore-debug/stockzero/actions/runs/47843046376) completed successfully on this exact implementation commit. Linux passed all257 tests in35.450s, pip consistency, compilation, AST checks, native LibreOffice fixture export, CLI/worker smoke and core OSV checks (61 packages/62 queries, NO_INDEXED_MATCHES). Windows passed installation, pip consistency, compilation, AST checks,6 selected security/template tests in0.073s, and CLI import→forecast→plan→review→export plus worker success/cancellation/cleanup. [Structured CI evidence](validation/phase2_completion/ci.json) retains job/step outcomes. These CI checks do not download a checkpoint or public datasets; local real-model/public evidence is separate. Virtual environments, weights, raw datasets and generated workbooks were excluded.

Live browser inspection was attempted but the browser access host was unavailable. Streamlit AppTest and CLI/worker integration passed; no visual or small-screen browser audit is claimed from that attempt.

## Opening-stock correction after publication

The final consistency review found that counterfactual initial state subtracted unusable/reserved metadata from an already-available snapshot. Simulation now shares the physical-versus-available interpretation of the live planner and historical replay. A hand reference with available10, demand8 and ending2 passes all three paths. The full fresh-install regression passed **258 tests in52.506s**, and the22-input/native release reproducer passed again with unchanged quantities/calibration metrics. The257-test CI evidence above remains tied to its exact earlier commit. Corrected source `e7869a276f0ad4c89d7998ac191b1a50d44025d7` was pushed, and [run47846103269](https://github.com/08arunrathore-debug/stockzero/actions/runs/47846103269) completed successfully: Linux258 tests in52.150s, native LibreOffice export, CLI/worker smoke and core advisory checks; Windows installation,6 selected tests and CLI/worker smoke also passed. The structured CI file now records this latest corrected-source run.
