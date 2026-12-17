# Advanced expansion requirements — 14 December 2026

Baseline: fetched main d75a22c52e40089dec7e6939bd845cf9193b4f15. Its complete tree is identical to the previously accepted combined candidate a6d563e. Main CI run 49107592079 is successful. PRs 6–10 remain open, but their production changes are already included through PR 11; they must not be reintegrated as new functionality. Existing 390 tests are retained. The user's untracked HTML report is preserved.

This matrix is written before new implementation. Historical 95% estimates are not reproducible weighted completion measures. Original technical scope, advanced expansion, customer validation and commercial acceptance are separate gates.

| ID | Requirement | Previous status | New acceptance gate | Current status |
|---|---|---|---|---|
| I1 | Exact mapping diagnostics | 180/216 correct preselected; 36 abstentions, not 36 wrong assignments | Enumerate each abstention and preserve false-assignment counts | Complete: all 36 recorded in validation/advanced |
| I2 | Context/semantic/locale mapping | Strict aliases and default-locale type checks | Context-specific exact aliases, explicit date/number rules; uncertain identities abstain | Implemented and targeted tests pass; full suite and UI integration tracked separately |
| I3 | Ragged CSV | Rejected | Opt-in bounded padding; preserve every supplied cell and source row; no truncation | Implemented and targeted tests pass; full suite and UI integration tracked separately |
| I4 | Held-out workbook corpus | 72 exposed CSV/XLSX cases | Freeze development/protocol before 200 distinct held-out structural cases; report precision, coverage, abstentions and reconciliation separately | Implemented and targeted tests pass; full suite and UI integration tracked separately |
| I5 | Profiles, formulas, relationships | Explicit ranges, drift fingerprints, safe caches, dimensions already supported | Preserve existing tests; add regression tests for new reader settings/context | Implemented and targeted tests pass; full suite and UI integration tracked separately |
| F1 | Forecast research and promotion | Many tested candidates; empirical default retained | Primary-source research and predeclared multi-metric promotion criteria | Pending |
| F2 | Per-series causal adaptation | Short-window prior selector and fixed ensemble | Prefix-only robust/ensemble selection, explainable fallback; no default change absent acceptance | Pending |
| F3 | Independent development/calibration/final data | Prior studies exposed | New seeds/partitions/protocol frozen before final scoring; report every loss | Pending |
| U1 | Multi-horizon uncertainty | Coherent paths and descriptive coverage | Evidence gates reach purchasing; small/dependent/censored/drifting cases explicit | Pending |
| U2 | Service claims | No customer calibration accepted | Quantile/tail/independence support and drift-aware recalibration tests; no IID fiction | Pending |
| S1 | Supplier alternatives | One preferred supplier required; history diagnostics only | Enumerate independently feasible alternatives with exact price/fees/calendar/lead assumptions | Pending |
| S2 | Split/emergency/disruption planning | Split lines within one rule; explicit scenarios | Bounded multi-supplier candidate allocation and independent hard-constraint verification | Pending |
| S3 | Reliability use | Conditional censored diagnostics | History/assumption distinction; inadequate support cannot fabricate probabilities | Pending |
| P1 | Continuous (s,Q)/(s,S) review | Not implemented | Explicit inventory-position accounting, reorder trigger, independent quantity constraints | Pending |
| P2 | Periodic review | Dated periodic protection already implemented | Retain existing behavior; explicit configured calendars and comparisons | Existing; regression required |
| P3 | Configurable ABC/XYZ policy support | Fixed descriptive thresholds only | Validate thresholds/service assignments; require confirmed annual value and complete history | Pending |
| P4 | Batch/expiry/FEFO | Not implemented | Dated batch conservation, FEFO fulfillment, expiry losses and shelf-life order restrictions | Pending |
| P5 | Dynamic multi-supplier replanning | Single-supplier rolling simulation | Own-state rolling decisions, bounded alternatives and receipt amendments | Pending |
| P6 | Location transfers | Movement reconciliation already supported; no proposal engine | Explicit excess/need, transit/cost/capacity, no double allocation | Pending |
| V1 | Matched advanced operational evaluation | 66 original runs conserved | New frozen scenarios for every new policy, common truth, full costs and conservation | Pending |
| V2 | Public data evaluation | Previously exposed cohorts retained | Usage-right evidence and untouched final partition; no customer-savings claim | Pending |
| X1 | Customer decision controls | Baseline intake/forecast/plan/review/export accepted | New decisions/options visible, explainable and configuration invalidates stale approvals | Pending |
| X2 | Browser/native/resource checks | Original adaptive browser and native Calc passed | Browser coverage of new controls, native export and bounded time/memory tests | Pending |
| X3 | Shadow-pilot records | Blank guides/checklists and readiness diagnostics | Pseudonymized intake, rule/stock/supplier confirmations, actual/recommended comparisons and acceptance records | Pending |
| G1 | Genuine customer/financial acceptance | Not supplied | Prospective confirmed records and sign-off | Customer-dependent |
| G2 | Native Windows/macOS and assistive technology | Python CI passed; native checks unavailable | Execute actual intended applications/technology | Environment-dependent |

Branches start from latest main for each independent phase. New merges require explicit authorization and successful checks. Every acceptance update must identify code, tests, independent outcomes and limitations; file presence is insufficient. No mandatory paid API, cloud service, hardware or sensor is introduced.
