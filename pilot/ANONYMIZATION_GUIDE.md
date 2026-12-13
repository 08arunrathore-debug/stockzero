# Preparing a pseudonymized pilot extract

Keep originals under the customer's access control. Work on a separate copy and obtain permission to use the extract. Do not upload it to public issue trackers, repositories or model services.

1. Remove names, emails, addresses, payment details and unrelated free-text descriptions. Inspect source filenames, worksheet names, comments, hidden sheets, formula links and source-coordinate error messages as well as visible cells.
2. Replace product, location, supplier, PO-line, receipt, commitment and movement IDs through a customer-held exact crosswalk. Apply the same replacement to every reference and every version. Preserve text type, uniqueness and relations; do not fuzzy-merge similar IDs. Keep the crosswalk separately and do not export it with the pilot.
3. Preserve base units, exact conversion factors, quantities, currency and the agreed price/cost basis. Changing or rounding them changes the purchasing experiment. If monetary data cannot be supplied, use forecast-only work or explicitly assumed scenarios; do not call the result real savings.
4. Preserve dates/timezones, ordering of known-at/effective/as-of times, calendar weekdays and supplier holidays. Arbitrarily shifting only sales dates breaks chronology and calendars. Any date transformation must be jointly defined, checked and declared as synthetic timing.
5. Reconcile counts, signed source quantities, stock/PO balances and source relationships before and after transformation. Re-import the transformed copy and inspect all errors and quality flags. Keep a private transformation manifest.
6. Retain availability/stockout meaning and completeness. Removing a stockout field must not convert unknown availability into measured available stock.
7. Review row uniqueness and uncommon combinations: pseudonymized quantities and timings can still identify a customer. Pseudonymization is not a guarantee of anonymity. Agree retention, access and deletion of originals, crosswalks, saved history, backups and exports separately.

StockZero's local-history deletion does not delete original files, downloaded exports or customer-held crosswalks. This guide is a preparation workflow, not an executed privacy certification or legal advice.
