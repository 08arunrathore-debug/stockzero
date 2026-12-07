StockZero blank intake templates

These files contain headers only. Supply real records or explicitly confirm a
table is absent. A blank file does not confirm zero stock, zero demand or no
open orders. Do not change your exports to match these templates if confirmed
mapping of the original files is more convenient.

Preserve SKU and location IDs as text, including leading zeros and case.
Use ISO dates/times and declare the business timezone. known_at means when the
business could first have used a record, not its later extraction date.
Quantities are integer base quanta; declare exact conversions for fractional
source units. Missing optional values mean unknown. Enter a measured zero as 0.
Supplier unit_price is per base quantum; case prices require the explicit
price_basis=purchase_uom import rule and purchase_to_base conversion.

Use sales_events for transactions OR demand_periods for already aggregated
complete periods. Do not import the same demand twice through both sources.
Receipts link to globally unique po_line_id. accepted_qty adds usable stock;
rejected_qty does not. closure_qty closes outstanding supply without adding stock.
Availability is observed evidence, not latent demand. Returns are separate sales
events and add stock only through an explicit accepted inventory movement.

The mapping profile is deliberately unconfirmed. Select only populated files,
review units/currency/calendar/coverage and record confirmation in the app.
Remove personal details, payment information and unrelated customer data.
See CUSTOMER_ONBOARDING.md, DATA_CONTRACT.md and PILOT_PROTOCOL.md in the repository.
