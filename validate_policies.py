"""Replay direct cumulative-demand policies against synthetic true demand.

Historical recorded sales features are replayed; simulated inventory does not
feed back into them. Quantile adjustment is an oracle synthetic calibration
experiment only: it uses saved uncensored true demand and is never applied to
an order policy. No multi-period optimality or conformal coverage is claimed.
"""
import argparse
import gc
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
from tabicl import TabICLRegressor
from inventory_simulation import simulate_inventory

spec = importlib.util.spec_from_file_location('stockzero_engine', Path(__file__).with_name('2_stockzero_engine.py'))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


def _regressor(model_path):
    return TabICLRegressor(device='cpu', n_estimators=4, kv_cache='repr',
                          model_path=model_path, allow_auto_download=False,batch_size=1)


def run(path, model_path, output):
    sales, econ = engine.load_workbook(path, date_format='mdy')
    truth = pd.read_csv(Path(path).with_name(Path(path).stem + '_ground_truth.csv'), parse_dates=['week_date'])
    dates = pd.DatetimeIndex(sorted(sales.week_date.unique()))
    panel = engine.build_global_panel(sales, econ)
    panel = panel.merge(truth[['sku','week_date','true_demand']], on=['sku','week_date'], validate='one_to_one')
    results = []
    for offset in (16, 8, 0):
        end = len(dates)-offset
        if end < 69:
            raise ValueError('Need 53 training weeks plus calibration and test windows')
        cutoff = dates[end-8]
        calibration_start = dates[end-16]
        calibration_train_panel = engine.build_global_panel(sales[sales.week_date < calibration_start], econ)
        calibration_train = engine.cumulative_training_frame(calibration_train_panel, 1, dates[52])
        calib = panel[(panel.week_date >= calibration_start) & (panel.week_date < cutoff)].copy()
        test = panel[(panel.week_date >= cutoff) & (panel.week_date <= dates[end-1])].copy()
        if calibration_train.empty or calib.empty or test.empty:
            raise ValueError('Insufficient observations for calibration and holdout')
        reg = _regressor(model_path)
        try:
            reg.fit(calibration_train[engine.FEATURES], calibration_train.cumulative_demand)
            q_cal = engine.predict_quantiles(reg, calib)
            q_test = engine.predict_quantiles(reg, test)
        finally:
            del reg
            gc.collect()
        # This oracle experiment has uncensored synthetic truth unavailable in
        # production; it is deliberately kept out of all replenishment targets.
        offsets_q = np.array([np.quantile(calib.true_demand.to_numpy()-q_cal[:,i], alpha)
                              for i, alpha in enumerate(engine.ALPHAS)])
        adjusted = np.maximum.accumulate(np.maximum(0, q_test+offsets_q), axis=1)
        calibration = {}
        for alpha in (.5, .9, .95):
            index = int(np.flatnonzero(engine.ALPHAS == alpha)[0])
            calibration[str(alpha)] = {
                'raw_coverage':float(np.mean(test.true_demand.to_numpy() <= q_test[:,index])),
                'oracle_adjusted_coverage':float(np.mean(test.true_demand.to_numpy() <= adjusted[:,index])),
            }
        # Every cumulative label ends before the final test cutoff. In
        # particular, an origin before cutoff cannot include a holdout week.
        train_panel = engine.build_global_panel(sales[sales.week_date < cutoff], econ)
        horizons = sorted(set(test.Lead_Time_Weeks.astype(int)) |
                          set((test.Lead_Time_Weeks+1).astype(int)))
        test['model_lead'] = np.nan
        test['model_review'] = np.nan
        test['ratio'] = (test.Unit_Margin_Stockout_Cost /
                         (test.Unit_Margin_Stockout_Cost+test.Weekly_Holding_Cost))
        training = {}
        for horizon in horizons:
            train = engine.cumulative_training_frame(train_panel, int(horizon), dates[52])
            if train.empty:
                raise ValueError(f'No complete pre-cutoff labels for horizon {horizon}')
            reg = _regressor(model_path)
            try:
                reg.fit(train[engine.FEATURES], train.cumulative_demand)
                quantiles = engine.predict_quantiles(reg, test)
            finally:
                del reg
                gc.collect()
            targets = np.array([engine.selected_quantile(row,ratio)
                                for ratio, row in zip(test.ratio, quantiles)])
            lead_mask = test.Lead_Time_Weeks.eq(horizon)
            review_mask = (test.Lead_Time_Weeks+1).eq(horizon)
            test.loc[lead_mask, 'model_lead'] = targets[lead_mask.to_numpy()]
            test.loc[review_mask, 'model_review'] = targets[review_mask.to_numpy()]
            training[str(horizon)] = {
                'rows':len(train),
                'latest_label_end':str((train.week_date.max()+pd.Timedelta(weeks=int(horizon)-1)).date()),
            }
        sales_by_sku = {sku:group.sort_values('week_date') for sku, group in sales.groupby('sku')}
        baseline = []
        for row in test.itertuples():
            history = sales_by_sku[row.sku]
            history = history[history.week_date < row.week_date]
            flags = history.stockout.to_numpy() if 'stockout' in history else None
            estimate = engine.empirical_cumulative_policy(history.units_sold.to_numpy(),
                int(row.Lead_Time_Weeks)+1, float(row.ratio), censored=flags)
            if estimate['target'] is None:
                raise ValueError(f'No complete empirical history for {row.sku}')
            baseline.append(estimate['target'])
        test['baseline_review'] = baseline
        policies = ('model_lead', 'model_review', 'baseline_review')
        totals = {key:{'cost':0., 'demand':0., 'immediate_fulfilled':0.,
                       'lost_sales':0., 'ending_on_hand':0., 'ordered':0.}
                  for key in policies}
        for _, group in test.groupby('sku'):
            rows = []
            for row in group.sort_values('week_date').itertuples():
                values = {'week':str(row.week_date.date()), 'lead_weeks':int(row.Lead_Time_Weeks),
                          'on_hand':float(row.On_Hand_Stock), 'demand':float(row.true_demand),
                          'unit_margin':float(row.Unit_Margin_Stockout_Cost),
                          'holding_cost':float(row.Weekly_Holding_Cost)}
                values.update({policy:float(getattr(row, policy)) for policy in policies})
                rows.append(values)
            for policy in policies:
                ledger = simulate_inventory(rows, policy, shortage_mode='lost_sales')
                out = totals[policy]
                for key in ('cost', 'demand', 'lost_sales', 'ordered'):
                    out[key] += sum(entry[key] for entry in ledger)
                out['immediate_fulfilled'] += sum(entry['fulfilled'] for entry in ledger)
                out['ending_on_hand'] += ledger[-1]['on_hand']
        for value in totals.values():
            value['fill_rate'] = value['immediate_fulfilled']/value['demand'] if value['demand'] else None
        results.append({'holdout_start':str(cutoff.date()), 'holdout_end':str(dates[end-1].date()),
                        'calibration_start':str(calibration_start.date()),
                        'oracle_calibration_training_rows':len(calibration_train),
                        'calibration_rows':len(calib), 'test_rows':len(test),
                        'oracle_calibration_diagnostic':calibration,
                        'direct_horizon_training':training, 'policy_simulation':totals})
        print(json.dumps(results[-1], indent=2), flush=True)
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps({
        'assumptions':'Weekly review before demand; orders arrive at start of t+lead weeks; '
                      'lost-sales mode with zero initial pipeline and no backlog; initial on-hand from economics; '
                      'lost-unit margin proxy charged once, holding charged on ending stock, no terminal liquidation; '
                      'direct cumulative horizon models and empirical consecutive-block comparator; '
                      'single-period critical ratio is not proven optimal for this multi-period lost-sales system; '
                      'historical sales features are replayed and do not reflect simulated stockouts. '
                      'Oracle calibration uses synthetic uncensored truth, is not a production conformal '
                      'guarantee, and is not applied to policies.',
        'windows':results}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--workbook', default='data/messy_sales_export.xlsx')
    parser.add_argument('--model-path', default='models/tabicl-regressor-v2-20260212.ckpt')
    parser.add_argument('--output', default='output/policy_validation.json')
    args = parser.parse_args()
    run(args.workbook, args.model_path, args.output)
