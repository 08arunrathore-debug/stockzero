"""Describe executed scenario ledgers without mixing physical units or currencies."""
from collections import defaultdict
import numpy as np


def summarize_policy_run(result):
    if result.get('evaluation')!='SIMULATED_SCENARIO' or result.get('conservation_passed') is not True:
        raise ValueError('CONSERVED_COUNTERFACTUAL_SCENARIO_REQUIRED')
    groups=defaultdict(list)
    for row in result['ledger']:
        if row.get('conservation_passed') is not True:raise ValueError('UNCONSERVED_LEDGER_ROW')
        groups[(row['sku_id'],row['location_id'])].append(row)
    per_series=[]
    for (sku,location),rows in sorted(groups.items()):
        demand=sum(r['demand'] for r in rows);fulfilled=sum(r['fulfilled'] for r in rows)
        decisions=[d for d in result['decisions'] if (d['sku_id'],d['location_id'])==(sku,location)]
        quantities=[d.get('feasible_qty',0) for d in decisions]
        per_series.append({'sku_id':sku,'location_id':location,'periods':len(rows),
            'demand_quanta':demand,'immediate_fulfillment_quanta':fulfilled,'fill_rate':fulfilled/demand if demand else None,
            'stockout_periods':sum(r['immediately_unmet']>0 for r in rows),
            'period_no_immediate_shortage_fraction':sum(r['immediately_unmet']==0 for r in rows)/len(rows),
            'mean_period_end_on_hand':float(np.mean([r['on_hand'] for r in rows])),
            'ending_on_hand':rows[-1]['on_hand'],'ending_pipeline':rows[-1]['pipeline'],'ending_backlog':rows[-1]['backlog'],
            'decision_count':len(decisions),'positive_proposals':sum(q>0 for q in quantities),
            'proposal_quantity_std':float(np.std(quantities)) if quantities else None,
            'blocked_decisions':sum(d['status']=='BLOCKED' for d in decisions)})
    placed=[r for r in result.get('scheduled_order_journal',[]) if r['event']=='ORDER_PLACED']
    return {'series':per_series,'actual_placed_order_lines':len(placed),
        'costs_by_currency':result.get('costs_by_currency',{}),'terminal_accounting':result.get('terminal_accounting'),
        'working_capital':None,'working_capital_reason':'A per-series confirmed valuation basis is required; holding cost is not automatically inventory asset value.',
        'customer_savings_verified':False,
        'scope':'Synthetic assumed operating scenarios. Inventory quantities stay per series; currencies are not converted or summed. End-period stock is a discrete ledger statistic, not continuous-time average capital.'}
