# Local import and review

Start the app with `.venv/bin/streamlit run app.py`. Choose **Phase 2 import and planning** for the new workflow or **Weekly TabICL** for the existing neural engine. The app binds to localhost and disables usage telemetry.

1. Upload up to twenty CSV/XLSX/XLS files, at most 25 MiB each and 100 MiB combined. XLS is enabled with the pinned xlrd reader and real BIFF fixtures. XLSX formulas need saved cached values. Macros, nested archives, external workbook links and encrypted containers are rejected. No formulas are executed during import.
2. Inspect the bounded previews. Select each table, header row and canonical column, or upload a saved mapping profile. Suggestions are header heuristics, not semantic confidence probabilities. Confirm every meaning and constant. Missing inventory and prices leave forecast-only use available.
3. Declare native frequency, timezone, date convention, location, units, coverage and return/cancellation rules. The final confirmation records your choices. An ISO date avoids numeric day/month ambiguity. Missing source periods stay unknown unless a complete coverage interval and active assortment are explicitly supplied.
4. Import and inspect errors and reconciliations. Correct source/mapping errors before forecasting affected products. Run jobs locally with cancel, 120-second and 1,400-MiB limits. A failed job publishes no successful result and removes its temporary files.
5. Choose the planning origin at a native period boundary, horizon and method. Review charts, missing/censored observations, history support and unestablished calibration. Prices are optional. Cold-start items can use explicitly entered manual forecasts.
6. For orders, import current stock and supplier terms. Confirm absent open orders/commitments only when the supplied record sets are complete. Set a service objective and any policy settings. Review dated shortages and feasible lots. Edit quantities through the JSON override field with a reason, then revalidate. A zero override is valid when explicitly reviewed.
7. Record a local reviewer and notes. Accept partial allocations explicitly. Download the materialized draft workbook and JSON manifest. Changing inputs, settings or quantities invalidates the corresponding prior result/review. Nothing is sent to a supplier.

The [synthetic golden example](tests/fixtures/phase2/) supplies five CSVs, a profile, rules and expected arithmetic. Upload the CSVs and use the profile plus the rules below, or execute:

```bash
.venv/bin/python -m stockzero import tests/fixtures/phase2/sales.csv tests/fixtures/phase2/inventory.csv tests/fixtures/phase2/supplier.csv tests/fixtures/phase2/orders.csv tests/fixtures/phase2/receipts.csv --profile tests/fixtures/phase2/profile.json --rules tests/fixtures/phase2/rules.json --output .stockzero/example.json
.venv/bin/python -m stockzero forecast .stockzero/example.json --as-of 2026-12-07 --horizon 8 --output .stockzero/forecast.json
.venv/bin/python -m stockzero plan .stockzero/example.json --forecast .stockzero/forecast.json --policy tests/fixtures/phase2/policy.json --output .stockzero/plan.json
.venv/bin/python -m stockzero export .stockzero/plan.json --forecast .stockzero/forecast.json --dataset .stockzero/example.json --reviewer "Local reviewer" --reason "Checked synthetic example" --output output/phase2_example.xlsx
```

The GUI saves private local records under `.stockzero/`. Use its history panel or `python -m stockzero history list plans` and `history delete plans --id ID`. Deletion does not remove original input files or previously downloaded exports. Never store business files in the Git repository. The ignored store, data, output, model and virtual-environment folders are excluded from pushes.

The GUI supports an A1 range, multiple header rows and native wide date-column mappings. Advanced profiles additionally support repeated-header exclusion, explicit SKU crosswalks, locale separators and quantity conversions. Confirmed `transforms` support concatenating source columns into unique keys and multiplying declared quantity columns. Ambiguous aliases and duplicate/colliding headers require manual correction. There is no automatic monthly-to-daily allocation, fuzzy entity merging or formula evaluation.

Profile drift checks compare the original header fingerprint. Suggestions include common multilingual aliases and typed sample compatibility; they are heuristics, not calibrated probabilities. Semantic changes with identical headers still require operator review, especially units and price basis. Merged multilevel headers are parsed during full import; bounded previews can lack merge metadata, so those layouts may need an explicit saved profile.
