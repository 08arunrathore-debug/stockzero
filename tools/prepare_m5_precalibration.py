"""Save pre-calibration M5 prices and assumed economics for prepared folds.

The selected products remain those chosen before the final holdout. For an
earlier calibration period ending at the final cutoff, prices and on-hand
proxies are computed only before that earlier period. Selection itself has
seen those calibration weeks and thus is not an unbiased calibration cohort.
"""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

import pandas as pd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, default=Path('data/regional_evaluation/m5.zip'))
    parser.add_argument('--samples', type=Path, default=Path('output/m5_expanded'))
    parser.add_argument('--calibration-weeks', type=int, default=8)
    args = parser.parse_args()
    if args.calibration_weeks < 1:
        parser.error('--calibration-weeks must be positive')
    manifest = json.loads((args.samples / 'manifest.json').read_text())
    folds = manifest['folds']
    selected = {(f['store'], sku) for f in folds for sku in f['skus']}
    with ZipFile(args.archive) as archive:
        with archive.open('calendar.csv') as source:
            calendar = pd.read_csv(source, parse_dates=['date'])
        weeks = calendar.groupby('wm_yr_wk').date.agg(['min','max'])
        parts = []
        with archive.open('sell_prices.csv') as source:
            for part in pd.read_csv(source, chunksize=300_000):
                mask = pd.MultiIndex.from_frame(part[['store_id','item_id']]).isin(selected)
                if mask.any():
                    parts.append(part.loc[mask])
        if not parts:
            raise ValueError('No prices for selected items')
        prices = pd.concat(parts, ignore_index=True)
    out = args.samples / 'precalibration'
    out.mkdir(exist_ok=True)
    metadata = []
    for fold in folds:
        final_cutoff = pd.Timestamp(fold['holdout_start'])
        calib_cutoff = final_cutoff - pd.Timedelta(weeks=args.calibration_weeks)
        start = pd.Timestamp(fold['training_start'])
        eligible_weeks = weeks[(weeks['min'] >= start) & (weeks['max'] < calib_cutoff)]
        p = prices[(prices.store_id == fold['store']) & prices.wm_yr_wk.isin(eligible_weeks.index)]
        stats = p.groupby('item_id').sell_price.agg(['count','median']).reindex(fold['skus'])
        if stats['median'].isna().any():
            raise ValueError(f"Missing pre-calibration prices for {fold['workbook']}")
        sales = pd.read_excel(args.samples / fold['workbook'], sheet_name='Sales_Export', parse_dates=['Week_Date'])
        sales = sales[sales.Week_Date < calib_cutoff].sort_values('Week_Date')
        on_hand = sales.groupby('SKU_Code').Units_Sold.apply(lambda s: s.tail(4).mean()).reindex(fold['skus'])
        result = pd.DataFrame({'SKU':fold['skus'], 'Precalibration_Median_Selling_Price':stats['median'].to_numpy(),
                               'Eligible_Price_Weeks':stats['count'].to_numpy(),
                               'Unit_Cost':stats['median'].to_numpy()*.4,
                               'Unit_Margin_Stockout_Cost':stats['median'].to_numpy()*.6,
                               'Weekly_Holding_Cost':stats['median'].to_numpy()*.4*.015,
                               'Lead_Time_Weeks':2, 'On_Hand_Stock':on_hand.to_numpy()})
        name = Path(fold['workbook']).stem + '_precalibration_economics.csv'
        result.to_csv(out / name, index=False)
        metadata.append({'workbook':fold['workbook'], 'sidecar':name, 'calibration_start':str(calib_cutoff.date()),
                         'last_price_day':str(eligible_weeks['max'].max().date()),
                         'cohort_selection':'Chosen before final holdout, after calibration period; not independent of calibration sales.'})
    (out / 'manifest.json').write_text(json.dumps({'calibration_weeks':args.calibration_weeks, 'folds':metadata}, indent=2))
    print(f'Wrote {len(metadata)} sidecars to {out}')


if __name__ == '__main__':
    main()
