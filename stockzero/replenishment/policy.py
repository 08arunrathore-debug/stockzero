"""Experimental periodic review using dated supply and one supplier-rule engine."""
from dataclasses import dataclass,field
from datetime import timedelta
from decimal import Decimal,ROUND_CEILING
from hashlib import sha256
import json
from copy import deepcopy

import numpy as np
from stockzero.domain.schemas import decimal,quanta,timestamp,serialize,series_key,currency_code
from stockzero.ingestion.validation import validate_dataset,known_rows,effective_rows,latest_versions,latest_snapshot,effective_policy,demand_as_of
from .constraints import SupplierRule,OrderContext,constrain_order,verify_decision
from .lead_time import LeadTimePolicy,feasible_dates,supplier_lead_scenarios
from .projection import InventoryState,remaining_supply,project_inventory,InsufficientUsableStock
from .scenarios import checked_spec,scenario_supply,joint_receipt_cases,pipeline_fingerprint,pooled_fill_rate,pipeline_delay_spec
from stockzero.manifest import runtime_manifest


@dataclass
class PlanResult:
    origin: str
    dataset_id: str
    forecast_id: str
    lines: list
    projections: list
    quality: dict
    policy: dict
    assumptions: list
    schema_version: str = '2.0'
    reviewed: bool = False
    review_records: list = field(default_factory=list)
    manifest: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.schema_version!='2.0':raise ValueError('Unsupported plan schema')

    @property
    def run_id(self):return sha256(json.dumps(serialize(self),sort_keys=True,allow_nan=False).encode()).hexdigest()[:24]
    def to_dict(self):return serialize(self)


def _calendar(term,frequency):
    if frequency=='MS' and term.get('lead_unit')=='buckets':
        raise ValueError('MONTHLY_LEAD_BUCKETS_UNSUPPORTED: supply calendar or business days')
    return LeadTimePolicy(quanta(term['lead'],'lead'),term.get('lead_unit','calendar_days'),
        tuple(term.get('order_weekdays',range(7))),tuple(term.get('receive_weekdays',range(7))),
        tuple(term.get('holidays',())),term.get('cutoff','23:59:59'),term.get('timezone','UTC'),
        7 if frequency=='W' else 1,tuple(term.get('order_holidays',())),tuple(term.get('receive_holidays',())))


def _effective_policy(dataset,sku,location,as_of,settings):
    return effective_policy(dataset,sku,location,as_of,settings)


def _supplier(dataset,sku,location,as_of,policy):
    terms=[r for r in effective_rows(dataset['supplier_items'],as_of) if r['sku_id']==sku and r.get('location_id',location)==location]
    preferred=policy.get('preferred_supplier_id')
    if preferred:terms=[r for r in terms if r['supplier_id']==preferred]
    if len(terms)!=1:raise ValueError('PREFERRED_SUPPLIER_REQUIRED: select one eligible effective supplier')
    return terms[0]


def plan_replenishment(dataset,forecasts,policy,as_of=None,*,_allocation_decisions=None):
    policy=deepcopy(policy)
    if '_allocation_applied' in policy:raise ValueError('INTERNAL_ALLOCATION_STATE_NOT_ALLOWED')
    cutoff=timestamp(as_of or forecasts.origin)
    if cutoff!=timestamp(forecasts.origin):raise ValueError('FORECAST_ORIGIN_MISMATCH')
    supplier_groups=policy.setdefault('supplier_policies',{})
    for term in effective_rows(dataset['supplier_items'],cutoff):
        if all(term.get(field) is None for field in ('min_order_value','max_order_value','fixed_order_fee')):continue
        if not term.get('currency'):raise ValueError('SUPPLIER_VALUE_CURRENCY_REQUIRED')
        group=f"{term['supplier_id']}|{currency_code(term['currency'])}";config=supplier_groups.setdefault(group,{})
        for field,target in (('min_order_value','min_value'),('max_order_value','max_value'),('fixed_order_fee','fixed_fee')):
            if term.get(field) is not None:
                if target in config and decimal(config[target])!=decimal(term[field]):raise ValueError('CONFLICTING_SUPPLIER_GROUP_TERMS')
                config[target]=term[field]
    if policy.get('budgets') or supplier_groups:
        from .optimizer import _limits
        budgets,supplier_groups=_limits(policy.get('budgets',{}),supplier_groups)
        policy['budgets']=serialize(budgets);policy['supplier_policies']=supplier_groups
    mode=policy.get('mode','advanced')
    validation_settings={**policy,'manual_series':[series_key(s['sku_id'],s['location_id']) for s in forecasts.series if s.get('method')=='manual']}
    quality=validate_dataset(dataset,mode,cutoff,policy.get('confirmed_absence',()),policy.get('max_snapshot_age_days',0),validation_settings)
    from stockzero.forecasting.interface import validate_planning_series
    from collections import defaultdict
    histories=defaultdict(list)
    for row in demand_as_of(dataset,cutoff):
        histories[(row['sku_id'],row['location_id'])].append(row)
    keys=[(s['sku_id'],s['location_id']) for s in forecasts.series]
    if len(keys)!=len(set(keys)):raise ValueError('DUPLICATE_FORECAST_SERIES')
    lines=[];projections=[]
    for series in forecasts.series:
        sku=series['sku_id'];location=series['location_id'];key=series_key(sku,location)
        base={'sku_id':sku,'location_id':location,'draft':True,'raw_required_qty':'0','feasible_qty':0,
              'status':'BLOCKED','reason_codes':[],'source_refs':[]}
        try:
            config=_effective_policy(dataset,sku,location,cutoff,policy)
            metric=config.get('target_metric','cycle_service')
            if metric not in ('cycle_service','fill_rate','expected_cost'):raise ValueError('UNKNOWN_TARGET_METRIC')
            if metric=='fill_rate' and config.get('allocation_objective')=='expected_cost':raise ValueError('FILL_RATE_COST_OBJECTIVE_CONFLICT')
            if config.get('target_metric')=='expected_cost' and config.get('allocation_objective')!='expected_cost':
                raise ValueError('EXPECTED_COST_OBJECTIVE_REQUIRED: set allocation_objective and confirmed expected_costs')
            if series['status']!='FORECAST':raise ValueError('NO_FORECAST: '+','.join(series['reason_codes']))
            if series.get('planning_eligible') is False:
                raise ValueError('INSUFFICIENT_MULTISTEP_UNCERTAINTY_SUPPORT' if series.get('method')=='adaptive' else 'DIRECT_CUMULATIVE_REQUIRES_JOINT_PATHS')
            validate_planning_series(forecasts,series,histories[(sku,location)])
            flags=quality.capabilities.get(key,{}).get('flags',[])
            explicit_pipeline=bool(config.get('pipeline_eta_scenarios') or config.get('joint_demand_lead_scenarios'))
            if 'DATED_PLAN' not in flags and not ('APPROXIMATE_PLAN' in flags and (mode=='basic' or explicit_pipeline)):
                raise ValueError('PLANNING_INPUTS_INCOMPLETE: '+','.join(quality.capabilities.get(key,{}).get('issues',[])))
            stock=latest_snapshot(dataset['inventory_snapshots'],sku,location,cutoff)
            if timestamp(stock['as_of'])!=cutoff:raise ValueError('SNAPSHOT_AS_OF_MISMATCH: refresh stock at the planning boundary or supply a reconciled roll-forward')
            term=_supplier(dataset,sku,location,cutoff,config)
            rule=SupplierRule.from_record(term);calendar=_calendar(term,series['frequency'])
            supply,supply_issues=remaining_supply(dataset,sku,location,cutoff)
            joint_spec=config.get('joint_demand_lead_scenarios');pipeline_spec=config.get('pipeline_eta_scenarios')
            if config.get('pipeline_delay_scenarios_days') is not None:
                if joint_spec or pipeline_spec:raise ValueError('CONFLICTING_PIPELINE_SCENARIO_SPECS')
                pipeline_spec=pipeline_delay_spec(config,forecasts.run_id,cutoff,supply)
            if joint_spec and pipeline_spec:raise ValueError('CONFLICTING_PIPELINE_SCENARIO_SPECS: include pipeline_receipts in joint cases')
            if joint_spec:
                if config.get('lead_time_mode','fixed') not in ('fixed','deterministic','joint'):raise ValueError('CONFLICTING_LEAD_SCENARIO_MODES')
                checked_spec(joint_spec,forecasts.run_id,cutoff,supply,True)
                lead_calendars=[calendar];lead_evidence={'status':'explicit_joint_scenario_assumption','reason':joint_spec['reason'],
                    'note':'User-supplied demand-path/lead pairing, not independently verified supplier reliability or calibrated dependence'}
            else:
                lead_calendars,lead_evidence=supplier_lead_scenarios(dataset,{**term,'location_id':location},cutoff,config,calendar)
            review=quanta(config.get('review_periods',1),'review_periods',positive=True)
            if review>len(series['period_starts']):raise ValueError('FORECAST_HORIZON_INSUFFICIENT')
            next_review=series['period_starts'][review] if review<len(series['period_starts']) else series['period_ends'][-1]
            order_at,receipt_at=feasible_dates(cutoff,calendar)
            joint_cases=joint_receipt_cases(joint_spec,series,calendar,cutoff,next_review) if joint_spec else None
            # Explicit order crossover must never place a receipt beyond the evaluated window.
            crossover=bool(joint_cases and any(c['receipt']>c['next_receipt'] for c in joint_cases))
            next_receipt=max(max(c['receipt'],c['next_receipt']) for c in joint_cases) if joint_cases else max(feasible_dates(next_review,c)[1] for c in lead_calendars)
            horizon=sum(timestamp(v)<timestamp(next_receipt) for v in series['period_starts'])
            if timestamp(series['period_ends'][-1])<timestamp(next_receipt) or horizon<1:
                raise ValueError('FORECAST_HORIZON_INSUFFICIENT: cover the next feasible review receipt')
            service=config.get('service_target')
            expected_objective=config.get('allocation_objective')=='expected_cost'
            if metric=='fill_rate' and service is None:raise ValueError('EXPLICIT_FILL_RATE_TARGET_REQUIRED: a cost critical ratio is not a fill rate')
            if service is None and expected_objective:
                objective='minimum explicit scenario expected cost within finite candidates'
            elif service is None:
                economics=[r for r in effective_rows(dataset['economics'],cutoff) if r['sku_id']==sku and r.get('location_id',location)==location]
                if len(economics)!=1 or any(economics[0].get(f) is None for f in ('stockout_cost','holding_cost')):
                    raise ValueError('SERVICE_OR_COST_OBJECTIVE_REQUIRED')
                cu=decimal(economics[0]['stockout_cost']);co=decimal(economics[0]['holding_cost'])
                if cu+co<=0:raise ValueError('INVALID_COST_OBJECTIVE')
                service=float(cu/(cu+co));objective='single-period cost-ratio heuristic'
            else:objective='user-selected immediate unit fill-rate scenario target' if metric=='fill_rate' else 'user-selected cycle-service scenario target'
            if service is not None:
                service=float(service)
                if not np.isfinite(service) or not 0<service<1:raise ValueError('Service objective must be strictly between zero and one; no guaranteed service claim')
            commitments=[r for r in latest_versions(dataset['customer_commitments'],'commitment_id',cutoff) if (r['sku_id'],r['location_id'])==(sku,location) and str(r.get('status','OPEN')).upper() not in ('CANCELLED','CLOSED','FULFILLED')]
            if commitments and config.get('commitment_strategy') not in ('includes','incremental'):
                raise ValueError('COMMITMENT_ACCOUNTING_CONFIRMATION_REQUIRED')
            overdue=sum(quanta(r['open_qty']) for r in commitments if timestamp(r['due_at'])<cutoff)
            backlog=quanta(stock.get('initial_backlog') or 0)
            if overdue and backlog:
                if config.get('backlog_includes_overdue_commitments') is True:backlog=max(backlog,overdue)
                elif config.get('backlog_includes_overdue_commitments') is False:backlog+=overdue
                else:raise ValueError('BACKLOG_ACCOUNTING_CONFIRMATION_REQUIRED')
            else:backlog+=overdue
            usable=quanta(stock['on_hand']);reserved_for_commitments=0
            if stock['stock_basis']=='physical':
                usable-=quanta(stock.get('unusable') or 0)
                reserved=quanta(stock.get('reserved') or 0)
                if reserved:
                    strategy=config.get('reservations_strategy')
                    if strategy=='subtract':
                        if commitments and config.get('commitments_exclude_reserved') is not True:raise ValueError('RESERVATION_DOUBLE_COUNT_RISK')
                        usable-=reserved
                    elif strategy=='commitments':reserved_for_commitments=reserved
                    else:raise ValueError('RESERVATION_ACCOUNTING_CONFIRMATION_REQUIRED')
            if usable<0:raise ValueError('UNUSABLE_OR_RESERVED_EXCEEDS_STOCK')
            opening_reserved_backlog=sum(quanta(r.get('reserved_qty') or 0) for r in commitments if timestamp(r['due_at'])<cutoff)
            if opening_reserved_backlog and (stock['stock_basis']!='physical' or config.get('reservations_strategy')!='commitments' or opening_reserved_backlog>reserved_for_commitments):
                raise ValueError('OPENING_RESERVED_BACKLOG_MISMATCH: reconcile physical reservations for overdue commitments')
            state=InventoryState(usable,backlog,reserved_for_commitments)
            movements=[]
            kinds={'RETURN_ACCEPTED':'return','TRANSFER_IN':'transfer_in','TRANSFER_OUT':'transfer_out','ADJUST_IN':'adjust_in','ADJUST_OUT':'adjust_out','DISPOSAL':'disposal','RESERVE':'reserve','RELEASE_RESERVATION':'release_reservation','CANCEL_BACKLOG':'cancel_backlog'}
            for r in latest_versions(dataset['inventory_movements'],'movement_id',cutoff):
                if (r['sku_id'],r['location_id'])!=(sku,location) or timestamp(r['event_at'])<cutoff:continue
                if r['movement_type'] not in kinds:raise ValueError('UNKNOWN_MOVEMENT_TYPE')
                movements.append({'kind':kinds[r['movement_type']],'at':r['event_at'],'qty':r['qty_base'],'movement_id':r['movement_id']})
            events=supply+movements
            all_paths=np.asarray(series['paths'],float)[:,:horizon]
            if all_paths.ndim!=2 or all_paths.shape[1]!=horizon or not np.isfinite(all_paths).all() or (all_paths<0).any():raise ValueError('INVALID_FORECAST_PATHS')
            count=quanta(config.get('planning_paths',64),'planning_paths',positive=True)
            paths=all_paths[np.linspace(0,len(all_paths)-1,min(count,len(all_paths))).astype(int)]
            # Cartesian pairing preserves demand paths rather than interpreting
            # separate marginal quantiles as paths. Bounded subsampling is seeded.
            receipt_dates=[feasible_dates(cutoff,c)[1] for c in lead_calendars]
            unresolved=[r['po_line_id'] for r in supply_issues]
            if pipeline_spec:
                checked_spec(pipeline_spec,forecasts.run_id,cutoff,supply)
                pipeline_cases=[scenario_supply(supply,case,cutoff,unresolved) for case in pipeline_spec['cases']]
            else:pipeline_cases=[supply]
            if joint_cases:
                cases=[(all_paths[c['path_index']],c['receipt'],
                    scenario_supply(supply,c.get('pipeline_receipts',{}),cutoff,unresolved)) for c in joint_cases]
                receipt_dates=[c['receipt'] for c in joint_cases]
            else:cases=None
            joint_count=len(cases) if cases else len(paths)*len(receipt_dates)*len(pipeline_cases)
            limit=quanta(config.get('max_joint_scenarios',256),'max_joint_scenarios',positive=True)
            if limit>4096:raise ValueError('JOINT_SCENARIO_RESOURCE_LIMIT')
            if joint_count>limit:
                import random
                indices=random.Random(config.get('scenario_seed',42)).sample(range(joint_count),limit)
            else:indices=range(joint_count)
            if cases:scenarios=[cases[index] for index in indices]
            else:
                combinations=[(index//(len(receipt_dates)*len(pipeline_cases)),(index//len(pipeline_cases))%len(receipt_dates),index%len(pipeline_cases)) for index in indices]
                scenarios=[(paths[i],receipt_dates[j],pipeline_cases[k]) for i,j,k in combinations]
            if explicit_pipeline and unresolved:
                quality.issues=[issue for issue in quality.issues if not (issue.code=='DATED_SUPPLY_REQUIRED' and issue.sku_id==sku and issue.location_id==location)]
                capability=quality.capabilities[key]
                capability['flags']=list(dict.fromkeys([*capability['flags'],'SCENARIO_PLAN']))
                capability['issues']=[code for code in capability['issues'] if code!='DATED_SUPPLY_REQUIRED']
            shortage_mode=config.get('shortage_mode','lost_sales')
            commitment_strategy=config.get('commitment_strategy','includes')
            def project(path,quantity,respect_commitments=True,arrival=None,scenario_events=None):
                future=[]
                if quantity:
                    po=f'draft:{sku}:{location}'
                    future=[{'kind':'place_order','at':order_at.isoformat(),'qty':quantity,'po_line_id':po},
                            {'kind':'receipt','at':(arrival or receipt_at).isoformat(),'qty':quantity,'po_line_id':po,'initial_pipeline':False}]
                demand=[]
                for i,value in enumerate(path):
                    at=series['period_starts'][i];end=series['period_ends'][i]
                    firm=sum(quanta(r['open_qty']) for r in commitments if timestamp(at)<=timestamp(r['due_at'])<timestamp(end)) if respect_commitments else 0
                    reserved_firm=sum(quanta(r.get('reserved_qty') or 0) for r in commitments if timestamp(at)<=timestamp(r['due_at'])<timestamp(end)) if respect_commitments else 0
                    demand.append({'at':at,'end':end,'quantity':int(decimal(float(value)).to_integral_value(rounding=ROUND_CEILING)),'firm_qty':firm,'reserved_fulfillment_qty':reserved_firm})
                selected_events=events if scenario_events is None else scenario_events+movements
                return project_inventory(state,selected_events+future,demand,shortage_mode=shortage_mode,commitment_strategy=commitment_strategy,opening_reserved_backlog=opening_reserved_backlog)
            needs=[];pre_risk=[];movement_minima=[]
            firm_outbound=sum(quanta(e['qty']) for e in movements if e['kind'] in ('transfer_out','adjust_out','disposal','reserve'))
            for path,scenario_receipt,scenario_events in scenarios:
                def attempt(quantity):
                    try:return project(path,quantity,arrival=scenario_receipt,scenario_events=scenario_events)
                    except InsufficientUsableStock:return None
                upper=quanta(int(np.ceil(path).sum())+backlog+sum(quanta(r['open_qty']) for r in commitments)+firm_outbound,
                    'scenario upper quantity')
                before=attempt(0)
                mandatory=0
                if before is None:
                    # A zero-order counterfactual can fail a firm movement
                    # even when a feasible dated order would satisfy it.
                    if attempt(upper) is None:raise ValueError('FIRM_MOVEMENT_UNATTAINABLE: dated supply cannot cover known movements')
                    low,high=0,upper
                    while low<high:
                        middle=(low+high)//2
                        if attempt(middle) is None:low=middle+1
                        else:high=middle
                    mandatory=low
                    before=attempt(mandatory)
                movement_minima.append(mandatory)
                pre_risk.append(sum(r['immediately_unmet'] for r in before['ledger'] if timestamp(r['at'])<scenario_receipt))
                low,high=mandatory,upper
                while low<high:
                    middle=(low+high)//2;candidate=attempt(middle)
                    bad=candidate is None or any(r['immediately_unmet'] or r['backlog'] for r in candidate['ledger'] if timestamp(r['at'])>=scenario_receipt)
                    if bad:low=middle+1
                    else:high=middle
                needs.append(low)
            movement_minimum=max(movement_minima)
            raw=max(movement_minimum,int(np.quantile(needs,service,method='inverted_cdf')) if service is not None else max(needs))
            maximum_fill=None;fill_attainable=None
            if metric=='fill_rate':
                def fill_at(quantity):return pooled_fill_rate([project(path,quantity,arrival=arrival,scenario_events=events) for path,arrival,events in scenarios])
                high=max(needs);maximum_fill=fill_at(high)
                fill_attainable=maximum_fill is None or maximum_fill+1e-12>=service
                target=min(service,maximum_fill) if maximum_fill is not None else 0
                low=movement_minimum
                while maximum_fill is not None and low<high:
                    middle=(low+high)//2
                    if fill_at(middle)+1e-12>=target:high=middle
                    else:low=middle+1
                raw=low
            capacity=config.get('capacity')
            free=None
            if capacity is not None:
                capacity=quanta(capacity,'capacity')
                # Hard constraints cover every declared pipeline case, even when demand
                # evaluation samples only a bounded subset of their combinations.
                all_supply_cases=[c[2] for c in cases] if cases else pipeline_cases
                distinct_supply={pipeline_fingerprint(events):events for events in all_supply_cases}
                stress=[project(np.zeros(horizon),0,False,scenario_events=events) for events in distinct_supply.values()]
                peak=max(r['peak_on_hand'] for p in stress for r in p['ledger'])
                free=max(0,capacity-peak)
                if peak>capacity:raise ValueError('EXISTING_HARD_CAPACITY_CONFLICT')
            context=OrderContext(config.get('allow_partial',False),free)
            decision=constrain_order(raw,rule,context)
            expected_cost_candidates=None
            if config.get('allocation_objective')=='expected_cost':
                if movement_minimum:
                    raise ValueError('EXPECTED_COST_MANDATORY_MOVEMENT_REQUIRES_REVIEW: zero order is not an executable candidate')
                from .optimizer import generate_cost_candidates
                cost_config=config.get('expected_costs',{}).get(key)
                if cost_config is None:raise ValueError('EXPLICIT_EXPECTED_COSTS_REQUIRED')
                cost_config={**cost_config}
                if cost_config.get('shortage_mode',shortage_mode)!=shortage_mode:raise ValueError('EXPECTED_COST_SHORTAGE_MODE_MISMATCH')
                cost_config['shortage_mode']=shortage_mode
                upper=max([raw,*needs,*[t['min_qty'] for t in rule.price_tiers]])
                expected_cost_candidates=generate_cost_candidates(rule,context,upper,
                    lambda q:[project(path,q,arrival=arrival,scenario_events=events) for path,arrival,events in scenarios],cost_config,
                    max_candidates=config.get('max_cost_candidates',64))
                # Independent single-line choice also works without a budget.
                best=min(expected_cost_candidates,key=lambda c:(decimal(c['expected_cost'],nonnegative=False),c['quantity']))
                decision=constrain_order(best['quantity'],rule,context)
                decision.raw_required_qty=Decimal(raw)
                decision.uncovered_qty=max(Decimal(0),Decimal(raw-decision.feasible_qty))
                objective='minimum explicit scenario expected cost within finite candidates'
            override=(None if _allocation_decisions is None else _allocation_decisions.get(key))
            if override is None:override=config.get('overrides',{}).get(key)
            if override:
                if not str(override.get('reason','')).strip():raise ValueError('OVERRIDE_REASON_REQUIRED')
                requested=quanta(override['quantity'],'override quantity')
                changed=constrain_order(requested,rule,OrderContext(True,free))
                if changed.feasible_qty!=requested or verify_decision(changed,rule,context):raise ValueError('OVERRIDE_VIOLATES_HARD_RULES')
                changed.raw_required_qty=Decimal(raw);changed.uncovered_qty=max(Decimal(0),Decimal(raw-requested))
                changed.status='PARTIAL' if requested<raw else changed.status
                decision=changed
            if decision.feasible_qty<movement_minimum:
                raise ValueError('HARD_CONSTRAINTS_PREVENT_FIRM_MOVEMENTS: review quantity and receipt timing')
            if decision.feasible_qty and term.get('effective_to') and timestamp(order_at)>=timestamp(term['effective_to']):
                base['raw_required_qty']=str(raw)
                raise ValueError('SUPPLIER_TERMS_EXPIRE_BEFORE_ORDER: confirm terms valid at planned placement')
            chosen=[project(path,decision.feasible_qty,arrival=arrival,scenario_events=events) for path,arrival,events in scenarios]
            representative=chosen[0] if joint_spec or pipeline_spec else project(np.mean(paths,axis=0),decision.feasible_qty)
            actual_fill=pooled_fill_rate(chosen)
            actual_cycle=sum(not any(r['immediately_unmet'] for r in p['ledger']) for p in chosen)/len(chosen)
            measured=actual_fill if metric=='fill_rate' else actual_cycle
            target_met=None if expected_objective or measured is None or service is None else measured+1e-12>=service
            warnings=[]
            if any(pre_risk):warnings.append('SHORTAGE_BEFORE_NORMAL_RECEIPT')
            if movement_minimum:warnings.append('FIRM_MOVEMENT_REQUIRES_PURCHASE')
            if supply_issues:warnings.append('UNCERTAIN_RECEIPT_DATE')
            if joint_spec:warnings.append('USER_SUPPLIED_JOINT_SCENARIOS')
            if crossover:warnings.append('ORDER_CROSSOVER_SCENARIO_REQUIRES_REVIEW')
            if pipeline_spec:warnings.append('USER_SUPPLIED_PIPELINE_SCENARIOS')
            if fill_attainable is False:warnings.append('FILL_RATE_TARGET_UNATTAINABLE_BEFORE_RECEIPT')
            if metric=='fill_rate' and actual_fill is None:warnings.append('ZERO_DEMAND_FILL_RATE_UNDEFINED')
            if target_met is False:warnings.append('SCENARIO_SERVICE_TARGET_NOT_MET')
            if series.get('calibration_status')!='ESTABLISHED':warnings.append('UNVALIDATED_SERVICE_TARGET' if service is not None else 'UNCALIBRATED_SCENARIO_DISTRIBUTION')
            if series.get('adaptive_diagnostics',{}):
                if series['adaptive_diagnostics'].get('censored_recent'):warnings.append('CENSORED_DEMAND_REMAINS_PARTIALLY_IDENTIFIED')
                if series['adaptive_diagnostics'].get('trailing_missing_periods'):warnings.append('STALE_DEMAND_STATE')
            if series.get('anomaly_flags'):warnings.extend(series['anomaly_flags'])
            if decision.status=='FEASIBLE' and warnings:decision.status='REVIEW_REQUIRED'
            line={**base,**decision.to_dict(),'sku_id':sku,'location_id':location,
                'order_at':order_at.isoformat(),'receipt_at':receipt_at.isoformat(),'protection_end':timestamp(next_receipt).isoformat(),
                'protection_periods':horizon,'raw_required_qty':str(raw),'requested_service_target':service,'objective':objective,
                'service_constraint_enforced':not expected_objective and target_met is True,
                'target_metric':metric,'scenario_target_met':target_met,
                'scenario_paths':len(scenarios),'scenario_cycle_service':actual_cycle,'scenario_fill_rate':actual_fill,
                'maximum_unconstrained_scenario_fill_rate':maximum_fill,'fill_rate_target_attainable':fill_attainable,
                'prearrival_shortage_units_mean':float(np.mean(pre_risk)),
                'earliest_shortage_at':representative['earliest_shortage_at'],
                'reason_codes':list(dict.fromkeys(decision.reason_codes+warnings)),
                'rule':serialize(rule),'context':serialize(context),'override':override,
                'lead_time_evidence':lead_evidence,'receipt_scenario_dates':sorted({v.isoformat() for v in receipt_dates}),
                'pipeline_fingerprint':pipeline_fingerprint(supply),
                'scenario_assumptions':{'joint':joint_spec,'pipeline':pipeline_spec},
                'projection_basis':'first evaluated explicit scenario case' if joint_spec or pipeline_spec else 'mean demand path and fixed quoted receipt',
                'expected_cost_candidates':expected_cost_candidates,
                'source_refs':stock.get('source_refs',[])+term.get('source_refs',[]),
                'uncovered_qty':str(decision.uncovered_qty),
                'note':'Draft advisory finite-scenario calculation; no global optimality or guaranteed service claim. Demand is credited at bucket start; late receipts cannot repair immediate fill.'}
            lines.append(line)
            projections.extend({'sku_id':sku,'location_id':location,**r} for r in representative['ledger'])
        except (ValueError,KeyError,TypeError,StopIteration) as exc:
            base['reason_codes']=[str(exc).split(':')[0]];base['explanation']=str(exc);lines.append(base)
    result=PlanResult(cutoff.isoformat(),dataset.run_id,forecasts.run_id,lines,projections,serialize(quality),policy,
        list(dataset.assumptions)+['No automatic ordering','Demand occurs at bucket start; mid-bucket receipts credited after demand',
        'Scenario demand rounded up to integer base quanta','Capacity, when supplied, includes a zero-demand stress within the projection window'])
    if policy.get('lead_time_mode')=='empirical' or any(v.get('lead_time_mode')=='empirical' for v in policy.get('series_overrides',{}).values()):
        result.assumptions.extend(['Demand and empirical completion lead samples independently paired; no claim of measured demand-lead dependence',
            'Protection ends at the latest sampled next-review receipt, a conservative finite-scenario assumption, not a guaranteed lead bound',
            'Existing order ETA remains a dated belief; random lead draws apply to the new draft order only'])
    result.manifest=runtime_manifest()
    if (policy.get('budgets') or policy.get('supplier_policies')) and _allocation_decisions is None:
        return _allocate(dataset,forecasts,policy,result,cutoff)
    return result


def _allocate(dataset,forecasts,policy,initial,cutoff):
    from math import lcm
    from .optimizer import optimize_candidates,optimize_expected_cost
    def block_all(code):
        for line in initial.lines:
            previous=list(line.get('reason_codes',[])) if line.get('status')=='BLOCKED' else []
            if line.get('rule'):
                zero=constrain_order(0,SupplierRule.from_record(line['rule']),OrderContext(**line['context']))
                raw=line['raw_required_qty'];line.update(zero.to_dict());line['raw_required_qty']=raw
            line.update(feasible_qty=0,status='BLOCKED',reason_codes=list(dict.fromkeys([*previous,code])))
        initial.projections=[]
        return initial
    candidate_lines=[line for line in initial.lines if 'rule' in line and line['status']!='BLOCKED']
    if not candidate_lines:return initial
    cost_modes=[line.get('expected_cost_candidates') is not None for line in candidate_lines]
    if any(cost_modes) and not all(cost_modes):return block_all('MIXED_ALLOCATION_OBJECTIVES')
    expected=policy.get('allocation_objective')=='expected_cost' or bool(cost_modes and all(cost_modes))
    if not expected and not policy.get('allocation_utility'):
        return block_all('ALLOCATION_UTILITY_REQUIRED')
    items=[]
    for line in initial.lines:
        if 'rule' not in line or line['status']=='BLOCKED':continue
        rule=SupplierRule.from_record(line['rule']);context=OrderContext(**line['context'])
        if expected:
            if line.get('expected_cost_candidates') is None:return block_all('EXPECTED_COST_CANDIDATES_REQUIRED')
            items.append({'key':series_key(line['sku_id'],line['location_id']),'rule':line['rule'],'context':line['context'],'order_at':line['order_at'],
                          'candidates':line['expected_cost_candidates']})
            continue
        target=line['feasible_qty'];step=lcm(rule.pack_size,rule.order_multiple);need=decimal(line['raw_required_qty'])
        weight=decimal(policy.get('allocation_weights',{}).get(series_key(line['sku_id'],line['location_id']),1))
        quantities={0,target}
        if context.allow_partial and target:
            for value in np.linspace(step,target,min(40,max(1,target//step))).astype(int):
                candidate=constrain_order(int(value),rule,context)
                if 0<candidate.feasible_qty<=target:quantities.add(candidate.feasible_qty)
        items.append({'key':series_key(line['sku_id'],line['location_id']),'rule':line['rule'],'context':line['context'],'order_at':line['order_at'],
            'candidates':[{'quantity':q,'score':str(min(need,Decimal(q))*weight)} for q in sorted(quantities)]})
    if not items:return initial
    try:
        allocation=optimize_expected_cost(items,policy.get('budgets'),policy.get('supplier_policies'),time_limit=float(policy.get('solver_time_limit',5))) if expected else optimize_candidates(items,policy.get('budgets'),policy.get('supplier_policies'),
            utility_unit=policy['allocation_utility'],time_limit=float(policy.get('solver_time_limit',5)))
    except ValueError as exc:return block_all(str(exc).split(':')[0])
    if not allocation.selected:
        initial.assumptions.append(allocation.status)
        return block_all('NO_VERIFIED_BUDGET_ALLOCATION')
    overrides={selected['key']:{'quantity':selected['quantity'],'reason':'Verified bounded allocation: '+allocation.status}
               for selected in allocation.selected}
    result=plan_replenishment(dataset,forecasts,policy,cutoff,_allocation_decisions=overrides)
    materialized={series_key(line['sku_id'],line['location_id']):line for line in result.lines}
    if any(key not in materialized or materialized[key]['status']=='BLOCKED' or materialized[key]['feasible_qty']!=value['quantity']
           for key,value in overrides.items()):
        return block_all('ALLOCATION_MATERIALIZATION_MISMATCH')
    if any(line['feasible_qty'] and key not in overrides for key,line in materialized.items()):
        return block_all('ALLOCATION_MATERIALIZATION_MISMATCH')
    from stockzero.reporting import verify_plan
    try:verify_plan(result)
    except ValueError:return block_all('ALLOCATION_MATERIALIZATION_INVALID')
    result.policy['allocation_result']=allocation.to_dict()
    result.assumptions.append('Allocation minimizes explicit scenario expected costs separately by currency over finite candidates' if expected else 'Budget allocation maximizes the declared common utility over bounded candidates; no claim of global cost optimality')
    return result
