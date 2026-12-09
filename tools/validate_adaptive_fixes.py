"""Frozen post-fix comparisons; all outcomes retained, no final-cohort tuning."""
import argparse
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import resource
import sys
import time

import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.domain.schemas import CanonicalDataset,timestamp
from stockzero.evaluation import evaluate_forecasts,point_metrics
from stockzero.forecasting import forecast
from stockzero.forecasting.calibration import fit_cumulative_adjustment
from stockzero.manifest import runtime_manifest
from stockzero.simulation import simulate
from stockzero.storage import read_json,write_json
from tools.prepare_freshretail_completion import normalized_sales_quanta
from tools.validate_independent_policy import make_dataset,BEGIN,HISTORY,SOURCE_SHA256,freeze_protocol,implementation_signature,policy_settings,simulation_settings

SEED=969120973
EXPOSED_STORES=(0,1,2,8,12,18,19,24,29,34,35,41,46,53,55,56,57,58,59,60,61)
REGIMES=('stable','seasonal','intermittent','level_shift','persistent','dependent_lead')
METHODS=('empirical','mean4','adaptive')
CONFIG={'n_paths':64,'lookback':52,'seed':193740,'season_period':13}


def protocol():
    return {'schema_version':'1.0','script_sha256':sha256(Path(__file__).read_bytes()).hexdigest(),
        'implementation':implementation_signature(),'seed':SEED,'methods':list(METHODS),
        'config':CONFIG,'regimes':list(REGIMES),'policy_replicates':4,'policy_weeks':16,
        'public_selection':'First2 product pairs at first20 distinct stores not in exposed-store exclusion list; IDs only, before outcomes',
        'public_excluded_stores':list(EXPOSED_STORES),
        'public_source_sha256':SOURCE_SHA256,'public_origins':[75,78,81,84,87],
        'calibration':'Separate synthetic partition, H4 disjoint origins96..236 step4; final240..272 step4; alpha0.9, no final refit',
        'neural':'Explicit offline CPU TabICLRegressor, estimators1/cachefalse/maxtrain128; stable and level_shift at156,160. Diagnostic small sample, not promotion.',
        'checkpoint_sha256':sha256((ROOT/'models/tabicl-regressor-v2-20260212.ckpt').read_bytes()).hexdigest(),
        'interpretation':'Previously exposed regime designs are development stresses with independent new seed. New stores are a fresh public comparison, not independent latent-demand/service evidence. No automatic default promotion.'}


def generated(regime,replicate,future=16,stream=1):
    rng=np.random.default_rng(np.random.SeedSequence([SEED,REGIMES.index(regime),replicate,stream]))
    size=HISTORY+future;t=np.arange(size)
    if regime=='stable':return rng.poisson(12,size)
    if regime=='seasonal':return rng.poisson(12+8*np.sin(2*np.pi*t/13),size)
    if regime=='intermittent':return (rng.random(size)<.18)*rng.poisson(18,size)
    if regime=='level_shift':return rng.poisson(np.where(t<HISTORY,12,24),size)
    state=0;values=[]
    for _ in t:
        if rng.random()<.1:state=1-state
        values.append(rng.poisson(4 if not state else 25))
    return np.asarray(values)


def policies():
    rows=[]
    for regime in REGIMES:
        for replicate in range(4):
            values=generated(regime,replicate);data=make_dataset(values,operational=True,dependent=regime=='dependent_lead')
            origin=BEGIN+timedelta(weeks=HISTORY)
            actual=[{'sku_id':'item','location_id':'store','period_start':(origin+timedelta(weeks=i)).isoformat(),
                'period_end':(origin+timedelta(weeks=i+1)).isoformat(),'frequency':'W','quantity':int(v)} for i,v in enumerate(values[HISTORY:])]
            for method in METHODS:
                policy=policy_settings()
                if regime!='dependent_lead':policy['confirmed_absence'].append('purchase_order_lines')
                config=simulation_settings();config['forecast']=CONFIG|{'method':method};config['fail_on_blocked']=False
                result=simulate(data,actual,policy,config)
                rows.append({'regime':regime,'replicate':replicate,'method':method,'cost':float(result['costs_by_currency']['USD']['total']),
                    'demand':result['demand'],'fulfilled':result['immediate_fulfillment'],'fill_rate':result['fill_rate'],
                    'blocked_decisions':sum(r['status']=='BLOCKED' for r in result['decisions']),
                    'conservation':result['conservation_passed'],'causal':all(timestamp(t['last_history_end'])<=timestamp(t['at']) for t in result['history_trace'])})
        print('POLICY',regime,flush=True)
    summary=[]
    for regime in REGIMES:
        for method in METHODS:
            selected=[r for r in rows if r['regime']==regime and r['method']==method]
            summary.append({'regime':regime,'method':method,'replicates':len(selected),'mean_assumed_USD_cost':float(np.mean([r['cost'] for r in selected])),
                'fill_rate':sum(r['fulfilled'] for r in selected)/sum(r['demand'] for r in selected),
                'blocked_decisions':sum(r['blocked_decisions'] for r in selected)})
    return {'summary':summary,'detail':rows,'scope':'Same cycle-service objective/rules/true demand for both baseline and adaptive; synthetic assumed costs, no verified savings'}


def objective_ablation():
    rows=[];origin=BEGIN+timedelta(weeks=HISTORY)
    for regime in ('stable','dependent_lead'):
        values=generated(regime,11,8,stream=3);data=make_dataset(values,operational=True,dependent=regime=='dependent_lead')
        actual=[{'sku_id':'item','location_id':'store','period_start':(origin+timedelta(weeks=i)).isoformat(),
            'period_end':(origin+timedelta(weeks=i+1)).isoformat(),'frequency':'W','quantity':int(v)} for i,v in enumerate(values[HISTORY:])]
        for method in ('mean4','adaptive'):
            for objective in ('cycle_service','fill_rate','expected_cost'):
                settings=policy_settings();settings['planning_paths']=8;settings['max_cost_candidates']=16
                if regime!='dependent_lead':settings['confirmed_absence'].append('purchase_order_lines')
                if objective=='fill_rate':settings['target_metric']='fill_rate'
                if objective=='expected_cost':
                    settings.update(target_metric='expected_cost',allocation_objective='expected_cost',service_target=None,
                        expected_costs={'item|store':{'currency':'USD','holding_per_period':'1','shortage_penalty':'9',
                            'include_purchase_cost':True,'cost_basis_confirmed':True,'salvage_per_unit':'.1','pipeline_value_per_unit':'.1'}})
                config=simulation_settings();config.update(horizon=4,fail_on_blocked=False,forecast=CONFIG|{'method':method})
                result=simulate(data,actual,settings,config)
                rows.append({'regime':regime,'method':method,'objective':objective,'assumed_cost':float(result['costs_by_currency']['USD']['total']),
                    'fill_rate':result['fill_rate'],'conservation':result['conservation_passed'],
                    'blocked_decisions':sum(d['status']=='BLOCKED' for d in result['decisions'])})
        if regime=='dependent_lead':
            for method in ('mean4','adaptive'):
                settings=policy_settings()|{'pipeline_delay_scenarios_days':[0,7],'pipeline_delays_confirmed':True,
                    'pipeline_delay_reason':'Frozen assumed possible one-week delay, not actual future receipt knowledge','pipeline_delay_known_at':origin.isoformat()}
                config=simulation_settings();config.update(fail_on_blocked=False,forecast=CONFIG|{'method':method})
                result=simulate(data,actual,settings,config)
                rows.append({'regime':regime,'method':method,'objective':'cycle_service_explicit_ETA_delays','assumed_cost':float(result['costs_by_currency']['USD']['total']),
                    'fill_rate':result['fill_rate'],'conservation':result['conservation_passed'],
                    'blocked_decisions':sum(d['status']=='BLOCKED' for d in result['decisions'])})
    return rows


def calibration():
    results=[]
    for regime in ('stable','persistent'):
        values=generated(regime,91,120,stream=4)
        rows=[]
        for i,v in enumerate(values):
            at=BEGIN+timedelta(weeks=i);rows.append({'sku_id':'item','location_id':'store','period_start':at.isoformat(),
                'period_end':(at+timedelta(weeks=1)).isoformat(),'known_at':(at+timedelta(weeks=1)).isoformat(),
                'frequency':'W','coverage':True,'availability_state':'OBSERVED_AVAILABLE','fulfilled_sales':int(v)})
        data=CanonicalDataset(tables={'demand_periods':rows});config=CONFIG|{'method':'adaptive'}
        cal=evaluate_forecasts(data,[BEGIN+timedelta(weeks=i) for i in range(96,237,4)],4,config,partition='calibration')
        artifact=fit_cumulative_adjustment(cal)
        origins=[BEGIN+timedelta(weeks=i) for i in range(240,273,4)]
        for label,cfg in (('raw',config),('corrected',config|{'calibration':artifact})):
            result=evaluate_forecasts(data,origins,4,cfg,partition='final_test')
            results.append({'regime':regime,'variant':label,'summary':result['summary'],
                'per_period_shift':artifact['per_period_shift'],'calibration_windows':artifact['disjoint_windows'],
                'known_by':artifact['known_by'],'first_final_origin':origins[0].isoformat(),
                'tail_support_warning':artifact['tail_support_warning']})
    return results


def new_public(source):
    import pyarrow.parquet as pq
    digest=sha256()
    with source.open('rb') as stream:
        for block in iter(lambda:stream.read(1024**2),b''):digest.update(block)
    if digest.hexdigest()!=SOURCE_SHA256:raise ValueError('PUBLIC_SOURCE_HASH_MISMATCH')
    selected=[];by_store={};seen=set()
    for batch in pq.ParquetFile(source).iter_batches(batch_size=10000,columns=['store_id','product_id']):
        for r in batch.to_pylist():
            store=r['store_id'];pair=(store,r['product_id'])
            if store in EXPOSED_STORES or pair in seen:continue
            seen.add(pair)
            if store not in by_store and len(by_store)<20:by_store[store]=0
            if store in by_store and by_store[store]<2:selected.append(pair);by_store[store]+=1
        if len(selected)==40:break
    if len(selected)!=40:raise ValueError('FROZEN_PUBLIC_COHORT_UNAVAILABLE')
    wanted=set(selected);records=[];raw=[]
    columns=['store_id','product_id','dt','sale_amount','stock_hour6_22_cnt']
    for batch in pq.ParquetFile(source).iter_batches(batch_size=10000,columns=columns):
        raw.extend(r for r in batch.to_pylist() if (r['store_id'],r['product_id']) in wanted)
        if len(raw)==3600:break
    from zoneinfo import ZoneInfo
    groups={pair:[] for pair in selected};origins=set()
    for r in raw:groups[(r['store_id'],r['product_id'])].append(r)
    for pair,items in groups.items():
        items.sort(key=lambda r:r['dt'])
        if len(items)!=90 or len({r['dt'] for r in items})!=90:raise ValueError('PUBLIC_SERIES_NOT_COMPLETE')
        dates=[timestamp(r['dt']).replace(tzinfo=ZoneInfo('Asia/Shanghai')) for r in items]
        if any(b-a!=timedelta(days=1) for a,b in zip(dates,dates[1:])):raise ValueError('PUBLIC_CALENDAR_GAP')
        for i,(r,at) in enumerate(zip(items,dates)):
            out=r['stock_hour6_22_cnt']
            if not isinstance(out,(int,float)) or not np.isfinite(out) or not 0<=out<=24:raise ValueError('PUBLIC_STOCKOUT_ANNOTATION_INVALID')
            records.append({'sku_id':str(pair[1]),'location_id':str(pair[0]),'period_start':at.isoformat(),
                'period_end':(at+timedelta(days=1)).isoformat(),'known_at':(at+timedelta(days=1)).isoformat(),
                'frequency':'D','business_timezone':'Asia/Shanghai','coverage':True,'fulfilled_sales':normalized_sales_quanta(r['sale_amount'],1_000_000),
                'availability_state':'OBSERVED_STOCKOUT' if out else 'OBSERVED_AVAILABLE'})
            if i in (75,78,81,84,87):origins.add(at)
    data=CanonicalDataset(tables={'demand_periods':records});result={}
    for method in (*METHODS,'ses'):
        evaluation=evaluate_forecasts(data,sorted(origins),3,CONFIG|{'method':method,'season_period':7},partition='final_test')
        metrics=point_metrics([r['actual'] for r in evaluation['point_detail']],[r['point'] for r in evaluation['point_detail']])
        for key in ('mae','bias','wape_denominator'):metrics[key]*=1e-6
        summary=deepcopy(evaluation['summary'])
        for r in summary:r['mean_pinball_loss']*=1e-6
        result[method]={'point':metrics,'cumulative':summary,'excluded':evaluation['excluded'],'failed_origins':len(evaluation['failures'])}
        print('PUBLIC',method,metrics['rows'],flush=True)
    return {'series':40,'stores':20,'rows':len(records),'masked_days':sum(r['availability_state']=='OBSERVED_STOCKOUT' for r in records),
        'source_sha256':SOURCE_SHA256,'cohort':selected,'units':'Original globally normalized sales units, not physical demand','methods':result}


def neural():
    results=[];checkpoint=ROOT/'models/tabicl-regressor-v2-20260212.ckpt'
    for regime in ('stable','level_shift'):
        values=generated(regime,301,16,stream=5)
        # Complete historical synthetic demand is observed here; this is a
        # forecast diagnostic, separate from own-sales closed-loop feedback.
        rows=[]
        for i,v in enumerate(values):
            at=BEGIN+timedelta(weeks=i);rows.append({'sku_id':'item','location_id':'store','period_start':at.isoformat(),
                'period_end':(at+timedelta(weeks=1)).isoformat(),'known_at':(at+timedelta(weeks=1)).isoformat(),
                'frequency':'W','fulfilled_sales':int(v),'coverage':True,'availability_state':'OBSERVED_AVAILABLE'})
        data=CanonicalDataset(tables={'demand_periods':rows})
        for method in (*METHODS,'tabicl_regression'):
            cfg=CONFIG|{'method':method}
            if method=='tabicl_regression':cfg.update(model_path=str(checkpoint),estimators=1,cache=False,n_jobs=1,batch_size=1,max_train_rows=128)
            tick=time.perf_counter()
            evaluation=evaluate_forecasts(data,[BEGIN+timedelta(weeks=i) for i in (156,160)],4,cfg,partition='final_test')
            points=evaluation['point_detail']
            results.append({'regime':regime,'method':method,'seconds':time.perf_counter()-tick,
                'point':point_metrics([r['actual'] for r in points],[r['point'] for r in points]) if points else None,
                'cumulative':evaluation['summary'],'failures':evaluation['failures'],
                'scope':'Only2 origins/8 point labels per regime; real CPU checkpoint diagnostic, not superiority/calibration proof'})
    return results


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=ROOT/'output/adaptive_fixes_v5');p.add_argument('--source',type=Path,default=ROOT/'data/freshretail_completion/train.parquet')
    p.add_argument('--stage',choices=['all','policy','objectives','calibration','public','neural'],default='all');a=p.parse_args()
    spec=protocol();protocol_id=freeze_protocol(a.output,spec);started=time.perf_counter();report={'protocol_sha256':protocol_id,'stages':{}}
    for name,run in [('policy',policies),('objectives',objective_ablation),('calibration',calibration),('public',lambda:new_public(a.source)),('neural',neural)]:
        if a.stage not in ('all',name):continue
        if implementation_signature()!=spec['implementation']:raise ValueError('IMPLEMENTATION_CHANGED')
        tick=time.perf_counter();result=run()
        if implementation_signature()!=spec['implementation']:raise ValueError('IMPLEMENTATION_CHANGED')
        target=a.output/(name+'.json');write_json(target,result)
        report['stages'][name]={'seconds':time.perf_counter()-tick,'sha256':sha256(target.read_bytes()).hexdigest()}
        write_json(a.output/('run_'+a.stage+'.json'),report)
    report.update(seconds=time.perf_counter()-started,peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
    write_json(a.output/('run_'+a.stage+'.json'),report);print('DONE',report['seconds'],report['peak_rss_mib'],flush=True)


if __name__=='__main__':main()
