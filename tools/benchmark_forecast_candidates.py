"""Frozen new synthetic rolling-origin candidate study; no automatic promotion."""
import argparse
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import json
from pathlib import Path
import resource
import sys
import time
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.domain.schemas import CanonicalDataset
from stockzero.evaluation import evaluate_forecasts,point_metrics
from stockzero.manifest import runtime_manifest

METHODS=('empirical','last','mean4','ses','adaptive','holt','damped','ensemble','sba','tsb','seasonal')
REGIMES=('stable','seasonal','intermittent','erratic','lumpy','declining','increase','decrease','persistent')
SEED=2026121204
CONFIG={'alphas':[.5,.75,.9,.95,.99],'lookback':52,'season_period':13,'n_paths':64,'seed':1873}


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    source={str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'stockzero').rglob('*.py'))}
    protocol={'seed':SEED,'methods':METHODS,'regimes':REGIMES,'config':CONFIG,'history_periods':320,'replicates':4,'final_origins':[300,304,308,312,316],'horizon':4,'source':source,'packages':runtime_manifest(),
        'acceptance':'No default promotion: improvements require separate policy costs/fill and independent public acceptance. All fixed candidates and losses retained. No post-result parameter changes.',
        'scope':'New independently seeded synthetic histories, exposed general regime concepts. Four replicate histories per regime; rolling origins within each replicate are dependent. Not customer evidence.'}
    # Exclusive creation prevents relabeling a changed protocol as the same run.
    with (a.output/'protocol.json').open('x') as f:json.dump(protocol,f,indent=2)
    started=time.perf_counter();begin=datetime(2020,1,6,tzinfo=timezone.utc);results=[]
    for regime in REGIMES:
        rows=[]
        for rep in range(4):
            rng=np.random.default_rng(np.random.SeedSequence([SEED,REGIMES.index(regime),rep]));t=np.arange(320)
            if regime=='stable':y=rng.poisson(40,320)
            elif regime=='seasonal':y=rng.poisson(np.maximum(1,40+25*np.sin(2*np.pi*t/13)))
            elif regime=='intermittent':y=(rng.random(320)<.18)*rng.poisson(40,320)
            elif regime=='erratic':y=rng.negative_binomial(2,.05,320)
            elif regime=='lumpy':y=(rng.random(320)<.18)*np.rint(rng.lognormal(3.5,1,320))
            elif regime=='declining':y=rng.poisson(np.maximum(1,100-.27*t))
            elif regime in ('increase','decrease'):y=rng.poisson(np.where(t>=280,100 if regime=='increase' else 10,40))
            else:
                y=[];state=40.
                for _ in range(320):state=max(1,.9*state+4+rng.normal(0,6));y.append(round(state))
            for i,value in enumerate(y):
                at=begin+timedelta(weeks=i);end=at+timedelta(weeks=1)
                rows.append({'sku_id':str(rep),'location_id':'synthetic','period_start':at.isoformat(),'period_end':end.isoformat(),'known_at':end.isoformat(),'frequency':'W','fulfilled_sales':int(value),'coverage':True,'availability_state':'OBSERVED_AVAILABLE'})
        data=CanonicalDataset(tables={'demand_periods':rows})
        for method in METHODS:
            tick=time.perf_counter();evaluation=evaluate_forecasts(data,[begin+timedelta(weeks=i) for i in (300,304,308,312,316)],4,CONFIG|{'method':method},partition='final_test',dataset_label=regime)
            points=evaluation['point_detail'];metrics=point_metrics([r['actual'] for r in points],[r['point'] for r in points],[r['mase_scale'] or np.nan for r in points]) if points else None
            results.append({'regime':regime,'method':method,'metrics':metrics,'cumulative':evaluation['summary'],'failures':evaluation['failures'],'excluded':evaluation['excluded'],'seconds':time.perf_counter()-tick})
        print(regime,flush=True)
    current={str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'stockzero').rglob('*.py'))}
    if current!=source:raise ValueError('IMPLEMENTATION_CHANGED_DURING_BENCHMARK')
    report={'protocol_sha256':sha256((a.output/'protocol.json').read_bytes()).hexdigest(),'results':results,'seconds':time.perf_counter()-started,'peak_process_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,'default_promoted':False}
    (a.output/'results.json').write_text(json.dumps(report,indent=2)+'\n');print('DONE',report['seconds'],flush=True)


if __name__=='__main__':main()
