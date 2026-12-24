# Purchasing integrity refinement — 24 December 2026

Based on the independently reproduced source audit of main `14126de`. These
changes address existing functionality, not a new commercial or expiry-aware
product claim. Drafts still require buyer review; the project never places orders.

| Audit finding | Correction |
|---|---|
| SZ-01 and SZ-12 — stale or malformed forecast artifacts | Each forecast series carries a SHA-256 fingerprint of normalized as-of demand/coverage/availability. Planning verifies the fingerprint, native calendar/time grid, lengths and joint paths, and rejects duplicate series. Stock and economic changes alone do not invalidate demand forecasts. Forecasts from older versions without a fingerprint remain readable but must be regenerated before purchasing. |
| SZ-02 — per-series override defeats budget rematerialization | Verified allocation quantities take precedence in the internal second pass; final materialization must match the selected quantities and pass independent budget/supplier/ledger verification before it is returned. Unverifiable results block orders. Public policy cannot skip allocation by setting internal state. |
| SZ-03, SZ-08 — inconsistent PO/supplier policy resolution | Readiness and planning resolve PO versions with both known and effective times and share the same effective policy settings. |
| SZ-04 — future-only or unrelated rows falsely imply current coverage | As-of PO and commitment evidence is scoped by exact product and location. A series with no such records requires explicit absence confirmation. A commitment already known at the origin may be due in the future. |
| SZ-05 and SZ-06 — invalid native periods/partial coverage | Use local business-time bucket duration, consistent anchors and non-overlapping periods. Generate covered zeroes only for complete covered and active buckets. Persist partial edge coverage on event records for later as-of reconstruction. |
| SZ-07 — zero-order baseline blocks a feasible firm movement | A projection unable to execute a firm outbound or reservation is treated as an infeasible candidate. Include firm movement quantities in bounds and search for a quantity that satisfies them. Report an unattainable movement or insufficient hard constraints explicitly. Expected-cost allocation with a mandatory positive movement is held for review rather than inventing a feasible zero candidate. |
| SZ-09 — auto picks an unrequested fallback | Score eligible methods on common earlier origins. When none have adequate comparable support, return NO_FORECAST unless an explicit statistical fallback is supplied. |
| SZ-10 — oversized fixed calendar lead crashes | Validate the converted lead duration for calendar, business and bucket units before timedelta arithmetic. |
| SZ-11 — reviewed export accepts invalid ledger balances | Independently check nonnegative physical, backlog, reserved and pipeline quantities, stock/commitment/pipeline conservation, demand accounting and continuity between periods before review/export. |

The regression cases live in `tests/test_purchasing_integrity_regressions.py`.
The earlier model comparison results are not overwritten: a fixed validation
protocol and actual customer acceptance remain separate requirements. No new
baseline winner, service guarantee, waste reduction or customer savings is asserted.

## Remaining product scope

Daily per-lot expiry tracking, FEFO, actual waste reconciliation, calibrated
customer demand evidence and pooled warehouse procurement are distinct work.
Existing aggregate disposal and usable-stock features do not implement expiry
prediction or batch-level replenishment.


## Separate advanced candidate

As of this review, draft PR #18 (`feat/advanced-release-integration`, head
`c2ec132`) remains open, and includes the draft PR #15 FEFO/continuous-review
work. It is not part of the audited main. Inspection of its corresponding
forecast, validation, planning and export modules shows the key pre-fix
logic is still present. This refinement is intentionally a separate branch
from current main. Reconcile overlapping code and rerun the exact regressions
on the combined candidate before merging advanced changes; do not blindly
merge both and do not duplicate the existing FEFO implementation.

## Local verification

- Fresh locked CPU environment, Python 3.12.16: dependency consistency passed.
- Full suite: **402/402 passed**, 0 failures, errors or skips, 149.957 seconds (390 existing + 12 new regression tests).
- AST source safety: 0 findings; compilation and staged whitespace checks passed.
- This is local Linux evidence, not a claim of completed hosted cross-platform CI or customer acceptance.

## Before/after behavior comparison

Executed the same deterministic synthetic harness on the original main
`14126de` and the refined working tree, using the same locked environment.
**31 of 31 valid cases were structurally identical** (forecast method, point
values, joint paths, quantiles, recommendations, statuses, cost, dates,
projections and purchase worksheet cells; volatile review/run metadata
excluded). Coverage included zero and positive stock, three lead durations,
11 model selectors, pack/MOQ, dated partial receipts, budgets, fill rate,
backorders, manual forecast, censored demand, expected cost, the imported
golden fixture and two closed-loop simulations. The fixture still recommends
12 units for INR 6; the ordinary budget case remains 4 units for INR 2.
The two simulation totals remain INR 31.8 and INR 70.2 with conserved ledgers.
The deliberately invalid counterexamples are fixed rather than preserved.

Reproduce by running `PYTHONPATH=. python tools/compare_purchasing_integrity.py`
from the refined checkout and the same script (with the baseline checkout
on PYTHONPATH) from the original checkout. Compare emitted JSON structurally.
This is a preservation test, not real-world forecast accuracy evidence.

## Performance investigation

A single original fixture benchmark observed 14.97 s for 100k transactions
and 11.64 s for 1000 SKU forecasts; the first refined run observed 22.77 s
and 15.51 s respectively. A follow-up after removing unnecessary event
period calculations and per-observation JSON serialization observed 27.98 s
and 15.16 s. Load differed between runs; CPU-time paired measurements
confirmed some overhead on smaller workloads, so further bounded caching
of immutable timestamp strings/native boundaries and reuse of coverage
intervals were added. Cache size is limited to 8192 entries, and invalid
input validation remains unchanged. Forecast median process CPU time at
100 SKU was 1.096 s original (4 measurements), 1.456 s intermediate
(4 measurements), 1.240 s after caching (2 measurements). At 10k
transaction rows, process CPU observations were 1.02–1.37 s original,
1.27–1.59 s intermediate, 5.35/1.47 s cached; the outlier is retained.
No speedup or non-regression guarantee is claimed. This branch prioritizes
preventing incorrect purchasing and will need more controlled throughput
measurement before a production-scale performance claim. No privacy or
business constraints were weakened to make a benchmark pass.

### Final refined source acceptance

All **402/402 tests passed again** after bounded caching (0 skipped, failed
or errored, 302.328 s test-runner duration on this shared cloud computer).
Final 31-case comparison remained exactly equal. The final CLI/worker smoke
passed import, forecast, plan, review, Excel export, exact quantities and
money, and worker cancellation/cleanup. Native Excel/LibreOffice and hosted
Windows/macOS verification remain separate.

### Timestamp-equivalent availability follow-up (24 December)

Equivalent ISO timestamp spellings and offsets now map to the same business instant when selecting availability annotations and validating canonical identity. This prevents a known stockout from becoming an apparently observed zero. Distinct visible knowledge-time versions are retained; conflicting tied versions and duplicate records still block the affected series. The latest as-of annotation is indexed once rather than scanned for every period.

Evidence against commit 7753099: all five new regression cases failed on the previous code and passed after correction (stockout censoring/fingerprint, latest as-of selection, conflicting tie, equivalent duplicate and implicit knowledge time). All 31 valid synthetic purchasing/forecast/workbook/simulation cases remained structurally identical to the previous candidate. The full locked Linux suite ran 407 tests: 406 passed, one Streamlit UI test timed out during the full run; the same unchanged UI test passed independently with its original timeout. Source-safety and CLI/worker smoke passed. Cross-platform verification is pending; the existing Pillow advisory remains an unresolved security gate. No claim of customer-validated savings or production readiness.

### Purchase-unit and scheduled supplier-term integrity (24 December)

The independent reviewed-plan verifier now checks `purchase_uom` against the
recomputed supplier decision, just as it already checks quantities, currency,
price and total. An edited or malformed plan with two cartons of 24 base units
can no longer pass review and export as two pieces. Correct 48-base-unit / two
carton / INR 12 per carton / INR 24 total output is unchanged.

The supplier term selected from information available at the planning cutoff
must also be valid at the actual proposed placement date. A positive purchase
with an exclusive `effective_to` at or before the planned order instant now
blocks that series and retains its raw requirement, with a specific reason.
Other series remain unaffected. The planner does not silently choose future
terms, a new supplier, or use future-known evidence. A zero purchase is not
blocked merely because the unused supplier term expires.

On the exact prior candidate tree 339da29682feca6b1d10b27c5d09dbb9fdd31698,
the three new synthetic regressions failed all five intended assertions.
After the two minimal checks, all three pass in the same pinned environment.
The existing 31-case before/after comparison is structurally identical,
including purchase workbook cells, projections and closed-loop simulations.
Source-safety checks report zero findings; CLI import through reviewed Excel
export and worker success/cancellation/cleanup smoke passed. The previous
407-test suite passed on Linux, Windows and macOS. The Pillow 13.0.0 advisory
GHSA-rr9w-vmjp-9cg9 remains a distinct unresolved security prerequisite; no
checks have been waived. These are synthetic test results, not customer
acceptance, claimed savings, or authority to place orders.

Final independent full locked Linux validation of this revision: **410/410**
passed, no failures, errors or skips, 166.915 s. The previously observed UI
timeout did not recur. This run includes the 407 existing cases and three new
regressions. Hosted cross-platform verification of this revision is pending.

### Opening backlog backed by explicit physical reservations (24 December)

Overdue open customer commitments enter the opening backlog. Previously, an
explicit reserved quantity for an already-overdue commitment was omitted from
the projection's reservation fulfillment. Five physical units explicitly
reserved for an overdue five-unit order could therefore remain stranded while
the planner suggested buying five more. With another three units of demand,
the synthetic recommendation was eight rather than three.

When physical stock and the commitments reservation strategy are confirmed,
the planner now separately accounts for the explicit overdue allocation.
It consumes those reserved units once against opening backlog, after the
known boundary movements, and checks both inventory and reservation
conservation. A missing or inconsistent physical allocation blocks the
affected plan instead of silently inventing or releasing stock. Existing
unallocated backlog still uses unreserved stock; due-at-origin and future
reservations retain their existing behavior. Ledger evidence separately
records nonzero `reserved_backorders_fulfilled`, not new demand fulfillment.
The independent ledger verifier rejects a removed or imbalanced reservation
entry, and the reviewed workbook exposes that ledger evidence. This is
pooled SKU/location accounting, not lot- or order-level allocation identity.

On exact prior draft head ee441324452eff2de4ccb7588bc6839d5fc1e56b, the
three targeted tests failed six intended assertions. With the scoped
policy and projection corrections, all four targeted tests passed in the
same pinned Linux environment, including current reservations, conflicting
boundary movements, two-bucket conservation, reviewed workbook readback
and independent ledger verification. All 31 existing valid synthetic
forecast/purchasing/projection/workbook/simulation cases remained exactly
structurally equal. Source-safety checks returned zero findings.
No customer data, validated savings, automatic ordering, expiry feature or
release-readiness claim is made. Existing Pillow advisory GHSA-rr9w-vmjp-9cg9
remains an unresolved separate dependency gate.

Independent locked Linux validation: **414/414** passed, no failures, errors
or skips (154.192 seconds). The CLI import, forecast, plan, review and workbook
export smoke, exact money/quantity/literal checks and worker success/cancel/
cleanup smoke all passed. The existing 31-case comparison remained identical.
Native Excel recalculation and hosted platform verification are separate.


### Effective per-series partial-order policy follow-up (24 December)

Budget allocation previously generated partial candidates from the global
allow_partial setting, even though the line's OrderContext correctly
reflected its effective per-series override or dated planning policy.
For an eight-unit requirement at INR 0.50 per unit under an INR 2 budget,
the old planner could recommend four units when the effective policy
prohibited partial orders, or recommend zero when the effective policy
explicitly permitted four units.

Candidate generation now uses the effective line-level context. This
retains zero and full target candidates, exact supplier constraints,
independent allocation verification, explicit reasoned buyer overrides
and the separate expected-cost objective. A target unmet by a zero
allocation is still subject to the existing review semantics; this
does not place orders automatically.

On exact prior draft head a840c82912cde96909057def8777d86d8c66ec35,
the four focused synthetic regression tests failed three intended
assertions (1.401 seconds). With the one-line correction, all four
passed (1.296 seconds), covering contradictory global/per-series
settings, an effective dated policy winning over an override across
two SKUs, full-budget behavior, an explicitly reasoned buyer override,
exact currency totals, independent plan verification and reviewed
Excel export. All 31 prior valid synthetic forecast, purchase,
projection, workbook and simulation comparison cases remained
exactly structurally equal.

The unchanged full dependency lock installed in the isolated Linux
Python 3.12.16 environment, and pip check reported no broken
requirements. The complete suite passed **418/418** (161.011 seconds),
with no failed, errored or skipped tests. AST source checks returned
zero findings. CLI import, forecast, plan, review and workbook export,
worker success/cancel/cleanup, and exact money/quantity/literal smoke
checks all passed. Native Excel recalculation and hosted platform checks
remain separate. The existing unresolved Pillow advisory
GHSA-rr9w-vmjp-9cg9 remains a blocking dependency gate; no suppression
or customer performance or commercial-readiness claim is made.


### Fixed supplier fee by actual placement follow-up (24 December)

The dated simulation already charged a fixed order fee once for each
distinct supplier/currency/actual placement timestamp, but budget
allocation, independent review verification and Supplier_Summary
previously charged it only once per supplier/currency, even when
different SKU order calendars produced separate purchase placements.

In the reproduced synthetic case, two eight-unit recommendations each
cost INR 4 in goods, with a shared supplier fixed fee of INR 3 and
placement dates of 7 and 8 December. The previous planner selected both
under an INR 11 budget and reported INR 11; two distinct fees would
actually cost INR 14. Same-instant placements correctly cost INR 11.

The bounded allocator now forwards and normalizes actual placement
timestamps, activates a fee once per distinct positive placement,
and verifies the result independently with exact Decimal arithmetic.
The explicit expected-cost objective counts the same fees. The existing
aggregate supplier/currency goods minimum/maximum policies, quantity
constraints, budget currency separation, buyer review and supplier
totals schema are retained. Legacy undated optimizer groups model one
placement; mixed dated/undated fee-bearing groups are rejected. The
aggregate Supplier_Summary corrects the fee and total and adds
placement_count and order_placements_UTC evidence only for multiple
distinct selected placements. The purchase recommendation sheet and
single-placement supplier-summary schema are unchanged.

On exact prior draft head c44f0b343fe9f6fbf51ee1a5ad47d39d8ec4ab71,
the four focused synthetic regression tests failed five intended
assertions (0.586 seconds). All four passed with the correction
(0.890 seconds), including same-instant UTC equivalence, distinct
placements one second apart, mixed dated/undated independent
verification, the expected-cost objective, retained aggregate goods
caps, and actual reviewed workbook totals. Distinct dates under the
INR 11 budget now select one eight-unit order at INR 7 total; the
INR 14 budget permits both with INR 6 in fees, INR 14 total. Same-instant
placements still permit both at INR 11. All 31 prior valid synthetic
forecast, purchase, projection, workbook and simulation comparison
cases remained structurally identical.

The unchanged pinned lock installed in the isolated Linux Python
3.12.16 environment; pip check reported no broken requirements. The
complete suite passed **422/422** (161.338 seconds), with no failures,
errors or skips. AST source checks returned zero findings. CLI import,
forecast, plan, review and workbook export, worker success/cancel/cleanup
and exact money/quantity/literal checks passed. Native Excel recalculation
and hosted platform validation remain separate. No customer savings,
automatic purchasing or commercial-readiness claim is made. The
existing unresolved Pillow advisory GHSA-rr9w-vmjp-9cg9 remains a
blocking dependency gate and has not been suppressed.


### Counterfactual opening commitment execution follow-up (24 December)

The planner already included known overdue obligations in opening
backlog and could consume explicitly allocated physical reserved stock.
Counterfactual simulation, however, initialized its actual execution
state only from the snapshot backlog and considered firm commitments
only in due buckets at or after the simulation origin. Known overdue
obligations could never be fulfilled in its ledger.

A reproduced synthetic case had five physical units explicitly reserved
for an overdue five-unit obligation and zero new demand. The direct
planner filled the opening five units, with no purchase and no ending
stock or reservation. The prior three-period simulation instead left all
five reserved units stranded, recorded no opening fulfillment and
reported INR 15 of holding cost. A zero-stock, unreserved overdue case
bought five units without fulfilling the opening demand.

Counterfactual opening execution now transfers only active commitments
known by the origin into simulated backlog, using the planner's explicit
snapshot-overlap convention and confirmed physical reservation basis.
Synthetic working-state closure records represent transfer into the
ledger, not observed historical fulfillment. The source dataset is
unchanged. The temporary opening observation and actual first bucket
use the same explicit reserved-backlog allocation, without posting the
temporary observation twice or treating old fulfillment as new sales.
Residual backlog is considered at subsequent reviews without re-adding
the transferred obligations. The optional opening_commitment_transfers
trace discloses the transferred IDs and quantities. Due-at-origin and
future demand retain the normal firm-demand path.

Ambiguous snapshot overlap, physical reservation mismatch, lack of
confirmed commitment/backorder convention, competing movement at the
opening boundary, a changed active revision of a transferred opening
obligation or a late-known overdue obligation requires explicit
reconciliation. No historical replay implementation or source history
was rewritten; unsupported opening transitions are not fabricated.

On exact prior draft head 55661175fc8f7931643b34f22ffcbef9833d4527, the
four focused synthetic tests failed fourteen intended assertions. A
cloud reset interrupted the first full run; after recreating the exact
source and unchanged pinned lock, the original four tests reproduced
those fourteen failures (3.274 seconds) and the byte-identical candidate
passed all four (2.164 seconds). Cases covered seven opening backlog
and reservation combinations, source dataset immutability, first-bucket
conservation, repeated periods without double counting, due-at-origin
and future reservations, and explicit ambiguous-evidence diagnostics.
All 31 prior valid forecast, purchasing, projection, workbook and
simulation comparison cases remained exactly structurally equal.

The recovered isolated Linux Python 3.12.16 full suite completed:
**426/426** passed, 163.006 seconds, zero failures, errors or skips.
The unchanged lock installed and pip check reported no broken
requirements; AST source safety found zero issues. CLI import, forecast,
plan, review and workbook export, money/quantity/literal checks and
worker success/cancel/cleanup passed. Native Excel recalculation and
hosted platform validation remain separate. These tests establish
synthetic software invariants, not customer savings, order-identity
allocation, historical replay completion or commercial readiness.
Existing unresolved Pillow advisory GHSA-rr9w-vmjp-9cg9 remains a
separate blocking dependency gate; it was not suppressed.


### Simulated supplier fee equivalent-instant follow-up (24 December)

The allocation and reviewed export already normalize actual order
placement instants, but counterfactual execution keyed its charged
supplier fixed fees by raw ISO timestamp text. Two simultaneous
orders for the same supplier/currency could therefore incur duplicated
simulated fees if their calendars used different timezones.

In the exact synthetic reproduction, two eight-unit orders each cost
INR 4, with a shared INR 3 fixed fee. Their placement strings were
2026-12-07T00:00:00+00:00 and 2026-12-07T05:30:00+05:30, the same instant.
The planner correctly totaled INR 11; execution previously totaled
INR 14. Two weekly simultaneous offset-different placements cost
INR 28 instead of INR 22. Identical-text and genuinely distinct
placement controls already behaved correctly.

The one-line correction normalizes only the execution fee identity
to UTC, preserving original local journal timestamps, distinct
placement charging, purchase quantities, budget limits, goods caps,
and the documented simulation accounting convention.

On exact prior draft head 757bd111d18690090a7da9b63dd259da222f791e,
the new focused regression failed two intended assertions
(1.265 seconds); the corrected test passed all four synthetic
subcases (1.347 seconds), including equivalent offsets, same-text
timestamps, genuinely distinct placements and two review periods.
Actual placement quantities and ledger conservation were checked.
All 31 prior valid synthetic comparison cases remained structurally
identical.

The unchanged pinned lock installed in isolated Linux Python 3.12.16;
pip check reported no broken requirements. The full suite passed
**427/427** (253.323 seconds), with no failed, errored or skipped
tests. AST source safety returned zero findings. CLI import, forecast,
plan, review and workbook export, exact money/quantity/literal and
worker success/cancel/cleanup smoke checks passed. Native Excel and
hosted platforms remain separate. These are synthetic software
invariants, not customer savings. The unresolved Pillow advisory
GHSA-rr9w-vmjp-9cg9 remains a blocking dependency gate and was not
suppressed.
