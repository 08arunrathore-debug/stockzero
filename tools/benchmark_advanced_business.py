"""Frozen matched advanced study. Costs are synthetic assumptions, never customer savings."""
import argparse,hashlib,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from stockzero.advanced_simulation import simulate_advanced

REGIMES=('stable','seasonal','intermittent','new_product','shock','disruption','late','partial','budget','expiry','substitution','high_value','low_margin')
def run(output):
    dest=Path(output);dest.mkdir(parents=True,exist_ok=True)
    protocol={'seed':2026121706,'regimes':REGIMES,'replications':3,'days':48,
      'policies':['periodic_single','continuous_single','multi_supplier'],
      'default_promotion':False,'high_value_unit_acquisition_cost':10,'new_product_launch_day':12,'scope':'Known synthetic demand and common supplier truth, causal four-period demand mean.',
      'limitations':['No customer outcomes.','No proof of global rolling optimality.','Multiple-location transfer validation is separate.']}
    blob=json.dumps(protocol,sort_keys=True).encode();(dest/'protocol.json').write_bytes(blob)
    started=time.perf_counter();results=[]
    for index,regime in enumerate(REGIMES):
      for rep in range(3):
        rng=np.random.default_rng(protocol['seed']+index*100+rep);y=rng.poisson(3,48)
        if regime=='seasonal':y=np.maximum(0,np.rint(3+3*np.sin(np.arange(48)*2*np.pi/12))).astype(int)
        if regime=='intermittent':y=rng.binomial(1,.2,48)*rng.poisson(10,48)
        if regime=='new_product':y[:12]=0
        if regime=='shock':y[24:]*=3
        truth=[dict(demand=int(v),normal_capacity=8,backup_capacity=10,normal_delay=2,backup_delay=0,
          normal_delivered_cap=8,backup_delivered_cap=10) for v in y]
        if regime=='new_product':
          for row in truth[:12]:row['active']=False
        if regime in ('disruption','substitution'):
          for row in truth[20:30]:row['normal_capacity']=0;row['normal_delivered_cap']=0
        if regime=='late':
          for row in truth[::4]:row['normal_delay']=5
        if regime=='partial':
          for row in truth[::3]:row['normal_delivered_cap']=2
        for policy in protocol['policies']:
          result=simulate_advanced(truth,policy=policy,opening=0 if regime=='new_product' else 10,unit_acquisition_cost=10 if regime=='high_value' else 1,shelf_life=2 if regime=='expiry' else 7,
             budget_per_review=5 if regime=='budget' else None,
             shortage_unit_cost=30 if regime=='high_value' else 2 if regime=='low_margin' else 10,
             holding_unit_day_cost=1 if regime=='high_value' else '.1')
          results.append({'regime':regime,'replication':rep,**result})
    result={'protocol_sha256':hashlib.sha256(blob).hexdigest(),'runs':len(results),
      'all_conserved':all(r['all_conserved'] for r in results),'seconds':time.perf_counter()-started,
      'results':results,'customer_savings_verified':False}
    (dest/'results.json').write_text(json.dumps(result,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='results'}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);run(p.parse_args().output)
