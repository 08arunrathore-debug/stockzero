"""Descriptive calibration evidence; dependence is never converted to IID support."""
import math
from stockzero.domain.schemas import timestamp


def coverage_evidence(records,*,origin,independent_replicates_confirmed=False):
    """One series/method/horizon; labels must be observable by the decision origin."""
    cutoff=timestamp(origin);seen=set();groups={};identity=set()
    for row in records:
        if timestamp(row['label_known_at'])>cutoff:raise ValueError('FUTURE_COVERAGE_LABEL')
        alpha=float(row['alpha']);actual=float(row['actual']);target=float(row['target'])
        if not 0<alpha<1 or not all(math.isfinite(v) for v in (actual,target)):raise ValueError('INVALID_COVERAGE_ROW')
        identity.add((row['series_key'],row['method'],row['horizon']))
        key=(row['origin'],alpha)
        if key in seen:raise ValueError('DUPLICATE_COVERAGE_ORIGIN')
        seen.add(key);groups.setdefault(alpha,[]).append(actual<=target)
    if len(identity)>1:raise ValueError('MIXED_COVERAGE_SERIES_METHOD_HORIZON')
    result=[]
    for alpha,hits in sorted(groups.items()):
        n=len(hits);coverage=sum(hits)/n;interval=None
        if independent_replicates_confirmed is True:
            z=1.959963984540054;den=1+z*z/n
            center=(coverage+z*z/(2*n))/den
            half=z*math.sqrt(coverage*(1-coverage)/n+z*z/(4*n*n))/den
            interval=[max(0,center-half),min(1,center+half)]
        result.append({'alpha':alpha,'observed_coverage':coverage,'sample_size':n,
          'effective_independent_observations':n if independent_replicates_confirmed is True else None,
          'wilson_95_interval':interval,'undercoverage':max(0,alpha-coverage),
          'overcoverage':max(0,coverage-alpha),'expected_tail_observations':n*min(alpha,1-alpha),
          'warning':'DEPENDENCE_NOT_ESTABLISHED' if interval is None else 'INTERVAL_CONDITIONAL_ON_CONFIRMED_INDEPENDENCE'})
    return {'coverage':result,'coverage_guarantee':False,'known_by':cutoff.isoformat()}


def purchasing_uncertainty_gate(series):
    reasons=[]
    if series.get('calibration_status')!='ESTABLISHED':reasons.append('SERVICE_COVERAGE_NOT_ESTABLISHED')
    if series.get('missing_periods',0):reasons.append('MISSING_DEMAND_HISTORY')
    if series.get('censored_periods',0):reasons.append('CENSORED_DEMAND_NOT_IDENTIFIED')
    if any(r.get('expected_tail_blocks',0)<5 for r in series.get('tail_support',[])):
        reasons.append('INSUFFICIENT_EXTREME_TAIL_SUPPORT')
    if not series.get('tail_support'):reasons.append('TAIL_EVIDENCE_UNAVAILABLE')
    if series.get('anomaly_flags'):reasons.append('DEMAND_DRIFT_OR_ANOMALY_REVIEW')
    if series.get('uncertainty_method')=='deterministic_no_interval_support':reasons.append('NO_SUPPORTED_INTERVAL')
    return {'status':'REVIEW_REQUIRED' if reasons else 'EVIDENCE_REVIEWED',
            'reason_codes':reasons,'verified_service_probability':False,
            'automatic_order_authorized':False}
