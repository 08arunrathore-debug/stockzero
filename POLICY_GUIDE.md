# Experimental replenishment policy

The new planner uses one supplier-quantity engine in live plans, simulations, allocations and export validation. It is advisory. The legacy engine remains a separate versioned workflow until migration gates pass; it is not silently replaced.

The planner computes the next feasible current and subsequent review receipt dates from lead units, cutoff, timezone, order weekdays, receiving weekdays and supplied holidays. Calendar-day, business-day and fixed daily/weekly bucket leads are supported. A ten-day lead on weekly data remains ten days. Monthly bucket lead conversion is rejected; supply calendar/business days instead. Missing calendars currently mean all days open and must be reviewed as a scenario assumption.

Nonnegative joint historical or residual-block paths supply every cumulative horizon. They preserve demand dependence within the sampled blocks and cannot cross across cumulative horizons or quantile levels. They do not guarantee calibration or recover censored demand. Very short histories fall back with warnings. SBA/TSB require a complete uncensored calendar. Seasonal forecasts require two complete seasonal cycles. The optional `auto` selector scores only earlier complete horizons; it remains experimental. The existing direct cumulative TabICL models remain available in the legacy workflow.

The default periodic-review protection interval ends at the next review's feasible receipt. The planner projects usable on-hand, backlog and dated remaining pipeline separately, searches each scenario for a required integer quantity, takes the requested scenario quantile and applies pack/MOQ/multiple/cap rules. It then reprojects the feasible quantity. Demand is conservatively placed at the native bucket start; supply arriving inside a coarse bucket is credited after that bucket's demand. Pre-arrival shortages are reported for expedite/manual action and cannot be erased by a later standard order.

For physical stock, unusable units are removed once. Reservations require an explicit strategy: subtract them only when commitments exclude the same demand, or account for them through commitments. Already available stock is not reduced a second time. Firm demand uses `max(forecast, commitments)` when included in forecasts, or adds commitments only under an explicit incremental convention. Existing backlog and overdue commitments require confirmation before combining them.

The shared quantity engine rounds to the least common multiple of pack and order multiple. MOQ affects positive orders only. Splits honor each line's MOQ and maximum. Hard total/capacity/budget conflicts block orders unless partial allocation is explicitly allowed. Uncovered units and constraint uplift remain visible. Hard capacity includes a zero-demand stress test; it is conservative within the projection window, not a warehouse-wide proof.

Budget optimization uses bounded verified candidates, including zero, one choice per product/location and separate currency budgets. Supplier minimum goods values and fixed fees are enforced by supplier/currency. A common utility unit must be declared; arbitrary money across currencies cannot serve as one objective. Integrated allocation maximizes explicitly weighted covered base quanta over its candidates, not global expected profit. Partial candidates require `allow_partial: true`. Every incumbent, including a timeout incumbent, is independently checked with Decimal costs and supplier rules. Missing/invalid incumbents produce no positive recommendations. All allocated quantities are reprojected.

Policy examples (values are examples, never customer facts):

```json
{
  "mode": "advanced",
  "review_periods": 1,
  "service_target": 0.95,
  "confirmed_absence": ["customer_commitments"],
  "shortage_mode": "lost_sales",
  "commitment_strategy": "includes",
  "allow_partial": true,
  "budgets": {"INR": "1500"},
  "allocation_utility": "weighted uncovered pieces avoided",
  "allocation_weights": {"001|A": "1"},
  "supplier_policies": {"S|INR": {"min_value": "1000", "fixed_fee": "0"}},
  "overrides": {"001|A": {"quantity": 120, "reason": "Purchasing review"}}
}
```

Policy keys use `SKU|location`; literal backslashes and pipe characters inside IDs are escaped with a backslash. Product IDs themselves remain unchanged. Service probability is a requested scenario target, not a promise. Cost-ratio mode needs explicit stockout and holding costs and is a single-period heuristic. Zero-cost or 100% objectives require an explicit reviewed alternative rather than an infinite or falsely guaranteed stock target.

Simulation uses the same planner and inventory ledger with each policy's own fulfilled-sales feedback. Actual future receipts and seeded lead delays are not exposed as known forecasts. Historical future orders and snapshots are excluded because they depend on the historical purchasing policy. Lost-sales and backorder accounting stay separate. Once-only new-backorder penalties and age-based backlog penalties are different settings. Ending stock, pipeline and backlog are reported, with explicit salvage/pipeline/backlog values when supplied. Unvalued terminal balances are disclosed. Public-data savings remain simulated under supplied assumptions.

The current simulator supports native-period demand, initial outstanding orders, dated/partial actual receipts and seeded lead-delay scenarios. It rejects datasets requiring commitment or inventory-movement replay instead of silently ignoring those tables. Live planning supports those known dated records, but richer counterfactual replay is still an explicit release gate.

Remaining advanced-policy gates include empirical lead-distribution integration, richer calendar/receipt/cancellation replay, expected-cost candidate generation, per-product review schedules, and independent validation against real dated inventory records. Current implemented scenarios must not be marketed as a full ERP replay or a globally optimal policy.
