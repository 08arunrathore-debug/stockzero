"""Summarize completed fold metrics and SKU-level cost diagnostics."""
import argparse
import json
from pathlib import Path

import pandas as pd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=Path, default=Path('output/m5_expanded'))
    args = parser.parse_args()
    folds = json.loads((args.samples / 'manifest.json').read_text())['folds']
    run_info = json.loads((args.samples / 'results' / 'runs.json').read_text())
    if len(run_info['runs']) != len(folds) or any(r['return_code'] != 0 for r in run_info['runs']):
        raise ValueError('Not all folds completed successfully')
    records = []
    by_sku = []
    for fold in folds:
        stem = Path(fold['workbook']).stem
        base = args.samples / 'results' / f'{stem}_po'
        metrics = json.loads(base.with_name(base.name + '_metrics.json').read_text())
        costs = metrics['weekly_simulated_costs']
        details = pd.read_excel(base.with_suffix('.xlsx'), sheet_name='Backtest_Detail')
        breakdown = metrics['weekly_cost_breakdown']
        records.append({'store':fold['store'], 'holdout_start':fold['holdout_start'], 'weeks':8,
                        'sku_weeks':len(details), 'baseline_cost':costs['4-week average plus cost-aware safety stock'],
                        'model_cost':costs['TabICL cost-aware'],
                        'baseline_shortage':breakdown['4-week average plus cost-aware safety stock']['shortage_cost'],
                        'baseline_holding':breakdown['4-week average plus cost-aware safety stock']['holding_cost'],
                        'model_shortage':breakdown['TabICL cost-aware']['shortage_cost'],
                        'model_holding':breakdown['TabICL cost-aware']['holding_cost'],
                        'model_median_coverage':metrics['calibration']['0.5']['observed_coverage'],
                        'model_target_coverage':float((details['Scoring Demand'] <= details['Model Target']).mean()),
                        'baseline_target_coverage':float((details['Scoring Demand'] <= details['Cost-aware Baseline Target']).mean()),
                        'mean_requested_quantile':float(details['Requested Quantile' if 'Requested Quantile' in details else 'Applied Service Level'].mean())})
        for sku, group in details.groupby('SKU'):
            b = group['Baseline Shortage Cost'].sum() + group['Baseline Holding Cost'].sum()
            m = group['Model Shortage Cost'].sum() + group['Model Holding Cost'].sum()
            by_sku.append({'store':fold['store'],'holdout_start':fold['holdout_start'],'SKU':sku,
                           'baseline_cost':b,'model_cost':m,'model_minus_baseline':m-b,
                           'baseline_holding':group['Baseline Holding Cost'].sum(),
                           'baseline_shortage':group['Baseline Shortage Cost'].sum(),
                           'model_holding':group['Model Holding Cost'].sum(),
                           'model_shortage':group['Model Shortage Cost'].sum(),
                           'mean_sales':group['Scoring Demand'].mean(),
                           'mean_baseline_target':group['Cost-aware Baseline Target'].mean(),
                           'mean_model_target':group['Model Target'].mean()})
    results = pd.DataFrame(records)
    results.to_csv(args.samples / 'fold_summary.csv', index=False)
    pd.DataFrame(by_sku).sort_values('model_minus_baseline', ascending=False).to_csv(args.samples / 'sku_diagnostics.csv', index=False)
    print(results.to_string(index=False, float_format=lambda x: f'{x:.2f}'))
    print(f"\nTotals: baseline {results.baseline_cost.sum():.2f}, model {results.model_cost.sum():.2f}; engine SHA256 {run_info['engine_sha256']}")
    print('Observed sales, not latent demand; economic costs and inventory are assumed. Windows and store samples are not independent.')


if __name__ == '__main__':
    main()
