"""Frozen independent synthetic candidate trial; no automatic default promotion."""
import argparse,json,hashlib,time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from stockzero.forecasting.baselines import point_forecast,block_paths

METHODS=('empirical','mean4','ensemble','tsb','damped','robust_ses','causal_blend')
REGIMES=('stable','seasonal','intermittent','lumpy','upshift','downshift','outliers','promotion','cold_start')

def run(destination):
    out=Path(destination);out.mkdir(parents=True,exist_ok=True)
    protocol={'seed':2026121702,'regimes':REGIMES,'replications':3,'development_end':64,
              'calibration_end':96,'origins':{'development':[40,48,56],'calibration':[72,80,88],'final':[104,112,120]},'horizon':4,
              'methods':METHODS,'default':'empirical',
              'promotion':{'cost_improvement_fraction':.05,'mae_no_worse':True,
                           'worst_regime_cost_increase_max_fraction':.1},
              'trial':'Expanded fixed-candidate metrics on new seed after initial diagnostic; prior trial retained, no tuning.',
              'cost_scope':'Single protection-period shortage/overage proxy, not a full rolling operating-cost ledger.',
              'cost_assumptions':{'shortage_per_unit':9,'overage_per_unit':1},
              'limitations':['Synthetic assumed costs; no customer savings.',
                              'Overlapping historical residuals are not independent calibration evidence.',
                              'Final evaluation does not tune parameters; no automatic default changes.']}
    encoded=json.dumps(protocol,sort_keys=True).encode();(out/'protocol.json').write_bytes(encoded)
    started=time.perf_counter();rows=[]
    for ri,regime in enumerate(REGIMES):
      for rep in range(3):
        rng=np.random.default_rng(protocol['seed']+ri*100+rep);t=np.arange(128)
        y=np.maximum(0,rng.normal(20,3,128))
        if regime=='seasonal':y=np.maximum(0,y+12*np.sin(2*np.pi*t/12))
        if regime=='intermittent':y=rng.binomial(1,.15,128)*rng.poisson(12,128)
        if regime=='lumpy':y=rng.binomial(1,.12,128)*rng.lognormal(3,1,128)
        if regime=='upshift':y[88:]*=2.5
        if regime=='downshift':y[88:]*=.25
        if regime=='outliers':y[::17]*=12
        if regime=='promotion':y[(t%24)<3]*=4
        for partition,origins in protocol['origins'].items():
         for origin in origins:
           history=y[:origin] if regime!='cold_start' else y[origin-8:origin]
           actual=y[origin:origin+4];total=float(actual.sum())
           for method in METHODS:
             try:
               paths,kind,support=block_paths(history,4,method,lookback=24,season=12)
               point=paths.mean(axis=0) if method=='empirical' else point_forecast(history,4,method,season=12)
               cumulative=paths.sum(axis=1);quantiles={str(a):float(np.quantile(cumulative,a,method='inverted_cdf')) for a in (.5,.75,.9,.95,.99)}
               target=quantiles['0.9'];short=max(0,total-target);over=max(0,target-total)
               scale=float(np.mean(np.abs(np.diff(history)))) if len(history)>1 else 0
               mae=float(np.mean(np.abs(actual-point)))
               rows.append({'partition':partition,'regime':regime,'replication':rep,'origin':origin,'method':method,
                 'mae':mae,'squared_error_mean':float(np.mean((actual-point)**2)),'target':target,'bias':float(np.mean(point-actual)),
                 'mase':mae/scale if scale>0 else None,
                 'wape_numerator':float(np.abs(actual-point).sum()),'actual_total':total,
                 'pinball':{str(a):max(a*(total-q),(a-1)*(total-q)) for a,q in ((float(k),v) for k,v in quantiles.items())},
                 'covered':{k:total<=v for k,v in quantiles.items()},'shortage_units':short,'overage_units':over,
                 'cost':9*short+over,'fill_rate':1-short/total if total else None,
                 'path_support':support,'path_method':kind})
             except ValueError as exc:rows.append({'partition':partition,'regime':regime,'replication':rep,'origin':origin,'method':method,'ineligible':str(exc)})
    summary={}
    for method in METHODS:
      valid=[r for r in rows if r['method']==method and r['partition']=='final' and 'cost'in r]
      summary[method]={'eligible':len(valid),'mae':float(np.mean([r['mae'] for r in valid])),
        'rmse':float(np.sqrt(np.mean([r['squared_error_mean'] for r in valid]))),
        'mean_bias':float(np.mean([r['bias'] for r in valid])),
        'mean_shortage_cost':float(np.mean([9*r['shortage_units'] for r in valid])),
        'mean_overage_cost':float(np.mean([r['overage_units'] for r in valid])),
        'aggregate_fill_rate':1-sum(r['shortage_units'] for r in valid)/sum(r['actual_total'] for r in valid),
        'mean_cost':float(np.mean([r['cost'] for r in valid])),
        'wape':sum(r['wape_numerator'] for r in valid)/sum(r['actual_total'] for r in valid),
        'coverage':{str(a):float(np.mean([r['covered'][str(a)] for r in valid])) for a in (.5,.75,.9,.95,.99)},
        'regime_cost':{g:float(np.mean([r['cost'] for r in valid if r['regime']==g])) for g in REGIMES}}
    baseline=summary['empirical']
    for method,v in summary.items():
      v['promotion_gate_passed']=bool(method!='empirical' and v['eligible']==baseline['eligible'] and
        v['mean_cost']<=.95*baseline['mean_cost'] and v['mae']<=baseline['mae'] and
        all(v['regime_cost'][g]<=1.1*baseline['regime_cost'][g] for g in REGIMES))
    result={'protocol_sha256':hashlib.sha256(encoded).hexdigest(),'seconds':time.perf_counter()-started,
      'summary':summary,'rows':rows,'default_changed':False}
    (out/'results.json').write_text(json.dumps(result,indent=2,allow_nan=False));print(json.dumps({'summary':summary,'seconds':result['seconds']}))
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);run(parser.parse_args().output)
