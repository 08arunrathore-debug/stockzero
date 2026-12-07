# Phase 2 completion audit

Audit started 7 December 2026 against `7e1283706364dc1c72a3ac3f2255042a8cca273a`, clean `main`. The attachment is a read-only specification; it is not edited. `git ls-remote` and the remote tracking state are checked before publishing. No virtual environment, customer data, model weights or generated benchmark datasets belong in commits.

## Reproduced baseline

` .venv/bin/python -m unittest discover -s tests -v ` passed **196 tests in 58.693 seconds** (log stored locally under `.tmp/`). ` .venv/bin/python -m pip check ` passed. Linux Python 3.14.4, four logical CPUs. This test run overlapped other read-only audit work; it is not an isolated performance measurement.

The previously observed GitHub run for this commit passed: https://github.com/08arunrathore-debug/stockzero/actions/runs/47671954954. A new unauthenticated API request returned HTTP 403 rate limit; that failure is not a new successful CI observation. The existing full release reproducer is rerun with explicit public-data requirements, local checkpoint evidence and native LibreOffice export checks. Its result is recorded in the completion reports after it finishes.

## Architecture and independent findings

The original numbered weekly engine and UI coexist with a canonical 14-table import → forecast bundle → dated planner → exact supplier constraint engine → bounded MILP → reviewed export pipeline. CLI and isolated GUI workers call the same package functions. The new statistical forecasts construct nonnegative joint paths; the old neural engine currently has a separate contract. Money uses Decimal and original purchase-price denominators; inventory uses integer base quanta. No currency conversion or customer facts should be invented.

| Package | Baseline verified scope | Defect or missing acceptance | Implementation / acceptance |
|---|---|---|---|
| P01 | Versioned tables, exact quantities, time filtering | Dictionary rows leave optional types, references, versions and calendars inconsistently validated; malformed optional timestamps may escape QualityReport | Reusable typed field contracts and source-aware issues; invalid optional data blocks recommendations; preserve sparse valid forecast-only inputs |
| P03 | Confirmed mappings, ranges, wide/multilevel imports | Preview omits merge metadata; XLS merge tuples incompatible with string range parser; first header hash alone misses semantic/type drift; hidden rules incomplete | Shared preview metadata, explicit hidden handling, profile migration and structural/type/unit/currency evidence; adversarial independent fixtures |
| P09 | Statistical, intermittent, manual candidates | Neural workflow disconnected; an ineligible method can silently become empirical | Explicit canonical offline CPU neural backends and declared eligibility/fallback; future-data perturbation tests; preserve original engine |
| P10 | Coherent cumulative paths and diagnostics | Native feasibility spike is not integration/calibration; no fresh split evaluation or broad promotion proof | Historical-only transformations, explicit joint dependence construction, separate development/calibration/final evaluation, full accuracy metrics and promotion decisions |
| P11 | Dated deterministic periodic policy | Empirical lead estimator unused; review and random lead coverage incomplete | Linked as-of order/receipt lead scenarios, explicit insufficient-data action, shared dated demand × lead projection and schedule tests |
| P12 | Supported counterfactual own-sales simulation | Commitments/movements rejected; no historical operational replay; global review cadence | Separate historical replay and supported counterfactual exogenous events; snapshot reconciliation, hand reference ledgers, randomized conservation; unsupported events still fail closed |
| P13 | Verified finite candidates and per-currency budgets | Weighted coverage is not expected cost; explicit price tiers absent | Shared exact tier pricing, per-currency scenario expected-cost candidates, independent enumeration and result verification; no global optimality claim |
| P14 | Review hashes, draft Excel, local history, worker controls | New backend/replay/optimizer APIs need common UI/CLI access and provenance | Shared actions/config; explicit model and replay selection; export reviewed materializations; old UI preserved |
| P15 | 196 tests, 22 exposed cases, Linux/native checks | Windows and advisory coverage incomplete; final sets and larger neural workloads not verified | Fresh independent operational fixtures/public availability data, installation/CI/platform/security checks, bounded benchmarks and honest limitations |
| P16 | Existing pilot protocol | Customer participation absent; templates/onboarding incomplete | Complete local onboarding/templates/checklists/feedback preparation; customer records, prospective outcomes and sign-off remain BLOCKED_EXTERNAL |

P00/P02/P04/P05/P06/P07/P08 remain subject to regression verification; their existing functioning code will be extended where needed, not rebuilt. A passed test count does not prove every business convention is supported.

## Order, dependencies and gates

1. Baseline audit and reproducibility before mutations.
2. Canonical contracts/readers/mapping acceptance; preserve exact identifiers and explicit unknowns.
3. Neural interface and native API research; shared forecast output with explicit planning eligibility.
4. Frozen chronological uncertainty/accuracy evaluation; no default promotion from the exposed 22 cases.
5. Empirical lead scenarios, supplier pricing/cost allocation and separate replay modes.
6. UI/CLI/reporting integration, resource/failure recovery, cross-platform and security checks.
7. Complete documentation and pilot preparation, commit verified changes, push and observe actual CI.

Dependencies: existing locked CPU PyTorch/TabICL; native forecast extras remain separately pinned; local trusted checkpoint; SciPy MILP; LibreOffice for interoperability; public dataset access with license/source hashes; external Windows runner; genuine customer operations for P16. Missing artifacts and failed checks must be reported explicitly while independent work continues.

## Findings resolved during implementation

- Explicit mapped completeness/native frequency were overwritten by global import defaults; row facts now prevail and mixed grains fail explicitly.
- A named statistical point could differ from its formula after clipped scenario sampling; formula point and scenario mean are now separate.
- Fully completed historical orders could falsely require a future ETA; remaining-balance validation now distinguishes completed orders.
- New source `max_order_value` could otherwise be ignored; solver and exact verification enforce its combined supplier goods limit. Unsupported supplier-policy keys fail.
- Unsupported fill-rate objectives no longer risk being interpreted as cycle-service targets; they block with an actionable reason. Allocation failures preserve prior blocking causes.
- Discounted purchase-unit display and model provenance were incomplete in Excel; selected tiers and checkpoint metadata now travel with the matching reviewed plan/bundle/dataset.
- Strict GUI JSON and atomic size bounds now match CLI/history semantics; oversized result writes cannot leave a saved record that cannot be read.
- Counterfactual initial-state construction could subtract unusable/reserved components twice from an already-available snapshot. It now matches live planning and historical replay; the independent stock10−demand8=ending2 check covers all three paths.

The baseline GitHub success was subsequently independently fetched through the connected GitHub tool, avoiding the unauthenticated rate limit. Final tests, new public data, benchmark/CI evidence and unresolved scopes are recorded in [the final report](PHASE_2_FINAL_REPORT.md). No unsupported customer readiness claim closes the open gates.

Final fresh-install regression: **258 tests passed in52.506s**, zero failures/skips. This adds62 independent completion tests to the196-test baseline. Linux source compilation, AST checks, pip consistency, CLI/worker smoke and the22-case/native release reproducer also passed. Full recorded evidence is linked from the final report.

Publication verification: implementation `f4416bb` was pushed without environments/weights/raw artifacts; [GitHub run47843046376](https://github.com/08arunrathore-debug/stockzero/actions/runs/47843046376) succeeded on Linux and Windows smoke. The final report and structured CI evidence record exact scope; no configured-only test is represented as execution.
