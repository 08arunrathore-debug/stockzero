# Explicit operational scenarios

The Phase 2 planner can target either cycle service or immediate unit fill rate, and can evaluate supplied demand/lead pairing and existing-order receipt assumptions. These are finite, advisory scenario calculations. They do not establish calibrated uncertainty, causal savings, or a globally optimal stochastic inventory policy.

## Service measure

Choose **Service measure** in the local UI. The API uses `target_metric: "cycle_service"` (default) or `"fill_rate"`, with an explicit `service_target` strictly between zero and one.

Cycle service is the fraction of evaluated paths without any immediately unmet demand over the protection window. Immediate fill rate is **total new demand fulfilled immediately / total new demand** across the evaluated paths. It includes shortages before the proposed receipt; later backorder fulfillment does not repair those earlier immediate shortages. It is not the average of per-path percentages. With paths demanding 10 and 100 units, an immediate receipt of 45 fills 55/110 = 50%; a 50% cycle target only requires 10.

The fill planner searches for the smallest integer quantity reaching the requested pooled fraction before supplier constraints. If pre-arrival losses make that level impossible, it finds the smallest quantity attaining the maximum modeled fill and reports `FILL_RATE_TARGET_UNATTAINABLE_BEFORE_RECEIPT`. Pack rounding, capacity, budgets and overrides can reduce attained service: inspect `scenario_target_met`, `scenario_fill_rate`, `scenario_cycle_service` and the exception list. These values include the full protection window. The maximum reported fill is unconstrained by purchase rules; it is not a feasibility promise. With zero new demand, fill is undefined, and old backlog alone does not manufacture a fill-rate objective. Use a backlog or cost objective when clearing old backlog is required.

A cost critical ratio is not a fill-rate target. Fill requires an explicit level and cannot be combined with `allocation_objective: "expected_cost"`. Expected-cost planning instead evaluates confirmed monetary definitions over its finite feasible candidates.

## Origin-bound assumptions

Download **forecasts JSON** and **scenario context JSON** after forecasting. Context contains the exact `forecast_id`, origin, current `pipeline_fingerprint` and outstanding order identities. Enter assumptions under **Planning policy (JSON)**, normally inside `series_overrides` keyed by `SKU|location`. Alternatively import the two JSON fields on canonical planning-policy rows.

Every artifact has this envelope:

```json
{
  "schema_version": "1.0",
  "forecast_id": "COPY_EXACT_CURRENT_FORECAST_ID",
  "known_at": "2026-12-07T00:00:00+00:00",
  "confirmed": true,
  "reason": "Record the actual basis for these assumptions",
  "cases": []
}
```

`known_at` must be at or before the origin. Rebuild and reconfirm assumptions after changing the forecast or relevant pipeline state. Cases are equally weighted; repeated cases intentionally add weight. This format does not infer dependence from incomplete supplier records. At most 1,024 supplied cases and 4,096 evaluated combinations are allowed. `max_joint_scenarios` bounds evaluation through reproducible seeded sampling; metrics describe the evaluated subset. Hard-capacity stress still checks **every declared distinct pipeline case**, including cases omitted from demand evaluation.

### Paired demand and lead times

Set `joint_demand_lead_scenarios` to the envelope, with cases such as:

```json
[
  {"path_index": 0, "lead_days": 7, "next_review_lead_days": 7},
  {"path_index": 1, "lead_days": 14, "next_review_lead_days": 21}
]
```

Indices refer to the original downloaded forecast paths; they are not marginal quantile indices or indexes into a sampled subset. All three values must be JSON integers. Leads are calendar days, subject to the supplier's order/receiving calendar, holidays and cutoffs. The protection window covers the latest supplied current-order or next-review receipt. An insufficient forecast blocks planning. Cases where a later order arrives first require review; the finite-window calculation is not a multi-stage optimizer.

Do not combine these assumptions with empirical lead mode or a separate pipeline artifact. When joint cases also change existing-order receipts, include `pipeline_receipts` on each case and add the exact `pipeline_fingerprint` to the envelope.

### Uncertain existing-order receipt dates

Set `pipeline_eta_scenarios` to the envelope, add the exact `pipeline_fingerprint`, and use cases such as:

```json
[
  {"PO-line-123": "2026-12-14T00:00:00+00:00"},
  {"PO-line-123": null}
]
```

Dates cannot precede the origin. `null` explicitly assumes no receipt within the projection; it does not cancel the physical order. Unknown order identities and changed quantity/date fingerprints are rejected. Every case must resolve every currently undated/overdue open line. Other order quantities remain unchanged. A fully supplied artifact permits `SCENARIO_PLAN` in advanced mode while retaining `UNCERTAIN_RECEIPT_DATE`; it does not turn uncertain supply into verified operational facts.

The UI provides draft-plan JSON. Reviewed Excel includes service results and origin-bound assumptions. The reserved `authoritative.policy_json` and `authoritative.line_scenarios_json` manifest entries preserve exact keys and series IDs even when they contain dots. Large values split into numbered cells; concatenate parts verbatim before decoding JSON. Flattened entries are for human navigation, not authoritative key reconstruction. The representative projection is one evaluated explicit case when these scenarios are supplied. Inspect all-case service metrics separately from that illustrative ledger.

## Counterfactual inherited purchase orders

Historical replay and policy simulation remain distinct. Simulation now carries the inherited physical pipeline independently from planner-known versions. Quantity amendments, cancellation increases and reversals, full cancellation/reopening, and receipts at a review boundary execute once at their effective event time. The planner sees a revision only when its `known_at` permits it. New recommendations belong to each policy's own generated order stream.

If inherited orders change after the origin, explicitly set `exogenous_initial_po_changes_confirmed: true` in simulation configuration **only when those particular inherited changes are assumed independent of the compared policies**. Without this confirmation, simulation rejects the assumption. Future historical orders are not copied into an alternative policy. Late-known pre-origin physical changes without a reconciled starting state are rejected rather than inventing inventory.

## Evidence and remaining boundaries

Hand-calculated tests distinguish unit-weighted fill from cycle quantiles, check lost-sales and backorder ledgers, reject changed/future assumptions, and reproduce capacity-sampling and out-of-window receipt failures before their fixes. See [the tests](tests/test_advanced_scenario_policy.py), [independent adversarial tests](tests/test_scenario_adversarial.py) and [inherited-order tests](tests/test_counterfactual_po_versions.py).

Daily, weekly and monthly demand still occurs at bucket start; a later within-bucket receipt cannot be assumed to fulfill that demand immediately. Finer timing requires genuine finer-grained records. Actual cost reconciliation, measured demand/lead dependence, reliable probabilities for uncertain delivery cases, and prospective customer acceptance require customer evidence. Independent calibration failures remain visible in [the validation report](INDEPENDENT_POLICY_VALIDATION.md); none of these new policy features automatically promotes a model or guarantees service.

Metric reference: the [MITx supply-chain key concepts](https://scx-static-assets.s3.amazonaws.com/SCx%20Key%20Concept%20Documents/MITx_MicroMasters_SCM_KeyConcepts.pdf) distinguish cycle service from unit fill rate. The implementation uses immediate new-demand fulfillment over the explicitly evaluated window.
