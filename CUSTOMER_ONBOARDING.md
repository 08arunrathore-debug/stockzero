# Customer onboarding

StockZero runs locally. Forecasting can start with sales history alone; purchasing also needs dated stock, confirmed units and supplier terms. Use your existing CSV/XLS/XLSX exports with confirmed mappings, or the blank files in [pilot/templates](pilot/templates). Templates are a convenience, not a required source format. The app offers a downloadable template ZIP.

1. Choose 10–20 anonymized representative product/location pairs, including slow, seasonal and difficult items. Record who can explain each export and its extraction cutoff.
2. Export sales with timestamps, exact IDs, quantities, transaction/return/cancellation meanings and trustworthy event IDs where available. State whether absent periods are genuinely complete zeros or missing records. Preserve stockout/availability annotations.
3. For purchasing, provide stock reconciled at the planning origin, reservation/unusable-stock definitions, open PO lines and partial receipts, supplier pack/MOQ/multiples, purchase/base units, lead units/calendars and price basis. Confirm absence explicitly when appropriate.
4. State currency, cost basis, shortage behavior, customer-commitment treatment, review schedule, capacity and budgets. Unknown costs allow forecast/service scenarios, not financial savings claims. No currency conversion is automatic.
5. Inspect source previews, map each table/range, resolve ambiguous dates and hidden content, confirm units and review accepted/rejected/excluded/duplicate source controls. Reconcile totals with the source owner before accepting the dataset.
6. Select a forecast method and review missingness, censoring, history eligibility and uncertainty limitations. Neural methods require the separately installed optional dependencies and a trusted local checkpoint. An ineligible model produces a visible reason or an explicitly selected fallback.
7. Review dated shortages, late supply, supplier adjustments, blocked quantities and budget allocation. Edit quantities through the application with a reason. Record review of the exact result before exporting a draft. StockZero does not transmit supplier orders.
8. Run the agreed historical checks and shadow protocol. Record actual outcomes and manager feedback over review cycles. Customer records, prospective performance and customer acceptance remain external requirements.

## Privacy and retention

Exclude names, addresses, payment details, credentials and unrelated personal records. Use stable pseudonymous product/location IDs. Canonical records, mapping profiles and results are stored in `.stockzero/` on the local computer. Delete selected saved records through local history; separately delete original uploads and downloaded copies when required. Processing workers block outbound IP connections. This guard is not a sandbox for malicious Python, local administrators or untrusted checkpoints. Model/data setup and explicitly invoked public-research/advisory tools use network access outside processing. Keep device access and backups under your organization's controls.

## Installation and supported formats

Use the pinned Linux environment described in [README](README.md). Windows execution evidence is reported separately, never inferred from Linux tests. The [import guide](IMPORT_GUIDE.md) defines bounded reader support, merged/wide layouts, exact unit conversion and rejected content. [Data meanings](DATA_CONTRACT.md), [policy assumptions](POLICY_GUIDE.md), [quality checklist](pilot/DATA_QUALITY_CHECKLIST.md), [feedback form](pilot/FEEDBACK_FORM.md) and [pilot protocol](PILOT_PROTOCOL.md) govern acceptance.
