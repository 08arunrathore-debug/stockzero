# Local security and platform audit

7 December 2026. This is a bounded application audit, not a security certification. Private business records, weights, environments and generated datasets remain excluded from Git.

## Controls and executed checks

| Area | Implemented / observed evidence | Limit |
|---|---|---|
| Spreadsheet intake | Existing bounded archive expansion, ZIP structure, XML parsing, cells/rows/columns and byte checks; macros/active content/external links, malformed archives and uncached formulas fail safely. Regression fixtures include real BIFF XLS and malicious formula-like values. | Arbitrary hostile parser exploits are not ruled out. XLS/XLSX readers are not a general malware sandbox. |
| Reviewed export | Text is written as literal strings, control characters bounded, exact materialized quantities/prices reverified, review hash required. Added forecast/dataset identity binding and selected-discount display-price test. | Editing a materialized workbook does not run a verified purchasing policy. Re-import and re-review changes. |
| Native interoperability | LibreOffice reopened/resaved seven sheets; quantity12 and INR6 unchanged, injection strings remained literal. Eleven constant-boolean rewrites independently matched original boolean cells. | This is the measured synthetic fixture; every Excel installation is not certified. |
| Paths and storage | Safe record identifiers, symlink output/store guards, atomic file replacement, POSIX private file/directory permissions, temporary cleanup and worker cancellation retained. Oversized JSON writes cannot replace valid records. | Windows ACL equivalence is not established by POSIX chmod. Downloads/originals are outside local-history deletion. |
| Configuration | GUI and CLI use strict duplicate-key/nonfinite JSON parsing. Null, explicit zero and absent values remain distinct. | User-confirmed assumptions can still be incorrect business facts. |
| Offline processing | Canonical CLI and isolated import/forecast/plan/simulate workers deny Python DNS, IPv4/IPv6 TCP connect/connect_ex and UDP sendto during processing. Actual checkpoint throughput benchmarks recorded no attempted socket connect. Auto-download is disabled. | This guard is application-level, not an OS firewall or isolation against arbitrary native/untrusted code. Browser-to-localhost Streamlit traffic is separate. Public download/install/advisory tools are explicit online setup/maintenance. Legacy command-line model setup retains its documented download option. |
| Resource exhaustion | Upload/archive/table/path/series guards, CPU parameters, parent watchdog, time/RSS cancellation; 50MiB saved/result JSON and150MiB job-request limits. | RSS polling can miss brief peaks; no guarantee that arbitrary100MiB input normalizes below50MiB. |
| Static checks | Compilation passed; AST scan found zero eval/exec, shell=True, pickle/joblib-load patterns in the package. | This limited rule scan is not a full semantic security review. |

## Dependency advisory coverage

Executed:

```bash
.venv/bin/python -m pip check
.venv/bin/python tools/audit_dependencies.py --lock requirements-lock.txt --lock requirements-forecast-lock.txt --output output/phase2_completion/security_osv.json
.venv/bin/python tools/check_source_safety.py
```

[OSV's official API](https://google.github.io/osv.dev/api/) returned **NO_INDEXED_MATCHES** for72 locked packages/73 queries. CPU PyTorch2.15.0+cpu was queried both as the exact distribution and as upstream2.15.0, closing the earlier skipped-upstream advisory query. This covers indexed upstream advisories; it does **not** independently audit CPU binary provenance or prove absence of vulnerabilities. Incomplete, failed, rate-limited or paginated responses are explicitly unavailable/error, never treated as a clean audit. The advisory output, versions and timestamp are preserved in [the compact evidence](validation/phase2_completion/summary.json).

[PyTorch's security policy](https://github.com/pytorch/pytorch/security/policy) treats model files as programs. Use a trusted local checkpoint with a recorded hash. The installed TabICL loader uses CPU mapping and weights_only=True, consistent with [torch.load documentation](https://docs.pytorch.org/docs/stable/generated/torch.load.html); that is not permission to load arbitrary untrusted checkpoints.

Installed distribution metadata was also inventoried for the exact lockfiles in the compact evidence. TabICL declares BSD3-Clause, and [its official license](https://github.com/soda-inria/tabicl/blob/main/LICENSE) separately identifies Apache2.0 for the forecast-derived code. [The original checkpoint page](https://huggingface.co/jingang/TabICL/blob/main/tabicl-regressor-v2-20260212.ckpt) declares BSD3-Clause and publishes the same SHA256 as the measured local file. Core dependencies declare their respective BSD/MIT/Apache or bundled multi-license expressions; their original notices must remain with distributions. Metadata inventory is not a comprehensive license adjudication. StockZero's existing repository license remains unchanged.

## Platform execution

A new Linux virtual environment installed the exact core lockfile including CPU PyTorch, passed pip check, full deterministic regression tests, CLI import→forecast→plan→review→export and worker success/cancellation/cleanup. Native LibreOffice checks ran separately in the working environment. Optional native forecast extras and real checkpoint tests ran in the pinned existing environment.

CI now includes Linux full tests/native export/security and Windows Python3.14 installation, strict JSON/offline/template tests, CLI/export/worker smoke. **Actual run status is recorded in [the final report](PHASE_2_FINAL_REPORT.md)**. A configured workflow is not a passed platform test. macOS and Windows native Excel/LibreOffice, full GUI/browser behavior, ACL equivalence and commercial deployment remain unverified.

## Data handling

Raw customer rows are not intentionally logged by the new workers. Canonical records and complete local error details remain on the operator's computer; invalid identifiers or source locations can appear in actionable validation errors. Remove unrelated personal information before intake. The operator controls local history and exports. No supplier purchasing, ERP writes, paid service or mandatory cloud data flow was added.

Observed CI: [run47843046376](https://github.com/08arunrathore-debug/stockzero/actions/runs/47843046376) completed successfully on implementation `f4416bb`. Both Linux full checks and Windows installation/CLI/export/worker smoke passed. Linux core-only OSV audit returned NO_INDEXED_MATCHES for61 packages/62 queries; the local core+forecast-extra inventory above covers72 packages/73 queries. Windows native spreadsheet/ACL/full-suite and macOS claims remain unverified.

After the available-stock correction, [run47846103269](https://github.com/08arunrathore-debug/stockzero/actions/runs/47846103269) succeeded on `e7869a2`: Linux258 tests in52.150s, native export, CLI/worker and core advisory checks; Windows installation,6 selected tests and CLI/worker smoke. The scope limitations above remain.
