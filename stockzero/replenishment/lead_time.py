"""Calendar-aware dates without rounding a ten-day lead down to one week."""
from dataclasses import dataclass, field
from datetime import timedelta, time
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

    def __post_init__(self):
        quanta(self.lead,'lead')
        quanta(self.bucket_days,'bucket_days',positive=True)
        if self.unit not in ('calendar_days','business_days','buckets'):
            raise ValueError('Unknown lead time unit')
        for days in (self.order_weekdays,self.receive_weekdays):
            if not days or any(isinstance(d,bool) or d not in range(7) for d in days):
                raise ValueError('Calendar needs valid weekdays')
        time.fromisoformat(self.cutoff)
        ZoneInfo(self.timezone)


def feasible_dates(as_of,policy):
    local=timestamp(as_of).astimezone(ZoneInfo(policy.timezone))
    closed=set(policy.holidays)
    order=local
    if local.timetz().replace(tzinfo=None)>time.fromisoformat(policy.cutoff):
        order=(local+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
    for _ in range(370):
        if order.weekday() in policy.order_weekdays and order.date().isoformat() not in closed:
            break
        order=(order+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
    else:
        raise ValueError('No feasible supplier order date within one year')
    receipt=order
    days=policy.lead*(policy.bucket_days if policy.unit=='buckets' else 1)
    if policy.unit=='business_days':
        if days>1000:
            raise ValueError('Lead time exceeds planning limit')
        for _ in range(days):
            receipt+=timedelta(days=1)
            while receipt.weekday() not in policy.receive_weekdays or receipt.date().isoformat() in closed:
                receipt+=timedelta(days=1)
    else:
        receipt+=timedelta(days=days)
    for _ in range(370):
        if receipt.weekday() in policy.receive_weekdays and receipt.date().isoformat() not in closed:
            return order,receipt
        receipt+=timedelta(days=1)
    raise ValueError('No feasible receiving date within one year')


def empirical_leads(orders,receipts,as_of,minimum=20):
    """Open and not-yet-known orders are censored, not completed observations."""
    cutoff=timestamp(as_of); values=[]
    for order in orders:
        if timestamp(order.get('known_at',order['order_at']))>cutoff:
            continue
        matching=[r for r in receipts if r['po_line_id']==order['po_line_id']
                  and timestamp(r.get('known_at',r['receipt_at']))<=cutoff
                  and timestamp(r['receipt_at'])<=cutoff]
        if sum(quanta(r['accepted_qty']) for r in matching)<quanta(order['ordered_qty']):
            continue
        end=max(timestamp(r['receipt_at']) for r in matching)
        days=(end-timestamp(order['order_at'])).total_seconds()/86400
        if days<0:
            raise ValueError('Receipt precedes order')
        values.append(days)
    return {'completed_observations':len(values),'values_days':values if len(values)>=minimum else [],
            'status':'empirical_scenarios' if len(values)>=minimum else 'confirmed_fixed_lead_required',
            'note':'Completion-selected lead times can be biased; unresolved open orders remain censored.'}
