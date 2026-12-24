# StockZero

A CPU forecasting experiment for weekly inventory demand. See [the plan](PHASE_1_PLAN.md) for scope and review notes.

## Experimental Phase 2

See the [24 December purchasing-integrity refinement](PURCHASING_INTEGRITY_2026-12-24.md) for point-in-time demand binding, strict coverage and allocation/review validation. Regenerate older forecast bundles before using them to plan purchases.

For the combined implementation candidate, start with the [release integration guide](STOCKZERO_RELEASE_INTEGRATION.md), [current evidence ledger](STOCKZERO_FINAL_COMPLETION_REPORT.md) and [remaining gates](STOCKZERO_REMAINING_BACKLOG.md). The candidate reconciles the phase branches; customer acceptance, model promotion and unsupported operational policies remain separate from passing software tests.

The local app now offers **Phase 2 import and planning** alongside the original **Weekly TabICL** workflow. It supports confirmed multi-table CSV/XLSX/XLS imports, forecast-only use without invented economics, statistical or explicit local TabICL backends, dated supplier-constrained draft orders, cost-aware candidate allocation, operational replay, reviewed exports and local history. Run `python -m stockzero --help` for the separate CLI.

Start with the [import guide](IMPORT_GUIDE.md), [data contract](DATA_CONTRACT.md), [policy guide](POLICY_GUIDE.md) and [customer onboarding](CUSTOMER_ONBOARDING.md). The [completion report](PHASE_2_FINAL_REPORT.md) records the latest deterministic suite, fresh Linux installation, 22 unchanged regression inputs, real-checkpoint integration and native spreadsheet checks. [Model comparisons](FORECAST_MODEL_COMPARISON.md) include a new fixed-prefix FreshRetail holdout: neural methods lose to empirical on comparable rows, so no default is promoted. [Package progress](PHASE_2_PROGRESS.md) separates tested scope, experimental methods, unresolved calibration/platform gates and the external customer pilot. Production readiness is not claimed.

The [8 December technical release](PHASE_2_RELEASE.md) adds checksummed backup/restore, explicit legacy migration, frozen-forecast monitoring, PO amendment/cancellation-reversal replay, paired transfer reconciliation and broader desktop CI. See its commands and acceptance limits before using operational results.

Canonical forecasting requires an already installed trusted checkpoint; processing does not auto-download. Native forecasting additionally needs the pinned optional extras:

```bash
pip install -r requirements-forecast-lock.txt --extra-index-url https://download.pytorch.org/whl/cpu
python -m stockzero forecast canonical.json --as-of 2026-12-07 --horizon 8 --method tabicl_regression --model-path models/tabicl-regressor-v2-20260212.ckpt --cache false --output forecast.json
```

`tabicl_native` uses the installed native API. `tabicl_direct` is a cumulative diagnostic and is blocked from purchasing because it has no joint paths. Ineligible models return a reason unless an explicit fallback is selected. See [resource measurements](PERFORMANCE_BENCHMARKS.md): 40 neural series and 1,000 statistical series were measured on bounded workloads; 5,000-series forecasting is rejected. The app also downloads [blank intake templates](pilot/templates/README.txt), which contain no fabricated business records.

## Setup and synthetic run

The locked environment was validated on Python 3.14.4. On Linux, install CPU-only PyTorch first to avoid downloading GPU libraries:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install torch==2.15.0+cpu --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-lock.txt
python 1_generate_messy_excel.py
python 2_stockzero_engine.py --date-format mdy
python -m unittest discover -s tests
```

The generated synthetic workbook deliberately includes month/day/year text dates; select that order in the app or use `--date-format mdy`. Automatic mode rejects ambiguous text dates instead of guessing. The first model run downloads TabICL weights. For reproducibility, record `python --version`, `pip freeze`, and the downloaded checkpoint; pass `--model-path PATH --offline` to use a local checkpoint without downloading. The generator writes mixed-format Excel dates and a separate test-only ground-truth CSV. Outputs are saved in `output/`, with filenames based on the input workbook. Excel or LibreOffice must recalculate workbook formulas.

## Real data

Download the UCI Online Retail II workbook to `data/online_retail_II.xlsx`, then run:

```bash
python 3_prepare_uci_retail.py
python 2_stockzero_engine.py data/uci_window_00.xlsx --currency GBP --model-path models/tabicl-regressor-v2-20260212.ckpt --offline
```

The adapter selects products and estimates prices using only pre-holdout data, excludes boundary weeks and assumes economics, lead times and on-hand inventory. UCI has no inventory availability or true demand data. The resulting cost differences are simulations, not verified savings. Three historical UCI windows were evaluated; see [validation results](VALIDATION.md) for the results and limitations.

## Interpretation

The backtest fits at the start of the eight-week holdout and makes rolling one-week predictions using observations available before each week. It retains the plain four-week average and normal safety-stock comparator for historical comparison, and adds a 52-week empirical-demand quantile using the same availability information as the model. Reported stockout weeks, including partial weeks, are excluded from training when an explicit `Stockout` column is supplied. Without flags, observed zeros remain in the data; the old zero-run assumption is available only with `--stockout-mode heuristic`. Missing model features use causal SKU-local filling with raw-sales and missingness indicators. None of these methods reconstructs unmet demand.

The target method is explicit: `--order-policy model` keeps direct TabICL targets (default), `--order-policy empirical` uses historical cumulative quantiles, and `--order-policy prior` experimentally compares the two on the eight weeks before holdout. The prior comparison chooses one method per horizon, excludes incomplete/censored labels, and freezes its choices before test outcomes; it can still lose when demand changes. The app offers the same choices. Exports retain raw model predictions alongside selected targets and include a `Policy_Selection` audit sheet. Neither a critical ratio nor historical coverage guarantees fill rate. The latest controlled reruns and remaining failures are documented in [RETEST_RESULTS.md](RETEST_RESULTS.md).

The [6 December investigation](IMPROVEMENT_RESULTS.md) adds paired tests on all 16 scenarios and six additional historical windows. `--model-scaling origin` optionally normalizes quantities and labels using each product's strictly earlier sales and restores forecasts into units. The app exposes it as experimental normalization. It improves several tail forecasts but fails the declared worst-case improvement guard, so `--model-scaling none` remains the default. No automatic demand cap or test-window winner selection is applied.

Synthetic evaluation uses uncensored generated demand only when its adjacent ground-truth CSV is present; app uploads are scored as observed sales. Real-data evaluation uses observed sales and reports flagged-week exclusions separately. Zero shortage penalty selects a zero demand target. Other requested quantiles beyond the supported 0.1%–99.9% grid use the nearest endpoint with an explicit warning. Coverage, strict coverage and pinball loss are reported; coverage is not fill rate. The workbook includes weekly details, per-SKU comparisons and cumulative protection-period details.

The purchase order uses direct cumulative-demand models for each required protection horizon. Every training label is the complete sum of the next H weeks, ending before the model-fit cutoff; censored and incomplete blocks are excluded. Weekly ordering defaults to H = lead time + one review week. `--review-period-weeks 0` requires a separately justified timing convention. No square-root aggregation is used in live orders. Requested quantiles are heuristic policy inputs, not guaranteed service or a proven optimum for multi-period operations. The empirical comparator uses consecutive historical block sums and reports limited tail support.

Optional paired `Open_Orders` and `Backorders` fields contribute to inventory position; when absent, both are explicitly assumed zero. Stock must be current and open orders are assumed to arrive in time because dated receipts are not supplied. Weekly target cost and overlapping cumulative coverage do not establish operational savings. Models are fitted sequentially with inference batch size one to limit memory; runtime grows with the number of protection horizons. A general 8 GB guarantee has not been established.

Exported orders explicitly remain drafts until stock and receipt timing are verified. Crossings between cumulative forecasts are reported globally and beside affected model order rows. Primary cumulative coverage excludes reported censored blocks unless complete uncensored synthetic truth is available; all-origin observed coverage remains a separate diagnostic.

## Local interface

Run `streamlit run app.py`, upload a workbook, select the source sheets, header rows and columns, select currency, and click **Run forecast**. Existing weekly sales and per-SKU economics must be supplied; the mapper does not invent missing data or aggregate transactions. The UI requires a local checkpoint and does not upload workbooks to an external service. See [validation results](VALIDATION.md) and [real-data requirements](REAL_DATA_VALIDATION.md) for measured limitations and the records needed to assess actual operations.

Currency selection controls labels and formatting only; it does not convert values. The app supports USD, INR, GBP, EUR, AED, CAD, AUD, SGD and JPY, plus a custom three-letter code and symbol. JPY is displayed without decimals.

## Engineering case study

The [StockZero case study](https://arunrathore.arunlabs.co.in/projects/stockzero/) explains the forecasting workflow, baseline comparison, rolling holdout and interpretation of simulated inventory costs. For a worked explanation of stockouts, missing demand and ordering-horizon backtesting, see [Inventory forecasting when stockouts hide demand](https://arunrathore.arunlabs.co.in/blog/inventory-forecasting-stockouts/). Refer to this repository's validation report for experimental results and limitations; the case study does not establish real-world inventory savings.
