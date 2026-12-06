# StockZero Phase 1

A CPU forecasting experiment for weekly inventory demand. See [the plan](PHASE_1_PLAN.md) for scope and review notes.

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

The backtest fits at the start of the eight-week holdout and makes rolling one-week predictions using observations available before each week. It compares a plain four-week sales average, a four-week average plus normal safety stock at the same critical ratio, and the model; reported stockout weeks, including partial weeks, are excluded from training when an explicit `Stockout` column is supplied; otherwise a limited zero-run heuristic is used. Both approaches can leave unmet demand unknown. Synthetic evaluation uses uncensored generated demand. Real-data evaluation uses observed sales and also reports results excluding suspected stockouts. Critical ratios are capped to the supported 0.1%–99.9% quantile grid. The workbook includes a Backtest_Detail sheet and a comparison against the cost-aware baseline; a positive difference means the model has lower simulated cost.

The purchase order forecasts the next week and estimates protection-period demand using a square-root buffer. It assumes independent weekly variability and timely arrival of open orders. Optional paired `Open_Orders` and `Backorders` fields contribute to inventory position; when absent, both are explicitly assumed zero. The default protection period covers lead time; an optional setting adds one week for weekly review. The weekly backtest does not validate either replenishment policy against real operations. Do not treat the output as a proven inventory recommendation without validating these assumptions and cumulative lead-time demand. Memory and runtime depend on hardware and model version; the synthetic workload was measured on this machine, but that does not guarantee all workloads fit within 8 GB (see [validation results](VALIDATION.md)).

## Local interface

Run `streamlit run app.py`, upload a workbook, select the source sheets, header rows and columns, select currency, and click **Run forecast**. Existing weekly sales and per-SKU economics must be supplied; the mapper does not invent missing data or aggregate transactions. The UI requires a local checkpoint and does not upload workbooks to an external service. See [validation results](VALIDATION.md) and [real-data requirements](REAL_DATA_VALIDATION.md) for measured limitations and the records needed to assess actual operations.

Currency selection controls labels and formatting only; it does not convert values. The app supports USD, INR, GBP, EUR, AED, CAD, AUD, SGD and JPY, plus a custom three-letter code and symbol. JPY is displayed without decimals.

## Engineering case study

The [StockZero case study](https://arunrathore.netlify.app/projects/stockzero/) explains the forecasting workflow, baseline comparison, rolling holdout and interpretation of simulated inventory costs. For a worked explanation of stockouts, missing demand and ordering-horizon backtesting, see [Inventory forecasting when stockouts hide demand](https://arunrathore.netlify.app/blog/inventory-forecasting-stockouts/). Refer to this repository's validation report for experimental results and limitations; the case study does not establish real-world inventory savings.
