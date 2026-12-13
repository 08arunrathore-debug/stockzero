# Replenishment validation — 12 December 2026

Requirement: validate formulas, explain actual purchase proposals and add bounded inventory diagnostics. Branch: feat/replenishment-optimization, based on fetched main 2dc4980.

Existing dated projection, quantity rules, finite-candidate allocation and exact monetary verification remain authoritative. Added independent EOQ, days-of-stock, ABC/XYZ and verified-plan explanation helpers in stockzero/replenishment/diagnostics.py; exposed explain-plan in the CLI. The explanation validates materialized supplier constraints and inventory-ledger arithmetic before reading quantities and describes actual inputs, constraints and outcomes; it does not invent confidence or service guarantees.

EOQ reference: Q=sqrt(2DK/H); annual ordering plus holding cost is DK/Q+HQ/2. Inputs require explicit constant demand/full receipt/no shortage/no discounts/no binding budget assumptions. D=1000, K=20, H=4 gives Q=100 and annual relevant cost=400. It is not silently applied to stochastic constrained purchase orders. Days of stock is stock × observed calendar days / observed demand, requiring complete uncensored history; zero demand has no finite estimate.

ABC ranks annual usage value separately by currency; tied values remain together. XYZ uses historical sample CV only with explicitly complete uncensored history and at least eight observations. Thresholds are fixed descriptive business conventions, not optimized policies. No FX mixing or invented annualization is performed.

Changed files: diagnostic module, CLI and tests/test_inventory_diagnostics.py. Six new tests cover hand formulas, absent assumptions, zero demand, actual plan details, monetary/tie isolation and rejection of tampered quantities. Full suite: **359 passed, 0 failed, 0 skipped**, 147.039 seconds. These tests establish calculation contracts, not realized savings.

Remaining: continuous-review ordering, dynamic expiry/FEFO, globally optimal supplier selection and arbitrary dynamic stochastic optimization are not implemented by these helpers. Existing optimizer proves optimality only within its declared finite candidates. Genuine supplier and customer data remain necessary. PR/CI publication is tracked in the completion ledger. Completion uses evidence gates rather than a percentage.
