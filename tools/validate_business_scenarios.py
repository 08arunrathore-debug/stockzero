"""Matched new-seed operational scenarios; no customer savings claim."""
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
from tools.validate_independent_policy import make_dataset,BEGIN,HISTORY,policy_settings,simulation_settings,implementation_signature
from stockzero.policy_metrics import summarize_policy_run
from stockzero.simulation import simulate
from stockzero.domain.schemas import timestamp

CASES=('stable','seasonal','intermittent','increase','decrease','supplier_delay','partial_receipt','budget','high_value','low_margin','multiple_suppliers')
METHODS=('empirical','mean4','adaptive');SEED=2026121208


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    identity=implementation_signature();protocol={'seed':SEED,'cases':CASES,'methods':METHODS,'replicates':2,'weeks':12,'implementation':identity,'script_sha256':sha256(Path(__file__).read_bytes()).hexdigest(),
        'scope':'New synthetic scenario innovations on existing general stress concepts; own-sales feedback; fixed common inherited receipts; no public/customer inventory facts; no automatic promotion.',
        'unsupported':'Dynamic expiry/FEFO and optimal multi-supplier selection are not modeled; multiple supplier case uses explicitly chosen S2 for all methods.'}
    with (a.output/'protocol.json').open('x') as f:json.dump(protocol,f,indent=2)
    started=time.perf_counter();results=[];origin=BEGIN+timedelta(weeks=HISTORY)
    for case in CASES:
        for rep in range(2):
            rng=np.random.default_rng(np.random.SeedSequence([SEED,CASES.index(case),rep]));t=np.arange(HISTORY+12)
            mean=np.full(len(t),12.)
            if case=='seasonal':mean+=8*np.sin(2*np.pi*t/13)
            if case=='increase':mean[t>=HISTORY]=24
            if case=='decrease':mean[t>=HISTORY]=5
            values=rng.poisson(mean)
            if case=='intermittent':values=(rng.random(len(t))<.18)*rng.poisson(18,len(t))
            data=make_dataset(values,operational=True);policy=policy_settings();config=simulation_settings();config['fail_on_blocked']=False
            policy['confirmed_absence'].append('purchase_order_lines')
            if case in ('supplier_delay','partial_receipt'):
                policy['confirmed_absence'].remove('purchase_order_lines')
                data['purchase_order_lines'].append({'sku_id':'item','location_id':'store','supplier_id':'S','po_line_id':'inherited','ordered_qty':24,'status':'OPEN','order_at':(origin-timedelta(weeks=1)).isoformat(),'known_at':(origin-timedelta(weeks=1)).isoformat(),'eta':(origin+timedelta(weeks=1)).isoformat()})
                quantities=[(2,24)] if case=='supplier_delay' else [(1,12),(2,12)]
                for index,(weeks,qty) in enumerate(quantities):
                    at=(origin+timedelta(weeks=weeks)).isoformat();data['receipts'].append({'receipt_id':'r'+str(index),'po_line_id':'inherited','receipt_at':at,'known_at':at,'accepted_qty':qty})
            if case=='budget':policy.update(budgets={'USD':'2.5'},allow_partial=True,allocation_utility='avoided uncovered base units')
            if case=='high_value':
                data['supplier_items'][0]['unit_price']='10';config['terminal_values']['item|store'].update(salvage_per_unit='10',pipeline_value_per_unit='10')
            if case=='low_margin':
                policy['service_target']=.2/1.2;config['costs']['item|store']['shortage_penalty']='.2'
            if case=='multiple_suppliers':
                term=deepcopy(data['supplier_items'][0]);term.update(supplier_id='S2',lead=2,unit_price='.08');data['supplier_items'].append(term)
                policy['preferred_supplier_id']='S2';config['terminal_values']['item|store'].update(salvage_per_unit='.08',pipeline_value_per_unit='.08')
            actual=[{'sku_id':'item','location_id':'store','period_start':(origin+timedelta(weeks=i)).isoformat(),'period_end':(origin+timedelta(weeks=i+1)).isoformat(),'frequency':'W','quantity':int(v)} for i,v in enumerate(values[HISTORY:])]
            scenario_id=sha256(json.dumps({'data':data.to_dict(),'actual':actual,'policy':policy,'config':config},sort_keys=True).encode()).hexdigest()
            for method in METHODS:
                settings=deepcopy(config);settings['forecast'].update(method=method,n_paths=32)
                result=simulate(data,actual,deepcopy(policy),settings)
                metrics=summarize_policy_run(result)
                if not all(timestamp(r['last_history_end'])<=timestamp(r['at']) for r in result['history_trace']):raise ValueError('FUTURE_FEEDBACK')
                results.append({'case':case,'replicate':rep,'method':method,'scenario_id':scenario_id,'metrics':metrics,'conservation':result['conservation_passed']})
        if implementation_signature()!=identity:raise ValueError('IMPLEMENTATION_CHANGED')
        print(case,flush=True)
    result={'protocol_sha256':sha256((a.output/'protocol.json').read_bytes()).hexdigest(),'results':results,'seconds':time.perf_counter()-started,'peak_process_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,'customer_savings_verified':False}
    (a.output/'results.json').write_text(json.dumps(result,indent=2)+'\n');print('DONE',len(results),result['seconds'],flush=True)


if __name__=='__main__':main()
