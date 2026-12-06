# Phase 2 implementation evidence

Scope: [the supplied Phase 2 specification](PHASE_2_PLAN.md). Technical completion and customer pilot acceptance are separate. No automatic purchasing or ERP write-back is authorized or implemented. The new workflow is opt-in and the complete M4/M5 release is **not finished**.

Baseline: source commit `2a60e57`; reviewed fixes committed as `425d5ec` (rebased from local `dfea6eb` to preserve the remote README update). Before Phase 2, 155 deterministic tests passed, 22 paired forecast scenarios ran, 16 full engine exports passed, and LibreOffice verified 740 order/value formulas. See [investigation](IMPROVEMENT_RESULTS.md). The normalized candidate remains optional after its failed guard.

| Package | Status | Evidence / remaining work |
|---|---|---|
| P00 baseline | VERIFIED | Existing frozen manifests, checkpoint/lock hashes and test log referenced in investigation |
| P01 schema | IN_PROGRESS | Versioned 14-table dataset, exact quanta/money, known-at/effective views and runtime manifests implemented. Full typed contracts and exhaustive validation for every optional operational field remain. |
| P02 safe readers | VERIFIED | Bounded XLSX/CSV/real BIFF XLS; malformed/active/oversized inputs rejected; Unicode/date/formula-cache tests. Supported scope in [import guide](IMPORT_GUIDE.md). |
| P03 mapping profiles | IN_PROGRESS | Confirmed aliases, typed samples, multilingual names, header fingerprints, ranges, multilevel/wide mappings and source transforms. More merged-header GUI and semantic-drift acceptance fixtures remain. |
| P04 normalization | VERIFIED | Gross sales/returns/linked cancellations, source-ID deduplication, exact source controls, native frequency, explicit coverage and point-in-time revisions tested. Unsupported correction conventions fail closed. |
| P05 import UI | VERIFIED | Five-file import → forecast-only → plan → review → download passes AppTest; legacy workflow retained. |
| P06 quantities | VERIFIED | Shared pack/MOQ/LCM/cap/split/partial engine; 300 brute-force quantity cases and exact purchase-price/budget regression. |
| P07 supplier integration | VERIFIED | Confirmed effective terms, explicit units, calendars, source case-price conversion, live/CLI/optimizer/simulator/export shared quantities. |
| P08 dated projection | VERIFIED | Partial receipts, cancelled pipeline, stock/backlog separation, reservations and firm-demand confirmation; 200 randomized 12-period ledger trials. |
| P09 forecasting | IN_PROGRESS | Last/mean4/SES/SBA/TSB/seasonal/empirical/manual paths and prior-only selection implemented. Canonical-to-legacy neural forecast wrapper is not integrated; the original neural workflow remains available separately. |
| P10 uncertainty | IN_PROGRESS | Nonnegative joint cumulative paths, earlier-origin calibration on 22 cases, offline native TabICL API spike and CPU benchmarks passed. Broad native comparison/calibration and promotion gates remain. |
| P11 replenishment | IN_PROGRESS | Dated periodic review, scenario quantity search, reprojected feasible orders and explicit shortage warnings implemented. Empirical lead-distribution planning and broader variable-review policy validation remain. |
| P12 simulation | IN_PROGRESS | Shared-planner scenario simulator with own-sales feedback, partial receipts, seeded delays, terminal accounting and conservation verified. Rich commitment/movement/cancellation replay is gated and explicitly rejected. |
| P13 optimization | VERIFIED | Bounded candidate MILP, zero candidates, independent Decimal/rational checks, per-currency budgets, supplier minima/fees and timeout-incumbent tests. Integrated utility objective is disclosed, not claimed to be globally cost optimal. |
| P14 reporting | VERIFIED | Materialized draft exports, exact-content review, overrides/revalidation, local history/deletion, worker cancellation/limits and CLI. Native LibreOffice preserved quantities, values and literal strings. |
| P15 validation | IN_PROGRESS | 196 tests passed, 22 saved inputs checked, raw UCI/M5 subsets imported, CPU measurements and Linux CI configuration added. Remote CI execution, Windows compatibility, fuller adversarial/replay suites and CPU Torch advisory coverage remain unverified. |
| P16 customer pilot | BLOCKED | Requires customer records, definitions and shadow-operation acceptance |

Evidence: [results and research](PHASE_2_RESULTS.md), [per-case comparisons](PHASE_2_COMPARISON.csv), deterministic tests under `tests/test_phase2_*.py`, and local manifests under `output/phase2_20261206/` (ignored deliberately). VERIFIED refers to the supported, tested behavior described in the row; it does not certify customer operating readiness or close the remaining gates in other rows.

Next technical packages, in dependency order: complete canonical optional-field contracts and difficult import fixtures; integrate the legacy neural backend without inventing costs; evaluate native/multi-horizon calibration; add empirical lead scenarios and richer event replay; validate expected-cost candidate generation and cross-platform installation. Then conduct the external shadow pilot. No claim that all of Phase 2, every input format or every purchasing scenario is complete.
