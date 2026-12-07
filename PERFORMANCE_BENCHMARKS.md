# CPU resource measurements

7 December 2026. Linux7.0/glibc2.43, Python3.14.4, two physical/four logical CPUs, 7,222.9 MiB physical RAM. Existing desktop applications remained open. RSS describes the measured process, not total laptop usage or a universal8GB guarantee. Versions and checkpoint hashes are retained in [summary.json](validation/phase2_completion/summary.json).

## Isolated core workloads

Fresh child processes were run serially with120-second/1,400MiB guards. RSS is sampled every20ms across the process tree; shared pages may be counted twice and brief peaks may be missed. Algorithm time excludes input generation; wall time includes interpreter/import/startup. Imports measure core normalization and reconciliation, **not** large JSON persistence or GUI transport. Forecasts use52 history periods, H8,32 paths, empirical method. Zero algorithm time for a rejected case means no completed forecast, not zero work.

| Task | Requested records/SKUs | Outcome | Algorithm seconds | Child wall seconds | Peak tree MiB |
|---|---:|---|---:|---:|---:|
| import | 1,000 | PASSED | 0.056 | 1.990 | 170.7 |
| import | 10,000 | PASSED | 0.537 | 1.647 | 188.8 |
| import | 100,000 | PASSED | 5.305 | 6.521 | 340.0 |
| import | 250,000 | PASSED | 15.230 | 16.926 | 592.3 |
| forecast | 10 | PASSED | 0.034 | 1.152 | 174.2 |
| forecast | 40 | PASSED | 0.080 | 1.215 | 176.6 |
| forecast | 100 | PASSED | 0.181 | 1.324 | 180.9 |
| forecast | 500 | PASSED | 0.866 | 2.147 | 208.8 |
| forecast | 1,000 | PASSED | 1.636 | 3.121 | 244.9 |
| forecast | 5,000 | REJECTED | 0.000 | 7.153 | 415.5 |

The 5,000-series case explicitly fails `SERIES_RESOURCE_LIMIT`; it is not supported. Import results reconcile exactly. GUI/CLI saved JSON and worker results have a50MiB bound; requests permit150MiB for base64 sources. Oversized writes fail atomically with a split/cohort message. The100MiB upload bound therefore does not promise that every100MiB source can fit its larger normalized JSON representation.

## Neural workloads and cache

Actual local checkpoint, four estimators, n_jobs1, batch1,48 historical weeks, H3. All counts below completed with no attempted network access under the benchmark guard. Fits include checkpoint setup; native timing instruments its underlying regressor. Model objects are freed between series; no two fitted model caches remain live.

| Backend | SKUs | Cache | Forecast seconds | Fit/setup seconds | Inference seconds | Peak tree MiB |
|---|---:|---|---:|---:|---:|---:|
| tabicl_regression | 10 | false | 19.36 | 4.76 | 12.00 | 664.0 |
| tabicl_regression | 40 | false | 77.57 | 19.59 | 47.83 | 670.5 |
| tabicl_native | 10 | false | 14.89 | 4.63 | 6.82 | 719.9 |
| tabicl_native | 40 | false | 57.91 | 17.97 | 27.59 | 722.5 |
| tabicl_direct | 10 | false | 19.73 | 5.18 | 12.02 | 667.6 |
| tabicl_direct | 40 | false | 76.84 | 18.90 | 47.78 | 667.6 |
| tabicl_regression | 1 | false | 1.99 | 0.51 | 1.23 | 636.7 |
| tabicl_regression | 1 | repr | 1.74 | 0.98 | 0.49 | 632.9 |
| tabicl_regression | 1 | true | 1.68 | 1.34 | 0.08 | 631.9 |

Cache variants were compared on only one short series; small memory differences are noise and cannot justify a scaling claim. False remains the conservative default. Native40-series inference completed in57.91s and722.5MiB tree RSS on this specific H3 workload. Regression40-series inference completed in77.57s and670.5MiB. Longer horizons/history can exceed the GUI120-second budget. Counts100/500/1,000 were deliberately tested as guard cases and rejected above the default40-series neural limit;5,000 also fails the global guard. Raising limits does not establish support.

## Matched before/after regression workload

The release reproducer uses156 history periods, H16. Same1,000-SKU empirical workload:20.728s before versus8.224s after, principally from grouping history once. These release measurements ran in a multi-stage process and are not isolated microbenchmarks. Cumulative process peak increased from409.3 to541.6MiB with broader contracts/evaluation/export state; no reduction in total peak is claimed.100k import took4.173s before and5.406s after additional validation. This is an explicit validation cost.

Fresh Linux lockfile installation, pip check, deterministic tests and platform CLI/worker smoke passed. Windows execution is tracked separately in [the final report](PHASE_2_FINAL_REPORT.md); no unexecuted platform or arbitrary large workbook is certified.

```bash
.venv/bin/python tools/benchmark_completion.py
.venv/bin/python tools/benchmark_completion_neural.py --help
.venv/bin/python tools/smoke_platform.py
```

Worker timeout, memory cancellation, parent exit and temporary cleanup remain separate acceptance checks. Benchmarks are generated synthetic operating workloads; they do not measure forecast quality or customer value.

Platform observation: [publication run47843046376](https://github.com/08arunrathore-debug/stockzero/actions/runs/47843046376) passed Linux full tests/native fixture export and Windows installation/CLI/worker smoke. Those runner checks are separate from this laptop CPU benchmark.
