# Remaining-items completion — 9 December 2026

The remaining local implementation work is complete within the supported advisory scope. Forecast calibration and customer operational acceptance are separate gates: testing a model does not make failed regimes pass. This increment retains the failures and does not promote a model or claim verified savings.

| Previously open item | Implemented result | Acceptance boundary |
|---|---|---|
| Counterfactual inherited PO changes | Physical pipeline and planner knowledge separated; effective-time quantity amendments, cancellation reversals/reopening, review-boundary receipts, exact conservation and an explicit exogenous-change gate. | Inherited future edits must truly be independent of the compared policy; unreconciled pre-origin changes are rejected. |
| Independent tail and policy evidence | Frozen independent synthetic replicates, matched production-planner cost/service comparisons, and 100 previously unused public series. Source/package binding rejects mixed implementations. | Shift/persistence and public coverage failures are retained. No universal superiority or calibrated P99 claim. |
| Distinct fill-rate targeting | Smallest integer quantity meeting pooled immediate new-demand fill, explicit unattainability, pack/capacity/budget revalidation, UI and Excel results. | Scenario estimates include pre-arrival losses; zero-demand fill is undefined. Cost ratios do not define a fill target. |
| Linked demand/lead and uncertain receipt assumptions | Confirmed forecast/origin/pipeline-bound cases, calendar-aware receipts, original path pairing, bounded sampling and all-case hard-capacity checks. | User assumptions do not estimate real supplier reliability or dependence; order crossover remains advisory finite-window analysis. |
| UI integration and bounded accessibility | Saved-profile-after-source semantics fixed, approvals invalidated on changed profiles, sequential regression fixtures and real local Chromium flow. | Responsive naming/keyboard checks are not full WCAG, native Windows/macOS or screen-reader certification. |
| Reproducibility and export | Finer explicit public quantity scale, strict spreadsheet JSON, exact-key authoritative manifest JSON, lossless bounded chunks, literal formula-like strings and updated guides. | Published normalized sales are not physical purchase units or uncensored demand. |

[Local verification](validation/phase2_remaining/summary.json) records final tests, 22 unchanged workbook regressions, native LibreOffice and browser checks. [Independent aggregate results](validation/phase2_remaining/independent.json) preserve protocol/source hashes, all regime outcomes, raw-result hashes, runtime and peak memory. [The operational scenario guide](OPERATIONAL_SCENARIOS.md) defines API/UI inputs and calculations; [the independent validation report](INDEPENDENT_POLICY_VALIDATION.md) explains the evaluation and failures.

Operational defects have explicit fail-before reproductions: inherited cancellation reversal/quantity amendment execution, capacity cases omitted by scenario sampling, and current-order receipts beyond the evaluated forecast. Sequential upload tests independently reproduce the saved-profile integration bug; the fixed import restores all 24 usable synthetic observations. Spreadsheet JSON rejects duplicate assumption keys rather than silently taking the last value. Authoritative JSON avoids ambiguous reconstruction when exact keys/series IDs contain dots.

## Gates that cannot be completed from these repository fixtures

- Genuine customer extracts, confirmed units/costs/lead assumptions, monetary-document reconciliation, purchasing-manager shadow cycles, observed outcomes and sign-off. Prepared intake material is available in the [pilot protocol](PILOT_PROTOCOL.md).
- Native Windows Excel/macOS spreadsheet and UI inspection, Windows ACL assurance and a full assistive-technology audit. Deterministic three-OS CI is recorded separately from these unexecuted checks.
- Successful prospective calibration and policy acceptance for the customer's actual regimes. Synthetic abrupt-shift and public-data undercoverage are genuine model limitations. Final cohorts must not be reused to tune and then advertised as untouched validation. Any new development candidate needs separate earlier training/calibration and a new locked evaluation.
- Finer within-period demand timing, actual supplier survival/dependence estimates and real probabilities for delivery cases require corresponding records. The app keeps bucket-start timing and explicit assumptions instead of inventing those facts.

The technical implementation is available for reviewed local experiments. Production operating acceptance and customer financial benefit remain unverified.
