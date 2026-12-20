# Advanced local proposals

Start the existing app with `.venv/bin/streamlit run app.py` and choose **Phase 2 import and planning**. Optional advanced inventory decision tools are available separately from the dated purchase-order workflow.

## Confirmed inputs and reviews

Supply whole base quanta, one currency per supplier comparison, explicit units/packs, and the actual decision-period costs. Missing history is not zero demand. The tool blocks calculation until the relevant confirmations and data are present. Supplier comparison in the simple UI assumes full arrivals within the confirmed protection period; the structured CLI supports dated joint lead/partial/disruption scenarios instead.

A proposal review stores the current input signature, result hash, reviewer and notes in local history. Editing inputs clears the current result/review. Historical records remain available under **proposals** and in the private local backup. Reviewing a proposal does not issue an order or automatically alter a different approved plan.

For a dated purchase order, import and validate stock/supplier records, run the selected forecast, inspect the plan and exceptions, then record review and export. Unverified uncertainty remains visible in the workbook. New forecast candidates are optional and have not earned default promotion.

## Structured requests

The additive CLI preserves all existing commands:

```bash
python -m stockzero advanced-decision request.json --output output/proposal.json
```

A request has `schema_version: "1.0"`, a `kind`, and a `parameters` object. Supported kinds:

| Kind | Required facts and gates |
|---|---|
| `continuous` | Usable stock, disjoint reserved/backlog, open supply, reorder point, sQ or sS quantities, confirmed supplier rule |
| `fefo` | Unique batch IDs, quantities, receipts, expiries, costs, dated demand, explicit origin/optional end and shelf-life rule |
| `suppliers` | Confirmed supplier alternatives, capacity/price/unit/pack terms, explicit probabilities and received fractions, cost horizon assumptions and emergency authorization |
| `dated_suppliers` | Supplier terms plus actual calendars, origin/protection end and explicit joint lead/partial/disruption scenarios |
| `historical_suppliers` | Canonical dataset, exact SKU/location cohorts, at least 20 completed as-of leads per supplier, explicit completion-selection and independence assumptions |
| `segments` | Confirmed annual usage/cost basis; optional ABC/XYZ thresholds, complete uncensored period history, segment targets and period-confirmed marginal costs |
| `transfers` | Confirmed location excess/needs, lanes, transit/capacity, currency and costs; stock/needs are arrays of SKU/location/quantity records |
| `shadow` | Pseudonymous pilot/buyer IDs, exact plan/dataset/forecast IDs, rule/stock/supplier/source confirmations, dated actual source records and acceptance scope |

For `historical_suppliers`, the bounded Monte Carlo scenarios are conditional on completed orders and explicit independence assumptions. They do not recover cancellation/partial/open-order risks or establish calibrated supplier probabilities. Use explicitly supplied joint disruption scenarios when those assumptions are unsuitable.

Partial-arrival scenarios round receipts down per supplier to whole base quanta; fractional pieces are never created. The supplier result is a minimum within the declared finite quantity bounds, not a global multi-period optimum.

## Shadow cycles

After reviewing the current dated plan, expand **Customer shadow-cycle record**. Use pseudonymous IDs and source-backed actual purchases. Record buyer overrides and unresolved issues. Pending records may remain incomplete; accepted/rejected scope requires the confirmations, actual source evidence and a scope note. Actual comparisons cannot be dated in the future. Saved records are available under **shadow_cycles** and included in backup/restore.

A recorded attestation is not independent financial verification. Prospective mature outcomes and genuine buyer acceptance remain necessary; this repository contains only synthetic test records.
