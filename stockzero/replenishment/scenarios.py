"""Explicit, origin-bound planning assumptions; no inferred demand/lead pairing."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json

from stockzero.domain.schemas import quanta,serialize,timestamp
from .lead_time import feasible_dates


def pipeline_fingerprint(supply):
    rows=sorted([{'po_line_id':r['po_line_id'],'qty':quanta(r['qty']),
                  'at':timestamp(r['at']).isoformat() if r.get('at') else None} for r in supply],key=lambda r:r['po_line_id'])
    return sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def validate_scenario_spec(value,joint=False):
    required={'schema_version','forecast_id','known_at','confirmed','reason','cases'}
    if not isinstance(value,dict) or set(value)-required-{'pipeline_fingerprint'} or not required<=set(value):
        raise ValueError('INVALID_SCENARIO_SPEC')
    if value['schema_version']!='1.0' or value['confirmed'] is not True:
        raise ValueError('CONFIRMED_SCENARIO_SPEC_REQUIRED')
    for key in ('forecast_id','reason'):
        if not isinstance(value[key],str) or not value[key].strip() or len(value[key])>1000:
            raise ValueError('SCENARIO_ID_AND_REASON_REQUIRED')
    timestamp(value['known_at'])
    cases=value['cases']
    if not isinstance(cases,list) or not cases or len(cases)>1024:raise ValueError('SCENARIO_CASE_LIMIT')
    for case in cases:
        if not isinstance(case,dict):raise ValueError('INVALID_SCENARIO_CASE')
        if joint:
            fields={'path_index','lead_days','next_review_lead_days'}
            if not fields<=set(case) or set(case)-fields-{'pipeline_receipts'}:raise ValueError('INVALID_JOINT_SCENARIO_CASE')
            if type(case['path_index']) is not int:raise ValueError('SCENARIO_INTEGER_REQUIRED')
            quanta(case['path_index'],'path_index')
            for field in ('lead_days','next_review_lead_days'):
                if type(case[field]) is not int:raise ValueError('SCENARIO_INTEGER_REQUIRED')
                if quanta(case[field],field)>1000:raise ValueError('LEAD_SCENARIO_EXCEEDS_PLANNING_LIMIT')
            receipts=case.get('pipeline_receipts',{})
        else:receipts=case
        if not isinstance(receipts,dict) or len(receipts)>1000:raise ValueError('PIPELINE_SCENARIO_RESOURCE_LIMIT')
        for key,eta in receipts.items():
            if not isinstance(key,str) or not key or len(key)>200:raise ValueError('INVALID_SCENARIO_PO_ID')
            if eta is not None:timestamp(eta)
    uses_pipeline=not joint or any(c.get('pipeline_receipts') for c in cases)
    if uses_pipeline and (not isinstance(value.get('pipeline_fingerprint'),str) or len(value['pipeline_fingerprint'])!=64):
        raise ValueError('PIPELINE_SCENARIO_FINGERPRINT_REQUIRED')
    return value


def checked_spec(value,forecast_id,cutoff,supply,joint=False):
    validate_scenario_spec(value,joint)
    if value['forecast_id']!=forecast_id:raise ValueError('SCENARIO_FORECAST_MISMATCH')
    if timestamp(value['known_at'])>timestamp(cutoff):raise ValueError('FUTURE_SCENARIO_ASSUMPTION')
    if value.get('pipeline_fingerprint') and value['pipeline_fingerprint']!=pipeline_fingerprint(supply):
        raise ValueError('PIPELINE_SCENARIO_STATE_MISMATCH')
    return value


def scenario_supply(supply,overrides,cutoff,unresolved=()):
    by_id={r['po_line_id']:r for r in supply}
    if set(overrides)-set(by_id):raise ValueError('UNKNOWN_PIPELINE_SCENARIO_PO')
    if set(unresolved)-set(overrides):raise ValueError('UNRESOLVED_PIPELINE_SCENARIO_PO')
    result=deepcopy(supply)
    for row in result:
        if row['po_line_id'] not in overrides:continue
        value=overrides[row['po_line_id']]
        if value is not None and timestamp(value)<timestamp(cutoff):raise ValueError('PIPELINE_SCENARIO_BEFORE_ORIGIN')
        row['at']=timestamp(value).isoformat() if value is not None else None
    return result


def joint_receipt_cases(spec,series,calendar,cutoff,next_review):
    result=[]
    for case in spec['cases']:
        if case['path_index']>=len(series['paths']):raise ValueError('SCENARIO_PATH_INDEX_OUT_OF_RANGE')
        _,receipt=feasible_dates(cutoff,replace(calendar,lead=case['lead_days'],unit='calendar_days'))
        _,next_receipt=feasible_dates(next_review,replace(calendar,lead=case['next_review_lead_days'],unit='calendar_days'))
        result.append({**case,'receipt':receipt,'next_receipt':next_receipt})
    return result


def pooled_fill_rate(projections):
    """Immediate units filled / all new units demanded over equal-weight cases."""
    demand=sum(r['demand'] for p in projections for r in p['ledger'])
    if not demand:return None
    fulfilled=sum(r['fulfilled'] for p in projections for r in p['ledger'])
    return fulfilled/demand


def pipeline_delay_spec(config,forecast_id,cutoff,supply):
    """Generate current-state-bound cases from explicitly confirmed ETA delays.

    This is an assumption, not fitted supplier reliability. An overdue/undated
    ETA needs a corrected anchor or a separately supplied explicit receipt case.
    """
    from datetime import timedelta
    delays=config.get('pipeline_delay_scenarios_days')
    if delays is None:return None
    if config.get('pipeline_delays_confirmed') is not True:raise ValueError('PIPELINE_DELAYS_CONFIRMATION_REQUIRED')
    reason=config.get('pipeline_delay_reason')
    if not isinstance(reason,str) or not reason.strip() or len(reason)>1000:raise ValueError('PIPELINE_DELAY_REASON_REQUIRED')
    if not config.get('pipeline_delay_known_at') or timestamp(config['pipeline_delay_known_at'])>timestamp(cutoff):
        raise ValueError('PIPELINE_DELAY_KNOWLEDGE_AT_OR_BEFORE_ORIGIN_REQUIRED')
    if not isinstance(delays,list) or not 1<=len(delays)<=32 or any(type(v) is not int or not 0<=v<=365 for v in delays):
        raise ValueError('PIPELINE_DELAY_SCENARIO_LIMIT')
    if not supply:return None
    if any(not r.get('at') or timestamp(r['at'])<timestamp(cutoff) for r in supply):
        raise ValueError('DATED_PIPELINE_ANCHOR_REQUIRED: correct overdue or undated ETA, or provide explicit receipt scenarios')
    return {'schema_version':'1.0','forecast_id':forecast_id,'known_at':config['pipeline_delay_known_at'],
        'confirmed':True,'reason':reason,'pipeline_fingerprint':pipeline_fingerprint(supply),
        'cases':[{r['po_line_id']:(timestamp(r['at'])+timedelta(days=delay)).isoformat() for r in supply} for delay in delays]}
