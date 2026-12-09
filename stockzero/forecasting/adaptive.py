"""Causal local-level scenarios with partial censoring information.

Censored sales are lower bounds, not reconstructed labels. Multi-step errors
come from forecasts made at a single earlier origin, never one-step stitching.
No distribution-free or latent-demand identification guarantee is claimed.
"""
import numpy as np


def _inputs(values,lower_bounds):
    y=np.asarray(values,float)
    bounds=np.full(y.shape,np.nan) if lower_bounds is None else np.asarray(lower_bounds,float)
    if y.ndim!=1 or bounds.shape!=y.shape:raise ValueError('ADAPTIVE_HISTORY_SHAPE')
    if np.isinf(y).any() or np.isinf(bounds).any() or (y[np.isfinite(y)]<0).any() or (bounds[np.isfinite(bounds)]<0).any():
        raise ValueError('ADAPTIVE_HISTORY_INVALID')
    if (np.isfinite(y)&np.isfinite(bounds)).any():raise ValueError('EXACT_AND_CENSORED_OBSERVATION_CONFLICT')
    return y,bounds


def local_levels(values,lower_bounds=None,alpha=.5):
    """Return the origin-state at each prefix; no observation looks ahead.

    The projection max(level, sales lower bound) uses identified information
    without assigning an invented demand value or a residual to censored rows.
    """
    y,bounds=_inputs(values,lower_bounds)
    if isinstance(alpha,bool) or not isinstance(alpha,(int,float,np.integer,np.floating)) or not np.isfinite(alpha) or not 0<alpha<=1:raise ValueError('ADAPTIVE_ALPHA_INVALID')
    levels=np.full(len(y)+1,np.nan);level=np.nan
    for index,(value,bound) in enumerate(zip(y,bounds)):
        if np.isfinite(value):level=value if not np.isfinite(level) else alpha*value+(1-alpha)*level
        elif np.isfinite(bound):level=bound if not np.isfinite(level) else max(level,bound)
        levels[index+1]=level
    return levels


def selected_levels(values,lower_bounds=None,*,window=24,half_life=8):
    """Choose a gain at every origin using only earlier exact-label losses.

    Four fixed gains; recency weights are fixed before evaluation. Censored
    observations update each candidate's lower bound but never score its error.
    """
    y,bounds=_inputs(values,lower_bounds)
    gains=(.1,.3,.5,.8)
    candidates=np.asarray([local_levels(y,bounds,a) for a in gains])
    selected=np.full(len(y)+1,np.nan);choices=np.full(len(y)+1,.3)
    for origin in range(len(y)+1):
        start=max(0,origin-window);positions=np.arange(start,origin)
        valid=np.isfinite(y[start:origin]) & np.isfinite(candidates[:,start:origin]).all(axis=0)
        if valid.sum()>=8:
            positions=positions[valid];weight=np.exp2(-(origin-1-positions)/half_life)
            losses=np.abs(candidates[:,positions]-y[positions])@weight/weight.sum()
            chosen=int(np.argmin(losses))
        else:chosen=1
        selected[origin]=candidates[chosen,origin];choices[origin]=gains[chosen]
    return selected,choices


def adaptive_paths(values,horizon,lower_bounds=None,*,alpha=None,lookback=52,min_history=8,min_vectors=8):
    y,bounds=_inputs(values,lower_bounds)
    if type(min_history) is not int or not 1<=min_history<=1000 or type(min_vectors) is not int or not 8<=min_vectors<=1000:raise ValueError('ADAPTIVE_SUPPORT_LIMIT')
    if type(horizon) is not int or not 1<=horizon<=104:raise ValueError('ADAPTIVE_HORIZON_LIMIT')
    if type(lookback) is not int or not 1<=lookback<=1000:raise ValueError('ADAPTIVE_WINDOW_LIMIT')
    if alpha is None:levels,choices=selected_levels(y,bounds)
    else:levels=local_levels(y,bounds,alpha);choices=np.repeat(alpha,len(y)+1)
    if not np.isfinite(levels[-1]):raise ValueError('NO_USABLE_HISTORY')
    point=np.repeat(levels[-1],horizon)
    vectors=[];origins=[]
    for origin in range(max(min_history,len(y)-lookback),len(y)-horizon+1):
        # Exact labels only. Lower-bound filter updates remain in prefix state.
        target=y[origin:origin+horizon]
        if np.isfinite(levels[origin]) and np.isfinite(target).all():
            vectors.append(target-levels[origin]);origins.append(origin)
    support=len(vectors)
    # Retain deterministic points if interval support is insufficient, and mark
    # them ineligible for service-target purchasing at the interface boundary.
    paths=np.maximum(0,point+np.asarray(vectors)) if support>=min_vectors else point[None,:]
    disjoint=[]
    for origin in origins:
        if not disjoint or origin>=disjoint[-1]+horizon:disjoint.append(origin)
    used=np.flatnonzero(np.isfinite(y)|np.isfinite(bounds))
    last=used[-1] if len(used) else -1
    censored_recent=int(np.isfinite(bounds[-lookback:]).sum())
    return {'paths':paths,'point':point,'support':support,
        'uncertainty':'fixed_origin_multistep_residual_vectors' if support>=min_vectors else 'deterministic_insufficient_multistep_support',
        'planning_eligible':support>=min_vectors,
        'metadata':{'adaptive_alpha':float(choices[-1]),'alpha_selection':'earlier-only exponentially weighted absolute error on fixed gain grid' if alpha is None else 'explicit fixed gain',
            'residual_origins':origins,'nonoverlapping_residual_vectors':len(disjoint),
            'censored_updates':int(np.isfinite(bounds).sum()),'censored_recent':censored_recent,
            'last_informative_position':int(last),'trailing_missing_periods':len(y)-1-int(last),
            'censoring_assumption':'Recorded covered stockout sales are a lower bound; no lost-demand labels imputed',
            'tail_warning':'Overlapping residual vectors are not independent; finite support does not identify unseen tails',
            'uncertainty_identified':support>=min_vectors,
            'latent_demand_identified':censored_recent==0}}
