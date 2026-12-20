"""Independent arithmetic and matched-truth verification of saved simulation output."""
import argparse,json,hashlib
from collections import defaultdict
from pathlib import Path
from decimal import Decimal

def audit(source,output):
    blob=Path(source).read_bytes();data=json.loads(blob);groups=defaultdict(list);summaries=[]
    for run in data['results']:
        ledger=run['ledger'];initial=ledger[0]['start'];received=filled=expired=0
        for index,row in enumerate(ledger):
            if index and row['start']!=ledger[index-1]['end']:raise ValueError('OPENING_BALANCE_MISMATCH')
            if row['start']+row['received']-row['expired']-row['filled']!=row['end']:raise ValueError('DAILY_BALANCE_MISMATCH')
            if row['filled']+row['unmet']!=row['demand']:raise ValueError('DEMAND_RECONCILIATION_MISMATCH')
            received+=row['received'];filled+=row['filled'];expired+=row['expired']
            if initial+received-filled-expired!=row['end']:raise ValueError('LIFETIME_BALANCE_MISMATCH')
            if min(row[k] for k in ('start','received','expired','filled','unmet','end','pipeline'))<0:raise ValueError('NEGATIVE_LEDGER')
        m=run['metrics']
        if sum(Decimal(r['cost']) for r in run['orders'])!=Decimal(m['procurement_cost']):raise ValueError('PROCUREMENT_COST_MISMATCH')
        if sum(Decimal(m[k]) for k in ('procurement_cost','holding_cost','shortage_cost'))!=Decimal(m['cash_and_penalty_total']):raise ValueError('TOTAL_COST_MISMATCH')
        daily=[sum(o['quantity'] for o in run['orders'] if o['day']==day) for day in range(len(ledger))]
        stability=sum(abs(b-a) for a,b in zip(daily,daily[1:]))/max(1,len(daily)-1)
        summaries.append({'regime':run['regime'],'replication':run['replication'],'policy':run['policy'],
          'metrics':{**m,'mean_absolute_daily_purchase_change':stability},
          'ledger_sha256':hashlib.sha256(json.dumps(ledger,sort_keys=True).encode()).hexdigest(),'independently_reconciled':True})
        groups[(run['regime'],run['replication'])].append([r['demand'] for r in ledger])
    if any(any(v!=values[0] for v in values) for values in groups.values()):raise ValueError('UNMATCHED_DEMAND_TRUTH')
    result={'source_sha256':hashlib.sha256(blob).hexdigest(),'runs':len(summaries),'all_independently_reconciled':True,
      'matched_demand_groups':len(groups),'results':summaries,
      'limitations':['Arithmetic verification does not establish unbiased customer economics.','Expiry loss is memo-only to avoid double counting procurement.']}
    Path(output).write_text(json.dumps(result,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='results'}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('--output',required=True);a=p.parse_args();audit(a.source,a.output)
