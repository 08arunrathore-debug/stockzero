# Performance, security and release validation — 13 December 2026

Requirement: bounded measurements at realistic sizes, explicit unsupported workloads and defensive validation. Branch: feat/performance-and-accessibility, based on main 2dc4980. Existing limits are preserved.

Implemented an early optimizer candidate preflight: known oversized collections are rejected before materializing quantities, and iterators stop at the first excessive candidate. Two tests verify early rejection without invoking quantity construction and acceptance at the exact boundary. Workbook export now reuses immutable styles and currency formats rather than creating identical objects per cell. Formula-like strings remain explicitly literal and reviewed quantities remain materialized values.

The extended benchmark uses fresh child processes, a 120-second limit, a 1,400 MiB process-tree limit and 20 ms RSS sampling. This measures process memory, not whole-machine usage or neural-model memory. Machine: four logical CPUs and approximately 7,223 MiB physical RAM. The table ran alongside test suites; it is a contention stress observation, not a quiet-machine latency guarantee.

| Stage | Requested size | Result | Wall seconds | Peak tree MiB |
|---|---:|---|---:|---:|
| import | 100,000 | PASSED | 17.331 | 339.7 |
| import | 1,000,000 | REJECTED | 7.840 | 403.1 |
| forecast | 100 | PASSED | 12.003 | 181.1 |
| forecast | 1,000 | PASSED | 24.774 | 246.0 |
| guard | 10,000 | REJECTED | 12.843 | 178.0 |
| guard | 50,000 | REJECTED | 12.130 | 206.9 |
| optimize | 100 | PASSED | 8.712 | 177.8 |
| optimize | 1,000 | PASSED | 9.136 | 195.3 |
| export | 100 | PASSED | 16.778 | 192.5 |
| export | 1,000 | RESOURCE_LIMIT | 120.263 | 321.7 |

The one-million-row input is deliberately rejected by the cell limit; 10,000/50,000 series are rejected by the series limit. These are successful safeguards, not supported-scale performance claims. Finite optimization proves optimality within 300/3,000 supplied candidates only.

The initial export fixture omitted base units and an explicit order multiple. The planner correctly blocked it; the harness incorrectly asserted a positive quantity. That failed run is retained. After correcting the fixture, 100-SKU export passed; 1,000-SKU export reached the 120-second limit under contention. Before shared styles, an isolated 1,000-SKU export passed in 58.295 seconds at 314.9 MiB (forecast 7.185, planning 21.127, review/export 27.160 seconds). After shared styles it passed in 25.604 seconds at 353.6 MiB (forecast 2.702, planning 13.993, review/export 7.462 seconds). Both outputs preserve the asserted quantities. Different CPU contention means these timings do not establish a controlled speedup ratio; repeated quiet-machine profiling remains advisable.

Full phase-10 suite before style reuse: 355 passed, zero failures/skips, 235.839 seconds under contention. Latest code, including shared styles, passed the combined integration suite: **388 passed, zero failures/errors/skips in 66.127 seconds**. Existing export/security tests are retained. Native workbook validation and browser evidence are recorded separately in the final ledger.

Fresh OSV queries against the lockfile: 61 packages / 62 version queries, no indexed advisory matches. This does not prove vulnerability freedom, binary provenance or platform installation equivalence. Existing malicious XML/archive/formula input defenses, bounded resources, local backup-integrity checks and private stores are exercised by retained tests; no broad penetration-test or regulatory claim is made.

Changed: stockzero/replenishment/optimizer.py, stockzero/reporting.py, tools/benchmark_completion.py, tests/test_optimizer_resource_preflight.py and evidence in validation/implementation_20261213. PR/CI are recorded after publication in the final completion ledger. Native Windows Excel/macOS GUI, Windows ACLs and assistive-technology acceptance remain unrun. No full WCAG certification, neural 50,000-SKU capacity or verified customer performance is claimed. Completion is evidence-gated rather than a fabricated percentage.

Combined release verification completed: all 22 exposed workbook regression results match the previous accepted release exactly for input hashes, quantities and empirical metrics. Native LibreOffice retained seven sheets, 12 units and INR 6; formula-like text did not execute. The real browser passed nine state/width combinations and confirmed requested/actual adaptive identity in backend JSON, display and downloaded Excel. Five new CLI commands executed successfully together. Full evidence and the reviewed CLI conflict resolution are retained in this validation directory.

The performance implementation at 4252cec passed Linux, Windows and macOS CI in run 49050229580, with 355 tests on each platform. This is separate from the 388-test combined detached integration. Counts/timings are retained in phase10_ci.json.

A final combined run after descriptive/corpus follow-ups again passed 388 tests, zero failures/skips, in 49.982 seconds. Both test records and exact integration source hashes are preserved.
