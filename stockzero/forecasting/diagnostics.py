"""Descriptive earlier-only demand diagnostics; never an automatic model switch."""
import numpy as np


def demand_profile(values):
    y=np.asarray(values,float)
    if y.ndim!=1 or np.isinf(y).any() or (y[np.isfinite(y)]<0).any():raise ValueError('INVALID_DIAGNOSTIC_HISTORY')
    exact=y[np.isfinite(y)];positive=exact[exact>0]
    complete=len(exact)==len(y)
    result={'calendar_periods':len(y),'exact_observations':len(exact),'positive_observations':len(positive),
        'complete_exact_calendar':complete,'automatic_model_switch':False,
        'classification_basis':'Descriptive exact history only; missing/censored timing does not identify interarrival intervals'}
    if not len(exact):return {**result,'pattern':'cold_start','adi':None,'positive_cv_squared':None}
    if not len(positive):return {**result,'pattern':'observed_zero','adi':None,'positive_cv_squared':None,'latent_demand_identified':complete}
    adi=len(y)/len(positive) if complete else None
    cv2=float(np.var(positive,ddof=1)/np.mean(positive)**2) if len(positive)>1 else None
    if not complete:pattern='incomplete_or_censored'
    elif len(positive)<4 or len(y)<8:pattern='short_history'
    else:pattern=('smooth' if cv2<.49 else 'erratic') if adi<1.32 else ('intermittent' if cv2<.49 else 'lumpy')
    result.update(pattern=pattern,adi=adi,positive_cv_squared=cv2,threshold_basis='ADI1.32/CV²0.49 descriptive historical categorization; not a routing guarantee')
    # Fixed, causal recent/past summary. No p-value or probability is invented.
    if len(y)>=16 and np.isfinite(y[-16:]).all():
        past=y[-16:-4];recent=y[-4:];center=float(np.median(past));mad=float(np.median(np.abs(past-center)))
        difference=float(np.median(recent)-center)
        score=abs(difference)/max(1.,1.4826*mad)
        result['level_change']={'recent_periods':4,'reference_periods':12,'median_change':difference,'robust_scale_score':score,'review_flag':score>=3,'guarantee':False}
    return result
