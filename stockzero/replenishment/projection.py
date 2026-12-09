"""Dated usable-stock ledger shared by forecasts and scenario simulation.

Demand occurs at bucket start. Mid-bucket supply is credited after that
bucket's demand (conservative for coarse data); exact arrival dates remain
visible. Physical usable stock, backlog, and order pipeline stay separate.
"""
from dataclasses import dataclass
from stockzero.domain.schemas import decimal,quanta,timestamp
from stockzero.ingestion.validation import known_rows


@dataclass(frozen=True)
class InventoryState:
    on_hand: int
    backlog: int = 0
    reserved: int = 0

    def __post_init__(self):
        quanta(self.on_hand,'on_hand');quanta(self.backlog,'backlog');quanta(self.reserved,'reserved')
        if self.reserved>self.on_hand:raise ValueError('Reservations exceed physical usable stock')


def remaining_supply(dataset,sku,location,as_of):
    """Subtract accepted partial receipts and cancellations once, at the cutoff."""
    cutoff=timestamp(as_of);versions={};issues=[];events=[]
    bindings={}
    for row in known_rows(dataset['purchase_order_lines'],cutoff,'order_at'):
        if timestamp(row.get('effective_from') or row.get('cancelled_at') or row.get('known_at') or row['order_at'])>cutoff:continue
        identity=(row['sku_id'],row['location_id'],row.get('supplier_id'))
        if row['po_line_id'] in bindings and bindings[row['po_line_id']]!=identity:raise ValueError('PO_LINE_ID_COLLISION: use a confirmed composite key')
        bindings[row['po_line_id']]=identity
    for row in known_rows(dataset['purchase_order_lines'],cutoff,'order_at'):
        effective=timestamp(row.get('effective_from') or row.get('cancelled_at') or row.get('known_at') or row['order_at'])
        if effective>cutoff:continue
        if (row['sku_id'],row['location_id'])!=(sku,location):continue
        key=row['po_line_id'];known=timestamp(row.get('known_at') or row['order_at']);version=(effective,known)
        if key not in versions or version>versions[key][0]:versions[key]=(version,row)
        elif version==versions[key][0] and row!=versions[key][1]:raise ValueError('CONFLICTING_PO_VERSION')
    receipts=known_rows(dataset['receipts'],cutoff,'receipt_at')
    ids=[r['receipt_id'] for r in receipts]
    if len(ids)!=len(set(ids)):raise ValueError('DUPLICATE_RECEIPT_ID')
    for key,(_,row) in versions.items():
        ordered=quanta(row['ordered_qty']);cancelled=quanta(row.get('cancelled_qty') or 0)
        accepted=sum(quanta(r['accepted_qty']) for r in receipts if r['po_line_id']==key)
        closed=sum(quanta(r.get('closure_qty') or 0) for r in receipts if r['po_line_id']==key)
        if accepted+closed+cancelled>ordered and row.get('overreceipt_approved') is not True:
            raise ValueError('PO_BALANCE_VIOLATION: receipts/cancellations exceed ordered quantity')
        if str(row.get('status','')).upper()=='CANCELLED':
            cancelled=max(cancelled,ordered-accepted-closed)
        remaining=max(0,ordered-accepted-closed-cancelled)
        if str(row.get('status','')).upper()=='CLOSED' and remaining:
            raise ValueError('PO_CLOSED_WITH_UNEXPLAINED_BALANCE')
        if not remaining:continue
        eta=row.get('eta')
        if not eta or timestamp(eta)<cutoff:
            issues.append({'code':'UNCERTAIN_RECEIPT_DATE','po_line_id':key,'quantity':remaining,
                           'message':'Overdue/undated supply excluded from usable dated receipts'})
            # Unknown-date quantities remain visible as outstanding pipeline.
            events.append({'kind':'receipt','at':None,'qty':remaining,'po_line_id':key,'initial_pipeline':True})
        else:
            events.append({'kind':'receipt','at':eta,'qty':remaining,'po_line_id':key,'initial_pipeline':True})
    return events,issues


def project_inventory(state,events,demand_path,calendar=None,*,shortage_mode='lost_sales',commitment_strategy='includes'):
    if shortage_mode not in ('lost_sales','backorder'):raise ValueError('Unknown shortage mode')
    if commitment_strategy not in ('includes','incremental'):raise ValueError('Confirm whether forecast includes commitments')
    stock=quanta(state.on_hand);backlog=quanta(state.backlog);reserved=quanta(state.reserved)
    if shortage_mode=='lost_sales' and backlog:raise ValueError('Existing backlog requires backorder mode or explicit cancellation')
    pending={};timed=[]
    for n,event in enumerate(events):
        item=dict(event);item['qty']=quanta(item['qty']);item.setdefault('po_line_id',f'event-{n}')
        if item['kind']=='receipt' and item.get('initial_pipeline',True):
            if item['po_line_id'] in pending:raise ValueError('Duplicate initial PO receipt event')
            pending[item['po_line_id']]=item['qty']
        if item.get('at') is not None:timed.append(item)
    priority={'place_order':0,'revise_po':1,'cancel_po':2,'receipt':3,'return':4,'transfer_in':4,'adjust_in':4,'release_reservation':5,'reserve':6,'transfer_out':7,'disposal':7,'adjust_out':7,'cancel_backlog':8}
    if any(e['kind'] not in priority for e in timed):raise ValueError('Unknown inventory event kind')
    timed.sort(key=lambda e:(timestamp(e['at']),priority[e['kind']],e['po_line_id']))
    cursor=0;ledger=[]
    previous_end=None
    for period in demand_path:
        begin=timestamp(period['at']);end=timestamp(period['end'])
        if begin>=end or (previous_end is not None and begin!=previous_end):raise ValueError('Demand buckets must be complete and consecutive')
        previous_end=end
        start_stock=stock;start_backlog=backlog;start_pipeline=sum(pending.values());start_reserved=reserved
        moves={'received':0,'placed':0,'cancelled_po':0,'ordered_qty_increased':0,'ordered_qty_reduced':0,
               'po_cancellation_reversed':0,'returns':0,'positive_adjustments':0,
               'negative_adjustments':0,'transfers_in':0,'transfers_out':0,'disposal':0,'cancelled_backlog':0,'reserved_added':0,'reserved_released':0}
        peak_stock=stock
        def apply_until(bound,inclusive=False):
            nonlocal cursor,stock,backlog,peak_stock,reserved
            while cursor<len(timed) and (timestamp(timed[cursor]['at'])<=bound if inclusive else timestamp(timed[cursor]['at'])<bound):
                event=timed[cursor];cursor+=1;quantity=event['qty'];key=event['po_line_id'];kind=event['kind']
                if kind=='place_order':
                    if key in pending:raise ValueError('Duplicate placed PO line')
                    pending[key]=quantity;moves['placed']+=quantity
                elif kind=='revise_po':
                    if key not in pending:raise ValueError('PO revision requires a registered order line')
                    changes=[]
                    for field in ('ordered_delta','cancelled_delta'):
                        value=decimal(event[field],nonnegative=False)
                        if value!=value.to_integral_value():raise ValueError('PO revision requires integer base quanta')
                        quanta(abs(value));changes.append(int(value))
                    ordered_delta,cancelled_delta=changes
                    if pending[key]+ordered_delta-cancelled_delta!=quantity:
                        raise ValueError('PO_REVISION_BALANCE_VIOLATION: amendment does not reconcile outstanding pipeline')
                    pending[key]=quantity
                    moves['ordered_qty_increased']+=max(0,ordered_delta)
                    moves['ordered_qty_reduced']+=max(0,-ordered_delta)
                    moves['cancelled_po']+=max(0,cancelled_delta)
                    moves['po_cancellation_reversed']+=max(0,-cancelled_delta)
                elif kind=='cancel_po':
                    if quantity>pending.get(key,0):raise ValueError('Cancellation exceeds outstanding order')
                    pending[key]-=quantity;moves['cancelled_po']+=quantity
                elif kind=='receipt':
                    accepted=min(quantity,pending.get(key,0))
                    if quantity>pending.get(key,0) and not event.get('cap_to_remaining',False):raise ValueError('Receipt exceeds remaining pipeline')
                    pending[key]=pending.get(key,0)-accepted;stock+=accepted;moves['received']+=accepted
                elif kind in ('return','transfer_in','adjust_in'):
                    stock+=quantity;moves[{'return':'returns','transfer_in':'transfers_in','adjust_in':'positive_adjustments'}[kind]]+=quantity
                elif kind in ('transfer_out','disposal','adjust_out'):
                    if quantity>stock-reserved:raise ValueError('Outbound movement exceeds unreserved physical usable stock')
                    stock-=quantity;moves[{'transfer_out':'transfers_out','disposal':'disposal','adjust_out':'negative_adjustments'}[kind]]+=quantity
                elif kind=='cancel_backlog':
                    if quantity>backlog:raise ValueError('Backlog cancellation exceeds backlog')
                    backlog-=quantity;moves['cancelled_backlog']+=quantity
                elif kind=='reserve':
                    if quantity>stock-reserved:raise ValueError('Reservation exceeds available stock')
                    reserved+=quantity;moves['reserved_added']+=quantity
                elif kind=='release_reservation':
                    if quantity>reserved:raise ValueError('Reservation release exceeds reserved stock')
                    reserved-=quantity;moves['reserved_released']+=quantity
                peak_stock=max(peak_stock,stock)
        apply_until(begin,True)
        filled_backorders=min(stock-reserved,backlog);stock-=filled_backorders;backlog-=filled_backorders
        forecast=quanta(period['quantity'],'scenario demand');firm=quanta(period.get('firm_qty',0),'firm demand')
        demand=max(forecast,firm) if commitment_strategy=='includes' else forecast+firm
        reserved_request=quanta(period.get('reserved_fulfillment_qty',0),'reserved fulfillment')
        if reserved_request>firm or reserved_request>demand:raise ValueError('Reserved fulfillment must be explicitly linked to firm demand')
        reserved_fulfilled=min(reserved,reserved_request)
        reserved-=reserved_fulfilled;stock-=reserved_fulfilled
        fulfilled=reserved_fulfilled+min(stock-reserved,demand-reserved_fulfilled);stock-=fulfilled-reserved_fulfilled;unmet=demand-fulfilled
        newly_backordered=unmet if shortage_mode=='backorder' else 0
        backlog+=newly_backordered
        apply_until(end)
        later_filled=min(stock-reserved,backlog);stock-=later_filled;backlog-=later_filled;filled_backorders+=later_filled
        pipeline=sum(pending.values())
        expected_stock=start_stock+moves['received']+moves['returns']+moves['positive_adjustments']+moves['transfers_in']-fulfilled-filled_backorders-moves['negative_adjustments']-moves['transfers_out']-moves['disposal']
        expected_backlog=start_backlog+newly_backordered-filled_backorders-moves['cancelled_backlog']
        expected_pipeline=(start_pipeline+moves['placed']+moves['ordered_qty_increased']+
            moves['po_cancellation_reversed']-moves['ordered_qty_reduced']-moves['received']-moves['cancelled_po'])
        expected_reserved=start_reserved+moves['reserved_added']-moves['reserved_released']-reserved_fulfilled
        if (stock,backlog,pipeline)!=(expected_stock,expected_backlog,expected_pipeline) or min(stock,backlog,pipeline)<0:
            raise ValueError('INVENTORY_CONSERVATION_FAILURE')
        if reserved!=expected_reserved or not 0<=reserved<=stock:raise ValueError('RESERVATION_CONSERVATION_FAILURE')
        ledger.append({'at':begin.isoformat(),'end':end.isoformat(),'start_on_hand':start_stock,
            'start_backlog':start_backlog,'start_pipeline':start_pipeline,**moves,'demand':demand,
            'forecast_demand':forecast,'firm_demand':firm,'fulfilled':fulfilled,'filled_backorders':filled_backorders,
            'start_reserved':start_reserved,'reserved_fulfilled':reserved_fulfilled,'reserved':reserved,'available_on_hand':stock-reserved,
            'newly_backordered':newly_backordered,'lost_sales':unmet if shortage_mode=='lost_sales' else 0,
            'immediately_unmet':unmet,'on_hand':stock,'peak_on_hand':peak_stock,'backlog':backlog,'pipeline':pipeline,'conservation_passed':True})
    return {'ledger':ledger,'earliest_shortage_at':next((r['at'] for r in ledger if r['immediately_unmet'] or r['backlog']),None),
            'ending_on_hand':stock,'ending_backlog':backlog,'ending_reserved':reserved,'ending_pipeline':sum(pending.values()),
            'ending_pipeline_by_order':dict(pending),
            'unprocessed_events':timed[cursor:],'note':'Demand at bucket start; mid-bucket supply credited after demand. Coarse timing is conservative, not a daily allocation.'}
