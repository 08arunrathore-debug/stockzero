"""Administrative right-censoring diagnostics; never inferred supplier promises."""
from math import isfinite
import numpy as np
from scipy.stats import CensoredData,ecdf


def lead_reliability(observations,*,deadline_days=None,independent_censoring_confirmed=False):
    if type(independent_censoring_confirmed) is not bool:raise ValueError('CENSORING_ASSUMPTION_MUST_BE_BOOLEAN')
    if not isinstance(observations,list) or len(observations)>10000:raise ValueError('LEAD_OBSERVATION_LIMIT')
    if any(not isinstance(r,dict) for r in observations):raise ValueError('LEAD_OBSERVATIONS_MUST_BE_OBJECTS')
    if any(r.get(k) is not None and not isinstance(r[k],str) for r in observations for k in ('supplier_id','sku_id','location_id')):raise ValueError('EXACT_SUPPLIER_COHORT_IDS_REQUIRED')
    cohorts={(r.get('supplier_id'),r.get('sku_id'),r.get('location_id')) for r in observations}
    if len(cohorts)>1:raise ValueError('ONE_HOMOGENEOUS_SUPPLIER_COHORT_REQUIRED')
    complete=[];censored=[];ids=set()
    for r in observations:
        key=r.get('order_id')
        if not isinstance(key,str) or not key or key in ids:raise ValueError('UNIQUE_ORDER_IDENTITIES_REQUIRED')
        ids.add(key);value=r.get('elapsed_days');event=r.get('completed')
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value) or value<0 or type(event) is not bool:raise ValueError('INVALID_LEAD_OBSERVATION')
        (complete if event else censored).append(float(value))
    if deadline_days is not None and (isinstance(deadline_days,bool) or not isinstance(deadline_days,(int,float)) or not isfinite(deadline_days) or deadline_days<0):raise ValueError('INVALID_LEAD_DEADLINE')
    result={'observations':len(observations),'completed_orders':len(complete),'right_censored_orders':len(censored),
        'completed_only_mean_days':float(np.mean(complete)) if complete else None,
        'completed_only_std_days':float(np.std(complete,ddof=1)) if len(complete)>1 else None,
        'completion_selection_warning':bool(censored),'late_probability':None,'median_lead_days':None,
        'restricted_mean_days':None,'restriction_horizon_days':None,'independent_censoring_confirmed':independent_censoring_confirmed,
        'automatic_supplier_selection':False,'planning_distribution_changed':False,
        'scope':'Elapsed calendar days to full delivery. Open orders are administrative right-censoring only under an explicit assumption. Cancellations/short closures require separate competing-event treatment; do not insert them as ordinary censoring.'}
    if not observations or not independent_censoring_confirmed:
        return {**result,'status':'DESCRIPTIVE_ONLY_ASSUMPTIONS_REQUIRED'}
    estimate=ecdf(CensoredData(uncensored=complete,right=censored));times=estimate.sf.quantiles;survival=estimate.sf.probabilities
    maximum=float(max(complete+censored));previous=0.;remaining=1.;area=0.
    for at,probability in zip(times,survival):
        area+=remaining*(float(at)-previous);previous=float(at);remaining=float(probability)
    median=next((float(at) for at,p in zip(times,survival) if p<=.5),None)
    deadline_supported=deadline_days is not None and deadline_days<=maximum
    result.update(status='ASSUMPTION_CONDITIONAL_KAPLAN_MEIER',curve=[{'elapsed_days':float(t),'not_fully_delivered_probability':float(p)} for t,p in zip(times,survival)],
        late_probability=float(estimate.sf.evaluate(deadline_days)) if deadline_supported else None,
        deadline_days=deadline_days,deadline_supported=deadline_supported,median_lead_days=median,
        restricted_mean_days=area,restriction_horizon_days=maximum,
        km_curve_reaches_zero=remaining==0.,unrestricted_population_mean_identified=False,tail_probability_at_last_followup=remaining,
        confidence_status='NOT_ESTABLISHED_SMALL_OR_DEPENDENT_SUPPLIER_HISTORY',coverage_guarantee=False)
    return result


def supplier_history(dataset,as_of,*,deadline_days=None,independent_censoring_confirmed=False):
    from collections import defaultdict
    from stockzero.domain.schemas import timestamp
    from stockzero.replenishment.lead_time import known_po_versions,empirical_leads
    from stockzero.ingestion.validation import known_rows
    cutoff=timestamp(as_of);versions=known_po_versions(dataset['purchase_order_lines'],as_of)
    receipts=known_rows(dataset['receipts'],as_of,'receipt_at')
    receipt_ids=[r['receipt_id'] for r in receipts]
    if len(receipt_ids)!=len(set(receipt_ids)):raise ValueError('DUPLICATE_RECEIPT_ID')
    groups=defaultdict(list);excluded=defaultdict(int)
    for key,(_,order) in versions.items():
        cohort=(order['supplier_id'],order['sku_id'],order['location_id'])
        evidence=empirical_leads([order],receipts,as_of,minimum=1)
        if evidence['excluded_cancelled_or_zero_orders']:
            excluded[cohort]+=1;continue
        complete=bool(evidence['values_days'])
        elapsed=evidence['values_days'][0] if complete else (cutoff-timestamp(order['order_at'])).total_seconds()/86400
        groups[cohort].append({'order_id':key,'supplier_id':cohort[0],'sku_id':cohort[1],'location_id':cohort[2],'elapsed_days':elapsed,'completed':complete})
    reports=[]
    for cohort in sorted(set(groups)|set(excluded)):
        reports.append({'supplier_id':cohort[0],'sku_id':cohort[1],'location_id':cohort[2],
            'excluded_cancellation_or_zero_lines':excluded[cohort],
            'evidence':lead_reliability(groups[cohort],deadline_days=deadline_days,independent_censoring_confirmed=independent_censoring_confirmed)})
    return {'origin':cutoff.isoformat(),'suppliers':reports,'planning_distribution_changed':False,
        'warning':'PO-line histories can share supplier shocks. Excluded cancellations/short closures can be informative competing events. Completion-selected or assumption-conditional estimates do not establish customer reliability.'}
