"""Reproduce the original regional M5 samples with precise economic inputs.

This promotes the original scratch adapter into an import-safe, testable tool.
SKU ranking, sample dates, lead time, and rounded hypothetical on-hand stock
are retained. Only calculation rounding of monetary coefficients is removed.

The original price-week eligibility is retained for reproduction: a retail
week qualifies when it touches a pre-holdout day. Such a price week may also
touch the holdout. Use prepare_m5_folds.py for strict complete pre-holdout
price weeks; the selected products' median prices agree in the saved samples.
"""

import argparse
from collections import defaultdict
import csv
import datetime as dt
import heapq
import io
import math
from pathlib import Path
import statistics
from zipfile import ZipFile

import openpyxl


def assumed_economics(selling_price):
    """Return full-precision assumed cost, margin and weekly holding cost."""
    if isinstance(selling_price, bool):
        raise ValueError('Selling price must be finite and strictly positive')
    try:
        price = float(selling_price)
    except (ValueError, TypeError) as exc:
        raise ValueError('Selling price must be finite and strictly positive') from exc
    if not math.isfinite(price) or price <= 0:
        raise ValueError('Selling price must be finite and strictly positive')
    coefficients = price * .4, price * .6, price * .4 * .015
    if not all(math.isfinite(value) and value > 0 for value in coefficients):
        raise ValueError('Assumed monetary coefficients must be finite and strictly positive')
    return coefficients


def sample_economics(sku, selling_price, weekly_sales, holdout=8):
    """Keep historical inventory rounding separate from precise cost inputs."""
    cost, margin, holding = assumed_economics(selling_price)
    on_hand = round(statistics.mean(weekly_sales[-holdout - 4:-holdout]))
    return [sku, cost, margin, holding, 2, on_hand]


def prepare_samples(archive_path, output_dir, stores=('CA_1', 'TX_1', 'WI_1')):
    """Create the original 96-week/10-product samples without monetary rounding."""
    n_weeks, holdout = 96, 8
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive_path) as archive:
        with archive.open('calendar.csv') as source:
            calendar = list(csv.DictReader(io.TextIOWrapper(source)))
        max_day = 1941
        days = [row for row in calendar if int(row['d'][2:]) <= max_day]
        final = dt.date.fromisoformat(days[-1]['date'])
        end = final - dt.timedelta(days=(final.weekday() - 6) % 7)
        first = end - dt.timedelta(days=n_weeks * 7 - 1)
        cutoff = end - dt.timedelta(days=holdout * 7 - 1)
        selected_days = [row for row in days
                         if first <= dt.date.fromisoformat(row['date']) <= end]
        if len(selected_days) != n_weeks * 7 or first.weekday() or cutoff.weekday():
            raise ValueError('Incomplete original sample calendar')
        columns = [row['d'] for row in selected_days]
        weeks_before_cutoff = {row['wm_yr_wk'] for row in selected_days
                               if dt.date.fromisoformat(row['date']) < cutoff}
        heaps = {store: [] for store in stores}
        with archive.open('sales_train_evaluation.csv') as source:
            for row in csv.DictReader(io.TextIOWrapper(source, newline='')):
                store = row['store_id']
                if store not in heaps:
                    continue
                values = [int(row[column]) for column in columns]
                sums = [sum(values[start:start + 7]) for start in range(0, len(values), 7)]
                train = sums[:-holdout]
                if sum(value > 0 for value in train) < 60:
                    continue
                entry = sum(train), row['item_id'], sums
                if len(heaps[store]) < 80:
                    heapq.heappush(heaps[store], entry)
                elif entry[:2] > heaps[store][0][:2]:
                    heapq.heapreplace(heaps[store], entry)
        eligible = {(store, item) for store, heap in heaps.items() for _, item, _ in heap}
        prices = defaultdict(list)
        with archive.open('sell_prices.csv') as source:
            for row in csv.DictReader(io.TextIOWrapper(source, newline='')):
                key = row['store_id'], row['item_id']
                if key in eligible and row['wm_yr_wk'] in weeks_before_cutoff:
                    price = float(row['sell_price'])
                    if price > 0:
                        prices[key].append(price)
    paths = []
    for store in stores:
        chosen = [item for item in sorted(heaps[store], reverse=True)
                  if len(prices[store, item[1]]) >= 60][:10]
        if len(chosen) < 10:
            raise ValueError(f'Insufficient pre-holdout eligible products in {store}')
        workbook = openpyxl.Workbook()
        sales = workbook.active
        sales.title = 'Sales_Export'
        sales.append(['Week_Date', 'SKU_Code', 'Units_Sold'])
        economics = workbook.create_sheet('SKU_Economics')
        economics.append(['SKU', 'Unit_Cost', 'Unit_Margin_Stockout_Cost',
                          'Weekly_Holding_Cost', 'Lead_Time_Weeks', 'On_Hand_Stock'])
        for _, sku, values in chosen:
            for week, quantity in enumerate(values):
                sales.append([first + dt.timedelta(weeks=week), sku, quantity])
                sales.cell(sales.max_row, 1).number_format = 'yyyy-mm-dd'
            economics.append(sample_economics(sku, statistics.median(prices[store, sku]),
                                              values, holdout))
            for column in (2, 3):
                economics.cell(economics.max_row, column).number_format = '"$"#,##0.00'
            economics.cell(economics.max_row, 4).number_format = '"$"#,##0.000000'
        notes = workbook.create_sheet('Source_Notes')
        for row in [
            ['Item', 'Description'], ['Sample', f'M5 Walmart {store}'],
            ['Region', store], ['Currency', 'USD'], ['Period', f'{first} to {end}'],
            ['Test cutoff', cutoff.isoformat()],
            ['Economics', 'Assumed cost=40%, margin=60% of median selling price; weekly holding=1.5% of cost. Stored at full precision.'],
            ['Inventory', 'Historical rounded four-week pre-cutoff sales average; hypothetical and stale for live orders. Lead=2; no dated receipt ledger.'],
            ['Price provenance', 'Original reproduction uses retail price weeks touching pre-cutoff days; complete-week strict source verification is required.'],
            ['Source', 'M5 Forecasting Accuracy, https://doi.org/10.5281/zenodo.12636070'],
        ]:
            notes.append(row)
        destination = output_dir / f'm5_{store}.xlsx'
        workbook.save(destination)
        workbook.close()
        paths.append(destination)
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, default=Path('data/regional_evaluation/m5.zip'))
    parser.add_argument('--output', type=Path, default=Path('output/regional_precision_samples'),
                        help='Separate destination; existing original regional samples are not overwritten')
    args = parser.parse_args(argv)
    for path in prepare_samples(args.archive, args.output):
        print(path, flush=True)


if __name__ == '__main__':
    main()
