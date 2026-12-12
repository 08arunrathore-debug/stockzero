# StockZero remaining implementation backlog

Recorded before code changes on12 December2026. Baseline `2dc4980`. Existing behavior and failures are described in [the independent audit](STOCKZERO_IMPLEMENTATION_AUDIT.md). Status is evidence-based, not a file-presence or historical-percentage score.

| ID | Phase / priority | Work | Acceptance | State |
|---|---|---|---|---|
| CI-01 | 1 / critical | Inspect remote runs, PRs, concurrency and cancellation evidence | Preserve exact failed/cancelled/successful observations without guessing cause | Inspected; cause unavailable |
| CI-02 | 1 / critical | Emit machine-readable test counts, duration, skips and failures; retain full suite | Hand fail/skip runner fixtures and full existing suite pass; per-platform CI artifacts | Local accepted:356 tests, no skips; remote CI pending |
| CI-03 | 1 / critical | Clean locked installation and22-input/native regression | Fresh install pip check/full tests; all input hashes/quantities/metrics reconcile | Local accepted:356 tests;22 cases unchanged; native passed |
| UI-01 | 2 / critical | Bind method selection to worker config; reject conflicting advanced JSON | Requested and actual methods explicit; no silent override/fallback; stale approval invalidated | Pending |
| UI-02 | 2 / critical | Real adaptive browser import→forecast→plan→review→download | Downloaded backend JSON actual method adaptive and exported manifest matches; test reruns | Pending |
| DATA-01 | 3 / high | Inspect parser ambiguity, locales, aliases/header/formula semantics | Independent synthetic corpus measures correct suggestions, false mappings, reconciliation/rejections, timing/RSS | Pending |
| FC-01 | 4 / high | Research/implement justified earlier-only demand classification and lightweight candidates | Causal tests; fixed development/calibration protocol; no default change without predeclared evidence | Pending |
| CAL-01 | 5 / high | Horizon/regime uncertainty evidence and diagnostics | P50/75/90/95/99 support/counts/coverage/limits; coherent inventory horizons | Pending |
| SUP-01 | 6 / high | Supplier reliability/censoring diagnostics | Distinguish completion selection bias, missing dates and supplied assumptions; do not fabricate probabilities | Pending |
| INV-01 | 7 / high | Explainable inventory diagnostics and policy gaps | Tested input-supported stockout/excess/cost/supplier explanations; preserve exact constraints | Pending |
| VAL-01 | 8 / high | New locked matched business scenarios | Same demand/supply/constraints/own-state feedback; retained losses, conservation, raw hashes | Pending |
| PILOT-01 | 9 / high | Customer materials and UX acceptance | Actual checked sample/template, anonymization/shadow/comparison forms; no fake customer outcomes | Pending |
| PERF-01 | 10 / high | Stage-specific bounded benchmarks and release/security validation | Measured supported sizes; explicit rejection/limit/skip at unsupported sizes; CI/native evidence | Pending |
| EXTERNAL-01 | cross-phase | Genuine customer records, meanings, prospective shadow cycles/sign-off | Customer evidence, financial reconciliation and acceptance | External; not software-completable |
| EXTERNAL-02 | cross-phase | Native Windows Excel/macOS GUI, ACL and full assistive-tech checks | Actually execute intended environment | External environment |

Eight requested reports will link exact evidence as it becomes available: audit, backlog, forecast benchmark, replenishment validation, compatibility, performance, pilot readiness and final completion. In-progress reports must not imply executed acceptance. Existing22 workbooks and every previously scored public cohort are exposed regression inputs. Any new default-promotion study must reserve independent final data first.
