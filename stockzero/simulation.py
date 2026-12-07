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
from stockzero.ingestion.validation import demand_as_of,known_rows,latest_versions,latest_snapshot
from stockzero.replenishment.policy import plan_replenishment,_effective_policy
from stockzero.replenishment.projection import InventoryState,remaining_supply,project_inventory

MOVEMENT_KINDS={'RETURN_ACCEPTED':'return','TRANSFER_IN':'transfer_in','TRANSFER_OUT':'transfer_out',
    'ADJUST_IN':'adjust_in','ADJUST_OUT':'adjust_out','DISPOSAL':'disposal','RESERVE':'reserve',
    'RELEASE_RESERVATION':'release_reservation','CANCEL_BACKLOG':'cancel_backlog'}


def _movement_events(dataset,sku,location,begin,end):
    result=[]
    for row in latest_versions(dataset['inventory_movements'],'movement_id',end):
        if (row['sku_id'],row['location_id'])!=(sku,location) or not begin<=timestamp(row['event_at'])<end:continue
        kind=MOVEMENT_KINDS.get(row['movement_type'])
        if kind is None:raise ValueError('UNSUPPORTED_REPLAY_MOVEMENT: '+row['movement_type'])
        result.append({'kind':kind,'at':row['event_at'],'qty':row['qty_base'],'movement_id':row['movement_id']})
    return result


def _commitments_due(dataset,sku,location,begin,end):
    """Firm demand at its due bucket, never a second count of historical sales.

    An after-due cancellation needs an explicit CANCEL_BACKLOG movement because
    open-order updates alone do not identify the policy's unfilled quantity.
    """
    result=[]
    for row in latest_versions(dataset['customer_commitments'],'commitment_id',begin):
        if (row['sku_id'],row['location_id'])!=(sku,location):continue
        due=timestamp(row['due_at'])
        if not begin<=due<end or str(row.get('status','OPEN')).upper() in ('CANCELLED','CLOSED','FULFILLED'):continue
        result.append(row)
    for row in known_rows(dataset['customer_commitments'],end):
        if (row['sku_id'],row['location_id'])!=(sku,location):continue
        known=timestamp(row.get('known_at') or row['due_at'])
        if begin<known<end and begin<=timestamp(row['due_at'])<end and str(row.get('status','OPEN')).upper() not in ('CANCELLED','CLOSED','FULFILLED'):
            raise ValueError('COMMITMENT_KNOWN_INSIDE_BUCKET_REQUIRES_FINER_PERIODS')
        if begin<=known<end and timestamp(row['due_at'])<begin and str(row.get('status','OPEN')).upper()=='CANCELLED':
            linked=any(m.get('commitment_id')==row['commitment_id'] and m.get('movement_type')=='CANCEL_BACKLOG' and begin<=timestamp(m['event_at'])<end for m in dataset['inventory_movements'])
            if not linked:raise ValueError('COMMITMENT_CANCELLATION_REQUIRES_EXPLICIT_BACKLOG_RELEASE')
    return result


def replay_history(dataset,actual_periods,config=None):
    """Reconstruct observed operational events; compare end-boundary snapshots.

    This mode may inspect historical future orders because reproducing that
    observed policy is its purpose. It is never a counterfactual savings test.
    """
    config=config or {}
    if config.get('demand_basis') not in ('synthetic_uncensored','observed_sales_scenario'):raise ValueError('DEMAND_BASIS_REQUIRED')
    if not actual_periods or len(actual_periods)>10000:raise ValueError('SIMULATION_PERIOD_LIMIT')
    rows=sorted(actual_periods,key=lambda r:(timestamp(r['period_start']),r['sku_id'],r['location_id']))
    origin=timestamp(rows[0]['period_start']);finish=max(timestamp(r['period_end']) for r in rows)
    from stockzero.domain.contracts import validate_contracts
    errors=[issue for issue in validate_contracts(dataset,finish) if issue.severity=='ERROR']
    if errors:raise ValueError('INVALID_REPLAY_DATA: '+','.join(sorted({issue.code for issue in errors})))
    keys=sorted({(r['sku_id'],r['location_id']) for r in rows})
    if len(keys)>100:raise ValueError('SIMULATION_SERIES_LIMIT')
    ledger=[];reconciliations=[];endings=[]
    for sku,loc in keys:
        periods=[r for r in rows if (r['sku_id'],r['location_id'])==(sku,loc)]
        stock=latest_snapshot(dataset['inventory_snapshots'],sku,loc,origin)
        if stock is None or timestamp(stock['as_of'])!=origin:raise ValueError('INITIAL_SNAPSHOT_MUST_MATCH_ORIGIN')
        if stock.get('stock_basis') not in ('physical','available'):raise ValueError('STOCK_BASIS_REQUIRED')
        reserved=quanta(stock.get('reserved') or 0) if stock['stock_basis']=='physical' else 0
        state=InventoryState(quanta(stock['on_hand'])-(quanta(stock.get('unusable') or 0) if stock['stock_basis']=='physical' else 0),quanta(stock.get('initial_backlog') or 0),reserved)
        initial,_=remaining_supply(dataset,sku,loc,origin)
        events=[{**e,'at':None} for e in initial]
        initial_ids={e['po_line_id'] for e in initial}
        versions={}
        for order in known_rows(dataset['purchase_order_lines'],finish):
            if (order['sku_id'],order['location_id'])==(sku,loc):versions.setdefault(order['po_line_id'],[]).append(order)
        relevant=set(versions)
        for key,records in versions.items():
            records.sort(key=lambda r:timestamp(r.get('known_at') or r['order_at']))
            prior=[r for r in records if timestamp(r.get('known_at') or r['order_at'])<=origin]
            base=prior[-1] if prior else records[0]
            ordered=quanta(base['ordered_qty']);last_cancel=quanta(base.get('cancelled_qty') or 0) if prior else 0
            if not prior:
                placed=timestamp(base['order_at'])
                if placed<origin:raise ValueError('REPLAY_LATE_KNOWN_INITIAL_ORDER: reconcile origin pipeline explicitly')
                events.append({'kind':'place_order','at':placed.isoformat(),'qty':ordered,'po_line_id':key})
            for version in records:
                at=timestamp(version.get('cancelled_at') or version.get('known_at') or version['order_at'])
                if at<=origin and prior:continue
                if quanta(version['ordered_qty'])!=ordered:raise ValueError('REPLAY_ORDER_QUANTITY_AMENDMENT_UNSUPPORTED')
                canceled=quanta(version.get('cancelled_qty') or 0)
                if str(version.get('status','')).upper()=='CANCELLED':
                    received=sum(quanta(r['accepted_qty'])+quanta(r.get('closure_qty') or 0) for r in dataset['receipts'] if r['po_line_id']==key and timestamp(r['receipt_at'])<=at)
                    canceled=max(canceled,ordered-received)
                if canceled<last_cancel:raise ValueError('REPLAY_CANCELLATION_REVERSAL_UNSUPPORTED')
                if canceled>last_cancel:events.append({'kind':'cancel_po','at':at.isoformat(),'qty':canceled-last_cancel,'po_line_id':key})
                last_cancel=canceled
        receipt_ids=set()
        for receipt in known_rows(dataset['receipts'],finish,'receipt_at'):
            if receipt['po_line_id'] not in relevant or timestamp(receipt['receipt_at'])<=origin:continue
            if receipt['receipt_id'] in receipt_ids:raise ValueError('DUPLICATE_RECEIPT_ID')
            receipt_ids.add(receipt['receipt_id'])
            if receipt.get('closure_qty'):events.append({'kind':'cancel_po','at':receipt['receipt_at'],'qty':receipt['closure_qty'],'po_line_id':receipt['po_line_id']})
            if quanta(receipt['accepted_qty']):events.append({'kind':'receipt','at':receipt['receipt_at'],'qty':receipt['accepted_qty'],'po_line_id':receipt['po_line_id'],'initial_pipeline':False})
        events.extend(_movement_events(dataset,sku,loc,origin,finish))
        demand=[]
        for period in periods:
            begin=timestamp(period['period_start']);end=timestamp(period['period_end'])
            commitments=_commitments_due(dataset,sku,loc,begin,end)
            demand.append({'at':begin,'end':end,'quantity':period['quantity'],
                'firm_qty':sum(quanta(r['open_qty']) for r in commitments),
                'reserved_fulfillment_qty':sum(quanta(r.get('reserved_qty') or 0) for r in commitments)})
        result=project_inventory(state,events,demand,shortage_mode=config.get('shortage_mode','lost_sales'),commitment_strategy=config.get('commitment_strategy','includes'))
        ledger.extend({'sku_id':sku,'location_id':loc,**r} for r in result['ledger'])
        boundaries={timestamp(r['end']):r for r in result['ledger']}
        for snapshot in known_rows(dataset['inventory_snapshots'],finish,'as_of'):
            if (snapshot['sku_id'],snapshot['location_id'])!=(sku,loc) or timestamp(snapshot['as_of'])<=origin:continue
            at=timestamp(snapshot['as_of'])
            if at not in boundaries:raise ValueError('REPLAY_SNAPSHOT_MUST_MATCH_DEMAND_BOUNDARY: use finer demand periods for intrabucket reconciliation')
            actual=quanta(snapshot['on_hand'])-(quanta(snapshot.get('unusable') or 0) if snapshot['stock_basis']=='physical' else 0)
            expected=boundaries[at]['on_hand'] if snapshot['stock_basis']=='physical' else boundaries[at]['available_on_hand']
            reserved_match=snapshot.get('reserved') is None or quanta(snapshot['reserved'])==boundaries[at]['reserved']
            backlog_match=snapshot.get('initial_backlog') is None or quanta(snapshot['initial_backlog'])==boundaries[at]['backlog']
            reconciliations.append({'sku_id':sku,'location_id':loc,'as_of':at.isoformat(),'observed':actual,'reconstructed':expected,
                'difference':expected-actual,'reserved_matches':reserved_match,'backlog_matches':backlog_match,'matches':expected==actual and reserved_match and backlog_match})
        endings.append({'sku_id':sku,'location_id':loc,'on_hand':result['ending_on_hand'],'backlog':result['ending_backlog'],'reserved':result['ending_reserved'],'pipeline':result['ending_pipeline']})
    return serialize({'schema_version':'2.0','evaluation':'HISTORICAL_OPERATIONAL_REPLAY','dataset_id':dataset.run_id,
        'demand_basis':config['demand_basis'],'ledger':ledger,'ending':endings,'snapshot_reconciliation':reconciliations,
        'reconciliation_passed':all(r['matches'] for r in reconciliations) if reconciliations else None,
        'conservation_passed':all(r['conservation_passed'] for r in ledger),
        'limitations':['Bucket-start demand timing; intrabucket snapshot reconciliation requires finer input',
            'Sales-only replay cannot establish latent demand or original-policy service',
            'Historical policy reconstruction is separate from counterfactual purchasing evaluation'],
        'config':config})


def simulate(dataset,actual_periods,policy,config=None):
    config=config or {};started=time.perf_counter();rng=random.Random(config.get('seed',42))
    if config.get('mode')=='historical_replay':return replay_history(dataset,actual_periods,config)
    if config.get('mode','counterfactual')!='counterfactual':raise ValueError('UNKNOWN_SIMULATION_MODE')
    if not actual_periods or len(actual_periods)>10000:raise ValueError('SIMULATION_PERIOD_LIMIT')
    if len({(r['sku_id'],r['location_id']) for r in actual_periods})>100:raise ValueError('SIMULATION_SERIES_LIMIT')
    # The caller must explicitly distinguish latent ground truth from recorded sales.
    if config.get('demand_basis') not in ('synthetic_uncensored','observed_sales_scenario'):
        raise ValueError('DEMAND_BASIS_REQUIRED')
    order=sorted(actual_periods,key=lambda r:(timestamp(r['period_start']),r['sku_id'],r['location_id']))
    for key in {(r['sku_id'],r['location_id']) for r in order}:
        series=[r for r in order if (r['sku_id'],r['location_id'])==key]
        if any(timestamp(a['period_end'])!=timestamp(b['period_start']) for a,b in zip(series,series[1:])):raise ValueError('SIMULATION_COMPLETE_CONSECUTIVE_CALENDAR_REQUIRED')
    origin=timestamp(order[0]['period_start']);current=deepcopy(dataset)
    if dataset['inventory_movements'] and config.get('exogenous_movements_confirmed') is not True:
        raise ValueError('SIMULATION_REPLAY_SCOPE: confirm movements are exogenous to the compared purchasing policies')
    if dataset['customer_commitments'] and config.get('exogenous_commitments_confirmed') is not True:
        raise ValueError('SIMULATION_REPLAY_SCOPE: confirm commitments and cancellation quantities are exogenous to the compared policies')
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
    if dataset['customer_commitments']:
        current.tables['customer_commitments']=deepcopy(known_rows(dataset['customer_commitments'],origin))
    keys=sorted({(r['sku_id'],r['location_id']) for r in order});states={}
    for sku,loc in keys:
        snapshots=[r for r in known_rows(dataset['inventory_snapshots'],origin,'as_of') if (r['sku_id'],r['location_id'])==(sku,loc)]
        if not snapshots:raise ValueError('INITIAL_SNAPSHOT_REQUIRED')
        stock=max(snapshots,key=lambda r:timestamp(r['as_of']))
        if timestamp(stock['as_of'])!=origin:raise ValueError('INITIAL_SNAPSHOT_MUST_MATCH_ORIGIN')
        if stock.get('stock_basis') not in ('physical','available'):raise ValueError('STOCK_BASIS_REQUIRED')
        reserved=quanta(stock.get('reserved') or 0) if stock['stock_basis']=='physical' else 0
        initial_policy=_effective_policy(current,sku,loc,origin,policy)
        if reserved and initial_policy.get('reservations_strategy')!='commitments':raise ValueError('SIMULATION_RESERVED_STOCK_REQUIRES_COMMITMENT_ACCOUNTING')
        usable=quanta(stock['on_hand'])-(quanta(stock.get('unusable') or 0) if stock['stock_basis']=='physical' else 0)
        states[(sku,loc)]=InventoryState(usable,quanta(stock.get('initial_backlog') or 0),reserved)
    current.tables['inventory_snapshots']=[]
    times=sorted({timestamp(r['period_start']) for r in order});ledger=[];decisions=[];history_trace=[];plans=[]
    horizon=quanta(config.get('horizon',16),'horizon',positive=True)
    if len(times)>520:raise ValueError('SIMULATION_REVIEW_LIMIT')
    delays=config.get('lead_delay_days',[0])
    if not delays or any(quanta(d,'lead_delay_days')>365 for d in delays):raise ValueError('Invalid lead delay scenarios')
    totals={};costs=config.get('costs',{});consumed_commitments=set();scheduled=[];schedule_journal=[];charged_supplier_fees={}
    schedule_policy=config.get('scheduled_order_policy','hold_until_placement')
    if schedule_policy not in ('hold_until_placement','replace_at_review'):raise ValueError('UNKNOWN_SCHEDULED_ORDER_POLICY')
    for step,at in enumerate(times):
        for version in known_rows(dataset['purchase_order_lines'],at,'order_at'):
            if version['po_line_id'] in initial_po_ids and version not in current['purchase_order_lines']:
                current['purchase_order_lines'].append(deepcopy(version))
        if dataset['customer_commitments']:
            for commitment in latest_versions(dataset['customer_commitments'],'commitment_id',at):
                if commitment['commitment_id'] in consumed_commitments:continue
                if commitment not in current['customer_commitments']:current['customer_commitments'].append(deepcopy(commitment))
        # Snapshots roll from the previous ledger, never from future supplied snapshots.
        for sku,loc in keys:
            current['inventory_snapshots'].append({'sku_id':sku,'location_id':loc,'as_of':at.isoformat(),
                'known_at':at.isoformat(),'stock_basis':'physical','on_hand':states[(sku,loc)].on_hand,'reserved':states[(sku,loc)].reserved,'initial_backlog':states[(sku,loc)].backlog})
        due_keys={series_key(sku,loc) for sku,loc in keys if step%quanta(_effective_policy(current,sku,loc,at,policy).get('review_periods',1),'review_periods',positive=True)==0}
        pending=[r for r in scheduled if not r.get('canceled') and timestamp(r['order_at'])>at]
        for proposal in pending:
            key=series_key(proposal['sku_id'],proposal['location_id'])
            if key not in due_keys:continue
            if schedule_policy=='hold_until_placement':due_keys.discard(key)
            else:
                proposal['canceled']=True
                current.tables['purchase_order_lines']=[r for r in current['purchase_order_lines'] if r['po_line_id']!=proposal['po_line_id']]
                actual_receipts[:]=[r for r in actual_receipts if r['po_line_id']!=proposal['po_line_id']]
                schedule_journal.append({'at':at.isoformat(),'event':'UNPLACED_PROPOSAL_REPLACED','po_line_id':proposal['po_line_id'],'quantity':proposal['ordered_qty']})
        if due_keys:
            bundle=forecast(current,horizon,config.get('forecast',{}),at)
            bundle.series=[s for s in bundle.series if series_key(s['sku_id'],s['location_id']) in due_keys]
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
                proposal={'po_line_id':po,'sku_id':line['sku_id'],'location_id':line['location_id'],
                    'supplier_id':line['supplier_id'],'order_at':line['order_at'],'known_at':line['order_at'],
                    'ordered_qty':qty,'eta':line['receipt_at'],'status':'OPEN'}
                current['purchase_order_lines'].append(proposal)
                group=f"{line['supplier_id']}|{line['currency']}"
                scheduled.append({**proposal,'decision':deepcopy(line),
                    'supplier_fixed_fee':plan.policy.get('supplier_policies',{}).get(group,{}).get('fixed_fee',0)})
                schedule_journal.append({'at':at.isoformat(),'event':'PROPOSAL_CREATED','po_line_id':po,'order_at':line['order_at'],'quantity':qty})
                actual_receipts.append({'receipt_id':po+':receipt','po_line_id':po,'receipt_at':due.isoformat(),'known_at':due.isoformat(),'accepted_qty':qty})
        for sku,loc in keys:
            actual=[r for r in order if timestamp(r['period_start'])==at and (r['sku_id'],r['location_id'])==(sku,loc)]
            if len(actual)!=1:raise ValueError('SIMULATION_COMPLETE_CALENDAR_REQUIRED')
            row=actual[0];end=timestamp(row['period_end']);qty=quanta(row['quantity'],'actual demand')
            supply,issues=remaining_supply(current,sku,loc,at)
            in_bucket_orders=[r for r in scheduled if not r.get('canceled') and (r['sku_id'],r['location_id'])==(sku,loc) and at<=timestamp(r['order_at'])<end]
            supplied={e['po_line_id'] for e in supply}
            for proposal in in_bucket_orders:
                if proposal['po_line_id'] not in supplied:supply.append({'kind':'receipt','at':None,'qty':proposal['ordered_qty'],'po_line_id':proposal['po_line_id'],'initial_pipeline':False})
            # Future ETA is only a belief. The execution ledger uses actual receipts.
            execution=[]
            for event in supply:
                pending=event['qty'];receipts=[r for r in actual_receipts if r['po_line_id']==event['po_line_id'] and at<=timestamp(r['receipt_at'])<end]
                if sum(quanta(r['accepted_qty'])+quanta(r.get('closure_qty') or 0) for r in receipts)>pending:raise ValueError('SIMULATED_OVERRECEIPT')
                placement=next((r for r in in_bucket_orders if r['po_line_id']==event['po_line_id']),None)
                if placement:
                    execution.append({'kind':'place_order','at':placement['order_at'],'qty':placement['ordered_qty'],'po_line_id':placement['po_line_id']})
                    schedule_journal.append({'at':placement['order_at'],'event':'ORDER_PLACED','po_line_id':placement['po_line_id'],'quantity':placement['ordered_qty']})
                else:execution.append({**event,'at':None})
                for receipt in receipts:
                    if receipt.get('closure_qty'):execution.append({'kind':'cancel_po','at':receipt['receipt_at'],'qty':receipt['closure_qty'],'po_line_id':event['po_line_id']})
                    execution.append({'kind':'receipt','at':receipt['receipt_at'],'qty':receipt['accepted_qty'],
                                      'po_line_id':event['po_line_id'],'initial_pipeline':False})
                    current['receipts'].append(deepcopy(receipt))
                source_versions=sorted((r for r in dataset['purchase_order_lines'] if r['po_line_id']==event['po_line_id'] and r['po_line_id'] in initial_po_ids),key=lambda r:timestamp(r.get('known_at') or r['order_at']))
                prior=[r for r in source_versions if timestamp(r.get('known_at') or r['order_at'])<=at]
                canceled=quanta(prior[-1].get('cancelled_qty') or 0) if prior else 0
                for version in source_versions:
                    cancel_at=timestamp(version.get('known_at') or version['order_at'])
                    if not at<cancel_at<end:continue
                    new_cancel=quanta(version.get('cancelled_qty') or 0)
                    if str(version.get('status','')).upper()=='CANCELLED':
                        received=sum(quanta(r['accepted_qty'])+quanta(r.get('closure_qty') or 0) for r in dataset['receipts'] if r['po_line_id']==event['po_line_id'] and timestamp(r['receipt_at'])<=cancel_at)
                        new_cancel=max(new_cancel,quanta(version['ordered_qty'])-received)
                    if new_cancel<canceled:raise ValueError('SIMULATION_INITIAL_CANCELLATION_REVERSAL_UNSUPPORTED')
                    if new_cancel>canceled:execution.append({'kind':'cancel_po','at':cancel_at.isoformat(),'qty':new_cancel-canceled,'po_line_id':event['po_line_id']})
                    canceled=new_cancel
            execution.extend(_movement_events(dataset,sku,loc,at,end))
            commitments=_commitments_due(dataset,sku,loc,at,end) if dataset['customer_commitments'] else []
            firm=sum(quanta(r['open_qty']) for r in commitments)
            reserved_firm=sum(quanta(r.get('reserved_qty') or 0) for r in commitments)
            execution_policy=_effective_policy(current,sku,loc,at,policy)
            result=project_inventory(states[(sku,loc)],execution,[{'at':at,'end':end,'quantity':qty,'firm_qty':firm,'reserved_fulfillment_qty':reserved_firm}],shortage_mode=execution_policy.get('shortage_mode','lost_sales'),commitment_strategy=execution_policy.get('commitment_strategy','includes'))
            record={'sku_id':sku,'location_id':loc,**result['ledger'][0]};ledger.append(record)
            states[(sku,loc)]=InventoryState(result['ending_on_hand'],result['ending_backlog'],result['ending_reserved'])
            # Consumed firm due demand becomes this policy's backlog/sales; it
            # cannot remain an overdue commitment and enter the next plan twice.
            for commitment in commitments:
                consumed_commitments.add(commitment['commitment_id'])
                current['customer_commitments'].append({**commitment,'known_at':end.isoformat(),'status':'CLOSED','open_qty':0,'reserved_qty':0})
            current['demand_periods'].append({'sku_id':sku,'location_id':loc,'period_start':at.isoformat(),'period_end':end.isoformat(),
                'known_at':end.isoformat(),'frequency':row.get('frequency','W'),'business_timezone':row.get('business_timezone','UTC'),
                'fulfilled_sales':record['fulfilled'],'coverage':True,
                'availability_state':'OBSERVED_STOCKOUT' if record['immediately_unmet'] else 'OBSERVED_AVAILABLE'})
            cost=costs.get(series_key(sku,loc))
            if cost:
                currency=cost['currency'];total=totals.setdefault(currency,{'holding':Decimal(0),'shortage':Decimal(0),'ordering':Decimal(0),'terminal':Decimal(0)})
                total['holding']+=decimal(cost['holding_per_period'])*record['on_hand']
                charge=record['lost_sales'] if execution_policy.get('shortage_mode','lost_sales')=='lost_sales' else (record['backlog'] if config.get('backorder_penalty','once')=='age' else record['newly_backordered'])
                total['shortage']+=decimal(cost['shortage_penalty'])*charge
                for placement in in_bucket_orders:
                    decision=placement['decision']
                    if decision['feasible_qty']:
                        fee=decimal(placement.get('supplier_fixed_fee',0))
                        if fee and decimal(cost.get('fixed_order_fee',0)):
                            raise ValueError('SIMULATION_FEE_DOUBLE_COUNT_RISK: use the shared supplier fee or an explicit per-line fee assumption, not both')
                        group=(decision['supplier_id'],decision['currency'],placement['order_at'])
                        if fee:
                            if decision['currency']!=currency:raise ValueError('CONSISTENT_SUPPLIER_FEE_CURRENCY_REQUIRED')
                            if group in charged_supplier_fees and charged_supplier_fees[group]!=fee:
                                raise ValueError('CONFLICTING_SIMULATED_SUPPLIER_FEES')
                            if group not in charged_supplier_fees:
                                total['ordering']+=fee;charged_supplier_fees[group]=fee
                        else:total['ordering']+=decimal(cost.get('fixed_order_fee',0))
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
        'unvalued_series':[series_key(sku,loc) for sku,loc in keys if series_key(sku,loc) not in costs],
        'scheduled_order_journal':schedule_journal,
        'ending_unplaced_proposals':[{k:r[k] for k in ('po_line_id','sku_id','location_id','order_at','ordered_qty')} for r in scheduled if not r.get('canceled') and timestamp(r['order_at'])>=max(timestamp(v['period_end']) for v in order)],
        'conservation_passed':all(r['conservation_passed'] for r in ledger),'terminal_accounting':'explicit values applied' if terminal else 'not valued; ending stock, backlog and pipeline reported',
        'ending':[{**{'sku_id':k[0],'location_id':k[1]},'on_hand':s.on_hand,'backlog':s.backlog,
                   'reserved':s.reserved,'pipeline':next(r['pipeline'] for r in reversed(ledger) if (r['sku_id'],r['location_id'])==k)} for k,s in states.items()],
        'runtime_seconds':time.perf_counter()-started,
        'assumptions':['Receipts at bucket start are available before fulfillment; mid-bucket receipts arrive after bucket demand',
            'Initial stock is reconciled usable inventory; supplier ETA is not actual future lead knowledge',
            'Historical sales feedback excludes fulfillment of old backlog to avoid counting original demand twice',
            'Unplaced proposals are not physical pipeline; scheduled-order convention: '+schedule_policy,
            'Variable future receipt delays are common seeded scenarios, not measured customer outcomes']})
