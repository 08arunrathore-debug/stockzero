# Optional advanced inventory policies

Continuous review computes inventory position as usable on hand + confirmed open supply − reserved − backlog, requiring reserved and backlog to be disjoint. A confirmed (s,Q) or (s,S) trigger then passes through the existing exact purchase-unit, pack, MOQ and cap checks. Existing dated periodic-review planning remains intact.

Configurable ABC thresholds preserve equal-value groups and compare annual usage values separately by currency. Configurable XYZ thresholds require complete uncensored histories. Explicit segment service targets are suggestions; no universal optimum or automatic policy change is claimed.

FEFO processes expiry before same-timestamp demand, excludes future receipts, allocates earliest expiry first, requires unique batch identities, and checks opening + receipts = fulfillment + expiry + remaining across the supplied batch population. A terminal projection date catches writeoffs after the last demand event. Optional remaining-shelf-life controls prevent unsuitable allocations. Shelf-life order restrictions bound purchases by an explicit pre-expiry demand scenario minus usable stock; packs that exceed this bound are blocked rather than silently purchased.

Transfer proposals reserve each confirmed donor excess once, carry explicit transit/capacity/currency/cost, and leave uncovered destination needs visible. Greedy lane cost ordering is not a globally optimal flow. Arrival-time need/excess assumptions require confirmation. Matched two-location rolling validation is separate from the primitive tests.

[WHO stock-management guidance](https://emanual.who.int/p06/s06_n/Pages/Home.aspx) supports issuing dated stock by expiry. The implementation uses supplied product expiry facts; it does not provide medical suitability advice or infer expiry dates.

Full branch suite: 397 tests pass, zero failures/skips. The main dated purchase plan and these optional proposal tools remain distinct; integrating every batch/transfer/supplier choice into one globally optimized purchase order is not claimed.

18 December extension: per-item marginal shortage/overage cost ratios require explicit cost-basis confirmation and a stated protection-period day count. No 95% clipping is applied: 99:1 remains 0.99. This is a single-period reference, not calibrated fill rate or automatic policy assignment. Full branch suite: 398 tests, zero failures/skips.
