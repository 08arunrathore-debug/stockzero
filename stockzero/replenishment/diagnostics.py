"""Input-supported purchasing explanations and optional analytical references."""
from decimal import Decimal,localcontext
from stockzero.domain.schemas import decimal,quanta


def eoq_reference(annual_demand,order_cost,annual_holding_cost,*,assumptions_confirmed=False):
    if assumptions_confirmed is not True:raise ValueError('EOQ_CONSTANT_DEMAND_COST_AND_FULL_RECEIPT_ASSUMPTIONS_REQUIRED')
    demand=decimal(annual_demand);fixed=decimal(order_cost);holding=decimal(annual_holding_cost)
    if holding<=0:raise ValueError('POSITIVE_ANNUAL_UNIT_HOLDING_COST_REQUIRED')
    if demand and fixed<=0:raise ValueError('POSITIVE_ORDER_COST_REQUIRED_FOR_EOQ')
    with localcontext() as ctx:
        ctx.prec=38;quantity=(Decimal(2)*demand*fixed/holding).sqrt() if demand else Decimal(0)
        relevant=fixed*demand/quantity+holding*quantity/2 if quantity else Decimal(0)
    return {'unconstrained_eoq':str(quantity),'annual_ordering_plus_holding_cost':str(relevant),
        'automatic_purchase_recommendation':False,'status':'ANALYTICAL_REFERENCE_ONLY',
        'scope':'Constant annual demand and costs; full receipts; no shortages/discounts/capacity/budget constraints. Actual orders must use the dated supplier constraint engine.'}


def days_of_stock(usable_stock,observed_demand,observed_calendar_days,*,complete_uncensored_confirmed=False):
    stock=quanta(usable_stock);demand=quanta(observed_demand);days=decimal(observed_calendar_days)
    if days<=0:raise ValueError('POSITIVE_CALENDAR_SPAN_REQUIRED')
    if complete_uncensored_confirmed is not True:return {'days':None,'status':'DEMAND_BASIS_NOT_CONFIRMED'}
    return {'days':str(decimal(stock)*days/decimal(demand)) if demand else None,
            'status':'DESCRIPTIVE_RATE_REFERENCE' if demand else 'ZERO_DEMAND_COVER_UNDEFINED',
            'scope':'Historical average rate, not a projected stockout date or stockout probability.'}


def explain_plan(plan):
    from stockzero.reporting import verify_plan
    verify_plan(plan)
    result=[]
    for line in plan.lines:
        ledger=[r for r in plan.projections if (r['sku_id'],r['location_id'])==(line['sku_id'],line['location_id'])]
        result.append({'sku_id':line['sku_id'],'location_id':line['location_id'],
            'status':line['status'],'order_recommended':line.get('feasible_qty',0)>0,
            'recommended_quantity':line.get('feasible_qty',0),'supplier_id':line.get('supplier_id'),
            'order_at':line.get('order_at'),'expected_receipt_at':line.get('receipt_at'),
            'protection_end':line.get('protection_end'),'objective':line.get('objective'),
            'starting_usable_stock':ledger[0]['start_on_hand'] if ledger else None,
            'starting_outstanding_pipeline':ledger[0]['start_pipeline'] if ledger else None,
            'starting_backlog':ledger[0]['start_backlog'] if ledger else None,
            'forecast_plus_confirmed_demand':sum(r['demand'] for r in ledger) if ledger else None,
            'representative_earliest_shortage_at':line.get('earliest_shortage_at'),
            'mean_prearrival_unmet_units':line.get('prearrival_shortage_units_mean'),
            'scenario_fill_rate':line.get('scenario_fill_rate'),'scenario_cycle_service':line.get('scenario_cycle_service'),
            'scenario_target_met':line.get('scenario_target_met'),'constraints':line.get('rule'),
            'currency':line.get('currency'),'estimated_goods_cost':line.get('estimated_total'),
            'review_reasons':line.get('reason_codes',[]),'explanation':line.get('explanation') or line.get('note'),
            'assumptions':plan.assumptions,'source_refs':line.get('source_refs',[]),
            'confidence':'SCENARIO_ESTIMATE_NOT_CALIBRATED_CUSTOMER_GUARANTEE',
            'projection_basis':line.get('projection_basis'),'automatic_supplier_action':False})
    return {'plan_id':plan.run_id,'forecast_id':plan.forecast_id,'dataset_id':plan.dataset_id,'recommendations':result}


def segment_inventory(items,*,annual_basis_confirmed=False,abc_thresholds=(.8,.95),xyz_thresholds=(.5,1.),service_targets=None):
    if annual_basis_confirmed is not True:raise ValueError('ANNUAL_USAGE_AND_COST_BASIS_CONFIRMATION_REQUIRED')
    import math
    if len(abc_thresholds)!=2 or not 0<float(abc_thresholds[0])<float(abc_thresholds[1])<1:raise ValueError('INVALID_ABC_THRESHOLDS')
    if len(xyz_thresholds)!=2 or not 0<=float(xyz_thresholds[0])<float(xyz_thresholds[1]) or not all(math.isfinite(float(v)) for v in xyz_thresholds):raise ValueError('INVALID_XYZ_THRESHOLDS')
    service_targets=service_targets or {}
    if any(k not in {a+x for a in 'ABC' for x in 'XYZ'} or not 0<float(v)<1 for k,v in service_targets.items()):raise ValueError('INVALID_SEGMENT_SERVICE_TARGET')
    if not isinstance(items,list) or len(items)>1000:raise ValueError('SEGMENTATION_RESOURCE_LIMIT')
    from collections import defaultdict
    import numpy as np
    groups=defaultdict(list);seen=set()
    for item in items:
        from stockzero.domain.schemas import currency_code
        key=(item['sku_id'],item['location_id'])
        if key in seen:raise ValueError('DUPLICATE_SEGMENTATION_SERIES')
        seen.add(key)
        currency=currency_code(item['currency']);usage=quanta(item['annual_usage_units'])
        value=decimal(usage)*decimal(item['unit_cost']);cv=None;xyz='UNKNOWN'
        values=item.get('demand_periods',[])
        if item.get('complete_uncensored_demand') is True and len(values)>=8:
            y=np.array([quanta(v) for v in values],float)
            if y.mean()>0:
                cv=float(y.std(ddof=1)/y.mean());xyz='X' if cv<=float(xyz_thresholds[0]) else 'Y' if cv<=float(xyz_thresholds[1]) else 'Z'
            else:xyz='ZERO_OBSERVED_DEMAND'
        economic_target=None;economic_scope='COST_BASIS_NOT_CONFIRMED'
        if item.get('cost_basis_confirmed') is True:
            horizon=quanta(item['cost_horizon_days'],'cost horizon',positive=True)
            under=decimal(item['shortage_cost_per_unit']);over=decimal(item['overage_cost_per_unit'])
            economic_target=str(under/(under+over)) if under+over else None
            economic_scope=f'Single {horizon}-day marginal shortage/overage cost ratio; not a fill-rate guarantee' if under+over else 'ZERO_MARGINAL_COSTS_UNDEFINED'
        groups[currency].append({'sku_id':key[0],'location_id':key[1],'currency':currency,'annual_usage_value':str(value),'xyz':xyz,'cv':cv,'cost_ratio_target':economic_target,'economic_scope':economic_scope})
    result=[]
    for currency,rows in groups.items():
        total=sum(decimal(r['annual_usage_value']) for r in rows);prior=Decimal(0)
        # Equal-value groups receive the same class, without identity tie-breaking.
        for value in sorted({decimal(r['annual_usage_value']) for r in rows},reverse=True):
            same=[r for r in rows if decimal(r['annual_usage_value'])==value]
            label='NO_VALUE' if not total or value==0 else 'A' if prior/total<Decimal(str(abc_thresholds[0])) else 'B' if prior/total<Decimal(str(abc_thresholds[1])) else 'C'
            for row in same:result.append({**row,'abc':label,'suggested_service_target':service_targets.get(label+row['xyz']),'annual_value_share':str(value/total) if total else None})
            prior+=value*len(same)
    return {'items':result,'automatic_policy_changed':False,'abc_thresholds':list(abc_thresholds),'xyz_thresholds':list(xyz_thresholds),'service_targets':service_targets,
        'assumptions':['ABC per currency; configured thresholds use cumulative value before equal-value group',
                       'XYZ uses complete uncensored historical sample CV and configured thresholds; segment targets are explicit suggestions, not universal optimal policies',
                       'Annual usage and costs are supplied facts; no annualization, foreign-exchange conversion or automatic service assignment']}
