# StockZero remaining implementation backlog

Recorded before code changes on12 December2026. Baseline `2dc4980`. Existing behavior and failures are described in [the independent audit](STOCKZERO_IMPLEMENTATION_AUDIT.md). Status is evidence-based, not a file-presence or historical-percentage score.

| ID | Phase / priority | Work | Acceptance | State |
|---|---|---|---|---|
| CI-01 | 1 / critical | Inspect remote runs, PRs, concurrency and cancellation evidence | Preserve exact failed/cancelled/successful observations without guessing cause | Inspected; cause unavailable |
| CI-02 | 1 / critical | Emit machine-readable test counts, duration, skips and failures; retain full suite | Hand fail/skip runner fixtures and full existing suite pass; per-platform CI artifacts | Accepted:356 tests, no skips; Linux/Windows/macOS CI passed |
| CI-03 | 1 / critical | Clean locked installation and22-input/native regression | Fresh install pip check/full tests; all input hashes/quantities/metrics reconcile | Local accepted:356 tests;22 cases unchanged; native passed |
| UI-01 | 2 / critical | Bind method selection to worker config; reject conflicting advanced JSON | Requested and actual methods explicit; no silent override/fallback; stale approval invalidated | Implemented; worker/config/export contracts and tests passed |
| UI-02 | 2 / critical | Real adaptive browser import→forecast→plan→review→download | Downloaded backend JSON actual method adaptive and exported manifest matches; test reruns | Accepted in real browser; requested/actual adaptive confirmed in JSON/display/Excel |
| DATA-01 | 3 / high | Inspect parser ambiguity, locales, aliases/header/formula semantics | Independent synthetic corpus measures correct suggestions, false mappings, reconciliation/rejections, timing/RSS | Scoped locale changes accepted; 72 CSV/XLSX variants reconcile, no false preselection; arbitrary layouts remain unsupported |
| FC-01 | 4 / high | Research/implement justified earlier-only demand classification and lightweight candidates | Causal tests; fixed development/calibration protocol; no default change without predeclared evidence | Causal candidates/classification tested; new frozen study complete; no default promotion |
| CAL-01 | 5 / high | Horizon/regime uncertainty evidence and diagnostics | P50/75/90/95/99 support/counts/coverage/limits; coherent inventory horizons | Evidence/reporting implemented; customer calibration and extreme-tail guarantees not established |
| SUP-01 | 6 / high | Supplier reliability/censoring diagnostics | Distinguish completion selection bias, missing dates and supplied assumptions; do not fabricate probabilities | As-of censored-history diagnostics accepted; probabilities assumption-conditional; supplier selection unaccepted |
| INV-01 | 7 / high | Explainable inventory diagnostics and policy gaps | Tested input-supported stockout/excess/cost/supplier explanations; preserve exact constraints | Verified explanations/EOQ/cover/ABC-XYZ diagnostics accepted; continuous review/dynamic expiry/global supplier optimum not added |
| VAL-01 | 8 / high | New locked matched business scenarios | Same demand/supply/constraints/own-state feedback; retained losses, conservation, raw hashes | 66 matched synthetic runs complete and conserved; public cohorts remain exposed regressions; no customer savings |
| PILOT-01 | 9 / high | Customer materials and UX acceptance | Actual checked sample/template, anonymization/shadow/comparison forms; no fake customer outcomes | Real sample/native export and blank materials accepted; genuine customer cycles/sign-off pending |
| PERF-01 | 10 / high | Stage-specific bounded benchmarks and release/security validation | Measured supported sizes; explicit rejection/limit/skip at unsupported sizes; CI/native evidence | Resource preflight/shared-style fix; bounded measurements; 388-test combined run/native/browser accepted; all ten implementation CI runs passed on Linux/Windows/macOS |
| EXTERNAL-01 | cross-phase | Genuine customer records, meanings, prospective shadow cycles/sign-off | Customer evidence, financial reconciliation and acceptance | External; not software-completable |
| EXTERNAL-02 | cross-phase | Native Windows Excel/macOS GUI, ACL and full assistive-tech checks | Actually execute intended environment | External environment |

Eight requested reports will link exact evidence as it becomes available: audit, backlog, forecast benchmark, replenishment validation, compatibility, performance, pilot readiness and final completion. In-progress reports must not imply executed acceptance. Existing22 workbooks and every previously scored public cohort are exposed regression inputs. Any new default-promotion study must reserve independent final data first.

## Continuation acceptance — 13 December 2026

Ten independent phase packages are published as draft PRs 1–10. Combined detached integration passed 388 tests, zero failures/skips, all 22 exposed regression cases unchanged, native Calc and real adaptive browser downloads verified. All ten phases passed Linux/Windows/macOS CI at the recorded implementation commits. Subsequent evidence-only updates are distinguished from those runtime acceptance records. These counts are bounded acceptance gates, not a replacement overall completion percentage. Main remains unchanged pending explicit merge authorization. Additive CLI conflicts were resolved and five new commands exercised in the detached integration only; actual merges require equivalent resolution and fresh checks.

The [final evidence ledger](https://github.com/08arunrathore-debug/stockzero/blob/feat/performance-and-accessibility/STOCKZERO_FINAL_COMPLETION_REPORT.md) records per-phase files/tests/benchmarks, retained failures, PRs, limits and operational/commercial gates. External rows above remain pending. Additional policies, arbitrary spreadsheet compatibility and customer-calibrated guarantees are not represented as completed merely because a diagnostic helper exists.

## Permanent integration follow-up

Upstream main now includes PR #1 at e4c2d2b. The remaining phase changes are combined on feat/release-validation with explicit CLI/UI/export reconciliation and two new integration tests. This provides an alternative review path while retaining the individual phase PRs. No merge or closure of the remaining PRs is automatic. See [release integration](STOCKZERO_RELEASE_INTEGRATION.md) for head-specific validation.


## Advanced expansion update — 18 December 2026

The original release evidence above is historical. New advanced implementation and remaining acceptance gates are tracked in [the advanced report](STOCKZERO_ADVANCED_IMPLEMENTATION.md) and [requirement matrix](STOCKZERO_ADVANCED_REQUIREMENTS.md). Do not interpret the prior completion estimate as acceptance of the new scope, genuine customer outcomes or all-platform CI.
