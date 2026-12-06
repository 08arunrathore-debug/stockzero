"""Prepare chronological UCI Retail II samples without rounding model inputs.

The source has selling prices, not inventory economics. The generated costs,
lead times and on-hand quantities are explicit assumptions for simulation.
"""
import argparse
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd


RAW_COLUMNS = ["Invoice", "StockCode", "Country", "Quantity", "Price", "InvoiceDate"]
SOURCE_SHEETS = ["Year 2009-2010", "Year 2010-2011"]
HOLDOUT_WEEKS = 8


def build_assumed_economics(top_skus):
    """Retain full precision; currency display rounding is not calculation rounding."""
    price = pd.to_numeric(top_skus["med_price"], errors="coerce")
    if price.empty or not np.isfinite(price.to_numpy()).all() or (price <= 0).any():
        raise ValueError("Median selling prices must be finite and strictly positive")
    unit_cost = price * 0.40
    margin = price * 0.60
    holding = unit_cost * 0.015
    if not all(np.isfinite(v.to_numpy()).all() and (v > 0).all()
               for v in (unit_cost, margin, holding)):
        raise ValueError("Assumed costs must be finite and strictly positive")
    # Same seed, draw order and choices as the original adapter.
    rng = np.random.default_rng(7)
    return pd.DataFrame({
        "SKU": top_skus["StockCode"],
        "Product_Name": "UCI SKU " + top_skus["StockCode"],
        "Unit_Cost": unit_cost,
        "Unit_Margin_Stockout_Cost": margin,
        "Weekly_Holding_Cost": holding,
        "Lead_Time_Weeks": rng.choice([1, 2, 3], size=len(top_skus)),
        "On_Hand_Stock": rng.integers(20, 200, size=len(top_skus)),
    })


def clean_transactions(raw):
    """Apply the original UK/positive-sale filters and assign Monday week starts."""
    missing = set(RAW_COLUMNS) - set(raw.columns)
    if missing:
        raise ValueError(f"Missing UCI source columns: {sorted(missing)}")
    raw = raw.loc[:, RAW_COLUMNS].copy()
    raw["Invoice"] = raw["Invoice"].astype(str)
    raw["StockCode"] = raw["StockCode"].astype(str).str.strip()
    raw["Quantity"] = pd.to_numeric(raw["Quantity"], errors="raise")
    raw["Price"] = pd.to_numeric(raw["Price"], errors="raise")
    clean = raw[
        (raw["Country"] == "United Kingdom")
        & (~raw["Invoice"].str.startswith("C"))
        & (raw["Quantity"] > 0)
        & (raw["Price"] > 0)
        & (raw["StockCode"].str.match(r"^\d{5}[A-Z]?$"))
    ].copy()
    if clean.empty:
        raise ValueError("No eligible positive UK sales in the UCI workbook")
    if not np.isfinite(clean[["Quantity", "Price"]].to_numpy()).all():
        raise ValueError("Eligible sale quantities and prices must be finite")
    dates = pd.to_datetime(clean["InvoiceDate"], errors="raise")
    if dates.isna().any():
        raise ValueError("Eligible sales must have an InvoiceDate")
    clean["Week_Date"] = dates.dt.to_period("W-SUN").dt.start_time
    return clean


def build_window(clean, all_available_weeks, offset):
    """Use only pre-holdout sales for SKU selection and median selling prices."""
    if not isinstance(offset, (int, np.integer)) or offset < 0:
        raise ValueError("Offsets must be nonnegative integers")
    all_weeks = all_available_weeks[:-offset] if offset else all_available_weeks
    if len(all_weeks) < 79:
        raise ValueError("Insufficient full weeks for selection and holdout")
    window_clean = clean[clean.Week_Date.isin(all_weeks)].copy()
    cutoff = all_weeks[-HOLDOUT_WEEKS]
    selection = window_clean[window_clean.Week_Date < cutoff].copy()
    with duckdb.connect() as con:
        con.register("clean", window_clean)
        con.register("selection", selection)
        con.register("calendar_weeks", pd.DataFrame({"Week_Date": all_weeks}))
        top_skus = con.execute("""
            SELECT StockCode, COUNT(DISTINCT Week_Date) AS active_wks, MEDIAN(Price) AS med_price
            FROM selection GROUP BY StockCode HAVING active_wks >= 70
            ORDER BY SUM(Quantity) DESC LIMIT 40
        """).df()
        if top_skus.empty:
            raise ValueError(f"No eligible SKUs for window ending {all_weeks[-1]}")
        con.register("top_skus", top_skus)
        weekly_sales = con.execute("""
            WITH grid AS (SELECT w.Week_Date, t.StockCode FROM calendar_weeks w CROSS JOIN top_skus t),
            agg AS (SELECT Week_Date, StockCode, SUM(Quantity) AS Units_Sold FROM clean GROUP BY Week_Date, StockCode)
            SELECT STRFTIME(g.Week_Date, '%Y-%m-%d') AS Week_Date, g.StockCode AS SKU_Code,
                   COALESCE(a.Units_Sold, 0) AS Units_Sold
            FROM grid g LEFT JOIN agg a ON g.Week_Date = a.Week_Date AND g.StockCode = a.StockCode
            ORDER BY g.Week_Date, g.StockCode
        """).df()
    return weekly_sales, build_assumed_economics(top_skus), cutoff, all_weeks[-1]


def prepare_workbooks(input_path="data/online_retail_II.xlsx", output_dir="data", offsets=(0, 8, 16)):
    """Create separate workbooks; callers can preserve originals with output_dir."""
    offsets = list(offsets)
    if not offsets or any(not isinstance(v, (int, np.integer)) or v < 0 for v in offsets):
        raise ValueError("Provide at least one nonnegative integer offset")
    print("Reading UCI Online Retail II (about 1M Excel rows)...", flush=True)
    frames = pd.read_excel(input_path, sheet_name=SOURCE_SHEETS, usecols=RAW_COLUMNS)
    raw = pd.concat([frames[sheet] for sheet in SOURCE_SHEETS], ignore_index=True)
    del frames
    clean = clean_transactions(raw)
    del raw
    all_available_weeks = pd.date_range(clean.Week_Date.min(), clean.Week_Date.max(), freq="W-MON")[1:-1]
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for offset in offsets:
        weekly_sales, econ, cutoff, last_week = build_window(clean, all_available_weeks, offset)
        output_path = output_dir / f"uci_window_{offset:02d}.xlsx"
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            weekly_sales.to_excel(writer, sheet_name="Sales_Export", index=False)
            econ.to_excel(writer, sheet_name="SKU_Economics", index=False)
            # Display precision must not alter the stored coefficients used by the engine.
            for row in writer.sheets["SKU_Economics"].iter_rows(min_row=2, min_col=3, max_col=5):
                row[0].number_format = '"£"#,##0.00'
                row[1].number_format = '"£"#,##0.00'
                row[2].number_format = '"£"#,##0.000000'
        print(f"Saved {output_path}, cutoff {cutoff.date()}, end {last_week.date()}", flush=True)
        paths.append(output_path)
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/online_retail_II.xlsx"),
                        help="Raw UCI Online Retail II workbook")
    parser.add_argument("--output-dir", type=Path, default=Path("data"),
                        help="Directory for prepared samples; defaults to the original data location")
    parser.add_argument("--offsets", type=int, nargs="+", default=[0, 8, 16],
                        help="Weeks to remove from the end for each 8-week holdout")
    args = parser.parse_args(argv)
    return prepare_workbooks(args.input, args.output_dir, args.offsets)


if __name__ == "__main__":
    main()
