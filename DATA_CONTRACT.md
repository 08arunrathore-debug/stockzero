# Phase 2 data contract (schema 2.0)

The experimental package uses local JSON canonical tables. The original weekly workbook and numbered scripts remain supported. No date, inventory, margin or supplier fact is inferred from a filename or regional currency. Run `python -m stockzero --help` for the new interface.

| Table | Required meaning |
|---|---|
| products / locations | Exact case-sensitive IDs, base unit or integer quantity quantum, business timezone. Leading zeros are preserved when present as text or an unambiguous Excel zero mask. Lost zeros cannot be recovered by guessing. |
| sales_events | Product/location, event time, integer base quantity, SALE/RETURN/CANCEL type. Optional trusted source event ID and linked cancellation ID. Returns remain separate from gross fulfilled sales. |
| demand_periods | Half-open start/end, D/W/MS native frequency, fulfilled sales, explicit completeness and availability state. Missing periods are unknown, not zeros. |
| inventory_snapshots | Product/location, exact as-of and known-at times, physical or already available stock, unusable stock, reservations and initial backlog. Planning requires a reconciled snapshot at the origin. |
| supplier_items | Effective and known-at terms, supplier, explicit lead units, pack size, order multiple and MOQ (zero allowed), optional caps/splitting, price and currency. Confirm the rules explicitly. |
| purchase_order_lines / receipts | Globally unique composite PO-line keys, ordered/cancelled quantities, status and dated ETA. Receipts have unique IDs, actual dates, accepted quantities and optional closure quantities. Partial receipts reduce pipeline once. |
| customer_commitments | Unique/versioned commitment ID, due date, open quantity and known-at time. Confirm whether demand forecasts include these commitments. |
| inventory_movements | Unique/versioned ID, date, movement type and integer base quantity. Returns only become usable stock through an explicit accepted return movement. |
| availability | Period and known-at date with OBSERVED_AVAILABLE, OBSERVED_STOCKOUT, SUSPECTED_STOCKOUT or UNKNOWN_AVAILABILITY. Unknown does not mean uncensored. |
| economics / planning_policies | Effective costs/objectives, currency and declared policy assumptions. Neither is required for forecasting alone. |

Quantities are nonnegative integer base quanta up to 10^15. Fractional kilograms, for example, require an explicit scale such as 1,000 quanta per kg. Each mapped quantity field can have a declared conversion factor. Mixed units are never reconciled by rounding. IDs do not receive automatic trimming, case conversion, fuzzy merging or value-based deduplication.

Canonical `unit_price` means price **per base quantum**. A source price per purchase case must declare `price_basis: "purchase_uom"` and `purchase_to_base`; the importer divides by that exact conversion. Quantities and pack rules remain in base quanta. A purchase quantity of two cases of twelve equals twenty-four pieces. Displaying INR or GBP never converts money. Currency budgets and supplier minimum values are kept separate.

The original `purchase_unit_price` is also retained. Budget and order-value calculations use that original price and an exact rational conversion before converting a terminating result to Decimal. This avoids false budget failures such as converting INR 10 per case of 24 into a repeating base price and then multiplying it back. A nonterminating monetary total requires a compatible lot or a separately confirmed rounding policy; it is not silently rounded. Excel displays finite numbers at its native precision, while the JSON manifest retains exact prices and totals.

Every imported row carries source SHA-256, worksheet and source row. Provenance retains confirmed mappings, rules and reconciliations. Counts and known source quantities split into accepted/rejected/excluded/trusted-ID duplicates. Missing numeric values are not treated as measured zeros. Generic inventory/supplier quantity fields have separate source controls. Rejected rows block affected series until corrected; there is no silent bad-row skipping.

Point-in-time decisions filter events, receipts, snapshots and terms by `known_at <= origin`; observations also need a completed period. If historical known-at times are absent, event/as-of dates are used as an explicit data convention. Such data does not establish a reliable historical operational replay. Exact tied conflicting versions, ambiguous stock snapshots, reused PO IDs and incompatible effective terms are errors. A current snapshot alone does not qualify a dataset for historical counterfactual claims.

Stockout periods are masked for baseline fitting, including positive censored sales. No latent demand is fabricated. Evaluation uses synthetic uncensored truth only when explicitly supplied to the existing synthetic harness. Public transaction and retail data generally support forecast-only and assumed scenarios, not verified savings.
