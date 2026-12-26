"""Optional causal candidates. No default promotion or latent-demand recovery."""
import numpy as np


def robust_level(values, horizon, alpha=.2):
    y=np.asarray(values,float)
    if len(y)<8 or not np.isfinite(y).all() or (y<0).any():
        raise ValueError('Robust level requires eight complete nonnegative observations')
    level=float(np.median(y[:4]))
    for i in range(4,len(y)):
        past=y[max(0,i-20):i]
        median=float(np.median(past));mad=float(np.median(np.abs(past-median)))
        scale=max(1.,1.4826*mad)
        # A sustained shift must already have been observed before this update.
        previous=y[i-3:i]
        shifted=bool(np.all(previous>level+3*scale) or np.all(previous<level-3*scale))
        innovation=float(y[i]-level)
        level+=alpha*(innovation if shifted else np.clip(innovation,-3*scale,3*scale))
    return np.repeat(max(0.,level),horizon)


def blend_details(values,horizon,season=52):
    """Shrink earlier nonoverlapping block MAE weights toward equal weights."""
    from .baselines import point_forecast
    y=np.asarray(values,float)
    if horizon<1 or len(y)<8 or not np.isfinite(y).all() or (y<0).any():
        raise ValueError('Causal blend requires complete nonnegative history')
    methods=['mean4','ses','tsb','damped','robust_ses']
    forecasts=[];losses=[]
    origins=list(range(len(y)-horizon,7,-horizon))[:8]
    for method in methods:
        forecasts.append(point_forecast(y,horizon,method,season=season))
        errors=[]
        for origin in origins:
            prediction=point_forecast(y[:origin],horizon,method,season=season)
            errors.append(float(np.mean(np.abs(y[origin:origin+horizon]-prediction))))
        losses.append(np.mean(errors) if len(errors)>=3 else np.nan)
    if np.isfinite(losses).all():
        inverse=1/(np.asarray(losses)+max(1e-8,float(np.mean(losses))*.05))
        weights=.5*inverse/inverse.sum()+.5/len(methods)
    else:weights=np.repeat(1/len(methods),len(methods))
    return {'point':np.maximum(0,np.average(forecasts,axis=0,weights=weights)).tolist(),
      'weights':dict(zip(methods,map(float,weights))),
      'prior_block_mae':dict(zip(methods,[float(v) if np.isfinite(v) else None for v in losses])),
      'completed_validation_origins':origins,'last_label_position':max((o+horizon-1 for o in origins),default=None),
      'weight_rule':'Half inverse prior block MAE, half equal weights; equal fallback with fewer than three completed blocks.',
      'default_promoted':False}


def causal_blend(values,horizon,season=52):
    return np.asarray(blend_details(values,horizon,season)['point'])
