# Phase 2 local technical release

Updated 8 December 2026. The supported local workflow is implemented: confirmed multi-file import → readiness checks → forecast → dated constrained plan → human review → draft export. Historical replay, counterfactual simulation, local history, backup/restore, legacy migration and forecast monitoring are available. Neural methods and scenario costs remain explicitly experimental; the customer pilot is a separate external acceptance milestone.

## 9 December continuation

The [remaining-items record](PHASE_2_REMAINING_COMPLETION.md) covers counterfactual inherited PO amendments/reversals, separate immediate-fill-rate targeting, explicit linked demand/lead and pipeline-ETA scenarios, saved-profile integration, and bounded browser checks. [Final local evidence](validation/phase2_remaining/summary.json) and [independent outcomes](validation/phase2_remaining/independent.json) supplement the historical checks below. Model coverage and policy comparisons have failures; no model is promoted.

Current continuation checks: **331 local tests passed**, all 22 regression inputs were unchanged, Linux native LibreOffice passed, and the nine-state/viewport browser audit passed. [CI run48213231524](https://github.com/08arunrathore-debug/stockzero/actions/runs/48213231524) passed 331 tests on each of Linux, Windows and macOS for implementation `5a9f1b3`. The independent96-policy run and tail/public experiments reproduced their prior outcomes exactly. Model coverage failures remain experimental acceptance limits.

## 8 December completion increment

- **Recoverable records:** bounded, SHA-256-checked backup manifests; strict JSON verification before restore; restore into a new private directory without overwriting the active store. Tampered, duplicate, unsafe, linked and oversized entries fail. A failed restore cleans its staging directory. Backups are unencrypted and include only saved records, not source uploads or checkpoints.
- **Explicit migration:** the original weekly workbook format migrates to canonical schema 2.0 with source hash and migration provenance. Undated legacy stock and aggregate open orders remain provenance, not invented dated operational facts. Mapping-profile migration retains its existing reviewed workflow. This is not a generic migration of undocumented third-party JSON schemas.
- **Replay:** quantity increases/reductions and cancellation reversals are atomic, auditable PO revisions. Live pipeline, receipt-balance validation and empirical lead extraction use the same effective-time ordering. Future-effective cancellations do not change current supply. Transfer links reconcile dispatch, receipt and in-transit stock across locations. Strict paired-transfer mode rejects missing links or counterpart scope; ordinary mode reports unresolved links explicitly.
- **Monitoring:** frozen forecasts bind content, configuration and supplied metadata. Only matured, covered labels are scored; observed/suspected stockouts are excluded. Marginal and cumulative metrics remain separate. Nonoverlapping windows, descriptive serial-dependence adjustments and tail sample checks avoid presenting small or dependent samples as independent evidence. Bias, coverage, distribution shifts, model age and changed source/supplier metadata trigger review. Configurations are not pooled. No automatic model replacement occurs.
- **Hardening:** Windows drive-style ZIP names, symlink members, external relationships and XML entities are rejected. JSON rejects nonfinite exponent overflow and excessive nesting. Saved-record symlinks are blocked. The static execution scan resolves import aliases. Full deterministic desktop CI replaces the earlier Windows-only smoke coverage and adds macOS; actual remote outcomes must be read separately from configuration.

## Commands

Run these with the installed environment. Replace example paths with your own.

```bash
python -m stockzero backup --store .stockzero --output output/records.zip
python -m stockzero restore output/records.zip --store .stockzero-restores/recovered
python -m stockzero history list datasets --store .stockzero-restores/recovered
python -m stockzero migrate-legacy weekly.xlsx --currency INR --date-format mdy --output output/canonical.json
python -m stockzero archive-forecast output/forecast.json --recorded-at 2026-12-08T00:00:00Z --output output/archive.json
python -m stockzero monitor output/actuals.json --archives output/archives.json --as-of 2027-01-08 --output output/monitoring.json
```

`archives.json` is a JSON list of frozen archive objects. Archive time must not precede the training/calibration information it contains, and must be at or before its forecast origin. Hashes prove content consistency, not independent historical timestamp attestation. A retrospective run must remain labelled retrospective. The app provides backup download, verified restore into a separate directory, and monitoring against imported actuals. Restoring does not silently replace active history.

## Reproducible checks

```bash
python -m unittest discover -s tests -q
python tools/check_source_safety.py
python tools/smoke_platform.py
python tools/validate_phase2_monitoring.py --output output/monitoring-stress.json
python tools/validate_phase2_release.py --output output/release
```

The release reproducer requires the 22 previously downloaded inputs and LibreOffice. CI explicitly uses `--fixture-only`, because private/local data must not be uploaded. The monitoring protocol fixes its seed and reference distribution in code before execution: 2,400 simulated origins per cohort, with IID, persistent and shifted demand. It tests monitoring behavior, not neural superiority or customer value. [Aggregate release evidence](validation/phase2_finish/summary.json) records executed counts and results.

The 8 December verification: **285 local tests passed** in 50.817 seconds, with no skips. All 22 saved-input hashes, imported quantities and calibration metrics matched the previous regression. Native LibreOffice preserved seven sheets, quantities, INR totals and literal injection fixtures. On implementation `ca77191`, [CI run 48077360029](https://github.com/08arunrathore-debug/stockzero/actions/runs/48077360029) passed all **285 tests on each of Linux, Windows and macOS**, plus CLI/worker and monitoring stress checks. Linux additionally passed native LibreOffice and core advisory checks. [Structured CI evidence](validation/phase2_finish/ci.json) retains the earlier failed attempts and successful corrected run. Later evidence-only commits do not change the tested implementation.

## Acceptance boundaries

The implementation supports bucket-start demand timing; late within-bucket commitments and intrabucket snapshots require finer input periods. Post-due commitment cancellation requires a linked backlog-release movement. Missing/overdue pipeline dates require correction or an explicitly supported scenario. Completed-order empirical leads can be selection biased, and independent demand/lead scenarios do not establish their real-world dependence. These cases remain explicit errors or assumptions rather than silently inferred facts.

The new stress tests do not establish calibrated 99% service on arbitrary real demand, justify a default neural promotion, certify arbitrary file safety, or prove unlimited scale. Existing 40-series neural and 1,000-series statistical measurements remain bounded workloads; 5,000-series forecasting is rejected. Native Windows Excel, macOS spreadsheet UI, Windows ACL equivalence and accessibility certification remain outside the executed local checks.

**Operational release still requires genuine customer data, confirmed policies, shadow cycles, feedback and sign-off.** Follow the [pilot protocol](PILOT_PROTOCOL.md). No customer savings or production-readiness claim is made from synthetic or public observed-sales tests.
