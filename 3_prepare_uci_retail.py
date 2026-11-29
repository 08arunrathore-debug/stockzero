import os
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

# Select products and estimate prices using only pre-holdout observations.
all_weeks = pd.date_range(clean.Week_Date.min(), clean.Week_Date.max(), freq="W-MON")
# Drop partial boundary weeks; they cannot be compared fairly with full weeks.
all_weeks = all_weeks[1:-1]
if len(all_weeks) < 79:
    raise ValueError("Insufficient full weeks for selection and holdout")
clean = clean[clean.Week_Date.isin(all_weeks)].copy()
cutoff = all_weeks[-8]
selection = clean[clean.Week_Date < cutoff].copy()
con.register("selection", selection)
con.register("calendar_weeks", pd.DataFrame({"Week_Date": all_weeks}))
# Pick top 40 active SKUs with >= 70 pre-holdout active weeks
top_skus = con.execute("""
    SELECT StockCode, COUNT(DISTINCT Week_Date) AS active_wks, MEDIAN(Price) AS med_price
    FROM selection
    GROUP BY StockCode
    HAVING active_wks >= 70
    ORDER BY SUM(Quantity) DESC
    LIMIT 40
""").df()

# Build dense weekly grid (zero-demand weeks materialized)
weekly_sales = con.execute("""
    WITH weeks AS (SELECT Week_Date FROM calendar_weeks),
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

os.makedirs("data", exist_ok=True)
with pd.ExcelWriter("data/uci_real_test.xlsx", engine="openpyxl") as writer:
    weekly_sales.to_excel(writer, sheet_name="Sales_Export", index=False)
    econ.to_excel(writer, sheet_name="SKU_Economics", index=False)

print("Saved data/uci_real_test.xlsx — now run python 2_stockzero_engine.py data/uci_real_test.xlsx --currency GBP!")

