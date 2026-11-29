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
truth_rows = []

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

        truth_rows.append({"week_date": dt.strftime("%Y-%m-%d"), "sku": sku, "true_demand": qty, "injected_stockout": w_idx in stockout_weeks})
        if w_idx in stockout_weeks:
            qty = 0  # Censored stockout!

        sales_rows.append({
            "Week_Date": (dt.to_pydatetime() if w_idx % 3 == 0 else dt.strftime("%m/%d/%Y") if w_idx % 3 == 1 else dt.strftime("%Y-%m-%d")),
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
pd.DataFrame(truth_rows).to_csv("data/messy_sales_export_ground_truth.csv", index=False)
print(f"Generated messy test workbook: {out_path} ({len(sales_df)} sales rows, {n_skus} SKUs)")

