"""Dated usable-stock ledger shared by forecasts and scenario simulation.

Demand occurs at bucket start. Mid-bucket supply is credited after that
bucket's demand (conservative for coarse data); exact arrival dates remain
visible. Physical usable stock, backlog, and order pipeline stay separate.
"""
from dataclasses import dataclass
from stockzero.domain.schemas import decimal,quanta,timestamp
from stockzero.ingestion.validation import known_rows


class InsufficientUsableStock(ValueError):
    """A firm outbound or reservation movement cannot execute in this scenario."""


@dataclass(frozen=True)
class InventoryState:
    on_hand: int
    backlog: int = 0
    reserved: int = 0

    def __post_init__(self):
        quanta(self.on_hand,'on_hand');quanta(self.backlog,'backlog');quanta(self.reserved,'reserved')
        if self.reserved>self.on_hand:raise ValueError('Reservations exceed physical usable stock')


def verify_ledger(rows):
    """Validate materialized ledger arithmetic and continuity independent of review."""
    prev=None
    moves=('received','returns','positive_adjustments','transfers_in','fulfilled','filled_backorders',
           'negative_adjustments','transfers_out','disposal','newly_backordered','cancelled_backlog',
           'placed','ordered_qty_increased','po_cancellation_reversed','ordered_qty_reduced','cancelled_po',
           'reserved_added','reserved_released','reserved_fulfilled','lost_sales','immediately_unmet','demand',
           'forecast_demand','firm_demand','peak_on_hand','available_on_hand','on_hand','backlog','pipeline','reserved',
           'start_on_hand','start_backlog','start_pipeline','start_reserved')
    for row in rows:
        try:
            q={k:quanta(row[k],k) for k in moves}
            reserved_backorders=quanta(row.get('reserved_backorders_fulfilled',0),'reserved_backorders_fulfilled')
            if timestamp(row['at'])>=timestamp(row['end']):raise ValueError('ledger interval')
            if prev is not None:
                if timestamp(prev['end'])!=timestamp(row['at']) or any(previous!=q['start_'+name] for name,previous in
                    ((key,quanta(prev[key])) for key in ('on_hand','backlog','pipeline','reserved'))):
                    raise ValueError('ledger continuity')
            stock=q['start_on_hand']+q['received']+q['returns']+q['positive_adjustments']+q['transfers_in']-q['fulfilled']-q['filled_backorders']-q['negative_adjustments']-q['transfers_out']-q['disposal']
            backlog=q['start_backlog']+q['newly_backordered']-q['filled_backorders']-q['cancelled_backlog']
            pipeline=q['start_pipeline']+q['placed']+q['ordered_qty_increased']+q['po_cancellation_reversed']-q['ordered_qty_reduced']-q['received']-q['cancelled_po']
            reserved=q['start_reserved']+q['reserved_added']-q['reserved_released']-q['reserved_fulfilled']-reserved_backorders
            if (stock,backlog,pipeline,reserved)!=(q['on_hand'],q['backlog'],q['pipeline'],q['reserved']):
                raise ValueError('ledger balances')
            if (q['reserved']>stock or q['start_reserved']>q['start_on_hand'] or q['available_on_hand']!=stock-reserved
                    or q['fulfilled']+q['immediately_unmet']!=q['demand']
                    or q['newly_backordered']+q['lost_sales']!=q['immediately_unmet']
                    or q['reserved_fulfilled']>q['fulfilled']
                    or reserved_backorders>min(q['filled_backorders'],q['start_reserved'],q['start_backlog'])
                    or (prev is not None and reserved_backorders)
                    or q['peak_on_hand']<max(q['start_on_hand'],stock)
                    or row.get('conservation_passed') is not True):
                raise ValueError('ledger state')
        except (ValueError,KeyError,TypeError) as exc:
            raise ValueError('EXPORTED_LEDGER_IMBALANCE: '+str(exc)) from exc
        prev=row


def remaining_supply(dataset,sku,location,as_of):
    """Subtract accepted partial receipts and cancellations once, at the cutoff."""
    from .lead_time import known_po_versions
    cutoff=timestamp(as_of);issues=[];events=[]
    versions={k:v for k,v in known_po_versions(dataset['purchase_order_lines'],cutoff).items()
              if (v[1]['sku_id'],v[1]['location_id'])==(sku,location)}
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


def project_inventory(state,events,demand_path,calendar=None,*,shortage_mode='lost_sales',commitment_strategy='includes',opening_reserved_backlog=0):
    if shortage_mode not in ('lost_sales','backorder'):raise ValueError('Unknown shortage mode')
    if commitment_strategy not in ('includes','incremental'):raise ValueError('Confirm whether forecast includes commitments')
    stock=quanta(state.on_hand);backlog=quanta(state.backlog);reserved=quanta(state.reserved)
    opening_reserved_backlog=quanta(opening_reserved_backlog,'opening_reserved_backlog')
    if opening_reserved_backlog>min(reserved,backlog):raise ValueError('OPENING_RESERVED_BACKLOG_MISMATCH')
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
                    if quantity>stock-reserved:raise InsufficientUsableStock('Outbound movement exceeds unreserved physical usable stock')
                    stock-=quantity;moves[{'transfer_out':'transfers_out','disposal':'disposal','adjust_out':'negative_adjustments'}[kind]]+=quantity
                elif kind=='cancel_backlog':
                    if quantity>backlog:raise ValueError('Backlog cancellation exceeds backlog')
                    backlog-=quantity;moves['cancelled_backlog']+=quantity
                elif kind=='reserve':
                    if quantity>stock-reserved:raise InsufficientUsableStock('Reservation exceeds available stock')
                    reserved+=quantity;moves['reserved_added']+=quantity
                elif kind=='release_reservation':
                    if quantity>reserved:raise ValueError('Reservation release exceeds reserved stock')
                    reserved-=quantity;moves['reserved_released']+=quantity
                peak_stock=max(peak_stock,stock)
        apply_until(begin,True)
        reserved_backorders=opening_reserved_backlog if not ledger else 0
        if reserved_backorders>min(reserved,backlog):raise ValueError('OPENING_RESERVED_BACKLOG_MOVEMENT_CONFLICT')
        reserved-=reserved_backorders;stock-=reserved_backorders;backlog-=reserved_backorders
        unreserved_backorders=min(stock-reserved,backlog);stock-=unreserved_backorders;backlog-=unreserved_backorders
        filled_backorders=reserved_backorders+unreserved_backorders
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
        expected_reserved=start_reserved+moves['reserved_added']-moves['reserved_released']-reserved_fulfilled-reserved_backorders
        if (stock,backlog,pipeline)!=(expected_stock,expected_backlog,expected_pipeline) or min(stock,backlog,pipeline)<0:
            raise ValueError('INVENTORY_CONSERVATION_FAILURE')
        if reserved!=expected_reserved or not 0<=reserved<=stock:raise ValueError('RESERVATION_CONSERVATION_FAILURE')
        ledger.append({'at':begin.isoformat(),'end':end.isoformat(),'start_on_hand':start_stock,
            'start_backlog':start_backlog,'start_pipeline':start_pipeline,**moves,'demand':demand,
            'forecast_demand':forecast,'firm_demand':firm,'fulfilled':fulfilled,'filled_backorders':filled_backorders,
            'start_reserved':start_reserved,'reserved_fulfilled':reserved_fulfilled,'reserved':reserved,'available_on_hand':stock-reserved,
            'newly_backordered':newly_backordered,'lost_sales':unmet if shortage_mode=='lost_sales' else 0,
            'immediately_unmet':unmet,'on_hand':stock,'peak_on_hand':peak_stock,'backlog':backlog,'pipeline':pipeline,'conservation_passed':True,**({'reserved_backorders_fulfilled':reserved_backorders} if reserved_backorders else {})})
    return {'ledger':ledger,'earliest_shortage_at':next((r['at'] for r in ledger if r['immediately_unmet'] or r['backlog']),None),
            'ending_on_hand':stock,'ending_backlog':backlog,'ending_reserved':reserved,'ending_pipeline':sum(pending.values()),
            'ending_pipeline_by_order':dict(pending),
            'unprocessed_events':timed[cursor:],'note':'Demand at bucket start; mid-bucket supply credited after demand. Coarse timing is conservative, not a daily allocation.'}
