"""Closed-loop scenario evaluation through the same forecast, planner and ledger.

This is a counterfactual simulator, not a savings claim. Forecast feedback is
each policy's own fulfilled sales; unavailable latent demand is never inferred.
"""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import random
import time

from stockzero.domain.schemas import decimal,quanta,serialize,timestamp,series_key
from stockzero.forecasting import forecast
from stockzero.ingestion.validation import demand_as_of,known_rows
from stockzero.replenishment.policy import plan_replenishment
from stockzero.replenishment.projection import InventoryState,remaining_supply,project_inventory


def simulate(dataset,actual_periods,policy,config=None):
    config=config or {};started=time.perf_counter();rng=random.Random(config.get('seed',42))
    if not actual_periods or len(actual_periods)>10000:raise ValueError('SIMULATION_PERIOD_LIMIT')
    if len({(r['sku_id'],r['location_id']) for r in actual_periods})>100:raise ValueError('SIMULATION_SERIES_LIMIT')
    # The caller must explicitly distinguish latent ground truth from recorded sales.
    if config.get('demand_basis') not in ('synthetic_uncensored','observed_sales_scenario'):
        raise ValueError('DEMAND_BASIS_REQUIRED')
    order=sorted(actual_periods,key=lambda r:(timestamp(r['period_start']),r['sku_id'],r['location_id']))
    origin=timestamp(order[0]['period_start']);current=deepcopy(dataset)
    if dataset['inventory_movements'] or dataset['customer_commitments']:
        raise ValueError('SIMULATION_REPLAY_SCOPE: v2 scenario execution currently supports demand, initial orders and actual receipts; commitments/movements require the richer event replay gate')
    # Historical future ordering and inventory are policy-dependent outcomes,
    # not exogenous inputs to a counterfactual policy.
    current.tables['purchase_order_lines']=deepcopy(known_rows(dataset['purchase_order_lines'],origin,'order_at'))
    initial_po_ids={r['po_line_id'] for r in current['purchase_order_lines']}
    current.tables['availability']=deepcopy(known_rows(dataset['availability'],origin,'period_start'))
    current.tables['demand_periods']=deepcopy(demand_as_of(dataset,origin));current.tables['sales_events']=[]
    # Never include future actual receipts in a decision's point-in-time inputs.
    historical_receipts=deepcopy(known_rows(dataset['receipts'],origin,'receipt_at'))
    actual_receipts=[r for r in dataset['receipts'] if r['po_line_id'] in initial_po_ids and timestamp(r['receipt_at'])>origin]
    current.tables['receipts']=historical_receipts
    keys=sorted({(r['sku_id'],r['location_id']) for r in order});states={}
    for sku,loc in keys:
        snapshots=[r for r in known_rows(dataset['inventory_snapshots'],origin,'as_of') if (r['sku_id'],r['location_id'])==(sku,loc)]
        if not snapshots:raise ValueError('INITIAL_SNAPSHOT_REQUIRED')
        stock=max(snapshots,key=lambda r:timestamp(r['as_of']))
        if timestamp(stock['as_of'])!=origin:raise ValueError('INITIAL_SNAPSHOT_MUST_MATCH_ORIGIN')
        if quanta(stock.get('reserved') or 0):raise ValueError('SIMULATION_RESERVED_STOCK_REQUIRES_EXPLICIT_RELEASE_EVENTS')
        states[(sku,loc)]=InventoryState(quanta(stock['on_hand'])-quanta(stock.get('unusable') or 0),quanta(stock.get('initial_backlog') or 0))
    current.tables['inventory_snapshots']=[]
    times=sorted({timestamp(r['period_start']) for r in order});ledger=[];decisions=[];history_trace=[];plans=[]
    review=quanta(policy.get('review_periods',1),'review_periods',positive=True)
    horizon=quanta(config.get('horizon',16),'horizon',positive=True)
    if len(times)>520:raise ValueError('SIMULATION_REVIEW_LIMIT')
    delays=config.get('lead_delay_days',[0])
    if not delays or any(quanta(d,'lead_delay_days')>365 for d in delays):raise ValueError('Invalid lead delay scenarios')
    totals={};costs=config.get('costs',{})
    for step,at in enumerate(times):
        # Snapshots roll from the previous ledger, never from future supplied snapshots.
        for sku,loc in keys:
            current['inventory_snapshots'].append({'sku_id':sku,'location_id':loc,'as_of':at.isoformat(),
                'known_at':at.isoformat(),'stock_basis':'available','on_hand':states[(sku,loc)].on_hand,'initial_backlog':states[(sku,loc)].backlog})
        if step%review==0:
            bundle=forecast(current,horizon,config.get('forecast',{}),at)
            history_trace.append({'at':at.isoformat(),'history_sales':sum(r['fulfilled_sales'] for r in demand_as_of(current,at)),
                                  'last_history_end':max((r['period_end'] for r in demand_as_of(current,at)),default=None)})
            plan=plan_replenishment(current,bundle,policy,at);plans.append(plan.to_dict())
            for line in plan.lines:
                decisions.append({'at':at.isoformat(),**line})
                if line['status']=='BLOCKED':
                    if config.get('fail_on_blocked',False):raise ValueError('SIMULATION_BLOCKED_PLAN: '+','.join(line['reason_codes']))
                    continue
                qty=line['feasible_qty']
                if not qty:continue
                po=f"simulation:{step}:{line['sku_id']}:{line['location_id']}"
                due=timestamp(line['receipt_at'])+timedelta(days=rng.choice(delays))
                current['purchase_order_lines'].append({'po_line_id':po,'sku_id':line['sku_id'],'location_id':line['location_id'],
                    'supplier_id':line['supplier_id'],'order_at':at.isoformat(),'known_at':at.isoformat(),
                    'ordered_qty':qty,'eta':line['receipt_at'],'status':'OPEN'})
                actual_receipts.append({'receipt_id':po+':receipt','po_line_id':po,'receipt_at':due.isoformat(),'known_at':due.isoformat(),'accepted_qty':qty})
        for sku,loc in keys:
            actual=[r for r in order if timestamp(r['period_start'])==at and (r['sku_id'],r['location_id'])==(sku,loc)]
            if len(actual)!=1:raise ValueError('SIMULATION_COMPLETE_CALENDAR_REQUIRED')
            row=actual[0];end=timestamp(row['period_end']);qty=quanta(row['quantity'],'actual demand')
            supply,issues=remaining_supply(current,sku,loc,at)
            # Future ETA is only a belief. The execution ledger uses actual receipts.
            execution=[]
            for event in supply:
                pending=event['qty'];receipts=[r for r in actual_receipts if r['po_line_id']==event['po_line_id'] and at<=timestamp(r['receipt_at'])<end]
                if sum(quanta(r['accepted_qty'])+quanta(r.get('closure_qty') or 0) for r in receipts)>pending:raise ValueError('SIMULATED_OVERRECEIPT')
                execution.append({**event,'at':None})
                for receipt in receipts:
                    if receipt.get('closure_qty'):execution.append({'kind':'cancel_po','at':receipt['receipt_at'],'qty':receipt['closure_qty'],'po_line_id':event['po_line_id']})
                    execution.append({'kind':'receipt','at':receipt['receipt_at'],'qty':receipt['accepted_qty'],
                                      'po_line_id':event['po_line_id'],'initial_pipeline':False})
                    current['receipts'].append(deepcopy(receipt))
            result=project_inventory(states[(sku,loc)],execution,[{'at':at,'end':end,'quantity':qty}],shortage_mode=policy.get('shortage_mode','lost_sales'))
            record={'sku_id':sku,'location_id':loc,**result['ledger'][0]};ledger.append(record)
            states[(sku,loc)]=InventoryState(result['ending_on_hand'],result['ending_backlog'])
            current['demand_periods'].append({'sku_id':sku,'location_id':loc,'period_start':at.isoformat(),'period_end':end.isoformat(),
                'known_at':end.isoformat(),'frequency':row.get('frequency','W'),'business_timezone':row.get('business_timezone','UTC'),
                'fulfilled_sales':record['fulfilled'],'coverage':True,
                'availability_state':'OBSERVED_STOCKOUT' if record['immediately_unmet'] else 'OBSERVED_AVAILABLE'})
            cost=costs.get(series_key(sku,loc))
            if cost:
                currency=cost['currency'];total=totals.setdefault(currency,{'holding':Decimal(0),'shortage':Decimal(0),'ordering':Decimal(0),'terminal':Decimal(0)})
                total['holding']+=decimal(cost['holding_per_period'])*record['on_hand']
                charge=record['lost_sales'] if policy.get('shortage_mode','lost_sales')=='lost_sales' else (record['backlog'] if config.get('backorder_penalty','once')=='age' else record['newly_backordered'])
                total['shortage']+=decimal(cost['shortage_penalty'])*charge
                for decision in decisions:
                    if decision['at']==at.isoformat() and (decision['sku_id'],decision['location_id'])==(sku,loc) and decision['feasible_qty']:
                        total['ordering']+=decimal(cost.get('fixed_order_fee',0))
                        if config.get('include_purchase_cost',False):
                            if decision.get('estimated_total') is None or decision['currency']!=currency:raise ValueError('CONSISTENT_PURCHASE_COST_REQUIRED')
                            total['ordering']+=decimal(decision['estimated_total'])
    terminal=config.get('terminal_values')
    if terminal:
        for (sku,loc),state in states.items():
            value=terminal.get(series_key(sku,loc))
            if value is None:raise ValueError('TERMINAL_VALUES_REQUIRED_FOR_ALL_SERIES')
            last=next(r for r in reversed(ledger) if (r['sku_id'],r['location_id'])==(sku,loc))
            currency=value['currency'];total=totals.setdefault(currency,{'holding':Decimal(0),'shortage':Decimal(0),'ordering':Decimal(0),'terminal':Decimal(0)})
            total['terminal']+=decimal(value['backlog_cost'])*state.backlog-decimal(value['salvage_per_unit'])*state.on_hand-decimal(value['pipeline_value_per_unit'])*last['pipeline']
    for value in totals.values():value['total']=sum(value.values())
    demand=sum(r['demand'] for r in ledger);fulfilled=sum(r['fulfilled'] for r in ledger)
    return serialize({'schema_version':'2.0','evaluation':'SIMULATED_SCENARIO','demand_basis':config['demand_basis'],
        'dataset_id':dataset.run_id,'policy':policy,'config':config,'ledger':ledger,'decisions':decisions,'history_trace':history_trace,
        'costs_by_currency':totals,'fill_rate':fulfilled/demand if demand else None,'demand':demand,'immediate_fulfillment':fulfilled,
        'conservation_passed':all(r['conservation_passed'] for r in ledger),'terminal_accounting':'explicit values applied' if terminal else 'not valued; ending stock, backlog and pipeline reported',
        'ending':[{**{'sku_id':k[0],'location_id':k[1]},'on_hand':s.on_hand,'backlog':s.backlog,
                   'pipeline':next(r['pipeline'] for r in reversed(ledger) if (r['sku_id'],r['location_id'])==k)} for k,s in states.items()],
        'runtime_seconds':time.perf_counter()-started,
        'assumptions':['Receipts at bucket start are available before fulfillment; mid-bucket receipts arrive after bucket demand',
            'Initial stock is reconciled usable inventory; supplier ETA is not actual future lead knowledge',
            'Historical sales feedback excludes fulfillment of old backlog to avoid counting original demand twice',
            'Variable future receipt delays are common seeded scenarios, not measured customer outcomes']})
