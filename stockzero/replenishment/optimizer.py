"""Bounded candidate MILP. Every returned incumbent is rechecked with Decimal.

Scores must use one explicitly declared common utility unit. Currency budgets
are independent; currencies are never converted or summed into one budget.
Optimality applies only to the supplied, finite candidate set.
"""
from dataclasses import dataclass
from decimal import Decimal
import math

import numpy as np
from scipy.optimize import Bounds,LinearConstraint,milp
from scipy.sparse import lil_matrix

from stockzero.domain.schemas import decimal,quanta,serialize,currency_code,timestamp
from .constraints import SupplierRule,OrderContext,constrain_order,verify_decision,quantity_cost


@dataclass
class Allocation:
    status: str
    selected: list
    currency_totals: dict
    supplier_totals: dict
    objective: str | None
    diagnostics: dict

    def to_dict(self):return serialize(self)


def _prepare(items):
    if not items or len(items)>1000:raise ValueError('RESOURCE_LIMIT: require 1–1000 items')
    prepared=[];keys=set();candidate_count=0
    for item in items:
        key=str(item['key'])
        if key in keys:raise ValueError('DUPLICATE_ITEM')
        keys.add(key)
        rule=SupplierRule.from_record(item['rule']);context=OrderContext(**item.get('context',{}))
        if not rule.confirmed or rule.unit_price is None:raise ValueError('CONFIRMED_PRICES_REQUIRED')
        candidates=[];quantities=set()
        source_candidates=item['candidates']
        if isinstance(source_candidates,(list,tuple)) and candidate_count+len(source_candidates)>5000:raise ValueError('RESOURCE_LIMIT: maximum 5000 candidates')
        for c in source_candidates:
            candidate_count+=1
            if candidate_count>5000:raise ValueError('RESOURCE_LIMIT: maximum 5000 candidates')
            quantity=quanta(c['quantity']);score=decimal(c['score'],'candidate score',nonnegative=False)
            if quantity in quantities:raise ValueError('DUPLICATE_CANDIDATE')
            quantities.add(quantity);decision=constrain_order(quantity,rule,context)
            if decision.feasible_qty!=quantity or verify_decision(decision,rule,context):raise ValueError('INVALID_CANDIDATE')
            candidates.append({'quantity':quantity,'score':score,'cost':decision.estimated_total or Decimal(0),
                               'decision':decision.to_dict()})
        if 0 not in quantities:raise ValueError('ZERO_CANDIDATE_REQUIRED')
        prepared.append({'key':key,'rule':rule,'context':context,'candidates':candidates,
                         'order_at':timestamp(item['order_at']).isoformat() if item.get('order_at') is not None else None})
    if sum(len(i['candidates']) for i in prepared)>5000:raise ValueError('RESOURCE_LIMIT: maximum 5000 candidates')
    return prepared


def _supplier_group(item):
    rule=item['rule'];return f'{rule.supplier_id}|{rule.currency}'


def _placement_times(prepared,supplier_policies):
    """Legacy undated groups represent one modeled placement; dated fees stay distinct."""
    groups={}
    for item in prepared:groups.setdefault(_supplier_group(item),set()).add(item['order_at'])
    for group,dates in groups.items():
        if None in dates and len(dates)>1 and decimal(supplier_policies.get(group,{}).get('fixed_fee',0)):
            raise ValueError('MIXED_DATED_UNDATED_SUPPLIER_PLACEMENTS')
    return groups


def verify_allocation(items,selected,budgets,supplier_policies):
    """Independent exact feasibility check; never trust solver tolerance alone."""
    budgets,supplier_policies=_limits(budgets,supplier_policies)
    prepared=_prepare(items);_placement_times(prepared,supplier_policies)
    errors=[];totals={};supplier_totals={};score=Decimal(0);active_placements=set()
    selected_by={s['key']:s for s in selected}
    if len(selected_by)!=len(selected) or set(selected_by)!={i['key'] for i in prepared}:errors.append('ITEM_SELECTION_MISMATCH')
    for item in prepared:
        selected_item=selected_by.get(item['key'])
        if selected_item is None:continue
        matches=[c for c in item['candidates'] if c['quantity']==selected_item.get('quantity')]
        if len(matches)!=1:errors.append('CANDIDATE_NOT_FOUND');continue
        candidate=matches[0];rule=item['rule'];score+=candidate['score']
        if not candidate['quantity']:continue
        currency=rule.currency;group=f'{rule.supplier_id}|{currency}'
        active_placements.add((group,item['order_at']))
        supplier_totals[group]=supplier_totals.get(group,Decimal(0))+candidate['cost']
        totals[currency]=totals.get(currency,Decimal(0))+candidate['cost']
    for group,value in supplier_totals.items():
        config=supplier_policies.get(group,{})
        minimum=decimal(config.get('min_value',0))
        if value<minimum:errors.append('SUPPLIER_MINIMUM_VALUE')
        if config.get('max_value') is not None and value>decimal(config['max_value']):errors.append('SUPPLIER_MAXIMUM_VALUE')
    for group,_ in sorted(active_placements,key=lambda value:(value[0],value[1] or '')):
        fee=decimal(supplier_policies.get(group,{}).get('fixed_fee',0))
        currency=group.rsplit('|',1)[1];totals[currency]=totals.get(currency,Decimal(0))+fee
    for currency,maximum in budgets.items():
        if totals.get(currency,Decimal(0))>decimal(maximum):errors.append('CURRENCY_BUDGET')
    return errors,totals,supplier_totals,score


def _limits(budgets,policies):
    clean_budgets={};clean_policies={}
    for code,value in budgets.items():
        key=currency_code(code)
        if key in clean_budgets:raise ValueError('DUPLICATE_CURRENCY_BUDGET')
        clean_budgets[key]=decimal(value)
    for group,value in policies.items():
        supplier,code=group.rsplit('|',1);key=supplier+'|'+currency_code(code)
        if key in clean_policies:raise ValueError('DUPLICATE_SUPPLIER_CURRENCY_POLICY')
        if not isinstance(value,dict) or set(value)-{'min_value','max_value','fixed_fee'}:
            raise ValueError('UNSUPPORTED_SUPPLIER_POLICY: supported fields are min_value, max_value, fixed_fee')
        for amount in value.values():decimal(amount)
        clean_policies[key]=value
    return clean_budgets,clean_policies


def optimize_candidates(items,budgets=None,supplier_policies=None,*,utility_unit=None,time_limit=5,solver=None,objective_mode='utility'):
    if not utility_unit:raise ValueError('COMMON_UTILITY_UNIT_REQUIRED: do not compare different currencies as one cost')
    if not math.isfinite(time_limit) or not 0<time_limit<=60:raise ValueError('Time limit must be in (0,60] seconds')
    budgets,supplier_policies=_limits(budgets or {},supplier_policies or {});prepared=_prepare(items)
    if objective_mode not in ('utility','expected_cost'):raise ValueError('UNKNOWN_ALLOCATION_OBJECTIVE')
    if objective_mode=='expected_cost' and len({i['rule'].currency for i in prepared})!=1:raise ValueError('EXPECTED_COST_REQUIRES_ONE_CURRENCY')
    columns=[]
    for i,item in enumerate(prepared):
        for candidate in item['candidates']:columns.append((i,candidate))
    groups=sorted({f"{i['rule'].supplier_id}|{i['rule'].currency}" for i in prepared})
    group_indices={g:len(columns)+n for n,g in enumerate(groups)};nvars=len(columns)+len(groups)
    # Keep aggregate supplier goods min/max constraints unchanged. A fixed fee
    # activates separately at each actual (normalized) order placement instant.
    times=_placement_times(prepared,supplier_policies);fee_indices={};separate_fees={}
    for group in groups:
        if len(times[group])>1 and decimal(supplier_policies.get(group,{}).get('fixed_fee',0)):
            for at in sorted(times[group]):
                fee_indices[(group,at)]=nvars;separate_fees[(group,at)]=nvars;nvars+=1
        else:fee_indices[(group,None)]=group_indices[group]
    rows=[];lower=[];upper=[]
    def add(coefficients,lo,hi):rows.append(coefficients);lower.append(lo);upper.append(hi)
    for i,item in enumerate(prepared):add({n:1 for n,(index,c) in enumerate(columns) if index==i},1,1)
    for group in groups:
        gi=group_indices[group];positive={n:1 for n,(i,c) in enumerate(columns) if c['quantity'] and f"{prepared[i]['rule'].supplier_id}|{prepared[i]['rule'].currency}"==group}
        add({**positive,gi:-len(prepared)},-np.inf,0)
        add({**positive,gi:-1},0,np.inf)
        config=supplier_policies.get(group,{})
        costs={n:float(c['cost']) for n,(i,c) in enumerate(columns) if c['quantity'] and f"{prepared[i]['rule'].supplier_id}|{prepared[i]['rule'].currency}"==group}
        add({**costs,gi:-float(decimal(config.get('min_value',0)))},0,np.inf)
        if config.get('max_value') is not None:
            add(costs,-np.inf,float(decimal(config['max_value'])))
    for (group,at),fi in separate_fees.items():
        positive={n:1 for n,(i,c) in enumerate(columns) if c['quantity'] and _supplier_group(prepared[i])==group and prepared[i]['order_at']==at}
        add({**positive,fi:-len(prepared)},-np.inf,0)
        add({**positive,fi:-1},0,np.inf)
    for currency,budget in budgets.items():
        costs={n:float(c['cost']) for n,(i,c) in enumerate(columns) if prepared[i]['rule'].currency==currency}
        costs.update({fi:float(decimal(supplier_policies.get(group,{}).get('fixed_fee',0))) for (group,_),fi in fee_indices.items() if group.rsplit('|',1)[1]==currency})
        add(costs,-np.inf,float(decimal(budget)))
    matrix=lil_matrix((len(rows),nvars),dtype=float)
    for r,coefficients in enumerate(rows):
        for c,value in coefficients.items():matrix[r,c]=value
    objective=np.zeros(nvars)
    for n,(_,candidate) in enumerate(columns):objective[n]=-float(candidate['score'])
    if objective_mode=='expected_cost':
        for (group,_),fi in fee_indices.items():objective[fi]=float(decimal(supplier_policies.get(group,{}).get('fixed_fee',0)))
    result=(solver or milp)(objective,integrality=np.ones(nvars),bounds=Bounds(np.zeros(nvars),np.ones(nvars)),
        constraints=LinearConstraint(matrix.tocsr(),lower,upper),options={'time_limit':time_limit,'mip_rel_gap':0})
    diagnostic={'solver_status':int(result.status),'message':str(result.message),'utility_unit':utility_unit,
                'candidate_count':len(columns),'optimality_scope':'supplied candidates only','time_limit_seconds':time_limit,'objective_mode':objective_mode}
    vector=getattr(result,'x',None)
    if result.status not in (0,1) or vector is None:
        return Allocation('NO_VERIFIED_SOLUTION',[],{},{},None,diagnostic)
    if len(vector)!=nvars or not np.isfinite(vector).all() or (abs(vector-np.rint(vector))>1e-6).any():
        return Allocation('REJECTED_INVALID_INCUMBENT',[],{},{},None,diagnostic)
    selected=[{'key':prepared[i]['key'],'quantity':c['quantity']} for n,(i,c) in enumerate(columns) if vector[n]>.5]
    errors,totals,supplier_totals,score=verify_allocation(items,selected,budgets,supplier_policies)
    if errors:
        diagnostic['verification_errors']=errors
        return Allocation('REJECTED_INVALID_INCUMBENT',[],{},{},None,diagnostic)
    if objective_mode=='expected_cost':
        chosen={s['key'] for s in selected if s['quantity']}
        placements={(_supplier_group(i),i['order_at']) for i in prepared if i['key'] in chosen}
        score=-score+sum(decimal(supplier_policies.get(group,{}).get('fixed_fee',0)) for group,_ in sorted(placements,key=lambda value:(value[0],value[1] or '')))
    return Allocation('OPTIMAL_WITHIN_CANDIDATES' if result.status==0 else 'VERIFIED_TIME_LIMIT_INCUMBENT',
                      selected,serialize(totals),serialize(supplier_totals),str(score),diagnostic)


def scenario_expected_cost(projections,rule,quantity,settings):
    """Explicit comparable incremental costs; no inferred margins or sales value.

    Shortage penalties must exclude purchase cost/margin already counted by the
    caller. Optional terminal credits are charged exactly once at horizon end.
    """
    if currency_code(settings['currency'])!=rule.currency:raise ValueError('EXPECTED_COST_CURRENCY_MISMATCH')
    required=('holding_per_period','shortage_penalty','include_purchase_cost','cost_basis_confirmed')
    if any(k not in settings for k in required) or settings['cost_basis_confirmed'] is not True:raise ValueError('EXPLICIT_COST_BASIS_CONFIRMATION_REQUIRED')
    if not isinstance(settings['include_purchase_cost'],bool):raise ValueError('EXPLICIT_PURCHASE_COST_SETTING_REQUIRED')
    mode=settings.get('shortage_mode','lost_sales');penalty=settings.get('backorder_penalty','once')
    if mode not in ('lost_sales','backorder') or penalty not in ('once','age'):raise ValueError('UNKNOWN_EXPECTED_COST_ACCOUNTING')
    holding=decimal(settings['holding_per_period']);shortage=decimal(settings['shortage_penalty'])
    values=[]
    for projection in projections:
        ledger=projection['ledger']
        if not ledger:raise ValueError('EXPECTED_COST_REQUIRES_PROJECTION')
        cost=holding*sum(r['on_hand'] for r in ledger)
        cost+=shortage*sum(r['lost_sales'] if mode=='lost_sales' else (r['backlog'] if penalty=='age' else r['newly_backordered']) for r in ledger)
        cost+=decimal(settings.get('terminal_backlog_cost',0))*projection['ending_backlog']
        cost-=decimal(settings.get('salvage_per_unit',0))*projection['ending_on_hand']
        cost-=decimal(settings.get('pipeline_value_per_unit',0))*projection['ending_pipeline']
        values.append(cost)
    if not values:raise ValueError('EXPECTED_COST_REQUIRES_SCENARIOS')
    return sum(values)/len(values)+(quantity_cost(rule,quantity) if settings['include_purchase_cost'] else Decimal(0))


def generate_cost_candidates(rule,context,upper,project,settings,max_candidates=64):
    """Bounded exact-feasible lots plus discount breakpoints, never global optimality."""
    from math import lcm
    maximum=quanta(max_candidates,'max_cost_candidates',positive=True)
    if maximum<2 or maximum>256:raise ValueError('COST_CANDIDATE_RESOURCE_LIMIT')
    upper=quanta(upper,'cost candidate upper quantity');step=lcm(rule.pack_size,rule.order_multiple)
    lots=max(1,(upper+step-1)//step)
    raw={0,upper,*[t['min_qty'] for t in rule.price_tiers]}
    raw.update(int(v)*step for v in np.linspace(1,lots,min(lots,maximum-1)).astype(int))
    quantities={0}
    for quantity in sorted(raw):
        candidate=constrain_order(quantity,rule,context)
        if candidate.feasible_qty and not verify_decision(candidate,rule,context):quantities.add(candidate.feasible_qty)
    if len(quantities)>maximum+len(rule.price_tiers)+1:raise ValueError('COST_CANDIDATE_RESOURCE_LIMIT')
    return [{'quantity':q,'expected_cost':str(scenario_expected_cost(project(q),rule,q,settings))} for q in sorted(quantities)]


def optimize_expected_cost(items,budgets=None,supplier_policies=None,*,time_limit=5):
    """Separate monetary optimizations by currency; no implicit exchange rates."""
    by_currency={}
    for item in items:
        code=currency_code(item['rule']['currency'])
        clean={**item,'candidates':[{'quantity':c['quantity'],'score':str(-decimal(c['expected_cost'],nonnegative=False))} for c in item['candidates']]}
        by_currency.setdefault(code,[]).append(clean)
    budgets,policies=_limits(budgets or {},supplier_policies or {})
    results=[]
    for code,group in sorted(by_currency.items()):
        results.append((code,optimize_candidates(group,{code:budgets[code]} if code in budgets else {},
            {k:v for k,v in policies.items() if k.rsplit('|',1)[1]==code},utility_unit=f'{code} scenario expected cost',time_limit=time_limit,objective_mode='expected_cost')))
    if any(not result.selected for _,result in results):return Allocation('NO_VERIFIED_SOLUTION',[],{},{},None,{'currency_runs':{c:r.to_dict() for c,r in results}})
    return Allocation('OPTIMAL_WITHIN_CANDIDATES' if all(r.status=='OPTIMAL_WITHIN_CANDIDATES' for _,r in results) else 'VERIFIED_TIME_LIMIT_INCUMBENT',
        [s for _,r in results for s in r.selected],{k:v for _,r in results for k,v in r.currency_totals.items()},
        {k:v for _,r in results for k,v in r.supplier_totals.items()},None,
        {'objective_mode':'expected_cost','expected_cost_by_currency':{c:r.objective for c,r in results},'optimality_scope':'finite supplied candidates per currency only'})
