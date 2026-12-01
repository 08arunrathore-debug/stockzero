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
python 2_stockzero_engine.py
python -m unittest discover -s tests
```

The first model run downloads TabICL weights. For reproducibility, record `python --version`, `pip freeze`, and the downloaded checkpoint; pass `--model-path PATH --offline` to use a local checkpoint without downloading. The generator writes mixed-format Excel dates and a separate test-only ground-truth CSV. Outputs are saved in `output/`, with filenames based on the input workbook. Excel or LibreOffice must recalculate workbook formulas.

## Real data

Download the UCI Online Retail II workbook to `data/online_retail_II.xlsx`, then run:

```bash
python 3_prepare_uci_retail.py
python 2_stockzero_engine.py data/uci_window_00.xlsx --currency GBP --model-path models/tabicl-regressor-v2-20260212.ckpt --offline
```

The adapter selects products and estimates prices using only pre-holdout data, excludes boundary weeks and assumes economics, lead times and on-hand inventory. UCI has no inventory availability or true demand data. The resulting cost differences are simulations, not verified savings. No real-data result has been established without running the dataset.

## Interpretation

The backtest fits at the start of the eight-week holdout and makes rolling one-week predictions using observations available before each week. It compares a plain four-week sales average, a four-week average plus normal safety stock at the same critical ratio, and the model; suspected stockouts are excluded from training. Synthetic evaluation uses uncensored generated demand. Real-data evaluation uses observed sales and also reports results excluding suspected stockouts. Critical ratios are capped to the supported 50%–99.9% quantile grid.

The purchase order forecasts the next week and estimates lead-time demand using a square-root buffer. This assumes independent weekly variability, omits open orders and backorders, and covers lead time rather than an additional review period. The weekly backtest does not validate that replenishment policy. Do not treat the output as a proven inventory recommendation without validating these assumptions and cumulative lead-time demand. Memory and runtime depend on hardware and model version; the 8 GB target remains to be measured.

## Local interface

Run `streamlit run app.py`, upload a workbook, select currency, and click **Run forecast**. The UI requires a local checkpoint and does not upload workbooks to an external service. See [validation results](VALIDATION.md) for measured limitations and results.

## Engineering case study

The [StockZero case study](https://arunrathore.netlify.app/projects/stockzero/) explains the forecasting workflow, baseline comparison, rolling holdout and interpretation of simulated inventory costs. Refer to this repository's validation report for experimental results and limitations; the case study does not establish real-world inventory savings.
