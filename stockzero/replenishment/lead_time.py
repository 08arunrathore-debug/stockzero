"""Calendar-aware dates without rounding a ten-day lead down to one week."""
from dataclasses import dataclass, field,replace
from datetime import timedelta, time,date
from zoneinfo import ZoneInfo
from stockzero.domain.schemas import quanta,timestamp


@dataclass(frozen=True)
class LeadTimePolicy:
    lead: int
    unit: str = 'calendar_days'
    order_weekdays: tuple = tuple(range(7))
    receive_weekdays: tuple = tuple(range(7))
    holidays: tuple = ()
    cutoff: str = '23:59:59'
    timezone: str = 'UTC'
    bucket_days: int = 7
    order_holidays: tuple = ()
    receive_holidays: tuple = ()

    def __post_init__(self):
        quanta(self.lead,'lead')
        quanta(self.bucket_days,'bucket_days',positive=True)
        if self.unit not in ('calendar_days','business_days','buckets'):
            raise ValueError('Unknown lead time unit')
        for days in (self.order_weekdays,self.receive_weekdays):
            if not days or any(not isinstance(d,int) or isinstance(d,bool) or d not in range(7) for d in days):
                raise ValueError('Calendar needs valid weekdays')
        if time.fromisoformat(self.cutoff).tzinfo is not None:raise ValueError('Cutoff must be local wall-clock time; timezone is a separate field')
        for value in (*self.holidays,*self.order_holidays,*self.receive_holidays):
            if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:raise ValueError('Calendar holidays require ISO dates')
        ZoneInfo(self.timezone)


def feasible_dates(as_of,policy):
    local=timestamp(as_of).astimezone(ZoneInfo(policy.timezone))
    order_closed=set(policy.holidays)|set(policy.order_holidays)
    receive_closed=set(policy.holidays)|set(policy.receive_holidays)
    order=local
    if local.timetz().replace(tzinfo=None)>time.fromisoformat(policy.cutoff):
        order=(local+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
    for _ in range(370):
        if order.weekday() in policy.order_weekdays and order.date().isoformat() not in order_closed:
            break
        order=(order+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
    else:
        raise ValueError('No feasible supplier order date within one year')
    receipt=order
    days=policy.lead*(policy.bucket_days if policy.unit=='buckets' else 1)
    if days>1000:raise ValueError('Lead time exceeds planning limit (1000 native/calendar days)')
    if policy.unit=='business_days':
        for _ in range(days):
            receipt+=timedelta(days=1)
            while receipt.weekday() not in policy.receive_weekdays or receipt.date().isoformat() in receive_closed:
                receipt+=timedelta(days=1)
    else:
        receipt+=timedelta(days=days)
    for _ in range(370):
        if receipt.weekday() in policy.receive_weekdays and receipt.date().isoformat() not in receive_closed:
            return order,receipt
        receipt+=timedelta(days=1)
    raise ValueError('No feasible receiving date within one year')


def known_po_versions(orders,as_of):
    cutoff=timestamp(as_of);versions={};bindings={}
    for order in orders:
        start=timestamp(order['order_at']);known=timestamp(order.get('known_at') or order['order_at'])
        effective=timestamp(order.get('effective_from') or order.get('cancelled_at') or known)
        if start>cutoff or known>cutoff or effective>cutoff:continue
        key=order['po_line_id'];identity=(order.get('sku_id'),order.get('location_id'),order.get('supplier_id'))
        if key in bindings and bindings[key]!=identity:raise ValueError('PO_LINE_ID_COLLISION')
        bindings[key]=identity
        version=(effective,known)
        if key not in versions or version>versions[key][0]:versions[key]=(version,order)
        elif version==versions[key][0] and order!=versions[key][1]:raise ValueError('CONFLICTING_PO_VERSION')
    return versions


def empirical_leads(orders,receipts,as_of,minimum=20):
    """Completion lead observations, linked and strictly known/effective at origin.

    Canceled/closed-short orders are not full-delivery observations. No survival
    distribution or reliability for the censored open population is fabricated.
    """
    minimum=quanta(minimum,'minimum lead observations',positive=True)
    cutoff=timestamp(as_of);values=[];versions={};bindings={};on_time=[];excluded=0;censored=0
    versions=known_po_versions(orders,as_of)
    usable={};receipt_ids=set()
    for index,receipt in enumerate(receipts):
        if receipt.get('po_line_id') not in versions:continue
        at=timestamp(receipt['receipt_at']);known=timestamp(receipt.get('known_at') or receipt['receipt_at'])
        if at>cutoff or known>cutoff:continue
        receipt_id=receipt.get('receipt_id',('legacy-unidentified-receipt',index))
        if receipt_id in receipt_ids:raise ValueError('DUPLICATE_RECEIPT_ID')
        receipt_ids.add(receipt_id);usable.setdefault(receipt['po_line_id'],[]).append(receipt)
    for key,(_,order) in sorted(versions.items()):
        quantity=quanta(order['ordered_qty']);matching=usable.get(key,[])
        if any(timestamp(r['receipt_at'])<timestamp(order['order_at']) for r in matching):raise ValueError('Receipt precedes order')
        accepted=sum(quanta(r['accepted_qty']) for r in matching)
        canceled=quanta(order.get('cancelled_qty') or 0)+sum(quanta(r.get('closure_qty') or 0) for r in matching)
        if accepted+canceled>quantity and order.get('overreceipt_approved') is not True:raise ValueError('PO_BALANCE_VIOLATION')
        if not quantity or canceled or str(order.get('status','')).upper()=='CANCELLED':excluded+=1;continue
        if accepted<quantity:censored+=1;continue
        positive=sorted((r for r in matching if quanta(r['accepted_qty'])),key=lambda r:timestamp(r['receipt_at']))
        running=0
        for receipt in positive:
            running+=quanta(receipt['accepted_qty'])
            if running>=quantity:end=timestamp(receipt['receipt_at']);break
        values.append((end-timestamp(order['order_at'])).total_seconds()/86400)
        if order.get('eta'):on_time.append(end<=timestamp(order['eta']))
    return {'completed_observations':len(values),'values_days':values if len(values)>=minimum else [],
            'censored_orders':censored,'excluded_cancelled_or_zero_orders':excluded,
            'completed_on_time_fraction':sum(on_time)/len(on_time) if on_time else None,
            'completed_with_eta':len(on_time),'minimum_observations':minimum,
            'status':'empirical_scenarios' if len(values)>=minimum else 'confirmed_fixed_lead_required',
            'note':'Completion-selected empirical calendar-day leads; open orders are censored. Completed-only on-time fraction is not overall supplier reliability.'}


def supplier_lead_scenarios(dataset,term,as_of,settings,calendar):
    """Return explicit receipt calendars plus evidence, never a silent fallback."""
    mode=settings.get('lead_time_mode','fixed')
    if mode in ('fixed','deterministic'):return [calendar],{'status':'confirmed_fixed' if term.get('confirmed') else 'unconfirmed_fixed','values_days':[]}
    if mode=='scenario':
        values=settings.get('lead_time_scenarios_days')
        if settings.get('lead_scenarios_confirmed') is not True or not isinstance(values,(list,tuple)) or not values:
            raise ValueError('EXPLICIT_LEAD_SCENARIOS_REQUIRED')
        if len(values)>1000:raise ValueError('LEAD_SCENARIO_RESOURCE_LIMIT')
        values=[quanta(value,'scenario lead days') for value in values]
        if any(value>1000 for value in values):raise ValueError('LEAD_SCENARIO_EXCEEDS_PLANNING_LIMIT')
        return [replace(calendar,lead=value,unit='calendar_days') for value in values],{'status':'confirmed_scenario_assumption','values_days':values,'note':'User-confirmed scenarios, not measured supplier reliability'}
    if mode!='empirical':raise ValueError('UNKNOWN_LEAD_TIME_MODE')
    orders=[r for r in dataset['purchase_order_lines'] if (r.get('sku_id'),r.get('location_id'),r.get('supplier_id'))==(term['sku_id'],term.get('location_id'),term['supplier_id'])]
    evidence=empirical_leads(orders,dataset['receipts'],as_of,settings.get('minimum_lead_observations',20))
    if not evidence['values_days']:
        if settings.get('insufficient_lead_action')!='confirmed_fixed' or term.get('confirmed') is not True:
            raise ValueError('EMPIRICAL_LEAD_HISTORY_INSUFFICIENT: confirm a fixed lead fallback explicitly')
        evidence['status']='explicit_confirmed_fixed_fallback'
        return [calendar],evidence
    from math import ceil
    days=[ceil(v) for v in evidence['values_days']]
    if any(v>1000 for v in days):raise ValueError('EMPIRICAL_LEAD_EXCEEDS_PLANNING_LIMIT')
    evidence['rounding']='Observed elapsed days rounded upward to calendar days; receiving/order calendars applied.'
    return [replace(calendar,lead=v,unit='calendar_days') for v in days],evidence
