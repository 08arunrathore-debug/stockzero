# Replenishment and operational simulation validation

Date: 2026-12-07. Baseline reviewed: `7e1283706364dc1c72a3ac3f2255042a8cca273a`; the final integration report records the eventual commit and full-suite/CI evidence. No customer stock records or verified savings are claimed.

## Implemented calculation changes

The shared supplier engine now supports explicit all-units order-total discounts. Pricing selects a tier by integer base quantity, retains rational purchase-unit conversion, verifies exact totals, and checks all relevant tier ranges for budget affordability. It does not assume that cost rises monotonically across discount breakpoints. MOQ, pack/multiple LCM, zero orders, line splits and independent verification remain shared by planning, optimization, simulation and export.

Completion lead observations use the latest known order version and linked known actual receipts. They exclude open/partial, canceled/closed-short and zero-quantity orders. Evidence reports the censored population and completed-only on-time fraction without representing that fraction as overall reliability. Negative chronology, duplicate identified receipts, conflicting versions and quantity balance violations fail. Insufficient empirical history needs explicit confirmed deterministic fallback. Independent demand-path/lead pairing retains each complete temporal demand path; finite-scenario protection uses the latest sampled next-review receipt. This conservative method makes no order-crossover optimality or demand/lead-correlation claim.

Expected-cost candidate generation projects the same dated scenario ledger for every exact feasible lot, includes zero and explicit discount breakpoints, and uses user-confirmed purchasing/holding/shortage/terminal settings. Backorder once/age charges remain distinct. The MILP minimizes explicit candidate costs plus active-supplier fees independently by currency. Exact post-solve verification enforces budgets, supplier minimum goods values and quantity rules. Selected quantities are reprojected. Optimality is restricted to supplied candidates, and a service target is not enforced as a hard constraint in this cost objective. The weighted-coverage objective remains available and accurately labeled.

The shared inventory ledger now keeps physical stock, reserved stock, backlog and pipeline separate. Reserve/release events alter availability but do not create physical inventory. Reserved fulfillment requires explicitly linked firm quantity. Old-backlog fulfillment is excluded from new-sales forecasting feedback. Counterfactual simulations retain their own operational state, exclude future historical orders/snapshots, execute initial-order cancellations and actual partial receipts, support product-specific reviews, and require explicit exogenous conventions for movements/commitments. Calendar-shifted proposals enter physical pipeline only at actual placement, with a disclosed hold-or-replace queue convention.

Historical operational replay is a separate API/mode. It reconstructs observed purchases and dated events and compares later snapshots at demand boundaries. Absence of comparison snapshots produces an undefined reconciliation result rather than a success. It does not estimate original-policy latent demand, fabricate monetary documents, or turn observed-policy replay into counterfactual savings.

## Independent acceptance cases

Executed command:

```bash
.venv/bin/python -m unittest tests.test_completion_policy_simulation tests.test_phase2_core tests.test_phase2_planning tests.test_phase2_optimizer tests.test_phase2_reporting_simulation -q
```

The final integration test count is recorded in the root results report after all agents finish. Targeted evidence before integration: all 34 existing core/planning/optimizer/reporting-simulation tests passed, followed by 14 newly authored completion cases. New cases cover:

- A 12-piece purchase unit with a quantity discount: 12 pieces cost INR 12 and 24 pieces also cost INR 12. A constant base-price cap would incorrectly block the affordable 24-piece order.
- Distinct supplier and receiving holidays: Monday supplier closure moves the order to Tuesday; Wednesday receiving closure moves a one-day receipt to Thursday.
- Three independently linked full deliveries with completion leads 3/7/10 days; a partial open order remains censored, and future-known orders/receipts cannot alter origin evidence.
- Empirical planner receipt scenarios and explicit insufficient-history blocking/fallback, including a real validation defect found and fixed: fully received historical orders no longer falsely require a future ETA merely because source status remains OPEN.
- Expected-cost MILP compared against exhaustive enumeration with a currency budget, supplier minimum goods value and fixed fee; a sufficiently large fee correctly preserves the zero-order option.
- Separate INR and USD cost runs without monetary aggregation, full reprojected plan integration, and an expected-cost policy with no service target or economics table.
- Reservation/firm consumption and backlog release conservation, including 100 seeded independent arithmetic reference trials.
- A two-week hand ledger: week 1 stock `10 - 8 + 3 + 2 = 7`, outstanding PO `10 - 3 - 2 = 5`; week 2 stock `7 - 4 + 5 + 4 - 1 = 11`, pipeline `5 + 4 - 9 = 0`. Real supplied snapshots match; changing ending stock by one correctly fails reconciliation.
- Counterfactual exogenous-event gates, initial cancellation execution, per-product review cadence, and firm reserved demand consumed once.
- Monday review/Tuesday supplier order: initial physical pipeline remains zero; only the Tuesday placement creates pipeline, and a later receipt cannot repair Monday's earlier shortage.
- Twenty independent randomized three-line expected-cost tables were checked by exhaustive enumeration with supplier goods minima/maxima, fee and currency budget. A separate36-line three-currency instance selects the independently known minimum in each currency. Unknown supplier-policy keys and unsupported fill-rate targets fail explicitly.
- Two products with identical unmet demand retain separate lost-sales/backorder execution under per-series policies. Two INR4 order lines at the same supplier/time incur exactly one INR3 supplier fee, totaling INR11; overlapping per-line/shared fee settings fail rather than double count. Missing cost definitions are listed as unvalued series.
- Available opening stock10 with already-excluded unusable/reserved metadata fulfills demand8 and ends at2 in both counterfactual execution and actual replay, matching the live zero-order decision and supplied boundary snapshot. Physical components are not subtracted twice. This final audit defect was fixed with a hand-calculated three-path regression.

These are deterministic synthetic arithmetic and regression checks. Existing randomized quantity/projection cases remain intact. The 22 already-exposed public forecasting scenarios remain development/regression evidence, not independent purchasing validation.

## Unresolved limits

- Lead samples are completion-selected, independently paired with demand, and do not estimate censored survival distributions or measured demand/lead dependence. Existing pipeline ETA uncertainty is disclosed rather than invented.
- Candidate bounds and finite sampling limit expected-cost search; no global stochastic optimization claim is made.
- User-confirmed shortage accounting is required to avoid double counting margin, purchase cost and lost-sale penalties. Historical unpriced records do not prove monetary conservation of an actual customer ledger.
- Coarse demand buckets use demand-at-start timing. Intrabucket snapshots and late-known within-bucket commitments require finer input rather than fabricated daily allocation.
- PO quantity amendments and cancellation reversals remain rejected; after-due commitment cancellations require an explicit linked backlog-release quantity. Boundary transfers do not fabricate missing warehouse counterparts.
- Actual customer shadow operation, inventory/monetary reconciliation and acceptance remain externally blocked.

## Research basis

[SciPy's official MILP documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html) defines the minimization/integrality/constraint interface and time-limit outcomes; it does not replace independent incumbent verification. The dated scenario approach avoids claiming that a square-root lead scaling validates inventory policy. [Consequences of Order Crossover Under Order-Up-To Inventory Policies](https://pubsonline.informs.org/doi/abs/10.1287/msom.3.3.175.9887) distinguishes inventory shortfall from simple lead-time demand when orders can cross, supporting the explicit limitation on stochastic optimality. [Exploiting Random Lead Times for Significant Inventory Cost Savings](https://doi.org/10.1287/OPRE.2021.2129) studies random lead times and order crossover under specified assumptions; its optimality results are not attributed to this implementation.
