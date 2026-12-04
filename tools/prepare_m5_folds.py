"""Build leak-free, rolling-origin M5 samples for StockZero.

The input is the M5 Forecasting Accuracy archive. Each sample selects SKUs and
derives selling prices using only the 88 weeks preceding its eight-week holdout.
Units and sales prices are real; inventory and economic parameters are assumed.
"""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, default=Path('data/regional_evaluation/m5.zip'))
    parser.add_argument('--output', type=Path, default=Path('output/m5_expanded'))
    parser.add_argument('--stores', nargs='+', default=['CA_1', 'TX_1', 'WI_1'])
    parser.add_argument('--ends', nargs='+', default=['2015-12-28', '2016-02-22', '2016-05-16'], help='Last Monday of each 8-week test period')
    parser.add_argument('--skus', type=int, default=20)
    args = parser.parse_args()
    if args.skus < 1:
        parser.error('--skus must be positive')
    ends = [pd.Timestamp(x) for x in args.ends]
    if any(x.weekday() != 0 for x in ends):
        parser.error('Each --ends date must be a Monday')
    args.output.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.archive) as archive:
        with archive.open('calendar.csv') as source:
            calendar = pd.read_csv(source, parse_dates=['date'])
        start = min(ends) - pd.Timedelta(weeks=95)
        end = max(ends) + pd.Timedelta(days=6)
        selected_dates = calendar[(calendar.date >= start) & (calendar.date <= end)].copy()
        if len(selected_dates) != (end - start).days + 1:
            raise ValueError('Requested calendar is outside the M5 archive')
        day_cols = selected_dates.d.tolist()
        metadata = ['item_id', 'store_id']
        chunks = []
        with archive.open('sales_train_evaluation.csv') as source:
            for chunk in pd.read_csv(source, usecols=metadata + day_cols, chunksize=500, dtype={d:'int16' for d in day_cols}):
                chunk = chunk[chunk.store_id.isin(args.stores)]
                if not chunk.empty:
                    chunks.append(chunk)
        if not chunks:
            raise ValueError('No matching stores')
        daily = pd.concat(chunks, ignore_index=True).set_index(metadata)[day_cols]
        week_labels = selected_dates.date - pd.to_timedelta(selected_dates.date.dt.day_of_week, unit='D')
        weekly = daily.T.groupby(week_labels.to_numpy()).sum().T
        del daily, chunks
        folds = {}
        candidates = set()
        for store in args.stores:
            if store not in weekly.index.get_level_values('store_id'):
                raise ValueError(f'Unknown store: {store}')
            store_weekly = weekly.xs(store, level='store_id')
            for last in ends:
                cutoff = last - pd.Timedelta(weeks=7)
                first = last - pd.Timedelta(weeks=95)
                train = store_weekly.loc[:, (store_weekly.columns >= first) & (store_weekly.columns < cutoff)]
                if train.shape[1] != 88:
                    raise ValueError(f'Incomplete training weeks for {store} {last.date()}')
                eligible = train[(train > 0).sum(axis=1) >= 60].sum(axis=1).sort_values(ascending=False)
                # Load prices for all active products so price eligibility is applied
                # before taking the top N rather than biasing toward an arbitrary slice.
                candidates.update((store, item) for item in eligible.index)
                folds[(store, last)] = (first, cutoff, eligible)
        price_parts = []
        with archive.open('sell_prices.csv') as source:
            for chunk in pd.read_csv(source, chunksize=300_000):
                chunk = chunk[chunk.store_id.isin(args.stores)]
                mask = pd.MultiIndex.from_frame(chunk[['store_id', 'item_id']]).isin(candidates)
                if mask.any():
                    price_parts.append(chunk.loc[mask])
        prices = pd.concat(price_parts, ignore_index=True)
    # Only retail price weeks fully contained within pre-holdout history qualify.
    price_weeks = calendar.groupby('wm_yr_wk').date.agg(['min', 'max'])
    manifest = []
    for (store, last), (first, cutoff, eligible) in folds.items():
        valid_weeks = price_weeks[(price_weeks['min'] >= first) & (price_weeks['max'] < cutoff)].index
        p = prices[(prices.store_id == store) & prices.wm_yr_wk.isin(valid_weeks)]
        stats = p.groupby('item_id').sell_price.agg(['count','median'])
        available = eligible.index.intersection(stats.index[stats['count'] >= 60], sort=False)
        chosen = eligible.loc[available].sort_values(ascending=False).head(args.skus).index
        if len(chosen) != args.skus:
            raise ValueError(f'Only {len(chosen)} eligible products for {store} {last.date()}')
        wk = weekly.xs(store, level='store_id').loc[chosen]
        wk = wk.loc[:, (wk.columns >= first) & (wk.columns <= last)]
        if wk.shape[1] != 96:
            raise ValueError('Unexpected sample week count')
        sales = wk.rename_axis('SKU_Code').reset_index().melt(id_vars='SKU_Code', var_name='Week_Date', value_name='Units_Sold')
        sales = sales[['Week_Date', 'SKU_Code', 'Units_Sold']].sort_values(['Week_Date','SKU_Code'])
        price = stats.loc[chosen, 'median']
        cost = price * .4
        econ = pd.DataFrame({'SKU':chosen, 'Unit_Cost':cost.to_numpy(), 'Unit_Margin_Stockout_Cost':(price*.6).to_numpy(),
                             'Weekly_Holding_Cost':(cost*.015).to_numpy(), 'Lead_Time_Weeks':2,
                             'On_Hand_Stock':wk.loc[:, (wk.columns < cutoff)].iloc[:,-4:].mean(axis=1).to_numpy()})
        filename = f'{store}_{last.date()}.xlsx'
        notes = pd.DataFrame({'Assumption': ['Source','Sales','Training period','Holdout','Price','Economics','Inventory'],
          'Value':['M5 Forecasting Accuracy, Kaggle / Zenodo DOI 10.5281/zenodo.12636070', 'Observed sales; lost demand and stockouts unknown',
                   f'{first.date()} to {(cutoff-pd.Timedelta(weeks=1)).date()}', f'{cutoff.date()} to {last.date()}',
                   'Median price in complete retail price weeks before cutoff', '40% price cost, 60% price margin, weekly holding 1.5% of cost; two-week lead',
                   'On-hand assumed equal to four-week pre-cutoff average; open orders/backorders unavailable']})
        with pd.ExcelWriter(args.output / filename, engine='openpyxl') as writer:
            sales.to_excel(writer, sheet_name='Sales_Export', index=False)
            econ.to_excel(writer, sheet_name='SKU_Economics', index=False)
            notes.to_excel(writer, sheet_name='Source_Notes', index=False)
        manifest.append({'store':store, 'holdout_start':str(cutoff.date()), 'holdout_last_week':str(last.date()), 'training_start':str(first.date()),
                         'workbook':filename, 'skus':list(chosen), 'price_weeks_max_date':str(price_weeks.loc[valid_weeks, 'max'].max().date())})
        print(f'Prepared {filename}: {len(chosen)} SKUs; holdout begins {cutoff.date()}', flush=True)
    (args.output / 'manifest.json').write_text(json.dumps({'archive_sha256':digest(args.archive), 'folds':manifest}, indent=2))


if __name__ == '__main__':
    main()
