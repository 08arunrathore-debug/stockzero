"""Closed-loop scenario evaluation through the same forecast, planner and ledger.

This is a counterfactual simulator, not a savings claim. Forecast feedback is
each policy's own fulfilled sales; unavailable latent demand is never inferred.
"""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import random
import time

from stockzero.domain.schemas import CanonicalDataset,decimal,quanta,serialize,timestamp,series_key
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


def _po_revision_time(row):
    """Operational amendments need their effective time, separate from knowledge.

    Historical imports often only have knowledge timestamps. In that case they
    are the documented amendment-time assumption; order_at remains placement.
    """
    return timestamp(row.get('effective_from') or row.get('cancelled_at') or row.get('known_at') or row['order_at'])


def _replay_order_events(dataset,sku,location,origin,finish,initial):
    events=[{**event,'at':None} for event in initial];journal=[]
    registered={event['po_line_id'] for event in initial};versions={}
    receipts=known_rows(dataset['receipts'],finish,'receipt_at')
    for order in known_rows(dataset['purchase_order_lines'],finish,'order_at'):
        if (order['sku_id'],order['location_id'])==(sku,location):
            versions.setdefault(order['po_line_id'],[]).append(order)
    for key,records in versions.items():
        records.sort(key=lambda row:(_po_revision_time(row),timestamp(row.get('known_at') or row['order_at'])))
        if len({timestamp(row['order_at']) for row in records})!=1:
            raise ValueError('REPLAY_ORDER_PLACEMENT_REBINDING: order_at is immutable across PO versions')
        placed=timestamp(records[0]['order_at'])
        prior=[row for row in records if _po_revision_time(row)<=origin and timestamp(row.get('known_at') or row['order_at'])<=origin]
        late_initial=[row for row in records if _po_revision_time(row)<=origin and timestamp(row.get('known_at') or row['order_at'])>origin]
        if late_initial:raise ValueError('REPLAY_LATE_KNOWN_INITIAL_ORDER: reconcile origin pipeline explicitly')
        if prior:
            previous=prior[-1];ordered=quanta(previous['ordered_qty'])
            received=sum(quanta(row['accepted_qty'])+quanta(row.get('closure_qty') or 0) for row in receipts if row['po_line_id']==key and timestamp(row['receipt_at'])<=origin)
            canceled=quanta(previous.get('cancelled_qty') or 0)
            if str(previous.get('status','')).upper()=='CANCELLED':canceled=max(canceled,ordered-received)
            # Fully cancelled/received lines still have an identity that a later
            # amendment or cancellation reversal may reopen.
            if key not in registered:
                events.append({'kind':'receipt','at':None,'qty':0,'po_line_id':key,'initial_pipeline':True})
                registered.add(key)
        else:
            if placed<origin:raise ValueError('REPLAY_LATE_KNOWN_INITIAL_ORDER: reconcile origin pipeline explicitly')
            if placed>=finish:continue
            if _po_revision_time(records[0])>placed:
                raise ValueError('REPLAY_INITIAL_ORDER_VERSION_MUST_MATCH_PLACEMENT: supply the original placed quantity')
            ordered=quanta(records[0]['ordered_qty']);canceled=0
            events.append({'kind':'place_order','at':placed.isoformat(),'qty':ordered,'po_line_id':key})
        previous_at=None;previous_balance=None
        for row in records:
            at=_po_revision_time(row)
            if at<placed:raise ValueError('REPLAY_PO_REVISION_BEFORE_PLACEMENT')
            if (prior and at<=origin) or at>=finish:continue
            new_ordered=quanta(row['ordered_qty']);new_canceled=quanta(row.get('cancelled_qty') or 0)
            through=sum(quanta(receipt['accepted_qty'])+quanta(receipt.get('closure_qty') or 0) for receipt in receipts if receipt['po_line_id']==key and timestamp(receipt['receipt_at'])<=at)
            if str(row.get('status','')).upper()=='CANCELLED':new_canceled=max(new_canceled,new_ordered-through)
            balance=(new_ordered,new_canceled)
            if at==previous_at and balance!=previous_balance:
                raise ValueError('REPLAY_AMBIGUOUS_PO_EVENT_TIME: distinct quantity revisions need distinct effective times')
            previous_at=at;previous_balance=balance
            before=sum(quanta(receipt['accepted_qty'])+quanta(receipt.get('closure_qty') or 0) for receipt in receipts if receipt['po_line_id']==key and timestamp(receipt['receipt_at'])<at)
            outstanding=new_ordered-new_canceled-before
            if outstanding<0 or new_ordered-new_canceled-through<0:
                raise ValueError('REPLAY_PO_REVISION_BELOW_RECEIVED: amendment or cancellation exceeds unreceived balance')
            if str(row.get('status','')).upper() in ('CLOSED','RECEIVED') and new_ordered-new_canceled-through:
                raise ValueError('REPLAY_PO_CLOSED_WITH_UNEXPLAINED_BALANCE')
            delta_ordered=new_ordered-ordered;delta_canceled=new_canceled-canceled
            if delta_ordered or delta_canceled:
                events.append({'kind':'revise_po','at':at.isoformat(),'qty':outstanding,'po_line_id':key,
                    'ordered_delta':delta_ordered,'cancelled_delta':delta_canceled})
                journal.append({'po_line_id':key,'effective_at':at.isoformat(),'known_at':row.get('known_at') or row['order_at'],
                    'timing_basis':'effective_from' if row.get('effective_from') else 'cancelled_at' if row.get('cancelled_at') else 'known_at_assumed_effective',
                    'previous_ordered_qty':ordered,'ordered_qty':new_ordered,'previous_cancelled_qty':canceled,
                    'cancelled_qty':new_canceled,'outstanding_before_same_time_receipts':outstanding})
            ordered=new_ordered;canceled=new_canceled
    relevant=set(versions);seen=set()
    for receipt in receipts:
        if receipt['po_line_id'] not in relevant:continue
        at=timestamp(receipt['receipt_at']);known=timestamp(receipt.get('known_at') or receipt['receipt_at'])
        if at<=origin:
            if known>origin:raise ValueError('REPLAY_LATE_KNOWN_INITIAL_RECEIPT: reconcile origin pipeline explicitly')
            continue
        if at>=finish:continue
        if receipt['receipt_id'] in seen:raise ValueError('DUPLICATE_RECEIPT_ID')
        seen.add(receipt['receipt_id'])
        if receipt.get('closure_qty'):events.append({'kind':'cancel_po','at':receipt['receipt_at'],'qty':receipt['closure_qty'],'po_line_id':receipt['po_line_id']})
        if quanta(receipt['accepted_qty']):events.append({'kind':'receipt','at':receipt['receipt_at'],'qty':receipt['accepted_qty'],'po_line_id':receipt['po_line_id'],'initial_pipeline':False})
    return events,journal


def _reconcile_transfers(dataset,origin,finish,keys,strict=False):
    """Reconcile explicit dispatch/receipt links including goods in transit.

    A transfer is never invented from equal quantities. Unlinked legacy moves
    remain usable local stock events, with a visible unresolved reconciliation.
    """
    groups={};unlinked=[];scope=set(keys)
    for row in latest_versions(dataset['inventory_movements'],'movement_id',finish):
        if row['movement_type'] not in ('TRANSFER_IN','TRANSFER_OUT') or timestamp(row['event_at'])>=finish:continue
        if not row.get('transfer_id'):
            if origin<=timestamp(row['event_at']) and (row['sku_id'],row['location_id']) in scope:
                unlinked.append({'movement_id':row['movement_id'],'status':'UNLINKED_TRANSFER','qty_base':quanta(row['qty_base'])})
            continue
        groups.setdefault(row['transfer_id'],[]).append(row)
    results=[]
    for key,records in groups.items():
        if not any(origin<=timestamp(row['event_at']) and (row['sku_id'],row['location_id']) in scope for row in records):continue
        if any(not row.get('counterpart_location_id') or row['location_id']==row.get('counterpart_location_id') for row in records):
            raise ValueError('TRANSFER_COUNTERPART_REQUIRED: linked transfers need a distinct explicit counterpart location')
        bindings={(row['sku_id'],row['location_id'],row['counterpart_location_id']) if row['movement_type']=='TRANSFER_OUT'
            else (row['sku_id'],row['counterpart_location_id'],row['location_id']) for row in records}
        if len(bindings)!=1:raise ValueError('TRANSFER_ID_COLLISION: transfer product and source/destination must remain identical')
        sku,source,destination=next(iter(bindings));in_scope={(sku,source),(sku,destination)}<=scope
        transit=0;opening=0;sent=0;received=0
        for row in sorted(records,key=lambda item:(timestamp(item['event_at']),0 if item['movement_type']=='TRANSFER_OUT' else 1,item['movement_id'])):
            quantity=quanta(row['qty_base']);outbound=row['movement_type']=='TRANSFER_OUT';at=timestamp(row['event_at'])
            transit+=quantity if outbound else -quantity
            if transit<0:raise ValueError('TRANSFER_RECEIPT_EXCEEDS_DISPATCH: receipt requires an earlier linked dispatch')
            if at<origin:opening=transit
            elif outbound:sent+=quantity
            else:received+=quantity
        results.append({'transfer_id':key,'sku_id':sku,'source_location_id':source,'destination_location_id':destination,
            'opening_in_transit':opening,'dispatched':sent,'received':received,'ending_in_transit':transit,
            'conservation_passed':opening+sent-received==transit,'scope_complete':in_scope,
            'status':'RECONCILED' if in_scope and not transit else 'IN_TRANSIT' if in_scope else 'COUNTERPART_OUTSIDE_REPLAY_SCOPE'})
    if strict and (unlinked or any(not row['scope_complete'] for row in results)):
        raise ValueError('TRANSFER_RECONCILIATION_REQUIRED: supply linked counterpart records and replay both locations')
    complete=not unlinked and all(row['scope_complete'] and row['conservation_passed'] for row in results)
    return results,unlinked,complete if results or unlinked else None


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
    if type(config.get('require_transfer_pairs',False)) is not bool:raise ValueError('require_transfer_pairs must be an explicit boolean')
    transfers,unlinked_transfers,transfer_passed=_reconcile_transfers(dataset,origin,finish,keys,config.get('require_transfer_pairs',False))
    ledger=[];reconciliations=[];endings=[];revisions=[]
    for sku,loc in keys:
        periods=[r for r in rows if (r['sku_id'],r['location_id'])==(sku,loc)]
        if timestamp(periods[0]['period_start'])!=origin or timestamp(periods[-1]['period_end'])!=finish or any(timestamp(a['period_end'])!=timestamp(b['period_start']) for a,b in zip(periods,periods[1:])):
            raise ValueError('REPLAY_COMMON_COMPLETE_CALENDAR_REQUIRED')
        stock=latest_snapshot(dataset['inventory_snapshots'],sku,loc,origin)
        if stock is None or timestamp(stock['as_of'])!=origin:raise ValueError('INITIAL_SNAPSHOT_MUST_MATCH_ORIGIN')
        if stock.get('stock_basis') not in ('physical','available'):raise ValueError('STOCK_BASIS_REQUIRED')
        reserved=quanta(stock.get('reserved') or 0) if stock['stock_basis']=='physical' else 0
        state=InventoryState(quanta(stock['on_hand'])-(quanta(stock.get('unusable') or 0) if stock['stock_basis']=='physical' else 0),quanta(stock.get('initial_backlog') or 0),reserved)
        initial,_=remaining_supply(dataset,sku,loc,origin)
        events,journal=_replay_order_events(dataset,sku,loc,origin,finish,initial)
        revisions.extend({'sku_id':sku,'location_id':loc,**row} for row in journal)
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
        'order_revision_journal':revisions,'transfer_reconciliation':transfers,
        'unlinked_transfers':unlinked_transfers,'transfer_reconciliation_passed':transfer_passed,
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
    origin=timestamp(order[0]['period_start']);finish=max(timestamp(r['period_end']) for r in order);current=deepcopy(dataset)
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
    actual_receipts=[]  # Generated policy orders only; inherited execution is prepared separately.
    current.tables['receipts']=historical_receipts
    if dataset['customer_commitments']:
        current.tables['customer_commitments']=deepcopy(known_rows(dataset['customer_commitments'],origin))
    keys=sorted({(r['sku_id'],r['location_id']) for r in order});states={}
    opening_commitments={};opening_reserved={};opening_transfers=[]
    origin_commitments=latest_versions(current['customer_commitments'],'commitment_id',origin)
    # Validate source obligations before transferring them into simulated state;
    # synthetic closure records must not hide invalid source evidence.
    opening_candidates=[r for r in origin_commitments if (r['sku_id'],r['location_id']) in keys
                        and timestamp(r['due_at'])<origin and quanta(r['open_qty'])
                        and str(r.get('status','OPEN')).upper() not in ('CANCELLED','CLOSED','FULFILLED')]
    if opening_candidates:
        from stockzero.domain.contracts import validate_contracts
        commitment_errors=[issue for issue in validate_contracts(current,origin)
                           if issue.severity=='ERROR' and issue.table=='customer_commitments'
                           and (not issue.sku_id or (issue.sku_id,issue.location_id) in keys)]
        if commitment_errors:raise ValueError('INVALID_SIMULATION_OPENING_COMMITMENTS: '+','.join(sorted({i.code for i in commitment_errors})))
    for sku,loc in keys:
        snapshots=[r for r in known_rows(dataset['inventory_snapshots'],origin,'as_of') if (r['sku_id'],r['location_id'])==(sku,loc)]
        if not snapshots:raise ValueError('INITIAL_SNAPSHOT_REQUIRED')
        overdue_rows=[r for r in opening_candidates if (r['sku_id'],r['location_id'])==(sku,loc)]
        stock=latest_snapshot(dataset['inventory_snapshots'],sku,loc,origin) if overdue_rows else max(snapshots,key=lambda r:timestamp(r['as_of']))
        if timestamp(stock['as_of'])!=origin:raise ValueError('INITIAL_SNAPSHOT_MUST_MATCH_ORIGIN')
        if stock.get('stock_basis') not in ('physical','available'):raise ValueError('STOCK_BASIS_REQUIRED')
        reserved=quanta(stock.get('reserved') or 0) if stock['stock_basis']=='physical' else 0
        initial_policy=_effective_policy(current,sku,loc,origin,policy)
        if reserved and initial_policy.get('reservations_strategy')!='commitments':raise ValueError('SIMULATION_RESERVED_STOCK_REQUIRES_COMMITMENT_ACCOUNTING')
        usable=quanta(stock['on_hand'])-(quanta(stock.get('unusable') or 0) if stock['stock_basis']=='physical' else 0)
        backlog=quanta(stock.get('initial_backlog') or 0)
        if overdue_rows:
            if initial_policy.get('commitment_strategy') not in ('includes','incremental'):
                raise ValueError('SIMULATION_OPENING_COMMITMENT_ACCOUNTING_CONFIRMATION_REQUIRED')
            if initial_policy.get('shortage_mode','lost_sales')!='backorder':
                raise ValueError('SIMULATION_OPENING_COMMITMENTS_REQUIRE_BACKORDER_MODE')
            overdue=sum(quanta(r['open_qty']) for r in overdue_rows)
            snapshot_backlog=backlog
            if backlog:
                if initial_policy.get('backlog_includes_overdue_commitments') is True:backlog=max(backlog,overdue)
                elif initial_policy.get('backlog_includes_overdue_commitments') is False:backlog+=overdue
                else:raise ValueError('SIMULATION_OPENING_BACKLOG_ACCOUNTING_CONFIRMATION_REQUIRED')
            else:backlog=overdue
            allocated=sum(quanta(r.get('reserved_qty') or 0) for r in overdue_rows)
            if allocated and (stock['stock_basis']!='physical' or initial_policy.get('reservations_strategy')!='commitments' or allocated>reserved):
                raise ValueError('SIMULATION_OPENING_RESERVED_BACKLOG_MISMATCH')
            opening_reserved[(sku,loc)]=allocated
            opening_commitments.update({r['commitment_id']:r for r in overdue_rows})
            opening_transfers.append({'sku_id':sku,'location_id':loc,'at':origin.isoformat(),
                'commitment_ids':sorted(r['commitment_id'] for r in overdue_rows),
                'snapshot_backlog':snapshot_backlog,'overdue_commitment_qty':overdue,
                'opening_backlog':backlog,'reserved_backlog_qty':allocated})
        states[(sku,loc)]=InventoryState(usable,backlog,reserved)
    if opening_commitments:
        # Transfer only known opening obligations into the simulated ledger, not
        # observed historical fulfillment. Replace their working versions with
        # closed state at the boundary so residual backlog is not added twice.
        current.tables['customer_commitments']=[r for r in current['customer_commitments']
            if r['commitment_id'] not in opening_commitments]+[
            {**r,'known_at':origin.isoformat(),'status':'CLOSED','open_qty':0,'reserved_qty':0}
            for r in opening_commitments.values()]
    # Reconstruct only inherited order identities. Future historical placements
    # belong to the observed policy and must never enter a counterfactual.
    # Physical event time and report knowledge are deliberately separate: the
    # ledger executes effective events while planner inputs retain known_at.
    evidence_cutoff=finish-timedelta(microseconds=1)
    if any((r.get('sku_id'),r.get('location_id')) in keys and r.get('po_line_id') not in initial_po_ids and timestamp(r['order_at'])<=origin
           for r in known_rows(dataset['purchase_order_lines'],evidence_cutoff,'order_at')):
        raise ValueError('SIMULATION_LATE_KNOWN_INITIAL_ORDER: reconcile origin pipeline explicitly')
    inherited=CanonicalDataset(tables={
        'purchase_order_lines':[deepcopy(r) for r in known_rows(dataset['purchase_order_lines'],evidence_cutoff,'order_at') if r['po_line_id'] in initial_po_ids],
        'receipts':[deepcopy(r) for r in known_rows(dataset['receipts'],evidence_cutoff,'receipt_at') if r['po_line_id'] in initial_po_ids]})
    from stockzero.domain.contracts import validate_contracts
    errors=[issue for issue in validate_contracts(inherited,evidence_cutoff) if issue.severity=='ERROR']
    if errors:raise ValueError('INVALID_INHERITED_PIPELINE: '+','.join(sorted({issue.code for issue in errors})))
    timed_inherited={};physical_pipeline={};inherited_revisions=[]
    has_changes=any(origin<_po_revision_time(r)<finish for r in inherited['purchase_order_lines'])
    if has_changes and config.get('exogenous_initial_po_changes_confirmed') is not True:
        raise ValueError('SIMULATION_REPLAY_SCOPE: confirm initial PO amendments, cancellations and delivery-date updates are exogenous to the compared purchasing policies (exogenous_initial_po_changes_confirmed)')
    for sku,loc in keys:
        initial,_=remaining_supply(current,sku,loc,origin)
        events,journal=_replay_order_events(inherited,sku,loc,origin,finish,initial)
        physical_pipeline[(sku,loc)]={r['po_line_id']:quanta(r['qty']) for r in events if r.get('at') is None}
        timed_inherited[(sku,loc)]=[r for r in events if r.get('at') is not None]
        inherited_revisions.extend({'sku_id':sku,'location_id':loc,**r} for r in journal)
    current.tables['inventory_snapshots']=[]
    times=sorted({timestamp(r['period_start']) for r in order});ledger=[];decisions=[];history_trace=[];plans=[]
    horizon=quanta(config.get('horizon',16),'horizon',positive=True)
    if len(times)>520:raise ValueError('SIMULATION_REVIEW_LIMIT')
    delays=config.get('lead_delay_days',[0])
    if not delays or any(quanta(d,'lead_delay_days')>365 for d in delays):raise ValueError('Invalid lead delay scenarios')
    totals={};costs=config.get('costs',{});consumed_commitments=set(opening_commitments);scheduled=[];schedule_journal=[];charged_supplier_fees={}
    schedule_policy=config.get('scheduled_order_policy','hold_until_placement')
    if schedule_policy not in ('hold_until_placement','replace_at_review'):raise ValueError('UNKNOWN_SCHEDULED_ORDER_POLICY')
    def execution_events(sku,loc,begin,end):
        result=[{'kind':'receipt','at':None,'qty':quantity,'po_line_id':key,'initial_pipeline':True}
                for key,quantity in physical_pipeline[(sku,loc)].items()]
        result.extend(r for r in timed_inherited[(sku,loc)] if begin<=timestamp(r['at'])<end)
        placements=[r for r in scheduled if not r.get('canceled') and (r['sku_id'],r['location_id'])==(sku,loc) and begin<=timestamp(r['order_at'])<end]
        result.extend({'kind':'place_order','at':r['order_at'],'qty':r['ordered_qty'],'po_line_id':r['po_line_id']} for r in placements)
        generated_ids={r['po_line_id'] for r in scheduled if (r['sku_id'],r['location_id'])==(sku,loc)}
        for receipt in actual_receipts:
            if receipt['po_line_id'] not in generated_ids or not begin<=timestamp(receipt['receipt_at'])<end:continue
            result.append({'kind':'receipt','at':receipt['receipt_at'],'qty':receipt['accepted_qty'],'po_line_id':receipt['po_line_id'],'initial_pipeline':False})
        return result,placements

    for step,at in enumerate(times):
        for version in known_rows(dataset['purchase_order_lines'],at,'order_at'):
            if version['po_line_id'] in initial_po_ids and version not in current['purchase_order_lines']:
                current['purchase_order_lines'].append(deepcopy(version))
        for receipt in known_rows(inherited['receipts'],at,'receipt_at')+known_rows(actual_receipts,at,'receipt_at'):
            if receipt not in current['receipts']:current['receipts'].append(deepcopy(receipt))
        if dataset['customer_commitments']:
            for commitment in latest_versions(dataset['customer_commitments'],'commitment_id',at):
                identity=commitment['commitment_id']
                active=str(commitment.get('status','OPEN')).upper() not in ('CANCELLED','CLOSED','FULFILLED') and quanta(commitment['open_qty'])
                if identity in opening_commitments and active:
                    initial=opening_commitments[identity]
                    def binding(row):
                        return (row['sku_id'],row['location_id'],timestamp(row['due_at']),quanta(row['open_qty']),
                                quanta(row.get('reserved_qty') or 0),row.get('reservation_id'))
                    if binding(commitment)!=binding(initial):
                        raise ValueError('SIMULATION_OPENING_COMMITMENT_REVISION_REQUIRES_RECONCILIATION')
                if identity in consumed_commitments:continue
                if active and (commitment['sku_id'],commitment['location_id']) in keys and timestamp(commitment['due_at'])<at:
                    raise ValueError('SIMULATION_LATE_KNOWN_OVERDUE_COMMITMENT: reconcile the opening obligation explicitly')
                if commitment not in current['customer_commitments']:current['customer_commitments'].append(deepcopy(commitment))
        # Snapshots roll from the previous ledger, never from future supplied snapshots.
        for sku,loc in keys:
            # Boundary receipts are available for the review before demand. Use
            # a temporary projection for the observed snapshot; the real bucket
            # still starts from the previous state and records every event once.
            boundary_end=at+timedelta(microseconds=1)
            boundary,_=execution_events(sku,loc,at,boundary_end)
            execution_policy=_effective_policy(current,sku,loc,at,policy)
            observed=project_inventory(states[(sku,loc)],boundary,[{'at':at,'end':boundary_end,'quantity':0}],
                shortage_mode=execution_policy.get('shortage_mode','lost_sales'),commitment_strategy=execution_policy.get('commitment_strategy','includes'),
                opening_reserved_backlog=opening_reserved.get((sku,loc),0) if step==0 else 0)
            current['inventory_snapshots'].append({'sku_id':sku,'location_id':loc,'as_of':at.isoformat(),
                'known_at':at.isoformat(),'stock_basis':'physical','on_hand':observed['ending_on_hand'],'reserved':observed['ending_reserved'],'initial_backlog':observed['ending_backlog']})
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
            execution,in_bucket_orders=execution_events(sku,loc,at,end)
            for placement in in_bucket_orders:
                schedule_journal.append({'at':placement['order_at'],'event':'ORDER_PLACED','po_line_id':placement['po_line_id'],'quantity':placement['ordered_qty']})
            movements=_movement_events(dataset,sku,loc,at,end)
            if step==0 and (sku,loc) in opening_reserved and any(timestamp(event['at'])==at for event in movements):
                raise ValueError('SIMULATION_OPENING_COMMITMENT_BOUNDARY_MOVEMENT_REQUIRES_RECONCILIATION')
            execution.extend(movements)
            commitments=_commitments_due(dataset,sku,loc,at,end) if dataset['customer_commitments'] else []
            firm=sum(quanta(r['open_qty']) for r in commitments)
            reserved_firm=sum(quanta(r.get('reserved_qty') or 0) for r in commitments)
            execution_policy=_effective_policy(current,sku,loc,at,policy)
            result=project_inventory(states[(sku,loc)],execution,[{'at':at,'end':end,'quantity':qty,'firm_qty':firm,'reserved_fulfillment_qty':reserved_firm}],shortage_mode=execution_policy.get('shortage_mode','lost_sales'),commitment_strategy=execution_policy.get('commitment_strategy','includes'),
                opening_reserved_backlog=opening_reserved.get((sku,loc),0) if step==0 else 0)
            record={'sku_id':sku,'location_id':loc,**result['ledger'][0]};ledger.append(record)
            states[(sku,loc)]=InventoryState(result['ending_on_hand'],result['ending_backlog'],result['ending_reserved'])
            physical_pipeline[(sku,loc)]=result['ending_pipeline_by_order']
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
                        group=(decision['supplier_id'],decision['currency'],timestamp(placement['order_at']).isoformat())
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
        'scheduled_order_journal':schedule_journal,'initial_order_revision_journal':inherited_revisions,
        'ending_unplaced_proposals':[{k:r[k] for k in ('po_line_id','sku_id','location_id','order_at','ordered_qty')} for r in scheduled if not r.get('canceled') and timestamp(r['order_at'])>=max(timestamp(v['period_end']) for v in order)],
        'conservation_passed':all(r['conservation_passed'] for r in ledger),'terminal_accounting':'explicit values applied' if terminal else 'not valued; ending stock, backlog and pipeline reported',
        'ending':[{**{'sku_id':k[0],'location_id':k[1]},'on_hand':s.on_hand,'backlog':s.backlog,
                   'reserved':s.reserved,'pipeline':next(r['pipeline'] for r in reversed(ledger) if (r['sku_id'],r['location_id'])==k)} for k,s in states.items()],
        'runtime_seconds':time.perf_counter()-started,
        **({'opening_commitment_transfers':opening_transfers} if opening_transfers else {}),
        'assumptions':['Receipts at bucket start are available before fulfillment; mid-bucket receipts arrive after bucket demand',
            'Initial stock is reconciled usable inventory; supplier ETA is not actual future lead knowledge',
            'Usable inventory is observed at each review, including boundary receipts; PO/receipt knowledge remains point-in-time',
            'Inherited PO amendments, cancellations, reversals and ETA changes require explicit exogeneity confirmation; future historical placements are excluded',
            'Historical sales feedback excludes fulfillment of old backlog to avoid counting original demand twice',
            'Unplaced proposals are not physical pipeline; scheduled-order convention: '+schedule_policy,
            'Variable future receipt delays are common seeded scenarios, not measured customer outcomes']})
