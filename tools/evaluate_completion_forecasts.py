"""Frozen chronological six-pattern comparison; no exposed22cases, no auto promotion.

Writes protocol before generating outcomes. All seeds/configuration are fixed;
calibration is fitted from its own earlier partition, never final-test labels.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys
import time

import numpy as np
import pandas as pd
import psutil

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.domain.schemas import CanonicalDataset,series_key
from stockzero.evaluation import evaluate_forecasts,point_metrics
from stockzero.forecasting.calibration import fit_quantile_adjustment
from stockzero.manifest import runtime_manifest

PATTERNS=('stable','seasonal','intermittent','declining','spikes','persistent')


def generated_dataset():
    dates=pd.date_range('2020-01-06',periods=241,freq='7D',tz='UTC');rows=[]
    for index,pattern in enumerate(PATTERNS):
        rng=np.random.default_rng(731829+index);t=np.arange(240)
        if pattern=='stable':values=rng.poisson(20,240)
        elif pattern=='seasonal':values=rng.poisson(np.maximum(1,20+14*np.sin(2*np.pi*t/52)))
        elif pattern=='intermittent':values=(rng.random(240)<.22)*rng.poisson(12,240)
        elif pattern=='declining':values=rng.poisson(35*np.exp(-t/85)+1)
        elif pattern=='spikes':values=rng.poisson(9,240)+(rng.random(240)<.04)*rng.poisson(60,240)
        else:
            values=np.empty(240,dtype=int);state=0
            for i in range(240):
                if rng.random()<.12:state=1-state
                values[i]=rng.poisson(5+25*state)
        for at,end,quantity in zip(dates[:-1],dates[1:],values):
            rows.append({'sku_id':pattern,'location_id':'synthetic','period_start':at.isoformat(),
                'period_end':end.isoformat(),'known_at':end.isoformat(),'frequency':'W',
                'fulfilled_sales':int(quantity),'coverage':True,'availability_state':'OBSERVED_AVAILABLE'})
    return CanonicalDataset(tables={'demand_periods':rows}),dates


def summarize(result):
    points=result['point_detail']
    metrics=point_metrics([r['actual'] for r in points],[r['point'] for r in points],
                         [np.nan if r['mase_scale'] is None else r['mase_scale'] for r in points]) if points else None
    h4=[r for r in result['detail'] if r['horizon']==4 and r['alpha']==.9]
    # Newsvendor diagnostic only: no inventory ledger/ordering timing/pack facts.
    cost=sum(9*max(0,r['actual_recorded_sales']-r['target'])+max(0,r['target']-r['actual_recorded_sales']) for r in h4)
    return {'point_metrics':metrics,'failures':result['failures'],'cumulative_p90_h4_rows':len(h4),
            'cumulative_p90_h4_coverage':float(np.mean([r['covered'] for r in h4])) if h4 else None,
            'cumulative_p90_h4_pinball':float(np.mean([r['pinball_loss'] for r in h4])) if h4 else None,
            'assumed_newsvendor_proxy_cost':cost if h4 else None,
            'proxy_cost_assumptions':'cu9/co1 synthetic cost units on cumulativeH4 target; not inventory policy savings',
            'per_series_horizon':result['point_summary'],'marginal_summary':result['marginal_summary'],
            'cumulative_summary':result['summary']}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--checkpoint',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'output/phase2_completion/forecast_comparison')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    methods=['empirical','last','mean4','ses','sba','tsb','seasonal','auto']
    if args.checkpoint:methods+=['tabicl_regression','tabicl_native','tabicl_direct']
    config={'seed':31415,'n_paths':128,'alphas':[.1,.5,.9,.95,.99],'lookback':104,'max_train_rows':512}
    if args.checkpoint:config.update(model_path=str(args.checkpoint.resolve()),estimators=4,cache=False,n_jobs=1,batch_size=1)
    protocol={'schema_version':'1.0','patterns':PATTERNS,'generator_seeds':[731829+i for i in range(len(PATTERNS))],
        'history_periods':240,'horizon':4,'frequency':'W','config':config,'methods':methods,
        'development_origins':[112,116],'calibration_origins':list(range(160,200,2)),
        'validation_origins':[212,216],'final_test_origins':[232,236],
        'candidate':'empirical marginal residual adjustment','candidate_fit_method':'empirical',
        'frozen_before_outcomes':True,'selection':'none; report all methods; no default promotion',
        'freshness':'Chronological holdout; resource/point-contract rerun after initial diagnostics, therefore regression evidence, not an untouched promotion test',
        'accuracy_guards':{'aggregate_mae_ratio_max':1.05,'per_pattern_mae_ratio_max':1.25,
                           'absolute_p90_coverage_error_max':.1},
        'promotion_requires':'independent policy-cost/service tests and adequate tail support; this experiment alone cannot promote',
        'generator_sha256':sha256(Path(__file__).read_bytes()).hexdigest(),
        'label_basis':'new independently generated observed uncensored integer demand; synthetic scenarios only'}
    frozen=args.output/'protocol.json'
    if frozen.exists() and json.loads(frozen.read_text())!=json.loads(json.dumps(protocol)):
        raise ValueError('FROZEN_PROTOCOL_CHANGED: use a new output directory before evaluating')
    frozen.write_text(json.dumps(protocol,indent=2))
    data,dates=generated_dataset();os.environ['HF_HUB_OFFLINE']='1'
    started=time.perf_counter();rss=psutil.Process();artifacts={};results={}
    # Only empirical candidate is calibrated. Neural methods remain unadjusted,
    # explicitly compared on the same final folds without selecting against them.
    for partition in ('development','calibration','validation'):
        origins=[dates[i].isoformat() for i in protocol[partition+'_origins']]
        evaluation=evaluate_forecasts(data,origins,4,{**config,'method':'empirical'},partition=partition,dataset_label='synthetic_six_patterns')
        (args.output/f'{partition}.json').write_text(json.dumps(evaluation,indent=2))
        if partition=='calibration':
            for sku in PATTERNS:
                subset={**evaluation,'marginal_detail':[r for r in evaluation['marginal_detail'] if r['sku_id']==sku]}
                artifacts[series_key(sku,'synthetic')]=fit_quantile_adjustment(subset,min_rows=20)
    origins=[dates[i].isoformat() for i in protocol['final_test_origins']]
    for method in methods+['empirical_adjusted']:
        model_config={**config,'method':method if method!='empirical_adjusted' else 'empirical'}
        if method=='empirical_adjusted':model_config['calibration_by_series']=artifacts
        method_start=time.perf_counter()
        evaluation=evaluate_forecasts(data,origins,4,model_config,partition='final_test',dataset_label='synthetic_six_patterns')
        (args.output/f'final_{method}.json').write_text(json.dumps(evaluation,indent=2))
        results[method]={**summarize(evaluation),'runtime_seconds':time.perf_counter()-method_start,
                         'rss_after_mib':rss.memory_info().rss/1024**2}
        print(method,results[method]['runtime_seconds'],results[method]['point_metrics'],flush=True)
    baseline=results['empirical'];candidate=results['empirical_adjusted'];checks={}
    if baseline['point_metrics'] and candidate['point_metrics']:
        checks['mae_ratio']=candidate['point_metrics']['mae']/baseline['point_metrics']['mae'] if baseline['point_metrics']['mae'] else None
    ratios=[]
    for pattern in PATTERNS:
        a=[r for r in candidate['per_series_horizon'] if r['sku_id']==pattern]
        b=[r for r in baseline['per_series_horizon'] if r['sku_id']==pattern]
        denominator=sum(r['mae'] for r in b)
        ratios.append({'pattern':pattern,'mae_ratio':sum(r['mae'] for r in a)/denominator if denominator else None})
    checks['per_pattern']=ratios
    report={'protocol':protocol,'results':results,'adjustment_guards':checks,
        'promotion':'NOT_PROMOTED: insufficient independent policy/tail evidence; final outcomes must not be retuned',
        'runtime_seconds':time.perf_counter()-started,'hardware':{'platform':platform.platform(),
            'cpu_count':psutil.cpu_count(),'physical_cores':psutil.cpu_count(logical=False),
            'machine_memory_mib':psutil.virtual_memory().total/1024**2},
        'manifest':runtime_manifest()}
    (args.output/'summary.json').write_text(json.dumps(report,indent=2))
    print('REPORT',args.output/'summary.json',flush=True)


if __name__=='__main__':main()
