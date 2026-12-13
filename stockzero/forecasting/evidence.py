"""Coverage evidence summaries; dependent labels never acquire IID intervals."""
from collections import defaultdict
from math import sqrt


def coverage_evidence(evaluation,*,independent_replicates_confirmed=False,minimum_tail_events=20):
    if type(independent_replicates_confirmed) is not bool:raise ValueError('INDEPENDENCE_CONFIRMATION_MUST_BE_BOOLEAN')
    if type(minimum_tail_events) is not int or minimum_tail_events<1:raise ValueError('MINIMUM_TAIL_EVENTS_MUST_BE_POSITIVE')
    groups=defaultdict(list)
    seen=set()
    for row in evaluation.get('detail',[]):
        alpha=float(row['alpha']);actual=float(row['actual_recorded_sales']);target=float(row['target'])
        import math
        if not 0<alpha<1 or not math.isfinite(actual) or not math.isfinite(target):raise ValueError('INVALID_COVERAGE_EVIDENCE_ROW')
        identity=tuple(row.get(k) for k in ('sku_id','location_id','origin','horizon','alpha','method'))
        if identity in seen:raise ValueError('DUPLICATE_COVERAGE_EVIDENCE_LABEL')
        seen.add(identity)
        groups[(row.get('method'),row['horizon'],alpha,row.get('regime','not_declared'))].append((row,actual<=target,actual<target))
    results=[]
    for (method,horizon,alpha,regime),items in sorted(groups.items()):
        count=len(items);covered=sum(v for _,v,_ in items);rate=covered/count
        # Explicit replicate IDs are required in addition to caller confirmation.
        ids=[r.get('independent_replicate_id') for r,_,_ in items]
        if independent_replicates_confirmed and (any(not isinstance(v,str) or not v for v in ids) or len(set(ids))!=count):
            raise ValueError('UNIQUE_INDEPENDENT_REPLICATE_IDS_REQUIRED')
        independent=independent_replicates_confirmed
        interval=None
        if independent:
            z=1.959963984540054;den=1+z*z/count
            center=(rate+z*z/(2*count))/den
            width=z*sqrt(rate*(1-rate)/count+z*z/(4*count*count))/den
            interval={'lower':max(0,center-width),'upper':min(1,center+width),'level':.95,'method':'pointwise Wilson; requires declared independent replicate construction'}
        tail=count*min(alpha,1-alpha)
        results.append({'method':method,'horizon':horizon,'alpha':alpha,'regime':regime,'sample_rows':count,
            'target_coverage':alpha,'actual_coverage':rate,'strict_coverage':sum(v for _,_,v in items)/count,
            'coverage_gap':rate-alpha,'nominal_smaller_tail_count':tail,'independent_replicates_confirmed':independent,
            'confidence_interval':interval,'support_status':'SUFFICIENT_DESCRIPTIVE_TAIL_COUNT' if independent and tail+1e-12>=minimum_tail_events else 'INSUFFICIENT_INDEPENDENT_TAIL_EVIDENCE',
            'calibration_status':'NOT_ESTABLISHED','coverage_guarantee':False})
    return {'partition':evaluation.get('partition'),'groups':results,'default_model_changed':False,
        'scope':'Recorded labels only. IID pointwise intervals require unique independently generated replicate IDs and confirmation; shared stores/overlapping dates do not establish independence.'}
