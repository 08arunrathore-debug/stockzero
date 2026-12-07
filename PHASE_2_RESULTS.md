# Phase 2 implementation and research results

**7 December 2026 update:** [The completion report](PHASE_2_FINAL_REPORT.md) supersedes the implementation-status and platform gaps below. The independently reproduced baseline was196 tests; the latest full count/CI is recorded there and in [compact evidence](validation/phase2_completion/summary.json). Canonical neural backends, richer contracts/import profiles, empirical leads, expected-cost candidates, operational replay and pilot preparation are implemented for the documented scope. [New model comparisons](FORECAST_MODEL_COMPARISON.md) and [calibration results](FORECAST_CALIBRATION_REPORT.md) retain failures and no-promotion decisions. [Security](SECURITY_AUDIT.md) now includes exact/upstream CPU PyTorch advisory queries, and [resource results](PERFORMANCE_BENCHMARKS.md) include40-series real neural runs. The following6 December results remain a historical record; they are not overwritten as if the newer evidence had already existed.

6 December 2026. This is an experimental technical increment, not a completed production release. [Package status and remaining gates](PHASE_2_PROGRESS.md) track the full supplied specification. The earlier demand-evaluation fixes are committed as `425d5ec` (original local `dfea6eb` before synchronizing the remote README update); the original default neural model has not been silently replaced.

## What changed

The new local package adds versioned canonical records, safe confirmed multi-file imports, source reconciliation, forecast-only readiness, short-history baselines, coherent joint cumulative paths, dated replenishment and shared supplier lot constraints. It includes a bounded candidate optimizer, a supported-scope scenario simulator, exact purchase-unit price conversion, private local history, CLI, cancelable workers and reviewed materialized Excel drafts. The Streamlit workflow is opt-in. [Import instructions](IMPORT_GUIDE.md), [data meanings](DATA_CONTRACT.md), [policy assumptions](POLICY_GUIDE.md) and [pilot gates](PILOT_PROTOCOL.md) describe its limits.

New calculation defects found during implementation were fixed before shipping: remaining partial receipts cannot be credited early; tied conflicting stock snapshots and reused PO-line IDs cannot silently choose a record; versioned commitments are not summed twice; physical reservations require explicit accounting; rejected SKUs remain visible; historical future stock and orders cannot enter a counterfactual policy. Purchase prices retain their original denominator, preventing a repeating base-price decimal from falsely exceeding an exact budget. Lowercase currency codes cannot bypass budgets. These fixes have regression tests.

## Executed validation

| Check | Observed result |
|---|---|
| Full deterministic suite | 196 tests passed in 41.990 s; 155 pre-existing tests plus 41 new tests. No skips reported. |
| Quantity search | 300 randomized small cases compared with independently enumerated feasible quantities; required pack/MOQ/cap/split examples passed. |
| Inventory conservation | 200 randomized 12-period ledger trials across lost-sales and backorder modes, plus dated partial/cancel fixtures and a 20-period variable-delay scenario, passed. |
| UI integration | Five CSVs → confirmed profile/rules → import → forecast → constrained order → local review → download passed with Streamlit AppTest. Legacy UI regression tests passed. |
| Saved test inputs | All 22 previously exposed canonical workbooks imported for forecast-only use, produced future forecasts and ran eight-origin cumulative calibration diagnostics. No stock, costs or supplier facts were fabricated. |
| Raw UCI transactions | First 100,000 source rows examined; a fixed cohort from the first 10,000 rows supplied 1,016 events, 288 observed periods and 40 successful forecast series. Unknown locations/units and partial extract boundaries disclosed. |
| Raw M5 daily-wide | First ten archive rows and first 365 days supplied 3,650 native daily observations. Quantity reconciliation was exact and all ten series forecast successfully. |
| Real XLS | Public xlrd BIFF fixtures verified Unicode sheets, real dates and numeric values; the fixture containing cached Excel errors was correctly rejected. Notices retained with the fixtures. |
| Native Excel interoperability | LibreOffice opened/resaved the seven-sheet golden export. Quantity 12, one purchase case and INR 6 stayed unchanged. External formula-like strings remained literal. Calc rewrote three original booleans as constant TRUE formulas; these were independently matched to original booleans. |
| Dependency checks | `pip check` passed. pip-audit 2.10.1 reported zero known vulnerabilities for 60 indexed core dependencies; the CPU Torch build was not found on PyPI and was **not audited**. This is not a complete security certification. |
| CI/platform | Linux workflow added; remote CI outcome and Windows installation have not been observed. |

The golden workbook is materialized from the planner. It does not recalculate different purchasing decisions when someone edits an exported cell. Changes must go through the app/CLI and be revalidated and reviewed. The JSON manifest preserves exact prices and results.

## CPU measurements

One Linux process, existing Python 3.14 environment. RSS is cumulative peak process RSS, not incremental allocation and not whole-computer RAM. The workload includes other validation stages and is not a neural scaling benchmark.

| Task | Size | Wall time | Process peak RSS |
|---|---:|---:|---:|
| Transaction import/reconciliation | 1,000 rows | 0.031 s | 160 MiB |
| Transaction import/reconciliation | 10,000 rows | 0.320 s | 163 MiB |
| Transaction import/reconciliation | 100,000 rows | 3.137 s | 267 MiB |
| Empirical joint forecast, 156 history periods, H=16 | 10 SKUs | 0.036 s | 267 MiB |
| Same forecast workload | 40 SKUs | 0.194 s | 267 MiB |
| Same forecast workload | 100 SKUs | 0.519 s | 267 MiB |
| Same forecast workload | 500 SKUs | 4.909 s | 324 MiB |
| Same forecast workload | 1,000 SKUs | 17.259 s | 406 MiB |

GUI subprocess limits are 120 seconds and 1,400 MiB. Imports have byte, expanded archive, row, column and cell limits. Larger workloads are rejected, cancelled or fail explicitly; the above measurements do not establish support for arbitrary files of those sizes.

## Research trials and model decision

[Forecasting: Principles and Practice](https://otexts.com/fpp3/toolbox.html) supports chronological evaluation, benchmark comparisons and care when back-transforming forecasts. A monotone inverse transforms quantiles appropriately; inverse-log point values must not be presented as conditional means. We tested a causal origin-scale plus log1p quantile adapter without caps. It remains a research tool because it failed to improve consistently.

The [TSB paper](https://doi.org/10.1016/j.ejor.2011.05.018) motivates updating occurrence probability every period for sparse/obsolete demand. SBA/TSB candidates were added alongside last, mean4, SES, eligible seasonal and empirical candidates. Missing/stockout periods are not reinterpreted as zero demand. Historical or residual blocks provide nonnegative joint paths; their cumulative sums preserve horizon order, while calibration remains measured separately.

The additional paired experiment ran all 22 **previously exposed** cases. Its 16 reused cases and six additional historical windows are not fresh independent test datasets. It used the same earlier training/holdout rows, costs, checkpoint and four CPU estimators, with sequential model lifetimes. Total measured child wall time was 324.56 s and maximum sampled RSS 983.1 MiB. [Per-case costs](PHASE_2_COMPARISON.csv) preserve currency and row eligibility; GBP and USD are not summed.

| Log-transform candidate comparison | Reused 16 | Additional, already exposed 6 |
|---|---:|---:|
| Lower weekly target cost than raw TabICL | 7/16 | 4/6 |
| Lower cost than earlier origin-scaled TabICL | 3/16 | 1/6 |
| Lower cost than cost-aware four-week normal baseline | 13/16 | 6/6 |
| Lower cost than prior matched empirical baseline | 3/16 | 1/6 |

The candidate loses to the earlier normalized model in 18 of 22 cases. It is rejected for default promotion. The seasonal candidate had zero eligible rows in this experiment and is reported as unavailable, never as a zero-cost winner. Weekly target loss is not purchase-policy profit; the experiments cannot establish prospective savings or universal superiority.

The [native TabICL documentation](https://tabicl.readthedocs.io/en/latest/tutorials/time_series_forecasting.html) describes a newer forecasting API and explicitly notes limited public benchmarking. Its optional dependencies were installed separately and pinned in [the research lockfile](requirements-forecast-lock.txt). One deterministic M5 SKU, 88 context weeks and eight future weeks ran offline using the existing checkpoint. The first API attempt exposed the indexed-timestamp output; the adapter was fixed by restoring index columns. The passing run took 3.455 s in-process, used about 734 MiB peak RSS and returned finite, nonnegative outputs with correctly future-dated rows. This is an API feasibility spike, not a validated replacement or joint inventory-demand model.

[SciPy MILP documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html) distinguishes optimal, limited, infeasible and missing-incumbent outcomes. The optimizer accepts only independently verified incumbents and states that optimality applies to its supplied candidates. Its integrated objective is declared weighted coverage, not an unproven global expected-cost optimum. Real customer objectives still require confirmation.

## Reproduce and inspect

```bash
.venv/bin/python -m unittest discover -s tests -q
.venv/bin/python tools/validate_phase2_release.py
.venv/bin/python tools/validate_phase2_public_sources.py
.venv/bin/python tools/evaluate_phase2_candidates.py
.venv/bin/python tools/summarize_phase2_candidates.py
```

Full public reruns require the existing saved input/checkpoint manifests. CI explicitly uses `--fixture-only`, not a silent skip of unavailable public inputs. Optional native forecasting uses the separate research lockfile and an explicit local model path. Local output includes code/input/checkpoint hashes, package versions, forecasts, calibration detail, receipts/stock ledgers and native export checks under `output/phase2_20261206/`. Generated data, customer records, weights, temporary environments and `.venv/` are deliberately excluded from Git.

Full Phase 2 completion still requires the technical gates in [the progress table](PHASE_2_PROGRESS.md) and the external customer shadow pilot. It is not honest to claim every format, every policy scenario, 16/16 model wins or production readiness from this evidence.

## Final local completion validation,7 December2026

258 tests passed in52.506s in a new lockfile installation;196 original tests and62 new tests, no failures/skips. All22 exposed imports retained identical quantities and empirical calibration metrics. Real local-checkpoint regression/native worker→plan→review→export passed; direct cumulative planning was correctly blocked. The latest small evidence, source hashes, numerical comparisons, limitations and observed publication/CI are in [the final report](PHASE_2_FINAL_REPORT.md).

Publication CI [47843046376](https://github.com/08arunrathore-debug/stockzero/actions/runs/47843046376) succeeded on `f4416bb`: Linux257 tests/native export/core advisory checks, Windows6 tests and installation/CLI/worker smoke. [Structured platform evidence](validation/phase2_completion/ci.json) records the observed scope.

A subsequent opening-snapshot consistency check fixed double subtraction of unusable/reserved metadata from already-available stock in counterfactual simulation. The258-test count above includes the hand-calculated live/simulation/replay reference; the22-input/native reproducer was rerun after that correction. Earlier CI evidence remains correctly bound to its original commit.

After the available-stock correction, [run47846103269](https://github.com/08arunrathore-debug/stockzero/actions/runs/47846103269) succeeded on `e7869a2`: Linux258 tests in52.150s, native export, CLI/worker and core advisory checks; Windows installation,6 selected tests and CLI/worker smoke. The scope limitations above remain.
