"""Evaluate an experimental prior-only choice of model or cost-aware baseline.

Each M5 sample was selected using data before its final holdout. A model is fit
before a separate preceding calibration period, and model versus baseline is
selected using only that period. Final holdout rows come from the independently
run engine. This is a diagnostic, not a live policy or proof of savings.
"""
import argparse
import gc
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from tabicl import TabICLRegressor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('stockzero_engine', ROOT / '2_stockzero_engine.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''): h.update(block)
    return h.hexdigest()


def choose_policy(calibration_costs, valid_rows, valid_weeks, min_rows=80, min_weeks=4):
    """Rule fixed before the final holdout; prefer baseline on ties or too little data."""
    if valid_rows < min_rows or valid_weeks < min_weeks:
        return 'baseline', 'insufficient clean calibration observations'
    return ('model', 'lower prior-period model cost') if calibration_costs['model'] < calibration_costs['baseline'] else ('baseline', 'baseline no worse in prior period')


def run_fold(sample, precal, final_po, model_path, calibration_weeks=8, estimators=4):
    sales, _ = engine.load_workbook(sample)
    econ = pd.read_csv(precal, dtype={'SKU':str})
    econ = econ[['SKU','Unit_Cost','Unit_Margin_Stockout_Cost','Weekly_Holding_Cost','Lead_Time_Weeks','On_Hand_Stock']]
    if econ.duplicated('SKU').any() or set(econ.SKU) != set(sales.sku):
        raise ValueError('Pre-calibration economics must match each SKU exactly')
    values = econ.drop(columns='SKU').to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any() or ((econ.Unit_Margin_Stockout_Cost+econ.Weekly_Holding_Cost)<=0).any():
        raise ValueError('Invalid pre-calibration economics')
    weeks = pd.DatetimeIndex(sorted(sales.week_date.unique()))
    if len(weeks)<53+2*calibration_weeks: raise ValueError('Not enough prior weeks')
    calibration_start, holdout_start = weeks[-2*calibration_weeks], weeks[-calibration_weeks]
    prior = sales[sales.week_date<calibration_start]
    known_before_test = sales[sales.week_date<holdout_start]
    train_panel = engine.build_global_panel(prior, econ)
    train = train_panel[(train_panel.week_date>=weeks[52]) & ~train_panel.suspected_stockout]
    known_panel = engine.build_global_panel(known_before_test, econ)
    cal = known_panel[known_panel.week_date>=calibration_start].copy()
    clean = ~cal.suspected_stockout
    if train.empty or cal.empty: raise ValueError('Training or calibration empty')
    reg = TabICLRegressor(device='cpu',n_estimators=estimators,kv_cache='repr',model_path=str(model_path),allow_auto_download=False)
    reg.fit(train[engine.FEATURES], train.actual_units)
    quantiles = np.maximum(0,np.asarray(reg.predict(cal[engine.FEATURES],output_type='quantiles',alphas=engine.ALPHAS.tolist())))
    ratio=(cal.Unit_Margin_Stockout_Cost/(cal.Unit_Margin_Stockout_Cost+cal.Weekly_Holding_Cost)).clip(engine.ALPHAS[0],engine.ALPHAS[-1]).to_numpy()
    model=np.array([np.interp(r,engine.ALPHAS,q) for r,q in zip(ratio,quantiles)])
    by_sku={sku:frame.sort_values('week_date') for sku,frame in known_before_test.groupby('sku')}
    baseline=[]
    for row,r in zip(cal.itertuples(),ratio):
        hist=by_sku[row.sku]; hist=hist[hist.week_date<row.week_date].units_sold.tail(4)
        baseline.append(engine.safety_stock_target(hist,r))
    actual=cal.actual_units.to_numpy(float); cu=cal.Unit_Margin_Stockout_Cost.to_numpy(float); co=cal.Weekly_Holding_Cost.to_numpy(float); mask=clean.to_numpy()
    costs={'baseline':engine.compute_inventory_cost(actual[mask],np.asarray(baseline)[mask],cu[mask],co[mask]),
           'model':engine.compute_inventory_cost(actual[mask],model[mask],cu[mask],co[mask])}
    n_weeks=int(cal.loc[clean,'week_date'].nunique())
    selected,reason=choose_policy(costs,int(mask.sum()),valid_weeks=n_weeks)
    # The untouched test is already produced by a separate full pre-holdout fit.
    detail=pd.read_excel(final_po,sheet_name='Backtest_Detail')
    if len(detail) != len(econ)*calibration_weeks or pd.to_datetime(detail['Week']).min()!=holdout_start:
        raise ValueError('Final detail does not match expected holdout')
    final={'baseline':float(detail['Baseline Shortage Cost'].sum()+detail['Baseline Holding Cost'].sum()),
           'model':float(detail['Model Shortage Cost'].sum()+detail['Model Holding Cost'].sum())}
    # An exploratory per-SKU selector: require all eight observed clean weeks;
    # otherwise use the cost-aware baseline. This is not enabled in the product.
    sku_choices={}
    baseline_array=np.asarray(baseline)
    for sku in sorted(cal.sku.unique()):
        sku_mask=(cal.sku.to_numpy()==sku) & mask
        sku_costs={'baseline':engine.compute_inventory_cost(actual[sku_mask],baseline_array[sku_mask],cu[sku_mask],co[sku_mask]),
                   'model':engine.compute_inventory_cost(actual[sku_mask],model[sku_mask],cu[sku_mask],co[sku_mask])}
        sku_choice,sku_reason=choose_policy(sku_costs,int(sku_mask.sum()),int(cal.loc[sku_mask,'week_date'].nunique()),min_rows=calibration_weeks,min_weeks=calibration_weeks)
        sku_choices[sku]={'selected':sku_choice, 'reason':sku_reason, 'calibration_costs':sku_costs}
    detail['SKU']=detail['SKU'].astype(str)
    if set(detail['SKU']) != set(sku_choices): raise ValueError('Holdout and calibration SKU sets differ')
    per_sku_final=0.0
    for sku,group in detail.groupby('SKU'):
        selected_sku=sku_choices[sku]['selected']
        prefix='Model' if selected_sku=='model' else 'Baseline'
        sku_cost=float(group[f'{prefix} Shortage Cost'].sum()+group[f'{prefix} Holding Cost'].sum())
        sku_choices[sku]['holdout_selected_cost']=sku_cost
        per_sku_final += sku_cost
    del reg; gc.collect()
    return {'sample':Path(sample).name,'training_end':str((calibration_start-pd.Timedelta(weeks=1)).date()),
            'calibration_start':str(calibration_start.date()),'holdout_start':str(holdout_start.date()),
            'calibration_rows':len(cal),'clean_calibration_rows':int(mask.sum()),'clean_calibration_weeks':n_weeks,
            'prior_simulated_costs':costs,'selected':selected,'selection_reason':reason,
            'holdout_simulated_costs':final,'selected_holdout_cost':final[selected], 'per_sku_selected_holdout_cost':per_sku_final, 'per_sku_choices':sku_choices,
            'warnings':'Selection is pooled, not per SKU. Stockout flags are inferred and incomplete. Pre-calibration prices use only earlier weeks, but SKU cohort was selected using all history before the final holdout, including calibration. Both periods are observed sales with assumed fixed economics; no real savings are established.'}


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--base',type=Path,default=ROOT/'output/m5_expanded'); parser.add_argument('--model-path',type=Path,default=ROOT/'models/tabicl-regressor-v2-20260212.ckpt'); parser.add_argument('--output',type=Path,default=ROOT/'output/m5_expanded/prior_selection'); args=parser.parse_args()
    manifest=json.loads((args.base/'manifest.json').read_text()); args.output.mkdir(parents=True,exist_ok=True)
    engine_hash=file_hash(ROOT/'2_stockzero_engine.py'); model_hash=file_hash(args.model_path); results=[]
    for fold in manifest['folds']:
        if file_hash(ROOT/'2_stockzero_engine.py') != engine_hash or file_hash(args.model_path) != model_hash:
            raise RuntimeError('Engine or checkpoint changed during the experiment')
        sample=args.base/fold['workbook']; stem=sample.stem
        out=run_fold(sample,args.base/'precalibration'/f'{stem}_precalibration_economics.csv',args.base/'results'/f'{stem}_po.xlsx',args.model_path)
        (args.output/f'{stem}.json').write_text(json.dumps(out,indent=2)); results.append(out)
        print(f"{stem}: selected {out['selected']}; holdout baseline={out['holdout_simulated_costs']['baseline']:.2f}, model={out['holdout_simulated_costs']['model']:.2f}",flush=True)
    payload={'engine_sha256':engine_hash,'checkpoint_sha256':model_hash,'folds':results}
    (args.output/'results.json').write_text(json.dumps(payload,indent=2))

if __name__=='__main__': main()
