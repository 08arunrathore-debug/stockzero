"""Explicit-input advanced policies. Proposals never place external orders."""
from dataclasses import dataclass
from datetime import timedelta
from stockzero.domain.schemas import quanta, decimal, timestamp,currency_code
from .constraints import constrain_order,OrderContext


def continuous_review(*,on_hand,outstanding,reserved,backlog,reorder_point,policy,
                      rule,fixed_quantity=None,order_up_to=None,confirmed=False):
    if confirmed is not True:raise ValueError('CONTINUOUS_POLICY_CONFIRMATION_REQUIRED')
    if policy not in ('sQ','sS'):raise ValueError('UNKNOWN_CONTINUOUS_POLICY')
    values={k:quanta(v,k) for k,v in dict(on_hand=on_hand,outstanding=outstanding,
      reserved=reserved,backlog=backlog,reorder_point=reorder_point).items()}
    position=values['on_hand']+values['outstanding']-values['reserved']-values['backlog']
    if policy=='sQ':quantity=quanta(fixed_quantity,'fixed_quantity',positive=True)
    else:
        ceiling=quanta(order_up_to,'order_up_to')
        if ceiling<values['reorder_point']:raise ValueError('ORDER_UP_TO_BELOW_REORDER_POINT')
        quantity=max(0,ceiling-position)
    triggered=position<=values['reorder_point']
    decision=constrain_order(quantity if triggered else 0,rule,OrderContext())
    return {'policy':policy,'inventory_position':position,'triggered':triggered,
            'decision':decision.to_dict(),'automatic_order':False,
            'assumption':'Reserved and backlog are disjoint commitments; outstanding includes only confirmed open supply.'}


@dataclass(frozen=True)
class Batch:
    batch_id:str
    quantity:int
    received_at:object
    expires_at:object
    unit_cost:object
    def __post_init__(self):
        if not self.batch_id:raise ValueError('BATCH_ID_REQUIRED')
        object.__setattr__(self,'quantity',quanta(self.quantity))
        object.__setattr__(self,'received_at',timestamp(self.received_at))
        object.__setattr__(self,'expires_at',timestamp(self.expires_at))
        object.__setattr__(self,'unit_cost',decimal(self.unit_cost))
        if self.expires_at<=self.received_at:raise ValueError('EXPIRY_MUST_FOLLOW_RECEIPT')


def project_fefo(batches,demands,*,as_of,minimum_remaining_days=0,through=None,confirmed=False):
    """Expiry at a timestamp precedes demand there; future batches cannot fill earlier demand."""
    if confirmed is not True:raise ValueError('BATCH_AND_EXPIRY_CONFIRMATION_REQUIRED')
    if len(batches)>10000 or len(demands)>10000:raise ValueError('BATCH_RESOURCE_LIMIT')
    days=quanta(minimum_remaining_days);origin=timestamp(as_of)
    by_id={b.batch_id:b for b in batches}
    if len(by_id)!=len(batches):raise ValueError('DUPLICATE_BATCH_ID')
    remaining={b.batch_id:b.quantity for b in batches};events=[];fulfilled=0;lost=0;expired=0;loss=decimal(0)
    ordered=sorted([(timestamp(d['at']),quanta(d['quantity'])) for d in demands])
    if any(at<origin for at,_ in ordered):raise ValueError('DEMAND_BEFORE_PROJECTION_ORIGIN')
    terminal=timestamp(through) if through is not None else (ordered[-1][0] if ordered else origin)
    if terminal<origin or (ordered and terminal<ordered[-1][0]):raise ValueError('PROJECTION_END_BEFORE_DEMAND')
    if not ordered or ordered[-1][0]<terminal:ordered.append((terminal,0))
    for at,quantity in ordered:
        waste=0
        for b in batches:
            if b.expires_at<=at and remaining[b.batch_id]:
                amount=remaining[b.batch_id];remaining[b.batch_id]=0;waste+=amount;expired+=amount;loss+=amount*b.unit_cost
        need=quantity;allocations=[]
        for b in sorted(batches,key=lambda b:(b.expires_at,b.received_at,b.batch_id)):
            if b.received_at>at or b.expires_at<=at+timedelta(days=days):continue
            take=min(need,remaining[b.batch_id]);remaining[b.batch_id]-=take;need-=take
            if take:allocations.append({'batch_id':b.batch_id,'quantity':take})
        fulfilled+=quantity-need;lost+=need
        total=sum(b.quantity for b in batches)
        if total!=sum(remaining.values())+fulfilled+expired:raise AssertionError('BATCH_CONSERVATION_FAILURE')
        events.append({'at':at.isoformat(),'demand':quantity,'filled':quantity-need,'unmet':need,
                       'expired':waste,'allocations':allocations,'remaining_total':sum(remaining.values()),'available_remaining':sum(remaining[b.batch_id] for b in batches if b.received_at<=at<b.expires_at)})
    return {'events':events,'remaining_by_batch':remaining,'fulfilled':fulfilled,'unmet':lost,
      'expired_units':expired,'expiry_loss':str(loss),'conserved':True,
      'scope':'Write-offs through the explicit projection end or final demand; future receipts unavailable until receipt.',
      'minimum_remaining_days':days}


def transfer_proposals(stock,needs,lanes,*,as_of,currency,confirmed=False):
    """Bounded deterministic transfers of confirmed excess, with no reuse of stock."""
    if confirmed is not True:raise ValueError('LOCATION_EXCESS_NEED_CONFIRMATION_REQUIRED')
    if max(len(stock),len(needs),len(lanes))>10000:raise ValueError('TRANSFER_RESOURCE_LIMIT')
    currency=currency_code(currency)
    remaining={k:quanta(v) for k,v in stock.items()};unmet={k:quanta(v) for k,v in needs.items()}
    origin=timestamp(as_of);proposals=[]
    validated=[];seen=set()
    for lane in lanes:
        key=(lane['sku_id'],lane['from_location'],lane['to_location'])
        if key in seen or key[1]==key[2]:raise ValueError('DUPLICATE_OR_SELF_TRANSFER_LANE')
        seen.add(key);days=quanta(lane['lead_days']);cost=decimal(lane['unit_cost']);cap=quanta(lane['capacity'])
        validated.append((cost,key,days,cap))
    for cost,(sku,source,dest),days,cap in sorted(validated):
        source_key=(sku,source);dest_key=(sku,dest)
        qty=min(remaining.get(source_key,0),unmet.get(dest_key,0),cap)
        if qty:
            remaining[source_key]-=qty;unmet[dest_key]-=qty
            proposals.append({'sku_id':sku,'from_location':source,'to_location':dest,'quantity':qty,
              'depart_at':origin.isoformat(),'arrive_at':(origin+timedelta(days=days)).isoformat(),
              'cost':str(cost*qty),'currency':currency,'automatic_transfer':False})
    return {'proposals':proposals,'remaining_excess':remaining,'uncovered_needs':unmet,
            'optimality':'Greedy explicit-cost ordering; not a globally optimal network flow.',
            'assumption':'Needs must be confirmed valid at arrival; stock is excess after local commitments.'}


def constrain_perishable_order(requirement,rule,*,receipt_at,expires_at,demand_before_expiry,existing_usable=0,confirmed=False):
    """Restrict purchasing to an explicit demand scenario inside usable shelf life."""
    from dataclasses import replace
    if confirmed is not True:raise ValueError('SHELF_LIFE_AND_DEMAND_SCENARIO_CONFIRMATION_REQUIRED')
    receipt=timestamp(receipt_at);expiry=timestamp(expires_at)
    if expiry<=receipt:raise ValueError('NO_USABLE_SHELF_LIFE_AT_RECEIPT')
    if len(demand_before_expiry)>10000:raise ValueError('SHELF_LIFE_DEMAND_RESOURCE_LIMIT')
    usable=quanta(existing_usable);total=0
    for row in demand_before_expiry:
        at=timestamp(row['at']);quantity=quanta(row['quantity'])
        if receipt<=at<expiry:total+=quantity
    cap=max(0,total-usable)
    bounded=replace(rule,total_cap=min(cap,rule.total_cap) if rule.total_cap is not None else cap)
    decision=constrain_order(requirement,bounded)
    return {'decision':decision.to_dict(),'shelf_life_quantity_cap':cap,
      'reason':'Explicit demand scenario before expiry less existing usable stock; not guaranteed sell-through.',
      'automatic_order':False}
