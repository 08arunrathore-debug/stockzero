# StockZero Phase 2: Universal Data Ingestion, Supplier Constraints and Replenishment

**Research-backed engineering specification | 6 December 2026**
Repository: [08arunrathore-debug/stockzero](https://github.com/08arunrathore-debug/stockzero)
Status: Proposed for implementation; no code changes made.
Audience: Developer or autonomous coding agent implementing the upgrade on the existing `main` branch.
Primary users: Small and medium packaging wholesalers and distributors using Excel or ERP exports.

Repository note: the specification above records its original proposed status. Current implementation evidence and unfinished gates are maintained in [PHASE_2_PROGRESS.md](PHASE_2_PROGRESS.md).
Constraints: Local-first, CPU-only operation, no paid AI APIs, no mandatory cloud service, backwards compatibility, transparent assumptions, customer approval before purchasing.

## 1. Executive decision and scope

Build a coordinated Phase 2 upgrade with three independently testable capabilities:

1. **Universal structured-data ingestion:** accept common spreadsheet and CSV exports, recognize their schema, normalize their business semantics, produce a traceable canonical dataset, and let users resolve ambiguities. Forecast-only mode must work without inventory economics.
2. **Supplier-compliant ordering:** use one deterministic quantity constraint engine shared by live planning, optimization, Excel exports and simulation. Support units of measure, pack sizes, MOQ, order multiples, caps and supplier schedules without silently violating a hard rule.
3. **Production-oriented replenishment:** forecast demand over the actual protection period, project stock and dated supply/demand events, propose feasible purchases, evaluate alternatives in chronological closed-loop simulations and produce explainable recommendations for human review.

Do not interpret universal ingestion as the ability to recover information that does not exist in a spreadsheet. Do not interpret production-oriented engineering as proven real-world savings or operational readiness without customer validation. This plan distinguishes implementation completion, technical release gates, and pilot acceptance.

### 1.1 Scope boundaries

- **Required core:** XLSX, CSV, multi-file import, legacy weekly workbook support, transaction and wide-table normalization, mapping confirmation, supplier constraints, dated order pipeline, periodic replenishment, short-history fallback, historical simulation, local UI/CLI and export.
- **Extended core:** XLS if a compatible reader passes the environment gate, daily planning from daily data, multiple locations, variable lead-time scenarios, supplier-level minimum order value, budget-constrained planning, model evaluation and monitoring.
- **Deferred unless explicitly approved:** automatic ordering, live ERP write-back, warehouse transfers as optimized decisions, full accounting/ERP replacement, multi-echelon network optimization, perishable shelf-life optimization, PDF invoice extraction, currency trading/conversion, hosted SaaS and LLM-based mapping. Record transfers if present, but do not propose transfers in the first release.
- **Pilot required:** production use of actual service targets, supplier lead time distributions, holding/shortage costs, and estimated financial benefit.

### 1.2 Research conclusions and decisions

| Research area | Evidence | StockZero decision |
|---|---|---|
| Spreadsheet ingestion | pandas supports multiple spreadsheet engines, explicit dtypes, missing value and locale controls [R1]; openpyxl supports workbook inspection [R2]. | Use format-specific adapters and preserve cell semantics; not a single `read_excel` call with type inference. |
| Mapping | RapidFuzz provides scored string comparisons [R3]. | Combine deterministic aliases, fuzzy suggestions and value profiling; confirm uncertain mappings. No LLM required. |
| Supplier constraints | Dynamics 365 distinguishes order multiple, minimum and maximum quantities [R4]; Odoo supports lot rounding and forecast-based reordering [R5]. | Separate MOQ, pack size, line cap, hard stock capacity and target stock. Never treat these as the same concept. |
| Lead times | ERP planning accounts for shipping/receiving dates and calendars [R6]. | Represent dated PO lines and receipt events, not only a total open-order number. |
| Forecasting | Rolling-origin evaluation and prediction intervals are established methods [R7]; sparse-demand methods are documented in StatsForecast [R8]. | Benchmark simple baselines and intermittent-demand models alongside TabICL, with chronological selection and explicit fallback. |
| Foundation model | Native `TabICLForecaster` exists; its documentation states its forecasting interface has not yet been assessed on a large public benchmark [R9]. | Spike native API against existing global regression and direct cumulative models; retain the locked existing model until evidence supports a change. |
| Cost optimization | SciPy exposes mixed-integer linear programming (HiGHS) [R10]. | Reuse SciPy already in the lockfile for bounded integer planning; do not add a large solver unless necessary. |
| Censored sales | FreshRetailNet provides stockout annotations [R11]; UCI Online Retail II provides transaction and cancellation records [R12]. | Validate ingestion, demand diagnostics and simulation separately. No dataset alone proves end-to-end customer savings. |
| Upload safety | OWASP and openpyxl document file processing and XML risks [R2, R13]. | Limit decompressed sizes, isolate parsing, disable macros/external processing, and protect exports. |

## 2. Verified repository baseline

Source files reviewed through GitHub (current `main`, not a pinned release snapshot): [README](https://github.com/08arunrathore-debug/stockzero/blob/main/README.md), [engine](https://github.com/08arunrathore-debug/stockzero/blob/main/2_stockzero_engine.py), [mapper](https://github.com/08arunrathore-debug/stockzero/blob/main/workbook_import.py), [date parser](https://github.com/08arunrathore-debug/stockzero/blob/main/date_parsing.py), [UI](https://github.com/08arunrathore-debug/stockzero/blob/main/app.py), [simulator](https://github.com/08arunrathore-debug/stockzero/blob/main/inventory_simulation.py), [closed-loop validation](https://github.com/08arunrathore-debug/stockzero/blob/main/validate_closed_loop.py), [validation report](https://github.com/08arunrathore-debug/stockzero/blob/main/VALIDATION.md), [real-data report](https://github.com/08arunrathore-debug/stockzero/blob/main/REAL_DATA_VALIDATION.md), [dependency lock](https://github.com/08arunrathore-debug/stockzero/blob/main/requirements-lock.txt), and existing [mapper tests](https://github.com/08arunrathore-debug/stockzero/blob/main/tests/test_workbook_import.py) and [simulator tests](https://github.com/08arunrathore-debug/stockzero/blob/main/tests/test_inventory_simulation.py).

| Existing component | Current implementation | Required change |
|---|---|---|
| `workbook_import.py` | First 20 rows offered as header candidates, exact-match defaults, explicit mapping to two sheets; one workbook, no aggregation. | Preserve legacy path; introduce multi-source discovery, aliases, transforms, provenance, validation and persisted profiles. |
| `date_parsing.py` | Rejects ambiguous date strings and raw serial dates; accepts real Excel dates and selected date format. | Preserve strict behavior; extend explicit source-specific locale, date/time and calendar semantics; never guess ambiguous dates. |
| `load_workbook` | Nonnegative weekly quantities; one economics row per SKU; complete common calendar; matching SKU sets. | New canonical loader with sparse per-series history, explicit missingness and SKU/location identity; legacy wrapper unchanged. |
| `run_stockzero` | Requires 53 training weeks + holdout; TabICL global regression; weekly forecasts; fixed integer lead weeks; review period 0 or 1. | Decouple forecast from economics; introduce adaptive history eligibility, horizon models and versioned planning policies. |
| Excel PO | Formula `MAX(0,ROUNDUP(target-on_hand-open_orders+backorders,0))`; no lot constraints. | Central policy/constraint engine; dated incoming stock, auditable quantities, feasibility status and safe export. |
| `inventory_simulation.py` | Single SKU, weekly time step, scheduled receipts, existing backlog, fixed order rounding; diagnostic. | Extend to deterministic event ledger and shared planner; add lost sales, partial receipts, constraints, budget and ending-state accounting. |
| `app.py` | Single XLSX upload, manual mapping, local checkpoint, Streamlit subprocess. | Import wizard, mode choice, data review, policy settings, exception queue, run history and approval export. |
| `requirements-lock.txt` | Python 3.14.4 validated previously; includes pandas, DuckDB, SciPy, scikit-learn, TabICL 2.2.0 and CPU PyTorch. | Test new dependencies against lock; no blind upgrades. |

### 2.1 Evidence from existing experiments

- Synthetic: 40 SKUs × 104 weeks; eight-week holdout, 320 SKU-weeks. Reported model weekly simulated cost $5,555.93 vs $8,537.57 for the cost-aware baseline; these are not realized savings.
- Synthetic run reported 58.5 seconds and 1,106 MiB peak process RSS without cache on the tested machine; hardware-specific, not a guarantee for arbitrary workloads.
- UCI three-window results: model worse than cost-aware baseline in one window.
- M5 nine-fold diagnostic: aggregate simulated model cost $2,793.59 vs $5,252.74 for the cost-aware baseline; model worse in 99/180 product-fold comparisons. Exploratory per-product selection was worse in aggregate than all-TabICL. One series showed a substantially inflated model target (463.47 against 48.75 average recorded weekly sales). Do not enable unvalidated selectors or conceal tail failures behind aggregate cost.
- FreshRetailNet sample: 534 of 600 weeks had some annotated out-of-stock hours, all had positive weekly sales; the existing zero-run heuristic detected none. This diagnoses partial-stockout limitations, not full-week zero-stockout recall.
- Existing periodic and closed-loop simulations found lead-plus-review promising under synthetic assumptions, but omit terminal valuation and rely on synthetic initialization. Current live lead-only default must remain explicit for legacy mode; new periodic policy requires separate approval and validation.

**Phase 0 must pin the actual commit SHA and rerun baseline tests.** The source was inspected, not executed in this research turn. Treat the figures above as repository-reported benchmarks.

## 3. Product operating modes and data requirements

| Field group | Forecast only | Basic planning | Advanced planning / evaluation |
|---|---|---|---|
| SKU, dated quantities, source coverage, base UOM | Required | Required | Required |
| Location | Optional single-location declaration | Required if multi-location | Required if multi-location |
| Current usable stock and as-of timestamp | No | Required | Required |
| Review schedule and supplier lead time | No | Required | Required |
| Service target OR cost model | No | Required | Required |
| Pack/MOQ/multiple | No | Required if applicable; confirm none | Required if applicable |
| Current open PO and outstanding commitments | No | Explicit values or confirmed absence; approximate if aggregate only | Dated lines required for time-phased decisions |
| Unit costs and currency | No | Required for monetary output | Required for budget/cost objective |
| Receipt, inventory and policy history | No | No | Required for historical operational replay |
| Stockout annotations / availability | Helpful | Helpful | Needed for credible demand-censoring analysis |
| Supplier schedule, budgets, warehouse caps | No | Optional | Required when applicable |

Output capability flags: `FORECAST_ONLY`, `APPROXIMATE_PLAN`, `DATED_PLAN`, `HISTORICAL_REPLAY_READY`. A dataset can have different readiness per SKU/location. Do not force missing economics to zero or fabricate historical inventory. A basic plan with unverified assumptions is not an approved PO. Require explicit customer confirmation for assumed absence of open orders, default lead times, unit conversion, true zero weeks and applicable supplier constraints.

## 4. Architecture and module contracts

```mermaid
flowchart TD
 A[XLSX / XLS / CSV exports] --> B[Safe reader and table discovery]
 B --> C[Mapping suggestions and profile]
 C --> D[User confirmation]
 D --> E[Normalization and provenance]
 E --> F[Canonical tables and quality report]
 F --> G[Forecast interface and candidates]
 F --> H[Inventory events and policies]
 G --> I[Forecast paths / cumulative demand]
 H --> J[Time-phased replenishment]
 I --> J
 J --> K[Supplier quantity rules]
 K --> L[Optional budget optimization]
 L --> M[Feasibility validation]
 M --> N[Review and export]
 M --> O[Closed-loop simulator]
 O --> P[Metrics and release gates]
```

Proposed package layout (incrementally migrate; no big-bang rewrite):

```text
stockzero/
  domain/{schemas,units,errors,calendar,provenance}.py
  ingestion/{readers,discovery,mapping,profiles,transforms,validation,pipeline}.py
  forecasting/{interface,legacy_tabicl,tabicl_horizon,baselines,calibration,evaluation}.py
  replenishment/{projection,lead_time,policy,constraints,optimizer,service}.py
  simulation/{events,ledger,runner,metrics,scenarios}.py
  reporting/{quality,purchase_order,backtest,manifest}.py
  storage/{workspace,runs}.py
app.py                         # retained entry point
2_stockzero_engine.py           # retained legacy CLI wrapper
workbook_import.py              # compatibility adapter
inventory_simulation.py         # compatibility adapter
validate_closed_loop.py         # retain reproduction path
tests/{unit,integration,fixtures,property,regression,performance}/
tools/{generate_phase2_fixtures,benchmark_phase2,validate_phase2}.py
docs/{DATA_CONTRACT,IMPORT_GUIDE,POLICY_GUIDE,PILOT_PROTOCOL}.md
```

Keep domain functions independent of Streamlit, Excel coordinates and ML checkpoints. Introduce typed contracts before UI refactor. Prefer dataclasses and explicit validation or Pydantic only if validated on the existing environment. DataFrames/DuckDB are appropriate for large tabular data; avoid row-wise Pydantic parsing across millions of rows.

Proposed public interfaces (names may change only with documented rationale):

```python
inspect_sources(files, limits) -> ImportInspection
suggest_mappings(inspection, profile=None) -> MappingProposal
normalize_sources(files, confirmed_mapping, rules) -> CanonicalDataset
validate_dataset(dataset, mode, as_of) -> QualityReport
forecast(history, horizon, config, as_of) -> ForecastBundle
project_inventory(state, events, demand_path, calendar) -> Projection
constrain_order(requirement, supplier_rule, context) -> OrderDecision
plan_replenishment(dataset, forecasts, policy, as_of) -> PlanResult
optimize_purchase(candidates, budgets, constraints) -> OptimizationResult
simulate(initial_state, demand_stream, supplier_model, policy) -> SimulationResult
export_plan(plan, audit_manifest, output_path) -> ExportManifest
```

Each public result carries a schema version, stable run ID, warnings, assumption flags and reason codes. Use `Decimal` or scaled integers for money and exact order units; floating point only for forecast values with explicit conversion to order quanta. Serialize dates as ISO and money as decimal strings or scaled integer amounts. Never export NaN/Infinity.

## 5. Canonical data contract

### 5.1 Tables and field definitions

All keys are tenant/workspace scoped. Retain raw SKU text, canonical SKU ID and location. Preserve source file hash, sheet, row/cell coordinates, mapping version and transform version in lineage; aggregated rows reference a provenance index rather than duplicating every raw cell.

| Table | Key / fields | Rules |
|---|---|---|
| `products` | `sku_id`, `sku_raw`, `name`, `base_uom`, `quantity_scale`, `active_from`, `active_to`, optional category | Unique canonical ID; no automatic merge of case/leading-zero variants. |
| `locations` | `location_id`, timezone, business calendar | Default single location only if confirmed. |
| `sales_events` | `source_event_id`, SKU, location, `event_at`, `known_at`, `event_type`, `qty_base`, transaction ID, optional linked original event | Types SALE, RETURN, CANCEL, CORRECTION; preserve signed source quantity and normalized magnitude separately. |
| `demand_periods` | SKU, location, period start/end, fulfilled sales, returns, observed/estimated demand, availability state, coverage flag | Keep gross fulfillment and net sales separate; missing is not zero; availability may be unknown. |
| `inventory_snapshots` | SKU, location, `as_of`, `known_at`, physical on-hand, damaged/quarantined, reservations if known | Define whether source field is physical or available to avoid double subtraction. |
| `suppliers` | supplier ID, currency, calendar, shipping/receiving rules, minimum order value | Supplier-level constraints not confused with line-level constraints. |
| `supplier_items` | supplier, SKU, location, effective dates, purchase UOM, base conversion, pack, multiple, MOQ, cap, unit price, lead-time days | Positive conversion; precise units; time-versioned policy; explicit unlimited cap. |
| `purchase_order_lines` | PO ID, line ID, supplier, SKU, location, order date, expected receipt date, ordered qty, status, known_at | Remaining quantity derived from dated receipts and cancellations; no double count. |
| `receipts` | receipt ID, PO line ID, actual receipt date, accepted qty, rejected qty, known_at | Partial receipts supported; validate against PO quantity, allow approved overreceipt exception only. |
| `customer_commitments` | commitment ID, SKU, location, due date, open qty, status, known_at | Distinguish overdue backlog, future firm demand and reservations. |
| `inventory_movements` | event ID, SKU, location, timestamp, known_at, event type, qty, linked source | Transfers, adjustments, returns-to-stock and disposal; movement accounting separate from demand. |
| `availability` | SKU, location, start/end, status, fraction available, source | Observed stockout, inferred, available, unknown; explicit evidence outranks heuristic. |
| `economics` | SKU, location, effective dates, currency, cost per base UOM, holding rate per period, shortage penalty basis | No mixing currencies; no future policy values in historical evaluation. |
| `planning_policy` | SKU/location or explicit inherited defaults, review calendar, target metric and target, planning horizon, lost-sales/backorder behavior, constraints | Versioned, auditable, effective dates. |

Use a local workspace directory with immutable import manifests, normalized Parquet files or DuckDB tables, and versioned JSON profiles. Store only data required for planning; unnecessary customer personal information should be excluded. Add migration schema v1→v2, compatibility adapter, backup/restore and reproducible run manifests.

### 5.2 Time and units

- `event_at` is when a business event happened; `known_at` is when it became available to the planner. A decision at t uses only records with known_at ≤ t. Receipt history and supplier terms are effective-dated. If knowledge timestamps are missing, document replay assumptions; do not claim point-in-time correctness.
- Preserve source timezone and convert to a confirmed location business calendar; use half-open periods `[start, end)`. Weekly start day is configurable; never infer monthly-to-weekly allocation. Exclude partial boundary periods unless coverage is known.
- Distinguish calendar days, business days and planning buckets; do not convert a 10-day lead time into one week by rounding down. Daily planning requires daily data or an explicitly approved allocation scenario with reduced confidence.
- Convert quantities from source UOM to integer quanta in canonical base UOM. For weight/volume use a configurable exact scale (e.g. grams), not arbitrary rounding. Store supplier cost basis (per unit, pack, case) separately and normalize. Preserve original values for review.
- Monetary values carry currency and scale. Support existing display currencies; no implicit currency conversion. Mixed-currency budgets require explicit exchange-rate policy, otherwise separate by currency.

### 5.3 Example customer upload set

```text
sales.csv            Invoice_ID, Line_ID, Date, Item_Code, Branch, Qty, UOM, Type
inventory.xlsx       Item_Code, Warehouse, On_Hand, Reserved, Snapshot_Date
suppliers.xlsx       Vendor, Item_Code, Pack_UOM, Units_Per_Pack, MOQ, Lead_Days, Pack_Cost
open_orders.xlsx     PO_Number, Line, Vendor, Item_Code, Warehouse, Qty, ETA, Status
receipts.csv         Receipt_ID, PO_Number, Line, Receipt_Date, Accepted_Qty
```

At minimum, a historical pilot needs sales plus a current inventory snapshot and supplier rules. Operational replay additionally needs time-aligned historical snapshots, orders, receipts, adjustments and availability information. A snapshot today is not sufficient to reconstruct history.

## 6. Workstream A: universal spreadsheet ingestion

### A1. Safe format adapters and inspection

- Recognize file signature as well as extension. Support XLSX with openpyxl, CSV with bounded streaming and explicit encoding/delimiter, XLS with xlrd or a verified alternative. No executing macros, formulas or external links; reject encrypted, malformed or unsupported workbooks with an actionable error.
- Scan configurable bounded sample (initial default 100 rows × 100 columns, expandable on demand). Inspect sheets, hidden status, merged ranges, cell types, number formats, formula presence, table names and worksheet dimensions; do not trust declared dimensions blindly.
- Detect BOM, UTF-8/UTF-8-SIG and explicitly selected legacy encoding, delimiters, quoted multiline CSV and decimal/thousands separators. Preview parsed records and allow override. Never silently skip bad lines.
- Preserve identifiers as strings. For numeric Excel cells with format `000000`, reconstruct displayed identifiers only where format is unambiguous; otherwise flag potential leading-zero loss. Precision already lost in a spreadsheet cannot be recovered.
- Read cached formula values only. Missing cache is missing data, not zero; provide instructions to recalculate using trusted local spreadsheet software. Avoid evaluating arbitrary user formulas.
- Collect import manifest: content SHA-256, file size, reader version, selected source table and import settings.

### A2. Structure recognition and mapping

Recognize supported table shapes:

| Shape | Example | Transformation |
|---|---|---|
| Long transaction | Invoice, date, item, qty | Normalize event types and aggregate periods. |
| Daily/weekly totals | Date, SKU, units | Validate frequency and coverage, do not aggregate duplicate snapshots blindly. |
| Wide table | SKU, Jan-2026, Feb-2026 | Unpivot recognized periods; keep native monthly granularity. |
| Multiple header rows | Product info / Date / Qty | Construct composite header from bounded merged ranges; show candidates. |
| Repeated report pages | Header repeats and subtotal lines | Detect, reconcile, classify; no silent discard of ambiguous rows. |
| Master data | Item, pack, supplier, price | Map to master/terms; validate effective dates and uniqueness. |
| Multiple tables on one sheet | Separate sales and stock blocks | Identify boundaries; allow explicit selected range. |

Use candidate scores combining alias match, string similarity, type/value consistency, uniqueness and context. Proposed initial scoring for suggestion only: 45% name/alias, 30% value profile, 15% table context, 10% relationships. Calibrate weights on fixtures. Exact unambiguous names may preselect; score ≥0.90 and runner-up margin ≥0.15 may preselect non-exact fields but still show them for confirmation. Medium scores require selection; low scores remain unmapped. These thresholds are heuristic starting points, not calibrated probabilities. Prevent assigning one source column to multiple unrelated required fields unless an explicit transformation justifies it.

Build a versioned alias dictionary (e.g. SKU / stock code / item code / article no.; invoice date / posting date; pack / carton / case). Include Indian/UK/US naming variants. Distinguish quantity sold from on-hand, ordered from received, purchase price from selling price. Never map a product name to an ID without explicit user confirmation and uniqueness checks. Support user-authored alias additions and profiles for repeat uploads.

### A3. Normalization and reconciliation

1. Select table, header, layout and business meaning for each source.
2. Parse values under explicit locale/UOM settings; annotate invalid or missing cells.
3. Normalize event types. A cancellation linked to a sale reverses the agreed demand accounting; returns may occur later and are not automatically negative latent demand. Returns-to-stock only enter inventory when accepted/available. Nonproduct fees and service lines require declared filtering rules.
4. Deduplicate by trustworthy source event IDs and version semantics. Two identical lines may be legitimate; if no stable ID exists, flag suspected duplicates rather than dropping by value. Idempotent import of an identical file must not double count events.
5. Resolve SKU/location joins with explicit crosswalks; report unmatched keys and mapping collisions. Do not invent supplier or warehouse matches.
6. Aggregate per SKU/location/week or day, retaining coverage and availability. Insert true zero periods only when a confirmed complete extract and active assortment imply no sales. Missing weeks remain missing. Distinguish pre-launch, discontinued and unavailable periods.
7. Reconcile counts and signed quantity totals by event type, UOM and period from source to canonical output. Record excluded rows with reason, not simply final totals. Validate inventory snapshots and PO line balances separately.
8. Persist accepted normalized data and generate a downloadable error/quality report; re-run with the same input/profile yields identical canonical data.

### A4. UX and quality gates

Wizard: upload → table preview → mapping suggestions → locale and units → event rules → validation → confirm → run. Profiles save schema fingerprints, mappings, transformation parameters and version, not blind column positions. Changed headers, unit changes or semantic drift trigger review.

Quality result categories: `ERROR` (blocks affected operation), `WARNING` (user acknowledgement), `INFO` (trace). Include issue code, source coordinates, business key, recommended fix, row counts and sample values. Allow forecast-only for valid SKUs when others lack replenishment inputs; never silently omit failed products from the final report. Export accepted, rejected and unresolved totals.

**A acceptance:** all supported fixtures import, valid records reconcile exactly, ambiguous critical mappings cannot proceed unconfirmed, missing numeric quantities never become zero, old workbook path produces the same normalized weekly data, and repeat imports do not duplicate sales. Unsupported arbitrary layouts fail clearly instead of guessing.

## 7. Workstream B: supplier constraints and purchase units

### B1. Quantity rule definitions

For an order in integer base quanta, let `p` = pack size, `m` = required order increment, `a` = minimum order quantity, `b` = maximum quantity per line if present, `r` = raw requirement. Use `step = lcm(p, m)` only if both rules independently constrain the same base-unit quantity; if supplier specifies multiple packs, convert to base units first. If only one rule exists, use that rule; explicitly confirmed no constraint = 1 quantum. Do not infer units from labels.

When r ≤ 0, return no order (MOQ must not initiate demand). Otherwise, unconstrained compliant quantity is:

```
q_min = ceil(a / step) * step
q_need = ceil(r / step) * step
q = max(q_min, q_need)
```

If `q > b`, split only if cap is per line and supplier explicitly permits multiple lines/orders. Every split must satisfy the same MOQ/multiple; minimize excess while covering the requirement, with deterministic tie-breaking. If max cap is total per delivery/window, splitting does not bypass it. For a hard capacity conflict, budget limit or impossible MOQ, return a feasible partial order only if explicitly enabled, with unmet quantity and `PARTIAL` status. Otherwise return `BLOCKED` or `REVIEW_REQUIRED`. Never recommend an infeasible quantity as approved.

### B2. Supplier policy and reason codes

Support effective-dated terms, supplier-specific pack conversion, per-line MOQ, order multiple, maximum line quantity, total supplier/order caps, supplier-level minimum order value, order calendars, receiving calendars, price basis and optional quantity tiers. Distinguish a soft inventory target from a hard storage limit. Multi-supplier sourcing is a later optimization extension; initial mode selects an explicitly preferred eligible supplier and reports alternative candidates, rather than assuming interchangeable terms.

Suggested return contract:

```text
OrderDecision:
  sku_id, location_id, supplier_id, policy_version
  raw_required_qty, feasible_qty, purchase_uom, purchase_qty
  pack_size, order_multiple, moq, line_cap
  split_lines[], unit_cost, currency, estimated_total
  added_due_to_constraints, uncovered_qty
  planned_order_at, estimated_receipt_at
  status: NO_ORDER | FEASIBLE | PARTIAL | BLOCKED | REVIEW_REQUIRED
  reason_codes[], assumptions[], source_refs[]
```

Reason codes include `MOQ_ROUND_UP`, `PACK_ROUND_UP`, `MULTIPLE_ROUND_UP`, `MAX_LINE_SPLIT`, `MOQ_CAP_CONFLICT`, `HARD_CAPACITY_CONFLICT`, `BUDGET_LIMIT`, `MIN_ORDER_VALUE_NOT_MET`, `UNKNOWN_SUPPLIER_TERMS`, `SUPPLIER_CLOSED`, `UOM_UNRESOLVED`.

### B3. Deterministic tests

| Raw need | Pack | Multiple | MOQ | Cap | Expected |
|---:|---:|---:|---:|---:|---|
| 0 | 50 | 50 | 100 | none | 0, no order |
| 73 | 50 | 50 | 100 | none | 100 |
| 101 | 50 | 50 | 100 | none | 150 |
| 20 | 24 | 24 | 100 | none | 120 |
| 125 | 12 | 12 | 0 | none | 132 |
| 49 | 12 | 18 | 0 | none | 72 (LCM 36) |
| 1 | 12 | 12 | 25 | 30 | blocked, min feasible 36 |
| 230 | 50 | 50 | 100 | 150/line | 250 split 150+100 if allowed |
| 230 | 50 | 50 | 100 | 150 total | blocked or explicit partial, not split |
| 2 cases needed | 24 units/case | 1 case | 0 | none | 2 cases / 48 base units |

Property tests: zero stays zero; positive feasible orders satisfy every hard rule; conversion round trips; no negative/NaN; same result under equivalent source UOM; splits conserve total; deterministic results; no unauthorized supplier substitution. Test invalid zero pack, fractional MOQ with integral units, overflow, contradictory rules, missing price and mixed currency.

**B acceptance:** live plan, simulator, CLI and Excel output use the same validated constraint decisions; all hard-constraint tests pass; no infeasible line is exported as ready for ordering.

## 8. Workstream C: forecasting and replenishment

### C1. Forecast interface and eligibility

Keep current TabICL regressor path as legacy comparator. Implement `ForecastBundle` keyed by SKU/location, origin, frequency, horizon, quantile grid, expected value if supported, method ID, fit window, data coverage, calibration status, uncertainty method and fallback reason. Include either jointly sampled demand paths or direct cumulative demand forecasts; marginal weekly quantiles alone do not determine a cumulative quantile.

Recommended candidate ladder:

| Candidate | Use / test |
|---|---|
| Last value, seasonal naive, 4-week mean | Minimum transparent baselines. |
| Simple exponential smoothing / ETS | Level/trend/seasonality where data supports fitting. |
| Croston-SBA and TSB | Intermittent and declining demand; evaluate on sparse series, do not treat point forecasts as calibrated intervals. |
| Existing TabICL global regressor | Current comparator, preserve features and offline checkpoint. |
| Direct horizon-conditioned TabICL | Train on origin features and horizon; predict multi-period values or cumulative sum labels without leakage. |
| Native TabICLForecaster | Research spike using installed version or separate pinned trial environment; compare performance and CPU memory. |
| Historical block bootstrap / empirical cumulative demand | Uncertainty fallback where enough comparable history exists. |
| User-entered demand for cold start | Explicit manual forecast with provenance; not automatically validated. |

History bands are proposed starting policy, not universal statistical minima: 0 usable observations = no automated demand forecast; 1–7 weekly observations = manual/very-low-confidence simple estimate; 8–25 = nonseasonal baseline candidates; 26–60 = richer nonseasonal candidates; at least 61 aligned usable weeks for legacy default training and holdout. Annual seasonal models require adequate full cycles; do not force annual features when insufficient history. Evaluate dynamic eligibility per series and per horizon.

For multi-horizon direct regression, construct each label using only target observations in training time: features at origin t, label sum of demand for t+1…t+h, label end must precede split cutoff. Avoid leakage from future promotions, realized receipts, future costs or revised inventory. Candidate shared training across SKUs is allowed; no future observations for any SKU at the origin. Quantiles must be finite, nonnegative for demand, and monotone across probability levels. If using direct cumulative forecasts for multiple horizons, ensure nondecreasing cumulative quantities with horizon or report reconciliation failure.

### C2. Stockout censoring and missingness

Observed fulfilled sales are a lower bound on actual demand during shortages, not exact demand. Implement four distinct states: `OBSERVED_AVAILABLE`, `OBSERVED_STOCKOUT`, `SUSPECTED_STOCKOUT`, `UNKNOWN_AVAILABILITY`; coverage/missingness is a separate axis. Preserve positive-sales partial stockout periods. Prefer explicit availability flags, hours or verified unfilled demand; never overwrite observed sales with guessed latent demand.

Candidate treatments: exclude censored targets, mask history features, model availability as a covariate if known at origin, or estimate latent demand from comparable available periods with uncertainty. Compare on synthetic true-demand fixtures and controlled masked available periods. Do not measure actual latent-demand accuracy when the ground truth is unobserved. If signal is sparse, downgrade confidence and require review. Keep zero-run heuristic only as a labeled weak signal; disable automatic claims of detection when explicit coverage is absent.

### C3. Lead time and calendars

Use `LeadTimePolicy` with unit (calendar days/business days/buckets), supplier order calendar, receiving calendar, order cutoff time, known processing/transport time and delivery uncertainty. Derive actual lead times from order placement to usable receipt; partial receipts have distinct receipt events. Estimate empirical distribution only from records available before origin; account for open/censored orders and missing dates rather than treating outstanding POs as completed deliveries. Suggested minimum 20 comparable completed observations for empirical scenario mode, adjustable and tested; below it use confirmed fixed lead time and user-defined stress scenarios. No universal accuracy guarantee from this count.

For weekly-only history, plan with conservative weekly buckets and explicit bucket boundary rules. If lead time is 10 days, a weekly-only plan must not claim accurate day-10 demand; use conservative coverage or a confirmed daily allocation assumption. Daily mode is supported when data is daily and complete.

### C4. Inventory projection

At as_of, reconcile on-hand, unusable stock, commitments, reservations, dated incoming PO lines and any accepted movements. Model physical stock separately from backlog. Define event order per bucket (receipts available before fulfillment if that is the selected convention; otherwise timestamp ordering); make convention explicit and identical in simulation and live projection.

```
physical_available = physical_on_hand - unusable_stock
remaining_po = ordered - accepted_receipts - cancelled_qty
projected_net[t] = prior_net + confirmed_receipts[t] + adjustments[t]
                   - incremental_demand[t]
```

In backorder mode, net stock may be negative (backlog); physical stock remains nonnegative. In lost-sales mode, unmet demand is not carried forward. Reservations and firm commitments must not be deducted twice: choose a documented demand-accounting strategy. For example, treat total forecast as including normal booked demand and use `max(forecast, firm_demand)` per bucket if consistent with customer semantics, rather than simply summing both; overdue backlog from prior periods is separate. If customer supplies incremental forecast excluding orders, sum explicitly. Confirm whether current available stock is already net of reservations.

Exclude cancelled PO lines and quantities already received. Overdue or undated open orders have uncertain ETA; show a scenario or require correction rather than counting them as on-time. Preserve known orders outside the protection period in the ledger, but do not use them to hide shortages within it. Distinguish earliest shortage date, projected units short, expected receipt and late-delivery risk. If shortage is before earliest new feasible receipt, recommend an exception such as expedite/review; do not imply a standard new order can solve it.

### C5. Replenishment policy

Initial default for **new advanced mode**: configurable periodic review `(R,S)` using the actual next feasible order/receipt window and selected service objective. Review interval R and lead time L determine protection period under standard assumptions. Preserve legacy lead-only calculations in legacy mode, explicitly labeled. Optional reorder-point/min-max policy later once separately validated; continuous review cannot be assumed from weekly data.

For deterministic fixed lead time and simple state, unconstrained requirement can be approximated as `max(0, S - inventory_position)`. For dated events, calculate required order based on projected inventory paths through the protection window, adjusting for whether a new order arrives before relevant shortages. Use a one-dimensional integer search over candidate order quantities with scenario simulation to meet the target/service or cost criterion. Keep constraints and optimization separate; after rounding, reproject and report residual risk.

Cumulative protection-period demand options:

1. Direct cumulative quantile regression for each relevant horizon.
2. Joint forecast paths using recursive model predictions with residual blocks or empirical historical paths, preserving serial dependence; sample supplier lead time jointly where evidence supports dependence.
3. Legacy square-root approximation as explicitly labeled fallback only under suitable assumptions; not a universal service guarantee.

Do not sum marginal quantiles and call the result a joint quantile. Distinguish cycle service level (probability of no shortage in review cycle) from fill rate (share of units fulfilled immediately); do not label a newsvendor critical ratio as fill rate. User may set service target directly. A single-period critical ratio `Cu/(Cu+Co)` is a candidate objective under appropriate cost assumptions, not automatically optimal for a multi-period system. Multi-period shortage penalty, holding cost, ordering costs and terminal state must be evaluated consistently.

### C6. Model selection, calibration and safeguards

- Use nested chronological training/calibration/validation/test windows, preferably multiple rolling origins with horizon-aware folds. Select candidate and tune parameters only on prior validation; reserve final folds for evaluation. Choose model cohorts before holdout. No random time-series split.
- Compare against seasonal naive, moving average and cost-aware replenishment baseline under identical service definitions and constraints. Measure MAE, bias, MASE/RMSSE where denominators are valid, pooled WAPE with nonzero denominator, horizon-specific pinball loss and interval coverage/width. Report all-zero and insufficient-history groups separately; avoid MAPE on zero demand.
- Evaluate decision metrics as well as forecast metrics: immediate fill, stockout cycles, average stock, backlog age, order cost, holding and shortage penalty, terminal inventory/pipeline, infeasible orders and cost-service tradeoff.
- Do not activate an adaptive selector solely because it wins aggregate cost; compare SKU-level tails, segments, frequency and low-volume cohorts. Minimum sample and performance tolerances are configurable; default to a validated baseline when the model fails, uncertainty is unreliable or performance is not established.
- Guard against extreme forecasts using transparent anomaly flags versus historical scale and business constraints; do not silently clip genuine promotions. Allow human-approved overrides and record original value, rationale and impact. Model failure must never produce fabricated output.
- Refit schedule and drift monitor: record model ID, checkpoint hash, training cutoff, hyperparameters, calibration data and baseline scores; trigger review on observed bias, interval under/overcoverage, new product mix, source profile drift or changed supplier terms.

**C acceptance:** time-phased recommendations use dated supply and demand, correctly distinguish unavailable stock and late receipts, show shortages that cannot be fixed by normal ordering, support multiple review intervals, and generate deterministic audited results. New forecasting methods remain behind feature flags until validation gates pass.

## 9. Workstream D: purchase optimization

Implement after the single-SKU feasible planner is complete. Start with deterministic independent decisions when no cross-line constraint exists; optimization must not complicate simple customer workflows.

### D1. Candidate-based integer optimization

For each SKU/location, generate a bounded set of feasible candidate orders (zero, MOQ, required rounded amount, nearby pack increments, approved partial and split options). Evaluate expected shortage and holding costs for each candidate on the same seeded scenarios. Represent each candidate with quantity, supplier, expected receipt, spend, service estimate and reason codes. Exclude hard-invalid candidates before solver invocation.

Let binary `x[i,j]` select candidate j for SKU/location i. Let binary `y[s]` activate supplier order s. Formulate a linear candidate selection problem:

- Exactly one candidate (including no-order) per item/location.
- Total spend per currency and budget period ≤ approved budget.
- Supplier minimum order value `sum(spend[s]) >= min_value[s] * y[s]` and maximum spend/volume when applicable; link positive candidates to supplier activation.
- Storage, receiving and supplier capacity constraints with correct time buckets; do not use physical capacity and soft target interchangeably.
- Objective: minimize estimated holding, shortage, purchase-related incremental costs and fixed supplier fees under the customer's selected policy; add explicit soft constraint penalties only if approved. Avoid double-counting acquisition cost, COGS, terminal value and shortage margin. When economics are absent, use stated service priorities and transparent risk scores, not invented dollar costs.

Use `scipy.optimize.milp` first. The existing lockfile already lists SciPy. Check integrality, time limit, result status, optimality gap, numerical tolerances, and all constraints independently with exact money/quantity arithmetic before accepting a solution. Time-limited incumbent solutions can be labeled feasible but not proven optimal. Infeasible or unvalidated solutions must not be exported as ready. A deterministic fallback may construct feasible orders in priority order but must satisfy supplier minima and all aggregate rules; otherwise return a blocked exception. Document that candidate discretization makes the result optimal only within the candidate set, even if the solver reports optimality.

### D2. Worked example

Budget ₹1,500, supplier A minimum purchase value ₹500, two items:

| SKU | Required units | Pack | MOQ | Unit price | Full feasible order |
|---|---:|---:|---:|---:|---:|
| Cups | 180 | 50 | 100 | ₹5 | 200 units / ₹1,000 |
| Lids | 160 | 100 | 100 | ₹4 | 200 units / ₹800 |

Full coverage costs ₹1,800, exceeding budget. A candidate of 200 cups and 100 lids costs ₹1,400, complies with both MOQs and pack sizes, and leaves 60 lids of raw need uncovered. Whether it should be selected depends on service/cost risk across alternatives; report the uncovered amount rather than claiming full replenishment. If partial planning is disabled, present the conflict for customer review instead.

**D acceptance:** no solver output violates independently verified hard constraints; results reproduce with identical settings and deterministic tie-breaking or documented solver behavior; optimization improves or transparently trades off the chosen objective relative to a feasible heuristic. Budget constraints must not silently activate in workspaces where no budget was supplied.

## 10. Workstream E: simulation and historical validation

### E1. Event-driven simulator

Extend `inventory_simulation.py` behind a compatibility adapter. Support fixed and stochastic lead time, scheduled order reviews, actual calendar buckets, dated initial pipeline, initial backlog, partial and cancelled receipts, supplier constraints, and separate lost-sales/backorder behaviors. Use one shared replenishment decision function; eliminate duplicated formulas in diagnostic scripts over time while preserving their reproducibility.

For each timestamp/bucket:

1. Apply events known to the policy at the decision cutoff and reconcile receipts, transfers and adjustments.
2. Fulfill existing backlog if the selected policy gives it priority; update physical available stock.
3. If review due, generate forecast from only policy-observed history, choose feasible orders and schedule simulated receipt events using the supplier scenario.
4. Apply demand and fulfill from available stock; record new unmet demand or lost sales. Update availability flags and observed sales history using this policy's own results.
5. Calculate period costs and inventory metrics; write an append-only event ledger.
6. Carry inventory, open orders and backlog to the next period. Record cancelled or rejected quantities separately.

The simulator may know scenario ground truth; the forecasting policy must never see it before its time. Use common demand and exogenous supplier randomness across policies when comparable, but account for different order timing/size and supplier choices. Define handling for lead-time dependence and ordering effects rather than assuming all policies receive identical realized shipments regardless of decision.

Inventory conservation per SKU/location and period:

```
end_on_hand = start_on_hand + accepted_receipts + returns_to_stock
              + transfers_in + positive_adjustments
              - fulfilled_new_demand - filled_backorders
              - transfers_out - disposal - negative_adjustments
end_backlog = start_backlog + newly_backordered - filled_backorders - cancelled_backlog
end_pipeline = start_pipeline + placed_orders - accepted_receipts
               - cancelled_po_qty - other documented closure_qty
```

Rejected receipt handling must match whether units remain on order or close the line. No negative physical on-hand, no double-counted fulfillment, no untracked quantity loss. Lost sales do not increase backlog. Charge shortage penalties according to defined business semantics (once for newly unmet demand, or time-based backlog cost, not both unless explicitly intended). Track acquisition costs separately from inventory holding and lost-margin costs. Include terminal on-hand, outstanding orders and backlog valuation or disclose that comparison is incomplete; test sensitivity to terminal assumptions.

### E2. Dataset and scenario matrix

| Dataset / fixture | Use | Limitation |
|---|---|---|
| Existing 40-SKU synthetic fixture | Backwards compatibility; reproduce Phase 1. | One generator, not independent real data. |
| Phase 2 synthetic transaction/event generator | Known demand, stockout truth, variable receipts, supplier rules, multiple locations, dirty files and exact conservation. | Simulated assumptions. |
| UCI Online Retail II [R12] | Real transaction import, cancellation semantics, aggregation, chronological observed-sales evaluation. | No actual inventory availability, true demand or operational PO history. |
| M5 data [R14] | Larger multi-series observed-sales forecast benchmark, seasonal and intermittent patterns, item/store identity. | Does not supply complete actual replenishment events; reuse repository's pinned subset protocol and document sampling. |
| FreshRetailNet-50K [R11] | Availability/partial-stockout stress test, daily forecasting and censored-target handling. | Short history; normalized quantities; not suitable for commercial pack-unit or full supplier economics validation. |
| Customer pilot | Actual source formats, supplier policies, historical inventory and purchasing workflow. | External dependency; counterfactual savings still model-based until prospective evidence. |

Add at least these synthetic scenarios: steady, trending, seasonal, promotion known/unknown, sparse/intermittent, obsolescence, cold start, full and partial stockouts, genuine zero sales, missing data, returns, multiple branches, long/variable lead, delayed and early deliveries, partial receipt and cancellation, MOQ/pack conflicts, supplier shutdown calendar, budget shortage, supplier minimum value, and terminal pipeline accumulation. Generate fixtures with fixed seeds and ground-truth manifest. Include negative/failure fixtures, not only happy paths.

### E3. Comparison and metric protocol

Separate three evaluations:

- **Import correctness:** reconcile exact record/quantity totals against ground truth, check mapping suggestions and confidence handling.
- **Forecast performance:** use chronological horizons, held-out actual observations or synthetic truth, and report missing/censored data exclusions. Avoid future-aware feature engineering and post-hoc cohort selection.
- **Replenishment policy:** compare legacy, cost-aware baseline, proposed advanced policy and ablations (pack-only, dated receipts, multi-horizon, optimization). Use identical eligible cohorts, starting state, constraints and comparable scenarios. Test both fixed and variable lead times, different review schedules and service targets.

Metrics per SKU/location, supplier, cohort and total: immediate fill rate = newly fulfilled units / new demand units; cycle service = cycles with zero shortages / completed cycles; shortage units, lost sales, backlog amount/age, average/end stock, excess stock, stockout days, inventory turns only if valid cost basis, purchase spend, order count, MOQ uplift, forecast bias and interval coverage. Report numerator and denominator, no invented percentage when denominator zero. Compare total costs with explicit components and terminal assumptions, distributions across seeds, tail failures and service/cost frontiers rather than one blended accuracy number. Use paired comparisons across comparable scenarios and report uncertainty; overlapping folds are not independent replicates.

### E4. Release evaluation gates (proposed; validate and approve before release)

| Gate | Required evidence |
|---|---|
| Data correctness | Exact reconciliation on supported valid fixtures; all deliberately unresolved critical fields blocked. |
| Constraint correctness | Zero hard-rule violations on unit, property, integration and simulation suites. |
| State correctness | Zero conservation violations and no negative physical stock across deterministic and randomized tests. |
| Leakage prevention | Automated cutoff assertions for features, labels, economics, receipts and model selection. |
| Regression | Existing Phase 1 test suite passes; legacy output behavior retained or changes explicitly versioned. |
| Forecast reliability | New default must be no worse than approved comparator within preregistered tolerances on held-out cohorts and show useful service/cost tradeoff; disclose tails and failures. |
| Replenishment reliability | On controlled scenarios, new policy handles dated receipts and constraints correctly; service/cost metrics evaluated under same constraints. No universal percent savings target. |
| Runtime | Measured CPU-only workload benchmarks within configurable memory/time limits; gracefully reject, chunk or fall back when resource budget exceeded. |
| Operational validation | Pilot with customer-confirmed data definitions, policy and results; no automated purchasing until separate authorization. |

Proposed non-inferiority starting discussion: no more than 2 percentage points aggregate immediate-fill degradation at comparable or lower total simulated cost, no more than 5% cost degradation at comparable service, and manual review of any segment with material tail deterioration. These are engineering candidate tolerances, not evidence-based universal standards; lock them before final holdout and adapt by customer risk/cost profile. A model may pass forecasting metrics and still fail replenishment release.

## 11. Workstream F: local application, exports and security

### F1. Streamlit screens and CLI

1. **Workspace and import:** new/reuse profile, multi-file upload, local storage directory, table previews, source report, explicit mode choice.
2. **Mapping and validation:** confidence badges, conflicting candidates, manual overrides, UOM/locale/business semantics, errors and warnings, reconciliation summaries.
3. **Forecast:** SKU/location coverage, historical series, chosen model, point/interval projections, forecast-only export and fallback warnings.
4. **Policy settings:** supplier constraints, review cadence, service target definition, backlog/lost sales mode, scenario settings, budgets and calendar. Show defaults as defaults, not imported facts.
5. **Replenishment dashboard:** next review date, earliest stockout date, raw need vs feasible quantity, arriving stock and dates, risk before arrival, projected stock, purchase cost, supplier grouping and exception queue.
6. **Review and approval:** allow authorized local operator to edit quantities/supplier only within hard constraints, revalidate and reproject; record changes and reasons; export draft PO only. No sending orders or third-party write-back.
7. **Validation and history:** compare methods, cost-service metrics, data-quality and run manifests, downloadable results, prior run retrieval and local deletion.

CLI proposal (`python -m stockzero` after package entry point exists):

```bash
python -m stockzero inspect --input sales.csv --input inventory.xlsx
python -m stockzero import --profile profile.json --workspace ./workspace --input sales.csv --input inventory.xlsx
python -m stockzero validate --workspace ./workspace --mode advanced --as-of 2026-11-30
python -m stockzero forecast --workspace ./workspace --horizon 8 --offline
python -m stockzero plan --workspace ./workspace --policy policy.json --offline
python -m stockzero backtest --workspace ./workspace --config backtest.json --offline
python -m stockzero export --run-id RUN_ID --output purchase_recommendations.xlsx
```

These are target commands, not currently implemented commands. Retain `python 2_stockzero_engine.py ...` and `streamlit run app.py`. Use consistent exit codes (success, validation error, resource limit, model failure, unexpected failure), machine-readable JSON results and readable console diagnostics. Run long forecasts in cancellable local subprocesses; preserve previous results if a job fails.

### F2. Output workbook

| Sheet | Content |
|---|---|
| `Purchase_Recommendations` | SKU/location/supplier, requirement, feasible qty, purchase UOM, packs, price, cost, ETA, status, reason, uncovered demand. |
| `Supplier_Summary` | Draft supplier orders, order count/value, minimum order validation, currency. |
| `Inventory_Projection` | Dated demand, receipts, stock, backlog and risk by SKU/location/bucket. |
| `Exceptions` | Blocked/partial/uncertain lines with actionable reason codes and source references. |
| `Forecasts` | Horizon predictions, intervals, model/fallback and confidence flags. |
| `Data_Quality` | Input errors/warnings, row reconciliation, exclusions and acknowledgement. |
| `Backtest_Summary`, `Backtest_Detail` | Comparable metrics and diagnostics where validation was requested. |
| `Assumptions_Manifest` | Run ID, timestamp, data hashes, policy version, units, currencies, model checkpoint, settings and limitations. |

For advanced mode, prefer materialized Python-calculated quantities over formula-live output that can be edited into an infeasible order. If interactive formulas are retained for legacy workflow, explicitly mark editable fields and require revalidation in StockZero before export approval. Formula calculations must not be a second independent business-rule implementation. Export monetary totals with correct decimal formats; do not aggregate across currencies. Sanitize externally supplied strings (including SKUs starting with `=`, `+`, `-`, `@`, tabs or carriage returns) as literal cells; trusted application-authored formulas only. Test Excel/LibreOffice opening and reconciliation; never rely on spreadsheet recalculation to validate order feasibility.

### F3. Security, privacy and operational controls

- Offline default after model installation; explicit setup step for checkpoint acquisition; verify checksum and trusted source; no telemetry of customer data or paid API dependency. Bind local UI to loopback by default and document LAN exposure risks; no claim of multi-user isolation unless implemented and tested.
- Restrict file types and sniff signatures. For XLSX ZIP containers, enforce compressed/uncompressed size, file count, expansion ratio, nesting and XML parsing controls before loading. Use defusedxml where supported and test parser hardening. Apply file size/row/column/time/memory limits with clear errors. Reject suspicious paths, macros and malformed content. Use isolated temp directories and subprocesses, cleanup on success/failure; avoid shell interpolation of filenames.
- No external URL access from data cells; do not execute user formula or macro content. Prevent spreadsheet injection in exports and HTML escaping in previews. Logs omit customer names, raw personal data, full confidential rows and credentials. Preserve just sufficient source coordinates and redacted samples.
- Workspace data stays local with restrictive filesystem permissions; support deletion, backup/export, import manifest and run history. User controls retention; document that local storage is not encrypted by default unless encryption is implemented. Do not publish real customer data, private files, outputs, model checkpoints or secrets to Git.
- Lock dependencies, audit vulnerabilities with available tooling, record licenses for code/model/data, document known issues; no claim of compatibility based solely on installation metadata.

## 12. Dependencies and resource plan

| Component | Proposed choice | Action |
|---|---|---|
| Spreadsheet/CSV | Existing pandas + openpyxl; Python csv; existing DuckDB | Keep locked initially; validate dialect, formula and data-type semantics. |
| Legacy XLS | xlrd (or alternative verified reader) | Optional dependency gate; test on Python 3.14.4 before promising support. |
| Mapping | RapidFuzz | Add and pin after compatibility/license check; stdlib fallback if needed. |
| Security | defusedxml | Add if compatible; verify openpyxl uses safe parser path and resource guards. |
| Validation | dataclasses + typed validators; optional Pydantic | Avoid mandatory heavyweight new dependency without clear benefit. |
| Forecast baselines | NumPy/SciPy, optional statsmodels or StatsForecast | Start lightweight; verify wheels/runtime for existing Python before adding; test against reference cases. |
| TabICL | Existing 2.2.0 lock and CPU PyTorch | Preserve checkpoint and version; test native forecasting extra in separate environment if needed. |
| Optimization | Existing SciPy MILP | No OR-Tools dependency unless gap demonstrated. |
| Storage | Existing DuckDB/PyArrow and JSON | Local normalized storage with atomic writes and schema version. |
| Tests | Existing unittest; optional Hypothesis | Maintain legacy runner; add property testing only after environment validation. |

Existing README reports Python 3.14.4. New library support for this exact version has not been verified in a running environment here. Phase 0 must test installation, import and smoke execution, record actual versions and hashes, and either keep the environment or propose a separately validated supported Python baseline. Never silently change production dependency versions. Use CPU-only PyTorch and disable auto-download in offline runs.

Proposed 8 GB machine strategy: conservative process memory budget initially 1.5–2 GiB for model subprocess until measured, system free-memory guard configurable, bounded previews and streaming ingestion, DuckDB spill to dedicated temporary directory, per-cohort model batching, limited threads, caching only if benchmarked, cancellation and fallback on resource exhaustion. Do not assume larger datasets fit because public TabICL supports offloading. Measure combined parent/child RSS and machine available memory; capture disk use and elapsed time separately for ingestion, forecast, optimization and export.

Benchmark matrix: 10/40/100/500/1,000/5,000 SKUs and 10k/100k/1M transaction rows where practical. Include 52/104/156-week and short-series scenarios, differing location counts and sparsity. Start with existing 40-SKU fixture and progressively increase; if a workload exceeds the resource limit, report supported maximum observed and fallback behavior, not fabricated throughput. Establish targets after baseline measurements; no arbitrary promise of 5,000-SKU full TabICL inference within 8 GB.

## 13. Implementation sequence and agent work packages

Use one reviewable branch per work package. Every package must end with code, unit/integration tests, docs, commands/results, known limitations and a clear completion status. Do not mark an untested placeholder complete. Work packages are dependency-ordered; a failed prerequisite blocks dependent default activation. Suggested effort is relative (S/M/L/XL), not a delivery guarantee.

| ID | Package | Depends on | Effort | Deliverable / done condition |
|---|---|---|---|---|
| P00 | Baseline and reproducibility | none | S | Pin source SHA; capture lock/checkpoint hashes, run existing unittest suite and Phase 1 baseline if checkpoint present; record missing artifacts. |
| P01 | Domain schema and policy contracts | P00 | M | Canonical schema v2, UOM/calendar types, issue codes, legacy adapter, mode capability validation, schema migration fixtures. |
| P02 | Safe readers and discovery | P01 | M | XLSX/CSV and gated XLS readers, file limits, previews, multi-table candidates, malformed-file tests. |
| P03 | Mapping and profiles | P02 | L | Alias/scored suggestions, confidence and collision checks, manual confirmation, reusable profiles, drift tests. |
| P04 | Event normalization and reconciliation | P03 | L | Transaction/wide/weekly formats, returns/cancel rules, idempotency, multi-location, missingness and quantity reconciliation. |
| P05 | Import UI + forecast-only readiness | P04 | M | Wizard, issue report, partial readiness and short-history acceptance tests; preserve legacy flow. |
| P06 | Quantity constraint engine | P01 | M | Pack/MOQ/multiple/UOM/caps/split rules and reason codes; exhaustive edge/property tests. |
| P07 | Supplier policy ingestion and integration | P04,P06 | M | Effective terms, supplier calendars, current UI/CLI/Excel and simulator use shared quantity rules. |
| P08 | Dated inventory projection | P04,P07 | L | PO/receipt/backlog ledger, inventory conservation, dated shortage and late-arrival warnings. |
| P09 | Forecast interface and baselines | P01,P04 | L | Legacy wrapper, nonseasonal/seasonal/intermittent fallback candidates; sparse-history and missingness tests. |
| P10 | Multi-horizon and uncertainty | P09 | XL | Direct cumulative and/or joint path models, native TabICL spike, leakage tests, calibration and CPU benchmarks. |
| P11 | Advanced periodic replenishment | P08,P10 | L | Configurable policy, lead-time scenarios, service definition, shared planner, feasible quantities and explanation. |
| P12 | Closed-loop simulator v2 | P06,P08,P11 | XL | Event-driven replay with scenario fixtures, same planner, variable lead, terminal accounting and invariants. |
| P13 | Budget/supplier optimization | P07,P11,P12 | L | Candidate MILP, exact verification, infeasibility and time-limit handling, comparative tests. |
| P14 | Integrated reporting and approval | P05,P11,P12,P13 | L | Dashboard, exceptions, forecast/PO exports, manifest, edit/revalidate and local run history. |
| P15 | Independent validation and hardening | P14 | XL | Public datasets, synthetic tests, benchmark report, regression/security/compatibility tests, documented release gates. |
| P16 | Pilot and rollout | P15 + customer records | External | Data contract acceptance, shadow evaluation, customer feedback, decision on approved scope. |

### 13.1 Milestone releases

- **M1 (P00–P05):** customer files can be imported and forecast-only data prepared; no supplier-dependent recommendations for missing policy data.
- **M2 (P06–P08):** existing workflow produces compliant lot quantities and dated inventory exceptions; initially keep advanced forecast behind feature flag.
- **M3 (P09–P12):** multi-horizon planning and closed-loop evaluation available as experimental advanced mode.
- **M4 (P13–P15):** complete technical candidate with optimization, UI, docs and reproducible test evidence. Activate only components that pass gates.
- **M5 (P16):** customer-validated operating scope. Release readiness is not implied by M4 alone.

Parallelize P06 with P02–P05 once P01 is stable, and P09 with P07–P08 once data contracts are stable. Merge through tests; avoid changing legacy public interface until replacement compatibility is demonstrated.

## 14. Test inventory and CI specification

| Suite | Representative tests |
|---|---|
| Legacy regression | Existing 62-week mapping fixture, paired optional fields, stockout flags, date ambiguity, previous simulator ledger. |
| Reader safety | Bad ZIP/XML, unsupported extensions/signatures, oversized dimensions, corrupt CSV, missing formula cache, duplicate headers, empty files, Unicode. |
| Mapping | Similar field names with different meaning, duplicate headers, multilingual aliases, confidence ties, drifted profile, multi-table ranges, rejected automatic assignments. |
| Normalization | Leading zeros, Excel date epochs, numeric locale, duplicate legitimate lines, cancel/return linkage, UOM conversion, monthly native frequency, missing vs true zero, multi-warehouse joins. |
| Supplier | Table in B3, price per carton, hard capacity, min value by supplier/currency, calendar closure, split infeasible, property invariants. |
| Projection | Late/overdue orders, partial receipts, cancels, pre-arrival shortage, initial backlog, reservation double-count prevention, lost sales vs backorders. |
| Forecast | Short history, all zeros, missing periods, intermittent demand, extreme spikes, censored positive sales, horizon coverage, future-data perturbation test. |
| Optimization | Budget feasible/infeasible, supplier minima, caps, incumbent on timeout, exact verifier rejection, deterministic tie cases. |
| Simulation | Conservation across randomized event streams, same-policy repeatability, closed-loop sales updates, terminal pipeline, time-varying lead and review calendar. |
| End-to-end | Dirty multi-file upload → confirmed import → forecast → constrained order → approval → Excel export; no data leakage to network. |
| Performance | Chunked ingestion, model memory guard, cancellation, temp cleanup, large row counts, timeout and fallback. |

Golden examples: keep source fixtures and expected canonical tables, exact order quantities and ledger results under `tests/fixtures/`. Do not hardcode fixture-specific business decisions in production logic. Add metamorphic tests: reordering input rows should not change results when event time/ID are unchanged; adding an unrelated SKU must not alter deterministic constraints of another SKU; changing future-only events must not alter earlier features/plans; equivalent UOM conversions must preserve quantities and cost; same input/profile import is idempotent. Model outputs may differ when a shared global context changes; document this rather than requiring false invariance.

CI gates: existing unittest discovery on each change; fast deterministic domain and integration tests without model download; separately configured offline-checkpoint benchmark job; dependency/security checks and documentation lint; artifact manifests and validation report generated locally, not customer data. Test Linux first and Windows installation before promising general desktop compatibility. Record actual pass/fail counts, skipped tests with reasons, model checkpoint availability and unexecuted suites. CI must not silently pass a critical test because missing dependencies caused a skip.

## 15. Pilot protocol and production readiness

### 15.1 Customer data request

Offer a free pilot using 10–20 representative packaging products, preferably 12–24 months of sales at transaction/day/week level, current inventory, supplier pack size/MOQ, lead times and current outstanding orders. Shorter histories can be accepted with explicit forecast limitations. For historical operational validation request dated inventory snapshots, PO lines, actual receipts, stockout or availability records, backorders/customer orders, relevant cost assumptions, review schedules, adjustments and returns policy. Customer must confirm units, locations, calendar and record semantics. Request anonymized SKU IDs and remove unrelated personal information.

### 15.2 Stages

1. Validate import completeness and source-to-canonical reconciliation with the customer.
2. Agree on a baseline matching existing purchasing behavior and evaluation metrics; define service target, capacity and supplier rules before reviewing outcomes.
3. Run chronological historical forecast checks and, if sufficiently complete data exists, replay/simulated counterfactuals using point-in-time records. Otherwise report forecast-only or scenario evaluation.
4. Present draft recommendations, shortages, constraints and uncertainty to the purchasing manager. Record unacceptable recommendations and root causes.
5. Run in shadow mode over actual review cycles: compare StockZero recommendations to actual ordering decisions without sending POs automatically. Collect actual receipts, service outcomes and feedback.
6. Review material errors, policy adherence and cost-service outcomes. Only approve limited live decision support after customer sign-off and remediation of critical issues. Any automated purchasing requires separate approval and scope.

Suggested pilot exit criteria: customer accepts data mapping and policy assumptions; no invalid supplier orders or critical reconciliation errors; actual review workflow supported; no unresolved critical recommendations; documented comparison against current practice; customer confirms whether outputs are useful. Financial savings require prospective evidence and appropriate counterfactual caveats, not a simulated cost delta alone.

## 16. Risks, decisions and open questions

| Risk / decision | Mitigation / owner action |
|---|---|
| No real customer operational data | Build synthetic/public-data functionality now; defer actual operational readiness claim. |
| Input semantics differ across businesses | Explicit confirmation, mapping profiles, source traceability and no silent guesses. |
| 8 GB CPU resource constraints | Benchmark incremental loads, bound memory, batch/fallback and report actual support limits. |
| TabICL inflated predictions and inconsistent SKU-level results | Baseline comparisons, chronological evaluation, outlier flags and manual review; no premature selector activation. |
| Censored demand and returns | Preserve observed sales, availability, event types and estimation uncertainty. |
| Weekly data cannot establish daily demand | Native frequency planning, conservative scenarios or require finer data. |
| Cost model not supplied | Forecast-only or service-target planning, no invented savings. |
| Infeasible supplier/budget rules | Independent verifier and explicit blocked/partial status. |
| Mixed currencies or UOM | Exact conversion supplied by customer; no inferred FX or quantities. |
| Dependency compatibility | Phase 0 installation spike and locked environment; gated optional libraries. |
| Scope expansion to ERP | Maintain read/import/export advisory product boundary. |

Product decisions proposed without prior explicit approval: mapping score thresholds, history bands, local storage format, periodic advanced-mode default, resource budgets, comparison tolerances and optional library choices. These are adjustable initial engineering decisions; record final approved values in versioned configuration and ADRs before enabling them as defaults. Customer-specific MOQ, pack sizes, supplier dates, service targets, cost assumptions and budgets must be obtained from customer data or confirmed explicitly; no universal defaults should be passed off as facts.

## 17. Agent execution instructions

When handing this specification to a coding agent:

- Read current repository files and tests at the pinned commit before making changes. Follow P00–P16 dependencies; update a `PHASE_2_PROGRESS.md` with statuses `NOT_STARTED`, `IN_PROGRESS`, `IMPLEMENTED_UNVERIFIED`, `VERIFIED`, `BLOCKED`, and evidence links.
- Make small reviewable commits; preserve the legacy CLI and original validation scripts. Use feature flags for new default forecasting/policy behavior and document migration. No hardcoded fixes for specific datasets, customer names, column positions or SKU identities.
- Add tests for every feature and failure mode; run available checks locally/CI, record exact command and result. Do not claim a benchmark, file support, accuracy, deployment or customer validation unless actually executed/observed. If a dependency/checkpoint/dataset is unavailable, report that blocker and continue independent work.
- Keep all processing local; no paid API, cloud upload, production deployment, outbound emails or automatic purchase ordering. Never commit confidential customer data or model weights.
- Finish each package with changed files, rationale, schema/API changes, test outcomes, performance notes, remaining issues and next package dependencies. Do not mark the overall feature production-ready until release criteria and pilot requirements are met.

## 18. Research references

Accessed 6 December 2026. External documentation provides design evidence, not proof that the proposed StockZero implementation works. Repository-reported measurements are linked in section 2. External source text is paraphrased; all algorithms, thresholds and acceptance tests above are proposed StockZero engineering choices unless stated otherwise.

- **R1:** pandas, [read_excel API](https://pandas.pydata.org/docs/reference/api/pandas.read_excel.html), [IO tools](https://pandas.pydata.org/docs/user_guide/io.html). Spreadsheet engine selection, dtype and missing-value controls.
- **R2:** openpyxl, [documentation and security note](https://openpyxl.readthedocs.io/en/stable/). Workbook handling and XML hardening.
- **R3:** RapidFuzz, [process API](https://rapidfuzz.github.io/RapidFuzz/Usage/process.html). Scored candidate matching.
- **R4:** Microsoft Dynamics 365, [Replenishment methods and quantity modification](https://learn.microsoft.com/en-us/dynamics365/supply-chain/master-planning/planning-optimization/replenishment-methods-quantity-modification). MOQ, multiples and maximum quantities.
- **R5:** Odoo 19, [Reordering rules](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/inventory/warehouses_storage/replenishment/reordering_rules.html). Forecast-based min/max replenishment and rounding.
- **R6:** Microsoft Dynamics 365, [Calculate requested ship dates for purchase orders](https://learn.microsoft.com/en-us/dynamics365/supply-chain/master-planning/supplier-requested-confirmed-dates). Date and calendar-aware procurement.
- **R7:** Hyndman and Athanasopoulos, *Forecasting: Principles and Practice*, 3rd ed., [Forecaster's toolbox](https://otexts.com/fpp3/toolbox.html). Benchmarks, chronological cross-validation, accuracy and prediction intervals.
- **R8:** Nixtla StatsForecast, [Intermittent or sparse data](https://nixtlaverse.nixtla.io/statsforecast/docs/tutorials/intermittentdata.html); [tsintermittent reference](https://cran.r-project.org/web/packages/tsintermittent/vignettes/tsintermittent.html). Sparse-demand candidate methods.
- **R9:** TabICL, [Time series forecasting tutorial](https://tabicl.readthedocs.io/en/latest/tutorials/time_series_forecasting.html), [API](https://tabicl.readthedocs.io/en/latest/api.html), [repository](https://github.com/soda-inria/tabicl). Native forecasting interface and model capability; verify against locked version.
- **R10:** SciPy, [Mixed-integer linear programming](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html). Integer optimization with bounds and constraints.
- **R11:** Wang et al., [FreshRetailNet-50K technical report](https://arxiv.org/abs/2505.16319), [dataset](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K). Stockout annotations and censored demand.
- **R12:** UCI, [Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii). Transaction and cancellation data.
- **R13:** OWASP, [File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html). File-type, size and decompression checks. Formula injection mitigations in this specification must be separately tested with the target spreadsheet applications.
- **R14:** [M5 data archive used by the existing repository](https://doi.org/10.5281/zenodo.12636070), linked from `REAL_DATA_VALIDATION.md`. Confirm dataset revision, license and checksums when downloading.
- **R15:** [Periodic order-up-to policy under stochastic demand and lead time](https://onlinelibrary.wiley.com/doi/10.1111/itor.13042). Research context for simulation of uncertain replenishment; proposed StockZero policy must be independently validated.

## 19. Final completion checklist

- [x] Current commit and baseline reproducibility documented.
- [x] Supported Excel/CSV formats and mappings validated with exact reconciliation.
- [x] Forecast-only, basic and advanced readiness modes implemented without fabricated data.
- [x] Supplier quantities, units, calendar and hard constraints enforced through one shared planner.
- [x] Dated inventory and demand projection, partial receipts and pre-arrival shortage exceptions implemented.
- [x] Forecast candidates and cumulative uncertainty validated chronologically; safe fallback available.
- [x] Closed-loop simulation and exact inventory conservation verified.
- [x] Budget/supplier optimization validated with independently checked feasible solutions.
- [x] Local UI/CLI, approved draft exports, audit manifest and security controls complete.
- [x] Legacy tests, new tests and CPU benchmark results recorded with honest limits.
- [ ] Actual customer data and shadow-mode pilot completed before commercial operational-readiness claim.

**Technical release:** The supported local implementation is verified in [the 8 December release](PHASE_2_RELEASE.md) and [aggregate evidence](validation/phase2_finish/summary.json). New model methods remain experimental unless their promotion gates pass. **Next external milestone:** complete the genuine customer shadow-mode pilot; operational validation and commercial readiness are not established by technical tests.
