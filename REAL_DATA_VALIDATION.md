# Data needed for real-world replenishment validation

For current investigation results, including the optional normalization candidate and its failures, see [IMPROVEMENT_RESULTS.md](IMPROVEMENT_RESULTS.md). The previous controlled workbook reruns are preserved in [RETEST_RESULTS.md](RETEST_RESULTS.md). The operational data requirements below still apply; fixing arithmetic does not supply missing inventory history.

The current product is an experimental forecast and purchase-order aid. UCI Online Retail II has transaction sales but not the operational records needed to establish its inventory performance. FreshRetailNet has hourly stockout annotations but uses normalized sales and does not supply the full order, receipt and inventory history needed for this policy. Neither supports a verified savings claim.

For a historical, chronological evaluation, provide or map records from the same business, SKUs and locations:

- **Weekly sales:** SKU, location, week start, units fulfilled and dates, including true zero-sales weeks and the meaning of returns, cancellations, and transfers.
- **Inventory snapshots:** SKU, location, timestamp, units on hand, open purchase orders and backorders as known before each forecast. A current snapshot alone cannot reconstruct earlier inventory positions.
- **Supplier orders and receipts:** SKU, location, order and expected/actual receipt timestamps, quantities ordered and received, cancellations, and partial receipts. This is needed to test actual lead times and whether outstanding stock arrives in the protection period.
- **Availability and demand evidence:** timestamps or periods of unavailable stock, and recorded customer requests or unfilled demand if available. Sales during stockouts are censored: unobserved demand cannot be inferred as a fact from sales alone.
- **Economics and policy:** currency, unit cost, contribution margin, holding-cost basis, review cadence, minimum order quantities and other supplier constraints, with effective dates. Use historical values known at the decision time, not future revisions.

Use a pre-holdout fit/calibration period and multiple later chronological holdouts. At each decision point, use only information then available; keep supplier orders in a time-dated pipeline. Compare StockZero and a transparent cost-aware baseline under the same initial stock, review cadence, demand observations, and constraints. Report fill rate, shortage and inventory measures, order quantities, and assumed costs; account for terminal on-hand and outstanding orders or explicitly mark them unvalued. Separate observed outcomes from simulated counterfactuals, since real historical outcomes show only the policy actually used. Do not label estimated costs as actual savings.

The input mapper accepts existing weekly sales and one economics row per SKU; it does not yet ingest a dated event ledger, reconstruct historic inventory states, or build this evaluation automatically. Please provide the workbook and an explanation of its fields before treating mappings as correct. Redact customer or supplier personal information if it is unnecessary for evaluation.

## Expanded M5 diagnostic (December 2026)

An observed-sales diagnostic used the [M5 data](https://doi.org/10.5281/zenodo.12636070) from one store each in California, Texas and Wisconsin. Each of three eight-week holdouts per store contained 20 products, for 1,440 product-weeks in total. The cohort and median prices for each fold were selected using only the 88 weeks before its holdout. Stores, products and training periods overlap between folds; they are not independent samples.

Under assumed unit margins and holding costs, the TabICL weekly target had a total simulated cost of $2,793.59 versus $5,252.74 for a four-week mean plus cost-aware safety-stock baseline. It had lower aggregate cost in all nine folds but higher cost in 99 of 180 product-fold comparisons. In one California window, a product averaged 48.75 recorded sales per week while its mean model target was 463.47. Per-fold median forecast coverage ranged from 43.8% to 65.6% against the nominal 50% quantile. These results are simulated, and the source cannot distinguish unmet demand from sales lost for other reasons.

A diagnostic rule selecting either method from the preceding eight weeks cost $3,009.74 in total when selecting by fold and $4,867.34 when selecting per product. The latter was worse than using the model in all nine folds and was not enabled. The selector was exploratory, and the product cohorts were chosen using all pre-holdout data, including the calibration period. Price assumptions for that prior period used only earlier data. This is not an independent confirmation of a selection rule.

The original nine-fold run used four estimators, the offline TabICL checkpoint, and an earlier engine version; after input and reporting changes, the Texas final window was rerun and its model cost differed by $0.00026. See the scripts in [tools](tools/) to prepare, run, and summarize the folds and test the prior-period selector. The source archive, checkpoints, and generated workbooks are kept locally rather than committed.
