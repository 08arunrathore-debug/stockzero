# Matched business validation — 12 December 2026

Requirement: compare complete replenishment decisions under matched scenarios. Branch: feat/independent-business-validation, based on main 2dc4980. Existing inventory simulation was already available; this phase adds an independently frozen 66-run scenario study and auditable metrics.

The protocol freezes seed 2026121208, source hashes, packages, eleven cases, two independent replicates, three policies and twelve weekly reviews before scoring. Each policy receives the same initial state and external demand/receipt truth, but sees its own fulfilled-sales feedback. Future knowledge assertions and inventory conservation are checked. All costs below are simulated USD costs under explicit assumptions; they are neither profit nor verified customer savings.

| Scenario | Policy | Mean assumed cost (USD) | Pooled immediate fill | Blocked decisions |
|---|---|---:|---:|---:|
| stable | empirical | 105.85 | 98.662% | 0 |
| stable | mean4 | 137.45 | 99.331% | 0 |
| stable | adaptive | 144.40 | 98.997% | 0 |
| seasonal | empirical | 215.10 | 100.000% | 0 |
| seasonal | mean4 | 277.10 | 100.000% | 0 |
| seasonal | adaptive | 247.10 | 100.000% | 0 |
| intermittent | empirical | 376.00 | 62.857% | 0 |
| intermittent | mean4 | 398.10 | 78.571% | 0 |
| intermittent | adaptive | 369.75 | 87.857% | 0 |
| increase | empirical | 891.20 | 66.319% | 0 |
| increase | mean4 | 431.25 | 85.590% | 0 |
| increase | adaptive | 405.55 | 88.368% | 0 |
| decrease | empirical | 273.10 | 100.000% | 0 |
| decrease | mean4 | 217.10 | 100.000% | 0 |
| decrease | adaptive | 199.10 | 100.000% | 0 |
| supplier_delay | empirical | 107.85 | 100.000% | 0 |
| supplier_delay | mean4 | 142.70 | 98.901% | 0 |
| supplier_delay | adaptive | 111.85 | 100.000% | 0 |
| partial_receipt | empirical | 123.95 | 98.993% | 0 |
| partial_receipt | mean4 | 147.10 | 100.000% | 0 |
| partial_receipt | adaptive | 125.10 | 100.000% | 0 |
| budget | empirical | 91.35 | 100.000% | 0 |
| budget | mean4 | 143.35 | 100.000% | 0 |
| budget | adaptive | 123.35 | 100.000% | 0 |
| high_value | empirical | 1369.00 | 97.030% | 0 |
| high_value | mean4 | 1390.50 | 96.370% | 0 |
| high_value | adaptive | 1367.00 | 95.710% | 0 |
| low_margin | empirical | 43.90 | 80.586% | 0 |
| low_margin | mean4 | 55.60 | 71.795% | 0 |
| low_margin | adaptive | 62.50 | 83.516% | 0 |
| multiple_suppliers | empirical | 266.32 | 100.000% | 0 |
| multiple_suppliers | mean4 | 272.16 | 98.438% | 0 |
| multiple_suppliers | adaptive | 267.62 | 98.047% | 0 |

All 66 runs completed with inventory conservation. Runtime: 84.733 seconds. No universal winner: adaptive has lower assumed cost in the increase/decrease cases, while empirical is better on stable, seasonal and low-margin cost. Fill and cost can disagree. Two replicates do not establish robust performance or statistical significance. No default policy is promoted from these results.

Supplier-delay and partial-receipt cases share inherited external receipts. Newly placed orders retain fixed assumed lead time; this is not a random supplier reliability model. The multiple-supplier case applies the same explicitly preferred supplier to every policy; it does not prove optimal supplier selection. This study does not simulate dynamic expiry/FEFO. Terminal credits are explicit and may include initial assets; cost differences are not net business profit. Working capital is unavailable without confirmed valuation assumptions.

Added stockzero/policy_metrics.py, two hand-ledger/conservation tests, and tools/validate_business_scenarios.py. Metrics keep physical units per SKU/location and cost per currency, distinguish actual placed lines from proposed quantities, and avoid mislabeling period service as cycle service. Full suite: 355 passed, 0 failed, 0 skipped in 234.603 seconds under concurrent load. PR/CI are recorded in the final completion ledger. Completion is tracked by technical, operational and commercial evidence gates, not an invented percentage.
