"""Small deterministic reference methods; missing observations are not zeros."""
import numpy as np


def point_forecast(values,horizon,method='mean4',alpha=.1,season=52):
    y=np.asarray(values,float)
    known=y[np.isfinite(y)]
    if not len(known):raise ValueError('NO_USABLE_HISTORY')
    if not 0<alpha<=1:raise ValueError('Smoothing alpha must be in (0,1]')
    if method in ('holt','damped'):
        if len(y)<3 or not np.isfinite(y).all():raise ValueError('Trend method requires at least three complete uncensored periods')
        phi=.9 if method=='damped' else 1.;beta=.1
        level=float(y[0]);trend=float(y[1]-y[0])
        for value in y[1:]:
            previous=level;level=alpha*value+(1-alpha)*(level+phi*trend)
            trend=beta*(level-previous)+(1-beta)*phi*trend
        return np.maximum(0,level+trend*np.cumsum(phi**np.arange(1,horizon+1)))
    if method=='ensemble':
        return np.mean([point_forecast(y,horizon,m,alpha,season) for m in ('last','mean4','ses')],axis=0)
    if method=='last':level=known[-1]
    elif method=='mean4':
        recent=y[-4:];level=np.nanmean(recent) if np.isfinite(recent).any() else known[-1]
    elif method=='ses':
        level=known[0]
        for value in y[1:]:
            if np.isfinite(value):level=alpha*value+(1-alpha)*level
    elif method in ('sba','tsb'):
        if not np.isfinite(y).all():raise ValueError('Intermittent timing requires a complete uncensored calendar')
        indices=np.flatnonzero(y>0)
        if not len(indices):return np.zeros(horizon)
        first=int(indices[0]);size=y[first];interval=float(first+1);elapsed=1
        probability=1/(first+1)
        for value in y[first+1:]:
            if method=='tsb':probability=alpha*float(value>0)+(1-alpha)*probability
            if value>0:
                size=alpha*value+(1-alpha)*size
                interval=alpha*elapsed+(1-alpha)*interval
                elapsed=1
            else:elapsed+=1
        level=size*probability if method=='tsb' else (1-alpha/2)*size/interval
    elif method=='seasonal':
        if len(y)<2*season or not np.isfinite(y[-2*season:]).all():raise ValueError('Two complete seasonal cycles required')
        return np.resize(y[-season:],horizon)
    else:raise ValueError('Unknown baseline method')
    return np.repeat(max(0,float(level)),horizon)


def residuals(values,method,alpha=.1,season=52):
    y=np.asarray(values,float); result=np.full(len(y),np.nan)
    for origin in range(1,len(y)):
        if not np.isfinite(y[origin]):continue
        try:result[origin]=y[origin]-point_forecast(y[:origin],1,method,alpha,season)[0]
        except ValueError:continue
    return result


def block_paths(values,horizon,method,seed=42,n_paths=256,lookback=52,alpha=.1,season=52):
    """Use common nonnegative paths for every cumulative horizon in a bundle."""
    y=np.asarray(values,float)
    if method=='empirical':
        recent=y[-max(lookback,horizon):]
        if len(recent)>=horizon:
            windows=np.lib.stride_tricks.sliding_window_view(recent,horizon)
            windows=windows[np.isfinite(windows).all(axis=1)]
            if len(windows):return windows.copy(),'historical_consecutive_paths',len(windows)
        method='mean4'
    point=point_forecast(y,horizon,method,alpha,season)
    # Evaluate each complete H-step target against a forecast made at its
    # original prefix. One-step errors stitched into H-step paths understate
    # uncertainty when the level estimate changes inside the target window.
    vectors=[]
    # lookback bounds scored origins, not the training context available at
    # each origin. Truncating that context would reset SES/short-window fits.
    for origin in range(max(1,len(y)-lookback),len(y)-horizon+1):
        target=y[origin:origin+horizon]
        if not np.isfinite(target).all():continue
        try:predicted=point_forecast(y[:origin],horizon,method,alpha,season)
        except ValueError:continue
        vectors.append(target-predicted)
    if len(vectors)<5:return point[None,:],'deterministic_no_interval_support',len(vectors)
    vectors=np.asarray(vectors)
    if len(vectors)>n_paths:
        rng=np.random.default_rng(seed)
        vectors=vectors[rng.choice(len(vectors),n_paths,replace=False)]
    return np.maximum(0,point[None,:]+vectors),'fixed_origin_multistep_residual_vectors',len(vectors)



def select_prior(values,methods,validation_periods=8,horizon=1,alpha=.5,season=52):
    """Nested-origin scores use only complete past labels, never the future run."""
    y=np.asarray(values,float); scores={};details={};losses_by_method={}
    start=max(8,len(y)-validation_periods-horizon+1)
    for method in methods:
        losses={}
        for origin in range(start,len(y)-horizon+1):
            actual=y[origin:origin+horizon]
            if not np.isfinite(actual).all():continue
            try:
                paths,_,_=block_paths(y[:origin],horizon,method,season=season,n_paths=64)
                target=float(np.quantile(paths.sum(axis=1),alpha,method='inverted_cdf'))
                error=actual.sum()-target
                losses[origin]=max(alpha*error,(alpha-1)*error)
            except ValueError:continue
        if len(losses)>=3:losses_by_method[method]=losses
    common=set.intersection(*(set(losses) for losses in losses_by_method.values())) if losses_by_method else set()
    if len(common)>=3:
        for method,losses in losses_by_method.items():
            scores[method]=float(np.mean([losses[origin] for origin in sorted(common)]))
            details[method]={'origins':len(common),'last_label_position':max(common)+horizon-1}
    winner=min(scores,key=lambda m:(scores[m],methods.index(m))) if scores else None
    return winner,{'scores':scores,'support':details,'common_origins':sorted(common),
                   'criterion':'prior complete-horizon pinball loss on common origins',
                   'note':'Short earlier windows and overlapping labels do not establish future superiority.'}
