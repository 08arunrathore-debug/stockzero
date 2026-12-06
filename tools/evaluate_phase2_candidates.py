"""Declared diagnostic on already exposed cases, not an independent test set."""
import argparse
import gc
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import time
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from stockzero.forecasting.baselines import block_paths
from stockzero.forecasting.transforms import CausalLogQuantileRegressor
from tools.evaluate_causal_scaling import target_summary,quantile_summary
from tools.retest_workbooks import monitor,digest


def child(job_path):
    job=json.loads(Path(job_path).read_text());old=json.loads(Path(job['previous_job']).read_text())
    for path,expected in job['code_hashes'].items():
        if digest(path)!=expected:raise ValueError('Experiment code changed')
    if digest(old['input'])!=old['identity']['input_sha256'] or digest(old['checkpoint'])!=old['identity']['checkpoint_sha256']:raise ValueError('Data/checkpoint changed')
    spec=importlib.util.spec_from_file_location('phase2_engine',ROOT/'2_stockzero_engine.py');engine=importlib.util.module_from_spec(spec);spec.loader.exec_module(engine)
    sales,econ=engine.load_workbook(old['input'],date_format=old['date_format'])
    dates=sorted(sales.week_date.unique());cutoff=pd.Timestamp(dates[-8])
    panel=engine.build_global_panel(sales,econ,stockout_mode='reported')
    train=panel[(panel.week_date>=dates[52])&(panel.week_date<cutoff)&~panel.suspected_stockout].copy()
    test=panel[(panel.week_date>=cutoff)&panel.actual_units.notna()].copy()
    prior=pd.read_csv(Path(old['output_dir'])/'RAW_forecasts.csv',dtype={'sku':str})
    if list(prior.sku)!=list(test.sku) or not np.array_equal(prior.recorded_sales.to_numpy(),test.actual_units.to_numpy()):raise ValueError('Paired rows changed')
    actual=prior.scoring_demand.to_numpy();cu=prior.shortage_coefficient.to_numpy();co=prior.holding_coefficient.to_numpy();ratios=cu/(cu+co)
    methods={};forecasts={}
    for method in ('empirical','mean4','last','ses','sba','tsb','seasonal'):
        started=time.perf_counter();targets=[];unavailable=0
        for row,alpha in zip(test.itertuples(),ratios):
            past=sales[(sales.sku==row.sku)&(sales.week_date<row.week_date)].sort_values('week_date')
            y=past.units_sold.to_numpy(float)
            if 'stockout' in past:y=np.where(past.stockout.to_numpy(bool),np.nan,y)
            try:paths,_,_=block_paths(y,1,method,n_paths=128);targets.append(float(np.quantile(paths[:,0],alpha,method='inverted_cdf')))
            except ValueError:targets.append(np.nan);unavailable+=1
        forecasts[method]=targets;methods[method]={**target_summary(actual,targets,cu,co),'unavailable':unavailable,'seconds':time.perf_counter()-started}
    from tabicl import TabICLRegressor
    model=CausalLogQuantileRegressor(TabICLRegressor(device='cpu',n_estimators=4,kv_cache=False,batch_size=1,model_path=old['checkpoint'],allow_auto_download=False,n_jobs=1,random_state=42),engine.FEATURES)
    started=time.perf_counter();engine.fit_demand_model(model,train,train.actual_units);q=engine.predict_quantiles(model,test)
    del model;gc.collect()
    targets=[engine.selected_quantile(values,float(alpha)) for values,alpha in zip(q,ratios)]
    forecasts['log_origin']=targets;methods['log_origin']={**target_summary(actual,targets,cu,co),**quantile_summary(actual,q,engine.ALPHAS),'seconds':time.perf_counter()-started}
    destination=Path(job['output']);destination.mkdir(parents=True,exist_ok=True)
    detail=prior[['sku','week','scoring_demand','recorded_sales','shortage_coefficient','holding_coefficient','normal_target','empirical_target']].copy()
    for method,values in forecasts.items():detail[method]=values
    detail.to_csv(destination/'targets.csv',index=False,float_format='%.17g')
    result={'workbook':old['workbook'],'group':old['group'],'currency':old['currency'],'rows':len(test),'methods':methods,
            'previous':json.loads((Path(old['output_dir'])/'metrics.json').read_text())['methods'],
            'identity':old['identity'],'code_hashes':job['code_hashes'],'note':'Reused diagnostic, no independent promotion evidence. Static weekly target loss is not purchase-policy profit.'}
    (destination/'metrics.json').write_text(json.dumps(result,indent=2,allow_nan=False));print(old['workbook'],methods['log_origin']['cost'],flush=True)


def main():
    p=argparse.ArgumentParser();p.add_argument('--child');p.add_argument('--prior',type=Path,default=ROOT/'output/improvement_20261206/weekly_scaling');p.add_argument('--output',type=Path,default=ROOT/'output/phase2_20261206/candidates');a=p.parse_args()
    if a.child:return child(a.child)
    a.output.mkdir(parents=True,exist_ok=True)
    paths=[ROOT/'2_stockzero_engine.py',ROOT/'causal_model_scaling.py',ROOT/'stockzero/forecasting/transforms.py',ROOT/'stockzero/forecasting/baselines.py',Path(__file__)]
    hashes={str(path):digest(path) for path in paths}
    protocol={'methods':['empirical','mean4','last','ses','sba','tsb','seasonal','log_origin'],'holdout':8,'cohorts':'All 22 previously exposed cases; no fresh holdout',
        'log_rule':'Scale with strictly earlier history, log1p quantity features/labels; inverse only quantiles. No caps. Offline checkpoint, four CPU estimators, sequential fits.',
        'promotion':'No automatic default change. Evaluate all methods independently; no per-case oracle winner routing.','code_hashes':hashes}
    (a.output/'protocol.json').write_text(json.dumps(protocol,indent=2));runs=[]
    for previous in sorted(a.prior.glob('*/job.json')):
        destination=a.output/previous.parent.name;destination.mkdir(exist_ok=True)
        job={'previous_job':str(previous),'output':str(destination),'code_hashes':hashes};path=destination/'job.json';path.write_text(json.dumps(job,indent=2))
        result=monitor([sys.executable,str(Path(__file__).resolve()),'--child',str(path)],destination/'run.log',1400,250)
        result['case']=previous.parent.name;runs.append(result)
        (a.output/'runs.json').write_text(json.dumps(runs,indent=2));print(json.dumps(result),flush=True)
        if result.get('return_code')!=0:raise RuntimeError('Candidate run failed; inspect bounded log')
    rows=[]
    for path in a.output.glob('*/metrics.json'):
        result=json.loads(path.read_text())
        for method,metrics in result['methods'].items():rows.append({'workbook':result['workbook'],'group':result['group'],'currency':result['currency'],'method':method,'cost':metrics['cost'],'rows':metrics['rows'],'coverage':metrics['coverage']})
    pd.DataFrame(rows).to_csv(a.output/'summary.csv',index=False)


if __name__=='__main__':main()
