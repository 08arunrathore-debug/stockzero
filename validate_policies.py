"""Evaluate rolling calibration and periodic-review policies on synthetic truth.

Diagnostic only: replays historical sales features; simulated stockouts do not feed
back into subsequent model features. Calibration uses only the eight weeks before
each holdout and an unadjusted model fitted before that calibration period.
"""
import argparse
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


def run(path, model_path, output):
    sales, econ = engine.load_workbook(path, date_format='mdy')
    truth = pd.read_csv(Path(path).with_name(Path(path).stem + '_ground_truth.csv'), parse_dates=['week_date'])
    dates = pd.DatetimeIndex(sorted(sales.week_date.unique()))
    panel = engine.build_global_panel(sales, econ)
    panel = panel.merge(truth[['sku','week_date','true_demand']], on=['sku','week_date'], validate='one_to_one')
    results = []
    for offset in (16,8,0):
        end = len(dates)-offset
        cutoff = dates[end-8]
        calibration_start = dates[end-16]
        train_panel = engine.build_global_panel(sales[sales.week_date < calibration_start], econ)
        train = train_panel[(train_panel.week_date >= dates[52]) & ~train_panel.suspected_stockout]
        calib = panel[(panel.week_date >= calibration_start) & (panel.week_date < cutoff)].copy()
        test = panel[(panel.week_date >= cutoff) & (panel.week_date < dates[end-1]+pd.Timedelta(weeks=1))].copy()
        if train.empty or calib.empty or test.empty: raise ValueError('Insufficient observations for calibration and holdout')
        reg = TabICLRegressor(device='cpu',n_estimators=4,kv_cache='repr',model_path=model_path,allow_auto_download=False)
        reg.fit(train[engine.FEATURES],train.actual_units)
        q_cal = np.maximum(0, np.asarray(reg.predict(calib[engine.FEATURES],output_type='quantiles',alphas=engine.ALPHAS.tolist())))
        q_test = np.maximum(0, np.asarray(reg.predict(test[engine.FEATURES],output_type='quantiles',alphas=engine.ALPHAS.tolist())))
        # Global empirical residual adjustment, fitted exclusively on prior weeks.
        offsets = np.array([np.quantile(calib.true_demand.to_numpy()-q_cal[:,i],alpha) for i,alpha in enumerate(engine.ALPHAS)])
        adjusted = np.maximum.accumulate(np.maximum(0,q_test+offsets),axis=1)
        calibration = {}
        for alpha in (.5,.9,.95):
            i = int(np.flatnonzero(engine.ALPHAS==alpha)[0])
            calibration[str(alpha)] = {'raw_coverage':float(np.mean(test.true_demand.to_numpy() <= q_test[:,i])),
                                       'adjusted_coverage':float(np.mean(test.true_demand.to_numpy() <= adjusted[:,i]))}
        cr = (test.Unit_Margin_Stockout_Cost/(test.Unit_Margin_Stockout_Cost+test.Weekly_Holding_Cost)).clip(engine.ALPHAS[0],engine.ALPHAS[-1]).to_numpy()
        opt = np.array([np.interp(c,engine.ALPHAS,q) for c,q in zip(cr,q_test)])
        test['q50'] = q_test[:,engine.MEDIAN_INDEX]; test['qopt'] = opt; test['ratio'] = cr
        test['model_lead'] = np.maximum(0, test.q50 * test.Lead_Time_Weeks + (test.qopt-test.q50)*np.sqrt(test.Lead_Time_Weeks))
        horizon = test.Lead_Time_Weeks+1
        test['model_review'] = np.maximum(0, test.q50 * horizon + (test.qopt-test.q50)*np.sqrt(horizon))
        sales_by_sku = {s:g.sort_values('week_date') for s,g in sales.groupby('sku')}
        base=[]
        for row in test.itertuples():
            hist=sales_by_sku[row.sku]; hist=hist[hist.week_date<row.week_date].units_sold.tail(4)
            one=engine.safety_stock_target(hist,row.ratio)
            base.append(engine.protection_target(hist.mean(),one,row.Lead_Time_Weeks+1))
        test['baseline_review'] = base
        totals = {key:{'cost':0., 'demand':0., 'immediate_fulfilled':0., 'new_backorders':0., 'ending_backorders':0., 'ending_on_hand':0., 'ordered':0.} for key in ('model_lead','model_review','baseline_review')}
        for sku, group in test.groupby('sku'):
            group=group.sort_values('week_date'); rows=[]
            for row in group.itertuples():
                rows.append({'week':str(row.week_date.date()),'lead_weeks':int(row.Lead_Time_Weeks),'on_hand':float(row.On_Hand_Stock),'demand':float(row.true_demand),'unit_margin':float(row.Unit_Margin_Stockout_Cost),'holding_cost':float(row.Weekly_Holding_Cost),'model_lead':float(row.model_lead),'model_review':float(row.model_review),'baseline_review':float(row.baseline_review)})
            for policy in totals:
                ledger=simulate_inventory(rows,policy); out=totals[policy]
                for key in ('cost','demand','new_backorders'):
                    out[key]+=sum(x[key] for x in ledger)
                out['immediate_fulfilled'] += sum(x['fulfilled'] for x in ledger)
                out['ordered'] += sum(x['ordered'] for x in ledger)
                out['ending_backorders'] += ledger[-1]['backorders']; out['ending_on_hand'] += ledger[-1]['on_hand']
        for v in totals.values(): v['fill_rate']=v['immediate_fulfilled']/v['demand'] if v['demand'] else None
        results.append({'holdout_start':str(cutoff.date()),'holdout_end':str(dates[end-1].date()),'calibration_start':str(calibration_start.date()),'training_rows':len(train),'calibration_rows':len(calib),'test_rows':len(test),'calibration':calibration,'policy_simulation':totals})
        print(json.dumps(results[-1],indent=2),flush=True)
        del reg
    Path(output).write_text(json.dumps({'assumptions':'Weekly review; initial on-hand from economics, zero initial pipeline/backlog; backorders filled before new demand; lost-margin charged once for newly unmet demand; holding charged on end-of-week stock; no terminal liquidation; historical sales features are replayed and do not reflect simulated stockouts.', 'windows':results},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--workbook',default='data/messy_sales_export.xlsx'); p.add_argument('--model-path',default='models/tabicl-regressor-v2-20260212.ckpt'); p.add_argument('--output',default='output/policy_validation.json'); a=p.parse_args(); run(a.workbook,a.model_path,a.output)
