"""Bounded optional multi-supplier proposals under explicit matched scenarios.

Each scenario specifies received fractions and arrival eligibility. Probabilities
are supplied assumptions, never fitted from sparse supplier diagnostics.
"""
from dataclasses import dataclass,field
from itertools import product
from math import lcm
from stockzero.domain.schemas import decimal,quanta,serialize
from .constraints import SupplierRule,constrain_order,OrderContext,verify_decision,quantity_cost

@dataclass(frozen=True)
class SupplierAlternative:
    rule:SupplierRule
    capacity:int
    fixed_cost:object=0
    minimum_spend:object=0
    emergency:bool=False
    calendar_eligible:bool=True
    evidence_basis:str='confirmed_terms'
    def __post_init__(self):
        object.__setattr__(self,'capacity',quanta(self.capacity))
        object.__setattr__(self,'fixed_cost',decimal(self.fixed_cost))
        object.__setattr__(self,'minimum_spend',decimal(self.minimum_spend))
        if type(self.emergency)is not bool or type(self.calendar_eligible)is not bool:raise ValueError('EXPLICIT_SUPPLIER_FLAGS_REQUIRED')
        if not isinstance(self.rule.supplier_id,str) or not self.rule.supplier_id.strip():raise ValueError('SUPPLIER_ID_REQUIRED')
        if not self.rule.confirmed or self.rule.unit_price is None:raise ValueError('CONFIRMED_SUPPLIER_PRICE_REQUIRED')
        if self.evidence_basis not in ('confirmed_terms','observed_history','user_assumption'):raise ValueError('SUPPLIER_EVIDENCE_BASIS_REQUIRED')


def _options(alternative,maximum_units):
    rule=alternative.rule;step=lcm(rule.pack_size,rule.order_multiple,rule.purchase_to_base)
    upper=min(alternative.capacity,maximum_units,rule.total_cap if rule.total_cap is not None else maximum_units)
    if not alternative.calendar_eligible:return [constrain_order(0,rule)]
    if upper//step>2000:raise ValueError('SUPPLIER_CANDIDATE_LIMIT: reduce confirmed maximum_units')
    result=[constrain_order(0,rule)]
    for qty in range(step,upper+1,step):
        decision=constrain_order(qty,rule,OrderContext(capacity_remaining=alternative.capacity))
        if decision.feasible_qty!=qty or verify_decision(decision,rule,OrderContext(capacity_remaining=alternative.capacity)):continue
        if decision.estimated_total<alternative.minimum_spend:continue
        result.append(decision)
    return result


def verify_allocation(decisions,alternatives,*,budget=None,allow_emergency=False,maximum_units):
    """Recompute constraints and every money amount independently of ranking."""
    if len(decisions)!=len(alternatives):raise ValueError('ALLOCATION_SHAPE_MISMATCH')
    total=decimal(0);quantity=0;errors=[]
    for d,a in zip(decisions,alternatives):
        errors.extend(verify_decision(d,a.rule,OrderContext(capacity_remaining=a.capacity)))
        quantity+=d.feasible_qty
        cost=quantity_cost(a.rule,d.feasible_qty)
        if d.feasible_qty:
            if not a.calendar_eligible:errors.append('SUPPLIER_CALENDAR_CLOSED')
            if a.emergency and not allow_emergency:errors.append('EMERGENCY_NOT_AUTHORIZED')
            if cost<a.minimum_spend:errors.append('SUPPLIER_MINIMUM_SPEND')
            total+=cost+a.fixed_cost
    if quantity>quanta(maximum_units):errors.append('TOTAL_QUANTITY_LIMIT')
    if budget is not None and total>decimal(budget):errors.append('BUDGET_LIMIT')
    return errors,total


def select_suppliers(alternatives,scenarios,*,maximum_units,shortage_cost,holding_cost,
                     budget=None,allow_emergency=False,confirmed=False,max_combinations=100000):
    if confirmed is not True:raise ValueError('SUPPLIER_SCENARIOS_AND_COSTS_CONFIRMATION_REQUIRED')
    if not 1<=len(alternatives)<=6 or not 1<=len(scenarios)<=100:raise ValueError('SUPPLIER_RESOURCE_LIMIT')
    if type(allow_emergency)is not bool:raise ValueError('EXPLICIT_EMERGENCY_AUTHORIZATION_REQUIRED')
    maximum_units=quanta(maximum_units);shortage_cost=decimal(shortage_cost);holding_cost=decimal(holding_cost)
    ids=[a.rule.supplier_id for a in alternatives]
    if len(set(ids))!=len(ids):raise ValueError('DUPLICATE_SUPPLIER_ALTERNATIVE')
    currencies={a.rule.currency for a in alternatives}
    if len(currencies)!=1:raise ValueError('SUPPLIER_COMPARISON_REQUIRES_ONE_CURRENCY')
    checked=[]
    for scenario in scenarios:
        probability=decimal(scenario['probability']);demand=quanta(scenario['demand'])
        if set(scenario['received_fraction'])!=set(ids):raise ValueError('EXPLICIT_EVERY_SUPPLIER_SCENARIO_REQUIRED')
        fractions={k:decimal(v) for k,v in scenario['received_fraction'].items()}
        if any(v>1 for v in fractions.values()):raise ValueError('INVALID_RECEIVED_FRACTION')
        checked.append((probability,demand,fractions))
    if sum(p for p,_,_ in checked)!=1:raise ValueError('SCENARIO_PROBABILITIES_MUST_SUM_EXACTLY_TO_ONE')
    choices=[_options(a,maximum_units) if allow_emergency or not a.emergency else [constrain_order(0,a.rule)] for a in alternatives]
    count=1
    for options in choices:count*=len(options)
    if type(max_combinations)is not int or not 1<=max_combinations<=100000 or count>max_combinations:
        raise ValueError('SUPPLIER_COMBINATION_LIMIT: narrow confirmed bounds')
    ranked=[]
    for decisions in product(*choices):
        errors,procurement=verify_allocation(decisions,alternatives,budget=budget,
          allow_emergency=allow_emergency,maximum_units=maximum_units)
        if errors:continue
        shortage=decimal(0);overage=decimal(0)
        for probability,demand,fractions in checked:
            received=sum(int(decimal(d.feasible_qty)*fractions[a.rule.supplier_id]) for d,a in zip(decisions,alternatives))
            shortage+=probability*max(decimal(0),decimal(demand)-received)
            overage+=probability*max(decimal(0),received-decimal(demand))
        total=procurement+shortage*shortage_cost+overage*holding_cost
        ranked.append((total,tuple(d.feasible_qty for d in decisions),procurement,shortage,overage,decisions))
    ranked.sort(key=lambda r:(r[0],r[1]));best=ranked[0] if ranked else None
    def explain(row):
        total,_,procurement,shortage,overage,decisions=row
        return serialize({'expected_total_cost':total,'procurement_and_fixed_cost':procurement,
          'expected_shortage_units':shortage,'expected_overage_units':overage,
          'allocations':[d.to_dict() for d in decisions]})
    return {'status':'REVIEW_REQUIRED' if best else 'NO_FEASIBLE_ALLOCATION',
      'chosen':explain(best) if best else None,'alternatives':[explain(row) for row in ranked[:20]],
      'combinations_examined':count,'feasible_combinations':len(ranked),'currency':next(iter(currencies)),
      'probability_basis':'USER_CONFIRMED_SCENARIOS_NOT_INFERRED_RELIABILITY',
      'optimality':'Minimum over enumerated integer allocations within explicit maximum_units only.',
      'scope':'Partial receipts are rounded down per supplier to whole base quanta. Received fractions mean usable arrivals within this decision horizon; costs charge all ordered units. Late pipeline beyond horizon requires separate rolling valuation.',
      'automatic_order':False}


def select_dated_suppliers(terms,scenarios,*,as_of,protection_end,**settings):
    """Apply explicit calendars and joint lead/partial/disruption scenarios.

    No scenario independence or lead probabilities are inferred. Supply that
    arrives after the protection end cannot satisfy demand in this horizon.
    """
    from dataclasses import replace
    from stockzero.domain.schemas import timestamp
    from .lead_time import LeadTimePolicy,feasible_dates
    origin=timestamp(as_of);end=timestamp(protection_end)
    if end<=origin:raise ValueError('PROTECTION_END_MUST_FOLLOW_ORIGIN')
    if not 1<=len(terms)<=6 or not 1<=len(scenarios)<=100:raise ValueError('DATED_SUPPLIER_RESOURCE_LIMIT')
    alternatives=[];calendars={};dates={}
    for term in terms:
        item=dict(term);calendar=LeadTimePolicy(**item.pop('calendar'));rule=SupplierRule.from_record(item.pop('rule'))
        if rule.supplier_id in calendars:raise ValueError('DUPLICATE_SUPPLIER_ALTERNATIVE')
        alternative=SupplierAlternative(rule=rule,**item);alternatives.append(alternative);calendars[rule.supplier_id]=calendar
        order,receipt=feasible_dates(origin,calendar)
        dates[rule.supplier_id]={'order_at':order.isoformat(),'fixed_receipt_at':receipt.isoformat(),'calendar':serialize(calendar),
          'evidence_basis':alternative.evidence_basis}
    adjusted=[];arrivals=[]
    for scenario in scenarios:
        fractions=dict(scenario['received_fraction']);leads=scenario.get('lead_days',{})
        if set(leads)-set(calendars):raise ValueError('UNKNOWN_SUPPLIER_LEAD_SCENARIO')
        row={}
        for code,calendar in calendars.items():
            selected=replace(calendar,lead=quanta(leads[code]),unit='calendar_days') if code in leads else calendar
            order,receipt=feasible_dates(origin,selected)
            fraction=decimal(fractions[code])
            if fraction>1:raise ValueError('INVALID_RECEIVED_FRACTION')
            fractions[code]=fraction if receipt<=end else decimal(0)
            row[code]={'order_at':order.isoformat(),'receipt_at':receipt.isoformat(),'within_protection':receipt<=end}
        adjusted.append({'probability':scenario['probability'],'demand':scenario['demand'],'received_fraction':fractions})
        arrivals.append(row)
    result=select_suppliers(alternatives,adjusted,**settings)
    result.update(origin=origin.isoformat(),protection_end=end.isoformat(),supplier_calendars=dates,scenario_arrivals=arrivals,
      lead_probability_basis='EXPLICIT_JOINT_SCENARIOS; no fitted supplier reliability probability',
      late_pipeline_warning='Orders arriving after the horizon remain charged; terminal pipeline value is not credited in this bounded comparison.')
    return result


def select_historical_suppliers(dataset,terms,demand_scenarios,*,sku_id,location_id,as_of,
        protection_end,completion_selection_confirmed=False,independent_demand_lead_confirmed=False,
        scenario_count=32,seed=42,**settings):
    """Opt-in completed-history scenario adapter, not population reliability.

    Monte Carlo scenarios deliberately retain selection and independence warnings.
    Open/cancelled orders do not turn into fabricated full-delivery observations.
    """
    from math import ceil
    import numpy as np
    from .lead_time import empirical_leads
    if completion_selection_confirmed is not True or independent_demand_lead_confirmed is not True:
        raise ValueError('COMPLETION_SELECTION_AND_DEMAND_LEAD_ASSUMPTIONS_REQUIRED')
    if scenario_count not in (16,32,64) or type(scenario_count)is not int:raise ValueError('HISTORICAL_SCENARIO_LIMIT')
    if type(seed)is not int or not 0<=seed<2**32:raise ValueError('EXPLICIT_REPRODUCIBLE_SCENARIO_SEED_REQUIRED')
    if not 1<=len(terms)<=6 or not 1<=len(demand_scenarios)<=100:raise ValueError('HISTORICAL_SUPPLIER_RESOURCE_LIMIT')
    if len(dataset['purchase_order_lines'])+len(dataset['receipts'])>100000:raise ValueError('SUPPLIER_HISTORY_RESOURCE_LIMIT')
    probabilities=[decimal(r['probability']) for r in demand_scenarios]
    if sum(probabilities)!=1:raise ValueError('DEMAND_SCENARIO_PROBABILITIES_MUST_SUM_TO_ONE')
    demands=[quanta(r['demand']) for r in demand_scenarios];evidence={};observations={}
    for term in terms:
        code=term['rule']['supplier_id']
        if code in evidence:raise ValueError('DUPLICATE_SUPPLIER_ALTERNATIVE')
        orders=[r for r in dataset['purchase_order_lines'] if (r['sku_id'],r['location_id'],r['supplier_id'])==(sku_id,location_id,code)]
        report=empirical_leads(orders,dataset['receipts'],as_of,minimum=20)
        if not report['values_days']:raise ValueError('INSUFFICIENT_COMPLETED_SUPPLIER_HISTORY: '+code)
        observations[code]=[ceil(v) for v in report['values_days']]
        evidence[code]={k:v for k,v in report.items() if k!='values_days'}
    rng=np.random.default_rng(seed);scenarios=[]
    for _ in range(scenario_count):
        demand=demands[int(rng.choice(len(demands),p=[float(v) for v in probabilities]))]
        scenarios.append({'probability':decimal(1)/scenario_count,'demand':demand,
          'received_fraction':{code:1 for code in observations},
          'lead_days':{code:int(rng.choice(values)) for code,values in observations.items()}})
    result=select_dated_suppliers(terms,scenarios,as_of=as_of,protection_end=protection_end,**settings)
    result.update(historical_lead_evidence=evidence,scenario_seed=seed,scenario_count=scenario_count,
      probability_basis='MONTE_CARLO_FROM_COMPLETION_SELECTED_HISTORY_AND_EXPLICIT_DEMAND_SCENARIOS',
      reliability_warning='Conditional on full completion. Cancellation/partial/open-order risks are not recovered. Supplier and demand-lead independence are explicit assumptions; use explicit joint disruption scenarios when these are unsuitable.',
      calibrated_supplier_reliability=False,observed_delivery_performance=delivery_performance(dataset,sku_id=sku_id,location_id=location_id,supplier_ids=list(observations),as_of=as_of))
    return result


def delivery_performance(dataset,*,sku_id,location_id,supplier_ids,as_of):
    """Observed cohort fractions only, with no future supplier probability."""
    from .lead_time import known_po_versions
    from stockzero.ingestion.validation import known_rows
    if len(dataset['purchase_order_lines'])+len(dataset['receipts'])>100000:raise ValueError('SUPPLIER_HISTORY_RESOURCE_LIMIT')
    versions=known_po_versions(dataset['purchase_order_lines'],as_of)
    receipts=known_rows(dataset['receipts'],as_of,'receipt_at');result={};by_po={};ids=set()
    for receipt in receipts:
        identity=receipt['receipt_id']
        if identity in ids:raise ValueError('DUPLICATE_RECEIPT_ID')
        ids.add(identity);by_po.setdefault(receipt.get('po_line_id'),[]).append(receipt)
    for code in supplier_ids:
        orders=[r for _,r in versions.values() if (r['sku_id'],r['location_id'],r['supplier_id'])==(sku_id,location_id,code) and quanta(r['ordered_qty'])>0]
        cancelled=partial=complete=late=with_eta=0
        for order in orders:
            matches=by_po.get(order['po_line_id'],[])
            accepted=sum(quanta(r['accepted_qty']) for r in matches);quantity=quanta(order['ordered_qty'])
            canceled=quanta(order.get('cancelled_qty') or 0)>0 or str(order.get('status','')).upper()=='CANCELLED'
            cancelled+=int(canceled);partial+=int(0<accepted<quantity and not canceled)
            if accepted>=quantity:
                complete+=1
                if order.get('eta'):
                    from stockzero.domain.schemas import timestamp
                    cumulative=0;completed_at=None
                    for receipt in sorted(matches,key=lambda r:timestamp(r['receipt_at'])):
                        cumulative+=quanta(receipt['accepted_qty'])
                        if cumulative>=quantity:completed_at=timestamp(receipt['receipt_at']);break
                    with_eta+=1;late+=int(completed_at>timestamp(order['eta']))
        result[code]={'positive_orders':len(orders),'orders_with_observed_cancellation':cancelled,
          'observed_any_cancellation_fraction':cancelled/len(orders) if orders else None,
          'currently_partial_orders':partial,'completed_orders':complete,'completed_with_eta':with_eta,
          'completed_late_orders':late,'completed_only_late_fraction':late/with_eta if with_eta else None,
          'future_cancellation_probability':None,'future_late_probability':None,
          'scope':'As-of descriptive cohort. Open follow-up, cancellation and shared shocks prevent a calibrated future probability.'}
    return result
