# StockZero Phase 1 Build & Testing Plan

> Historical design document: the embedded scripts below predate the formula and evaluation audit and must not be used as current runnable code or outreach evidence. Use the repository's [engine](2_stockzero_engine.py), [README](README.md), and [controlled retest results](RETEST_RESULTS.md). The corrected implementation has different stockout handling, cumulative forecasts, policy options, costs and validation limits. Preserve the review comments below as design history.

Here is the complete **Phase 1 build & testing plan** for **StockZero**, including the exact verified `TabICLv2` API, the best real-world datasets for testing, and **ready-to-run Python scripts** designed to run smoothly on an 8 GB RAM laptop CPU.

---

## 1. Project Folder Structure & Setup (Ubuntu Linux)

Create a clean workspace folder:

```bash
mkdir -p stockzero/{data,output}
cd stockzero
python3 -m venv .venv
source .venv/bin/activate

```

Install the verified dependencies (Python 3.10+ required by `tabicl`):

```bash
pip install tabicl duckdb pandas numpy openpyxl scipy

```

*(Optional later for explainability and local UI: `pip install "tabicl[shap]" streamlit`. Note: The very first time `TabICLRegressor` runs, it downloads its pretrained weights from Hugging Face once and caches them locally; after that, it runs 100% offline.)*

> **Review comment — Reproducibility.** The install command leaves dependency versions and the default TabICL checkpoint floating. Record the Python version, package versions, and checkpoint after the first successful run. For a repeatable offline run, use an explicit local `model_path` and set `allow_auto_download=False`. [TabICL API reference](https://tabicl.readthedocs.io/en/latest/api.html#tabicl.TabICLRegressor)

---

## 2. Datasets to Use for Testing (Dummy → Real World)

Test in **two stages** so you catch messy-spreadsheet bugs first, then prove accuracy on real wholesale data:

1. **Stage A — Synthetic Messy SMB Excel (`1_generate_messy_excel.py` below):**
* **Why:** Real small-business Excel exports have merged title banners, blank rows, mixed date formats, and **stockout-censored zeros** (weeks where sales = 0 only because the item was out of stock). We generate 40 realistic SKUs × 104 weeks (4,160 rows) plus a `SKU_Economics` sheet (Lead Time, Unit Margin, Holding Cost, Current Stock).


2. **Stage B — UCI Online Retail II (Real UK Wholesaler Dataset):**
* **Source:** [UCI Machine Learning Repository — Dataset #502](https://archive.ics.uci.edu/ml/datasets/online+retail+II) (`online_retail_II.xlsx`, 43.5 MB, CC BY 4.0 license).
* **Why it is perfect for StockZero:** It contains **1,067,371 real wholesale & gift-ware invoice lines** across 2 full years (Dec 2009 – Dec 2011). It has real-world messes: cancellation invoices starting with `"C"`, non-product lines (`POST`, `DOT`, `M`, `BANK CHARGES`), massive one-off wholesale spikes, and a sharp Q4 Christmas surge.


> **Review comment — Real-data validation.** UCI describes a UK online giftware retailer with many wholesale customers. Its data records transactions and prices in GBP. Inventory availability, supplier lead times, and actual margins are unavailable in the dataset, which limits what the experiment can establish about stockouts and savings. [UCI dataset documentation](https://archive.ics.uci.edu/dataset/502/online+retail+ii)

3. **Stage C (Optional Stress Test) — Kaggle Store Item Demand / M5 Subset:**
* Good for testing slow-moving/intermittent items once Stages A and B pass.



---

## 3. Full Working Scripts

### Script 1: `1_generate_messy_excel.py`

Generates a realistic, messy SMB wholesale Excel workbook (`data/messy_sales_export.xlsx`) with merged header cells, stockout streaks, seasonal spikes, and item economics.

```python
import os
import numpy as np
import pandas as pd
import openpyxl
from openpyxl.styles import Font

os.makedirs("data", exist_ok=True)
rng = np.random.default_rng(42)

n_skus = 40
n_weeks = 104  # 2 years of weekly sales
dates = pd.date_range(start="2024-11-04", periods=n_weeks, freq="W-MON")

sales_rows = []
econ_rows = []

for i in range(1, n_skus + 1):
    sku = f"SKU-{i:03d}"
    base_demand = rng.uniform(15, 120)
    season_amp = base_demand * rng.uniform(0.15, 0.45)
    phase = rng.uniform(0, 2 * np.pi)
    trend = rng.uniform(-0.08, 0.25)

    # Business economics for asymmetric Newsvendor math
    unit_cost = round(float(rng.uniform(5.0, 45.0)), 2)
    unit_margin = round(unit_cost * float(rng.uniform(0.45, 1.2)), 2)  # Lost profit on stockout (c_u)
    weekly_holding_cost = round(unit_cost * 0.015, 2)                  # Storage/cash cost per week (c_o)
    lead_time_weeks = int(rng.choice([1, 2, 3, 4]))
    on_hand = int(max(0, round(base_demand * rng.uniform(0.3, 2.2))))

    econ_rows.append({
        "SKU": sku,
        "Product_Name": f"Wholesale Item {i:03d}",
        "Unit_Cost": unit_cost,
        "Unit_Margin_Stockout_Cost": unit_margin,
        "Weekly_Holding_Cost": weekly_holding_cost,
        "Lead_Time_Weeks": lead_time_weeks,
        "On_Hand_Stock": on_hand,
    })

    # Inject 1 or 2 fake stockout streaks (2-3 consecutive zero-sales weeks)
    stockout_weeks = set()
    for _ in range(rng.integers(1, 3)):
        start_w = int(rng.integers(10, n_weeks - 15))
        for offset in range(int(rng.integers(2, 4))):
            stockout_weeks.add(start_w + offset)

    for w_idx, dt in enumerate(dates):
        seasonal = season_amp * np.sin(2 * np.pi * w_idx / 52.0 + phase)
        # Q4 holiday bump (Nov/Dec)
        q4_bump = base_demand * 0.35 if dt.month in (11, 12) else 0.0
        noise = rng.normal(0, base_demand * 0.15)
        qty = max(0, int(round(base_demand + trend * w_idx + seasonal + q4_bump + noise)))

        if w_idx in stockout_weeks:
            qty = 0  # Censored stockout!

        sales_rows.append({
            "Week_Date": dt.strftime("%Y-%m-%d"),
            "SKU_Code": sku,
            "Units_Sold": qty,
        })

sales_df = pd.DataFrame(sales_rows)
econ_df = pd.DataFrame(econ_rows)

# Intentionally make the Excel file "messy" like real ERP exports
wb = openpyxl.Workbook()
ws_sales = wb.active
ws_sales.title = "Sales_Export"

# Add merged title banner & blank rows above real headers
ws_sales.merge_cells("A1:C1")
ws_sales["A1"] = "CONFIDENTIAL — ACME WHOLESALE ERP WEEKLY SALES EXPORT"
ws_sales["A1"].font = Font(bold=True, size=13)
ws_sales["A2"] = "Generated: 2026-11-28 | Currency: USD"
# Row 3 intentionally left blank

# Write headers on Row 4
headers = list(sales_df.columns)
ws_sales.append([])  # Row 3 blank
ws_sales.append(headers)  # Row 4 headers
for row in sales_df.itertuples(index=False):
    ws_sales.append(list(row))

# Second sheet: SKU Economics
ws_econ = wb.create_sheet("SKU_Economics")
ws_econ.append(list(econ_df.columns))
for row in econ_df.itertuples(index=False):
    ws_econ.append(list(row))

out_path = "data/messy_sales_export.xlsx"
wb.save(out_path)
print(f"Generated messy test workbook: {out_path} ({len(sales_df)} sales rows, {n_skus} SKUs)")

```

> **Review comment — Synthetic coverage.** Every generated date uses the same `YYYY-MM-DD` format. Add a fixture with actual Excel dates and mixed text formats to exercise the stated requirement. Save uncensored demand and the injected stockout flags as test-only ground truth before overwriting sales with zeros. That makes it possible to measure stockout detection accuracy and score forecasts against the demand the generator knows.

---

### Script 2: `2_stockzero_engine.py`

This is the complete **StockZero MVP Engine**. It:

1. Auto-repairs merged banner rows and finds the true header row in `.xlsx`.
2. Uses **DuckDB** to build a global cross-SKU panel (4,000+ rows — right inside TabICLv2's 300–48,000 row sweet spot) and marks suspected **stockout-censored zeros** as `NaN` so TabICLv2 handles them natively.
3. Runs **`TabICLRegressor`** on CPU using verified native quantile outputs (`output_type="quantiles"`, `alphas=...`).
4. Evaluates an **8-week chronological backtest** comparing StockZero's asymmetric Newsvendor reorder math against a standard **Excel 4-Week Moving Average** in real dollars saved.
5. Exports a **formula-live Purchase Order** (`output/StockZero_Purchase_Order.xlsx`).

> **Review comment — CPU and memory budget.** The documented regressor supports `output_type="quantiles"` and `alphas`. The 8 GB claim still needs a benchmark with these panel sizes. Compare `kv_cache=True` against `kv_cache=False` or `kv_cache="repr"` when measuring time and peak memory. [TabICL API reference](https://tabicl.readthedocs.io/en/latest/api.html#tabicl.TabICLRegressor)

```python
import os
import warnings
import duckdb
import numpy as np
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from tabicl import TabICLRegressor

warnings.filterwarnings("ignore")
os.makedirs("output", exist_ok=True)


# ---------------------------------------------------------
# 1. MESSY EXCEL AUTO-REPAIR LOADER
# ---------------------------------------------------------
def load_messy_excel_sheet(filepath: str, sheet_name: str, expected_keywords: list[str]) -> pd.DataFrame:
    """Unmerges cells, scans for the real header row, and returns a clean DataFrame."""
    wb = openpyxl.load_workbook(filepath, data_only=True)
    ws = wb[sheet_name]

    # Unmerge any banner cells safely
    for merged_range in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(merged_range))

    rows = list(ws.iter_rows(values_only=True))
    header_idx = None
    for idx, row in enumerate(rows[:20]):
        row_text = " ".join(str(c).lower() for c in row if c is not None)
        if any(kw in row_text for kw in expected_keywords):
            header_idx = idx
            break

    if header_idx is None:
        raise ValueError(f"Could not detect header row in sheet '{sheet_name}'")

    headers = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(rows[header_idx])]
    data = rows[header_idx + 1:]
    df = pd.DataFrame(data, columns=headers).dropna(how="all")
    return df


# ---------------------------------------------------------
# 2. DUCKDB PANEL BUILDER + STOCKOUT CENSORING DETECTOR
# ---------------------------------------------------------
def build_global_panel(sales_df: pd.DataFrame, econ_df: pd.DataFrame) -> pd.DataFrame:
    sales_df = sales_df.copy()
    sales_df.columns = ["week_date", "sku", "units_sold"]
    sales_df["week_date"] = pd.to_datetime(sales_df["week_date"])
    sales_df["units_sold"] = pd.to_numeric(sales_df["units_sold"], errors="coerce").fillna(0.0)

    con = duckdb.connect()
    con.register("raw_sales", sales_df)
    con.register("econ", econ_df)

    # Flag stockout-censored zeros: if an active SKU (rolling 8-week avg >= 10)
    # suddenly hits 0 for 2+ consecutive weeks, treat as censored (NULL/NaN) in features
    query = """
    WITH ordered AS (
        SELECT
            sku,
            week_date,
            units_sold,
            LAG(units_sold, 1) OVER (PARTITION BY sku ORDER BY week_date) AS prev_1,
            LEAD(units_sold, 1) OVER (PARTITION BY sku ORDER BY week_date) AS next_1,
            AVG(units_sold) OVER (
                PARTITION BY sku ORDER BY week_date ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING
            ) AS rolling_8w_raw
        FROM raw_sales
    ),
    cleaned AS (
        SELECT
            sku,
            week_date,
            units_sold AS actual_units,
            CASE
                WHEN units_sold = 0 AND rolling_8w_raw >= 10 AND (prev_1 = 0 OR next_1 = 0)
                THEN NULL
                ELSE units_sold
            END AS clean_units
        FROM ordered
    )
    SELECT
        c.sku,
        c.week_date,
        c.actual_units,
        c.clean_units,
        EXTRACT(WEEK FROM c.week_date) AS week_of_year,
        EXTRACT(MONTH FROM c.week_date) AS month_of_year,
        SIN(2 * PI() * EXTRACT(WEEK FROM c.week_date) / 52.0) AS sin_week,
        COS(2 * PI() * EXTRACT(WEEK FROM c.week_date) / 52.0) AS cos_week,
        LAG(c.clean_units, 1) OVER (PARTITION BY c.sku ORDER BY c.week_date) AS lag_1,
        LAG(c.clean_units, 2) OVER (PARTITION BY c.sku ORDER BY c.week_date) AS lag_2,
        LAG(c.clean_units, 4) OVER (PARTITION BY c.sku ORDER BY c.week_date) AS lag_4,
        LAG(c.clean_units, 8) OVER (PARTITION BY c.sku ORDER BY c.week_date) AS lag_8,
        LAG(c.clean_units, 12) OVER (PARTITION BY c.sku ORDER BY c.week_date) AS lag_12,
        LAG(c.clean_units, 52) OVER (PARTITION BY c.sku ORDER BY c.week_date) AS lag_52,
        AVG(c.clean_units) OVER (
            PARTITION BY c.sku ORDER BY c.week_date ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING
        ) AS ma_4w,
        AVG(c.clean_units) OVER (
            PARTITION BY c.sku ORDER BY c.week_date ROWS BETWEEN 12 PRECEDING AND 1 PRECEDING
        ) AS ma_12w,
        STDDEV(c.clean_units) OVER (
            PARTITION BY c.sku ORDER BY c.week_date ROWS BETWEEN 12 PRECEDING AND 1 PRECEDING
        ) AS std_12w,
        e.Unit_Cost,
        e.Unit_Margin_Stockout_Cost,
        e.Weekly_Holding_Cost,
        e.Lead_Time_Weeks,
        e.On_Hand_Stock
    FROM cleaned c
    LEFT JOIN econ e ON c.sku = e.SKU
    ORDER BY c.week_date, c.sku
    """
    panel = con.execute(query).df()
    con.close()
    return panel


# ---------------------------------------------------------
# 3. ASYMMETRIC NEWSVENDOR COST EVALUATOR
# ---------------------------------------------------------
def compute_inventory_cost(actual: np.ndarray, stock_level: np.ndarray, c_u: np.ndarray, c_o: np.ndarray) -> float:
    """Real business cost: lost margin from stockouts + holding cost of leftover units."""
    stockout_units = np.maximum(0.0, actual - stock_level)
    overstock_units = np.maximum(0.0, stock_level - actual)
    return float(np.sum(stockout_units * c_u + overstock_units * c_o))


# ---------------------------------------------------------
# 4. MAIN PIPELINE: BACKTEST + NEXT-WEEK PO GENERATION
# ---------------------------------------------------------
def run_stockzero(excel_path: str = "data/messy_sales_export.xlsx", holdout_weeks: int = 8):
    print("1/5 Loading and repairing messy Excel workbook...")
    sales_df = load_messy_excel_sheet(excel_path, "Sales_Export", ["sku", "units", "date"])
    econ_df = load_messy_excel_sheet(excel_path, "SKU_Economics", ["sku", "margin", "lead"])

    print("2/5 Building global DuckDB panel & detecting censored stockouts...")
    panel = build_global_panel(sales_df, econ_df)
    censored_count = int(panel["clean_units"].isna().sum())
    print(f"    -> Flagged {censored_count} suspected stockout-censored SKU-weeks as NaN.")

    feature_cols = [
        "sku", "week_of_year", "month_of_year", "sin_week", "cos_week",
        "lag_1", "lag_2", "lag_4", "lag_8", "lag_12", "lag_52",
        "ma_4w", "ma_12w", "std_12w", "Unit_Cost"
    ]

    # Drop first 12 warm-up weeks so lags exist
    unique_weeks = sorted(panel["week_date"].unique())
    valid_panel = panel[panel["week_date"] >= unique_weeks[12]].copy()

    cutoff_date = unique_weeks[-holdout_weeks]
    train_df = valid_panel[(valid_panel["week_date"] < cutoff_date) & (valid_panel["clean_units"].notna())].copy()
    test_df = valid_panel[valid_panel["week_date"] >= cutoff_date].copy()

    print(f"3/5 Running TabICLv2 zero-shot quantile regression on CPU ({len(train_df)} train rows, {len(test_df)} test rows)...")
    # Dense quantile grid — extra quantiles in TabICLv2 are virtually free in one forward pass
    alphas = [0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]

    # n_estimators=4 keeps RAM & CPU time very comfortable on an 8 GB laptop
    reg = TabICLRegressor(device="cpu", n_estimators=4, kv_cache=True)
    reg.fit(train_df[feature_cols], train_df["clean_units"])

    q_preds = reg.predict(test_df[feature_cols], output_type="quantiles", alphas=alphas)
    q_preds = np.maximum(0.0, q_preds)

    # Pick each SKU's profit-optimal Newsvendor quantile: CR = c_u / (c_u + c_o)
    c_u = test_df["Unit_Margin_Stockout_Cost"].values.astype(float)
    c_o = test_df["Weekly_Holding_Cost"].values.astype(float)
    critical_ratios = np.clip(c_u / (c_u + c_o), 0.50, 0.95)

    # Interpolate exact quantile for each row's Critical Ratio
    optimal_stock = np.array([
        np.interp(cr, alphas, row_q) for cr, row_q in zip(critical_ratios, q_preds)
    ])

    actuals = test_df["actual_units"].values.astype(float)
    baseline_ma4 = np.maximum(0.0, test_df["ma_4w"].fillna(0.0).values.astype(float))

    cost_baseline = compute_inventory_cost(actuals, baseline_ma4, c_u, c_o)
    cost_stockzero = compute_inventory_cost(actuals, optimal_stock, c_u, c_o)
    savings = cost_baseline - cost_stockzero
    pct_reduction = (savings / cost_baseline * 100.0) if cost_baseline > 0 else 0.0

    print("\n" + "=" * 62)
    print(f" BACKTEST RESULT (Last {holdout_weeks} Weeks | {len(econ_df)} SKUs)")
    print("=" * 62)
    print(f" Excel 4-Week Moving Average Cost : ${cost_baseline:,.2f}")
    print(f" StockZero (TabICLv2 Newsvendor)  : ${cost_stockzero:,.2f}")
    print(f" Estimated Profit/Cash Saved      : ${savings:,.2f} ({pct_reduction:.1f}% lower cost)")
    print("=" * 62 + "\n")

    # ---------------------------------------------------------
    # 5. GENERATE NEXT-WEEK FORMULA-LIVE EXCEL PURCHASE ORDER
    # ---------------------------------------------------------
    print("4/5 Forecasting next-week demand & calculating Lead-Time Reorder Points...")
    latest_week = valid_panel["week_date"].max()
    latest_rows = valid_panel[valid_panel["week_date"] == latest_week].copy()

    # Refit on all available non-censored history for live PO
    full_train = valid_panel[valid_panel["clean_units"].notna()].copy()
    reg_live = TabICLRegressor(device="cpu", n_estimators=4, kv_cache=False)
    reg_live.fit(full_train[feature_cols], full_train["clean_units"])
    live_q = np.maximum(0.0, reg_live.predict(latest_rows[feature_cols], output_type="quantiles", alphas=alphas))

    po_rows = []
    for idx, (_, r) in enumerate(latest_rows.iterrows()):
        cr = float(np.clip(r["Unit_Margin_Stockout_Cost"] / (r["Unit_Margin_Stockout_Cost"] + r["Weekly_Holding_Cost"]), 0.50, 0.95))
        q50 = float(live_q[idx, 0])
        q_opt = float(np.interp(cr, alphas, live_q[idx]))
        L = int(r["Lead_Time_Weeks"])

        # Scale weekly median & safety buffer to supplier lead time L
        lead_time_median = q50 * L
        safety_stock = (q_opt - q50) * np.sqrt(L)
        rop = round(lead_time_median + safety_stock, 1)

        po_rows.append({
            "SKU": r["sku"],
            "Lead_Time_Wks": L,
            "Target_Service_Level": round(cr, 3),
            "Forecast_Weekly_P50": round(q50, 1),
            "Lead_Time_Reorder_Point": rop,
            "On_Hand_Stock": int(r["On_Hand_Stock"]),
            "Unit_Cost": float(r["Unit_Cost"]),
        })

    out_xlsx = "output/StockZero_Purchase_Order.xlsx"
    print(f"5/5 Exporting formula-live Purchase Order to {out_xlsx}...")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Purchase_Order"

    headers = [
        "SKU", "Lead Time (Wks)", "Optimal Service Level (CR)",
        "Weekly Median Forecast", "Reorder Point (ROP)", "On-Hand Stock",
        "Recommended Order Qty", "Unit Cost ($)", "Estimated PO Total ($)"
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for r_idx, item in enumerate(po_rows, start=2):
        ws.cell(row=r_idx, column=1, value=item["SKU"])
        ws.cell(row=r_idx, column=2, value=item["Lead_Time_Wks"])
        ws.cell(row=r_idx, column=3, value=item["Target_Service_Level"]).number_format = "0.0%"
        ws.cell(row=r_idx, column=4, value=item["Forecast_Weekly_P50"])
        ws.cell(row=r_idx, column=5, value=item["Lead_Time_Reorder_Point"])
        ws.cell(row=r_idx, column=6, value=item["On_Hand_Stock"])
        # Live Excel formulas so planners can tweak On-Hand or Unit Cost directly in Excel
        ws.cell(row=r_idx, column=7, value=f"=MAX(0, ROUNDUP(E{r_idx}-F{r_idx}, 0))")
        ws.cell(row=r_idx, column=8, value=item["Unit_Cost"]).number_format = "$#,##0.00"
        ws.cell(row=r_idx, column=9, value=f"=G{r_idx}*H{r_idx}").number_format = "$#,##0.00"

    # Summary Backtest Sheet
    ws_sum = wb.create_sheet("Backtest_Summary")
    ws_sum.append(["Metric", "Value"])
    ws_sum.append(["Backtest Window (Weeks)", holdout_weeks])
    ws_sum.append(["Excel 4-Week Moving Average Cost ($)", round(cost_baseline, 2)])
    ws_sum.append(["StockZero TabICLv2 Cost ($)", round(cost_stockzero, 2)])
    ws_sum.append(["Total Dollars Saved ($)", round(savings, 2)])
    ws_sum.append(["Cost Reduction (%)", round(pct_reduction, 2)])

    wb.save(out_xlsx)
    print("Done! Open output/StockZero_Purchase_Order.xlsx to inspect live formulas and backtest savings.")


if __name__ == "__main__":
    run_stockzero()

```

> **Review comment — Backtest leakage.** In `build_global_panel`, `LEAD(units_sold)` can make the preceding week's stockout flag depend on sales from the week being predicted. That flag enters `lag_1` and the moving averages. Build features using only the weeks available at each forecast origin. Declare whether the holdout consists of eight rolling one-week forecasts or a single eight-week forecast from the split date. For an eight-week forecast, later holdout sales cannot feed its lag features.
>
> **Review comment — Backtest targets and baseline.** `actual_units` scores a suspected stockout week against zero recorded sales even if underlying demand was higher. Use the synthetic demand ground truth where available. On UCI, report observed-sales results and show how they change when suspected censored weeks are excluded. The current baseline averages `clean_units`, so document that preprocessing or add a plain four-week sales average to match the stated Excel baseline. Include a simple cost-aware baseline to measure how much improvement comes from the model versus the choice of stock target.
>
> **Review comment — Next-week forecast.** `latest_rows` contains the most recent historical week, and those rows also appear in `full_train` wherever the target is present. The current purchase order uses predictions for that historical week. Build rows dated one week after the latest observation and compute their lags and rolling statistics using history through that observation.
>
> **Review comment — Critical ratio.** The generated margin and holding-cost rates yield raw critical ratios of roughly 0.97–0.99. The UCI assumptions yield roughly 0.99 before cost rounding. Clipping at 0.95 therefore makes the examples use essentially the same target for every SKU. Validate that costs produce a finite ratio, then extend the quantile grid to cover the intended targets or explicitly label 95% as a policy cap and check calibration at that level.
>
> **Review comment — Reorder point and order quantity.** Scaling the buffer by `sqrt(L)` assumes roughly independent weekly demand variability with similar variance each week. Seasonality and correlated weekly demand can make the approximation unreliable. Validate against cumulative lead-time demand. For a weekly ordering policy, specify whether the stock target covers lead time plus the review interval and use inventory position (on hand plus open orders minus backorders). The current backtest evaluates weekly stock targets, so it does not validate the exported multi-week replenishment policy.
>
> **Review comment — Workbook and panel validation.** Header detection accepts the first row containing any keyword, and sales columns are renamed by position. Match required column names before mapping them. Validate dates, quantities, one row per SKU/week, and exactly one economics record per SKU. Distinguish blank or invalid sales from genuine zeros before censoring. Check that the weekly calendar is complete and the holdout leaves enough training history. A 12-week warm-up still leaves `lag_52` missing until 52 weeks of history exist. Keep diagnostic warnings visible during these checks.

---

### Script 3: `3_prepare_uci_retail.py` (Real-World Validation Script)

Once `2_stockzero_engine.py` works on your synthetic file, download `online_retail_II.xlsx` from [UCI Dataset #502](https://archive.ics.uci.edu/ml/datasets/online+retail+II) into `data/online_retail_II.xlsx` and run this adapter to convert the top 40 real UK wholesale SKUs into the exact format StockZero reads:

```python
import duckdb
import numpy as np
import pandas as pd
import openpyxl

print("Reading UCI Online Retail II (this takes ~20-30s for 1M Excel rows)...")
df1 = pd.read_excel("data/online_retail_II.xlsx", sheet_name="Year 2009-2010")
df2 = pd.read_excel("data/online_retail_II.xlsx", sheet_name="Year 2010-2011")
raw = pd.concat([df1, df2], ignore_index=True)

# Clean real-world retail noise: UK only, drop cancellations ('C'), drop postage/adjustments
raw["Invoice"] = raw["Invoice"].astype(str)
raw["StockCode"] = raw["StockCode"].astype(str).str.strip()
clean = raw[
    (raw["Country"] == "United Kingdom")
    & (~raw["Invoice"].str.startswith("C"))
    & (raw["Quantity"] > 0)
    & (raw["Price"] > 0)
    & (raw["StockCode"].str.match(r"^\d{5}[A-Z]?$"))
].copy()

clean["Week_Date"] = pd.to_datetime(clean["InvoiceDate"]).dt.to_period("W-SUN").apply(lambda r: r.start_time)

con = duckdb.connect()
con.register("clean", clean)

# Pick top 40 active SKUs with >= 70 active weeks
top_skus = con.execute("""
    SELECT StockCode, COUNT(DISTINCT Week_Date) AS active_wks, MEDIAN(Price) AS med_price
    FROM clean
    GROUP BY StockCode
    HAVING active_wks >= 70
    ORDER BY SUM(Quantity) DESC
    LIMIT 40
""").df()

# Build dense weekly grid (zero-demand weeks materialized)
weekly_sales = con.execute("""
    WITH weeks AS (SELECT DISTINCT Week_Date FROM clean),
         grid AS (SELECT w.Week_Date, t.StockCode FROM weeks w CROSS JOIN top_skus t),
         agg AS (
             SELECT Week_Date, StockCode, SUM(Quantity) AS Units_Sold
             FROM clean
             GROUP BY Week_Date, StockCode
         )
    SELECT
        STRFTIME(g.Week_Date, '%Y-%m-%d') AS Week_Date,
        g.StockCode AS SKU_Code,
        COALESCE(a.Units_Sold, 0) AS Units_Sold
    FROM grid g
    LEFT JOIN agg a ON g.Week_Date = a.Week_Date AND g.StockCode = a.StockCode
    ORDER BY g.Week_Date, g.StockCode
""").df()

# Create realistic economics from real UCI unit prices (assume 40% COGS, 60% margin)
rng = np.random.default_rng(7)
econ = pd.DataFrame({
    "SKU": top_skus["StockCode"],
    "Product_Name": "UCI SKU " + top_skus["StockCode"],
    "Unit_Cost": (top_skus["med_price"] * 0.40).round(2),
    "Unit_Margin_Stockout_Cost": (top_skus["med_price"] * 0.60).round(2),
    "Weekly_Holding_Cost": (top_skus["med_price"] * 0.40 * 0.015).round(2),
    "Lead_Time_Weeks": rng.choice([1, 2, 3], size=len(top_skus)),
    "On_Hand_Stock": rng.integers(20, 200, size=len(top_skus)),
})

with pd.ExcelWriter("data/uci_real_test.xlsx", engine="openpyxl") as writer:
    weekly_sales.to_excel(writer, sheet_name="Sales_Export", index=False)
    econ.to_excel(writer, sheet_name="SKU_Economics", index=False)

print("Saved data/uci_real_test.xlsx — now run run_stockzero('data/uci_real_test.xlsx')!")

```

> **Review comment — UCI holdout.** The adapter uses the full dataset to select the top SKUs and estimate median prices, so the holdout influences both. Estimate these from pre-holdout data. Generate calendar weeks from a complete weekly date range, and check for partial first and last weeks before scoring. Sparse transaction data alone cannot distinguish zero sales caused by stockouts from zero sales caused by low demand.
>
> **Review comment — Currency and exports.** UCI prices are in GBP, but the console and the purchase order display USD. Carry the currency through the pipeline and label both outputs accordingly. The synthetic and UCI engine runs also write to the same filename, so keep separate filenames if you want to compare both workbooks. [UCI dataset documentation](https://archive.ics.uci.edu/dataset/502/online+retail+ii)

---

## 4. Your 4-Step Execution Checklist

1. **Run Dummy Test (Today, ~15 mins):** Run `python 1_generate_messy_excel.py` then `python 2_stockzero_engine.py`. Verify CPU runtime, RAM usage, and inspect `output/StockZero_Purchase_Order.xlsx` in LibreOffice Calc / Excel.
2. **Run Real Data Test (Day 2):** Download UCI Online Retail II, run `3_prepare_uci_retail.py`, and pass `data/uci_real_test.xlsx` into `run_stockzero()`. Note the exact `% cost reduction` on real wholesale Christmas-surge data — this becomes your honest proof number for outreach.
3. **Wrap in a 1-Page Local UI (Days 3–4):** Once the numbers look solid, we wrap `2_stockzero_engine.py` into a clean local **Streamlit** app (drag-and-drop Excel → click "Run Forecast" → download PO + Backtest chart) and record a 45-second screen capture.
4. **Quiet Assisted Outreach (Days 5–7):** Come back with your backtest screenshot/numbers, and I will compile your first **15 real small-business wholesale/e-commerce leads** and draft your first low-pressure Gmail outreach emails for your approval.

> **Review comment — Runtime and outreach claims.** Measure wall-clock time and peak RAM on the 8 GB target for both the backtest and live forecast, including the case where the first model and its cache are still resident during the second fit. TabICL documents that full KV caching can use substantial memory. Report any UCI percentage as a simulated cost difference under assumed economics. Compare multiple chronological windows before quoting a result in outreach. [TabICL API reference](https://tabicl.readthedocs.io/en/latest/api.html#tabicl.TabICLRegressor)

Go ahead and run Scripts 1 and 2 on your machine—paste the terminal output (or any error) here and we'll tune it together!
