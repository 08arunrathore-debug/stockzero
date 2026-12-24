"""Forecast-only API with joint nonnegative paths and explicit fallbacks."""
from dataclasses import dataclass,field
from hashlib import sha256
import json
from collections import defaultdict

import numpy as np
import pandas as pd
from stockzero.domain.schemas import CanonicalDataset,quanta,serialize,timestamp,series_key,native_period_end
from stockzero.domain.contracts import validate_contracts
from stockzero.ingestion.validation import demand_as_of,known_rows
from .baselines import block_paths,select_prior,point_forecast
from .neural import NEURAL_METHODS,IneligibleForecast,neural_forecast
from .calibration import adjust_paths
from .adaptive import adaptive_paths
from .diagnostics import demand_profile
from stockzero.manifest import runtime_manifest


@dataclass
class ForecastBundle:
    origin: str
    horizon: int
    series: list
    config: dict
    schema_version: str = '2.0'
    warnings: list = field(default_factory=list)
    manifest: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.schema_version!='2.0':raise ValueError('Unsupported forecast schema')

    @property
    def run_id(self):
        return sha256(json.dumps(serialize(self),sort_keys=True,allow_nan=False).encode()).hexdigest()[:24]

    def to_dict(self):return serialize(self)


def demand_fingerprint(rows):
    """Bind purchasing forecasts to the as-of history actually consumed, not stock.

    Equivalent ordering and timestamp spellings produce the same fingerprint.
    Future records and current inventory, costs and PO changes are intentionally
    not included; the replenishment plan independently evaluates those facts.
    """
    facts=[]
    for row in rows:
        facts.append((row['sku_id'],row['location_id'],timestamp(row['period_start']).isoformat(),
            timestamp(row['period_end']).isoformat(),row['frequency'],row.get('business_timezone') or 'UTC',
            quanta(row['fulfilled_sales']),str(row.get('coverage')),str(row.get('availability_state','UNKNOWN_AVAILABILITY'))))
    # Hash one sorted serialization rather than allocating a JSON object and
    # encoding it for every observation. This is a versioned fingerprint shape.
    return sha256(json.dumps(['demand-history-v1',sorted(facts)],separators=(',',':')).encode()).hexdigest()


def validate_planning_series(bundle,series,history_rows):
    if series.get('demand_fingerprint')!=demand_fingerprint(history_rows):
        raise ValueError('FORECAST_HISTORY_MISMATCH: regenerate the forecast from the current as-of demand history')
    origin=timestamp(bundle.origin);horizon=quanta(bundle.horizon,'forecast horizon',positive=True)
    if horizon>104 or timestamp(series['origin'])!=origin:
        raise ValueError('FORECAST_SERIES_ORIGIN_MISMATCH')
    starts=series['period_starts'];ends=series['period_ends']
    if len(starts)!=horizon or len(ends)!=horizon or timestamp(starts[0])!=origin:
        raise ValueError('INVALID_FORECAST_TIME_GRID')
    zone=series.get('business_timezone') or 'UTC';frequency=series['frequency']
    if history_rows and any(r['frequency']!=frequency or (r.get('business_timezone') or 'UTC')!=zone for r in history_rows):
        raise ValueError('FORECAST_NATIVE_GRAIN_MISMATCH')
    for i,(start,end) in enumerate(zip(starts,ends)):
        if native_period_end(start,frequency,zone)!=timestamp(end) or (i and timestamp(start)!=timestamp(ends[i-1])):
            raise ValueError('INVALID_FORECAST_TIME_GRID')
    paths=np.asarray(series['paths'],float)
    if paths.ndim!=2 or not paths.shape[0] or paths.shape[1]!=horizon or not np.isfinite(paths).all() or (paths<0).any():
        raise ValueError('INVALID_FORECAST_PATHS')
    if paths.size>2_000_000:
        raise ValueError('PATH_RESOURCE_LIMIT')


def forecast(history,horizon,config=None,as_of=None):
    config=config or {};horizon=quanta(horizon,'horizon',positive=True)
    if horizon>104:raise ValueError('FORECAST_HORIZON_LIMIT: maximum104 native periods')
    cutoff=timestamp(as_of)
    dataset=history if isinstance(history,CanonicalDataset) else CanonicalDataset(tables={'demand_periods':list(history)})
    relevant={'products','locations','sales_events','demand_periods','availability'}
    contract_issues=[serialize(i) for i in validate_contracts(dataset,cutoff) if i.table in relevant]
    all_issues=[i for i in dataset.warnings if isinstance(i,dict)]+contract_issues
    rows=demand_as_of(dataset,cutoff)
    grouped=defaultdict(list)
    for row in rows:grouped[(row['sku_id'],row['location_id'])].append(row)
    keys={(r['sku_id'],r['location_id']) for r in rows} | {(r['sku_id'],r['location_id']) for r in known_rows(dataset['inventory_snapshots'],cutoff,'as_of')}
    keys.update((i['sku_id'],i['location_id']) for i in all_issues if i.get('severity')=='ERROR' and i.get('sku_id') and i.get('location_id') and (not i.get('known_at') or timestamp(i['known_at'])<=cutoff))
    keys=sorted(keys)
    if len(keys)>int(config.get('max_series',1000)):raise ValueError('SERIES_RESOURCE_LIMIT')
    requested_method=config.get('method','empirical')
    if requested_method not in (*NEURAL_METHODS,'last','mean4','ses','sba','tsb','seasonal','empirical','adaptive','auto','holt','damped','ensemble'):
        raise ValueError('UNKNOWN_FORECAST_METHOD: '+str(requested_method))
    if requested_method in NEURAL_METHODS and len(keys)>int(config.get('max_neural_series',40)):
        raise ValueError('NEURAL_SERIES_RESOURCE_LIMIT: use bounded explicitly selected cohorts')
    alphas=np.asarray(config.get('alphas',[.1,.5,.9,.95,.99]),float)
    if alphas.ndim!=1 or not len(alphas) or not np.isfinite(alphas).all() or (alphas<=0).any() or (alphas>=1).any() or (np.diff(alphas)<=0).any():
        raise ValueError('Quantile grid must increase strictly within (0,1)')
    n_paths=quanta(config.get('n_paths',256),'n_paths',positive=True)
    if n_paths>1024 or len(keys)*horizon*max(n_paths,int(config.get('lookback',52)))>int(config.get('max_path_cells',2_000_000)):
        raise ValueError('PATH_RESOURCE_LIMIT')
    series=[]
    for sku,location in keys:
        selected=sorted(grouped.get((sku,location),[]),key=lambda r:timestamp(r['period_start']))
        entry={'sku_id':sku,'location_id':location,'origin':cutoff.isoformat(),'alphas':alphas.tolist(),'requested_method':requested_method}
        error_issues=[i for i in all_issues if i.get('severity')=='ERROR' and (not i.get('known_at') or timestamp(i['known_at'])<=cutoff) and (not i.get('sku_id') or i.get('sku_id')==sku) and (not i.get('location_id') or i.get('location_id')==location)]
        if error_issues:
            series.append({**entry,'status':'NO_FORECAST','reason_codes':['UNRESOLVED_IMPORT_ERROR'],
                           'validation_issues':error_issues});continue
        entry['demand_fingerprint']=demand_fingerprint(selected)
        if not selected:
            manual=config.get('manual',{}).get(series_key(sku,location))
            if manual is None:
                series.append({**entry,'status':'NO_FORECAST','reason_codes':['NO_USABLE_HISTORY']});continue
            selected=[];frequency=config.get('frequency','W');values=np.array([]);lower_bounds=np.array([]);gaps=0;censored=0
        else:
            frequencies={r['frequency'] for r in selected}
            if len(frequencies)!=1:raise ValueError('MIXED_FREQUENCY: no silent monthly/weekly conversion')
            frequency=frequencies.pop()
            dates=[timestamp(r['period_start']) for r in selected]
            if len(dates)!=len(set(dates)):raise ValueError('DUPLICATE_PERIOD')
            freq={'D':'D','W':'7D','MS':'MS'}.get(frequency)
            if freq is None:raise ValueError('Unsupported native frequency')
            zone=selected[0].get('business_timezone') or 'UTC'
            local_cutoff=pd.Timestamp(cutoff).tz_convert(zone)
            local_first=pd.Timestamp(dates[0]).tz_convert(zone)
            if local_cutoff.time()!=local_first.time() or (frequency=='W' and local_cutoff.weekday()!=local_first.weekday()) or (frequency=='MS' and local_cutoff.day!=1):
                raise ValueError('ORIGIN_NOT_ALIGNED: plan at a native period boundary; no partial-period allocation')
            index=pd.date_range(local_first,local_cutoff,freq=freq,inclusive='left')
            if len(index)>int(config.get('max_history_periods',10000)):
                raise ValueError('HISTORY_RESOURCE_LIMIT')
            mapped={timestamp(r['period_start']):r for r in selected}
            values=[];lower_bounds=[];gaps=0;censored=0
            for date in index:
                r=mapped.get(date.to_pydatetime())
                lower_bounds.append(float(quanta(r['fulfilled_sales'])) if r is not None and r.get('coverage') is True and r.get('availability_state') in ('OBSERVED_STOCKOUT','SUSPECTED_STOCKOUT') else np.nan)
                if r is None or r.get('coverage') is not True:values.append(np.nan);gaps+=1
                elif r.get('availability_state') in ('OBSERVED_STOCKOUT','SUSPECTED_STOCKOUT'):values.append(np.nan);censored+=1
                else:values.append(float(quanta(r['fulfilled_sales'])))
            values=np.asarray(values,float);lower_bounds=np.asarray(lower_bounds,float)
            manual=config.get('manual',{}).get(series_key(sku,location))
        usable=int(np.isfinite(values).sum())
        method=requested_method;validation={};fallback=[];backend={}
        calibration=config.get('calibration_by_series',{}).get(series_key(sku,location),config.get('calibration'))
        freq={'W':'7D','D':'D','MS':'MS'}[frequency]
        zone=(selected[0].get('business_timezone') or 'UTC') if selected else config.get('timezone','UTC')
        periods=pd.date_range(pd.Timestamp(cutoff).tz_convert(zone),periods=horizon+1,freq=freq)
        if manual is not None:
            points=np.repeat(float(manual),horizon) if np.isscalar(manual) else np.asarray(manual,float)
            if points.shape!=(horizon,) or not np.isfinite(points).all() or (points<0).any():raise ValueError('Manual forecast must be nonnegative and match horizon')
            paths=points[None,:];uncertainty='manual_no_distribution';support=0;method='manual'
        elif not usable and not (method=='adaptive' and np.isfinite(lower_bounds).any()):
            series.append({**entry,'status':'NO_FORECAST','reason_codes':['NO_USABLE_HISTORY']});continue
        else:
            season=quanta(config.get('season_period',{'W':52,'D':7,'MS':12}[frequency]),'season_period',positive=True)
            if season>1000 or not 1<=int(config.get('lookback',52))<=1000:raise ValueError('HISTORY_WINDOW_RESOURCE_LIMIT')
            if method=='auto':
                candidates=config.get('selection_methods',['empirical','mean4','last','ses','sba','tsb','seasonal'])
                if not isinstance(candidates,list) or not candidates or len(set(candidates))!=len(candidates) or any(m not in ('empirical','mean4','last','ses','sba','tsb','seasonal','holt','damped','ensemble') for m in candidates):raise ValueError('INVALID_SELECTION_METHODS')
                method,validation=select_prior(values,candidates,
                    horizon=min(horizon,int(config.get('selection_horizon',horizon))),alpha=float(config.get('selection_alpha',.5)),season=season)
                fallback.append('EXPERIMENTAL_PRIOR_SELECTION')
                if method is None:
                    replacement=config.get('fallback_method')
                    if not replacement:
                        series.append({**entry,'status':'NO_FORECAST','method':'auto','reason_codes':['NO_ELIGIBLE_AUTO_CANDIDATE'],
                                      'prior_validation':validation,'usable_observations':usable,
                                      'missing_periods':gaps,'censored_periods':censored});continue
                    if replacement not in ('last','mean4','ses','sba','tsb','seasonal','empirical'):
                        raise ValueError('FALLBACK_METHOD_MUST_BE_EXPLICIT_STATISTICAL_METHOD')
                    method=replacement;fallback.append('EXPLICIT_FALLBACK_FROM_AUTO: no candidate has comparable prior support')
            seed=int.from_bytes(sha256(f"{config.get('seed',42)}:{sku}:{location}".encode()).digest()[:4],'little')
            try:
                if method=='adaptive':
                    backend=adaptive_paths(values,horizon,lower_bounds,alpha=config.get('adaptive_alpha'),lookback=int(config.get('lookback',52)))
                    paths=backend['paths'];uncertainty=backend['uncertainty'];support=backend['support']
                elif method in NEURAL_METHODS:
                    backend=neural_forecast(values,index,periods[:-1],horizon,frequency,method,config,alphas,seed)
                    paths=backend['paths'];uncertainty=backend['uncertainty'];support=backend['support']
                else:
                    paths,uncertainty,support=block_paths(values,horizon,method,seed,n_paths,int(config.get('lookback',52)),float(config.get('smoothing_alpha',.1)),season)
            except (IneligibleForecast,ValueError) as exc:
                # A model request is not permission to silently change model.
                replacement=config.get('fallback_method')
                if not replacement:
                    series.append({**entry,'status':'NO_FORECAST','method':method,
                        'reason_codes':['METHOD_INELIGIBLE'],'eligibility_reason':str(exc),
                        'usable_observations':usable,'missing_periods':gaps,'censored_periods':censored});continue
                if replacement not in ('last','mean4','ses','sba','tsb','seasonal','empirical'):
                    raise ValueError('FALLBACK_METHOD_MUST_BE_EXPLICIT_STATISTICAL_METHOD')
                fallback.append(f'EXPLICIT_FALLBACK_FROM_{method}: {exc}');method=replacement;backend={}
                paths,uncertainty,support=block_paths(values,horizon,method,seed,n_paths,int(config.get('lookback',52)),float(config.get('smoothing_alpha',.1)),season)
            if method=='empirical' and uncertainty!='historical_consecutive_paths':
                fallback.append('EMPIRICAL_BLOCK_SUPPORT_INSUFFICIENT: mean4 point with available residual blocks')
            if method not in NEURAL_METHODS and method not in ('empirical','adaptive'):
                backend['point']=point_forecast(values,horizon,method,float(config.get('smoothing_alpha',.1)),season)
            if usable<8:fallback.append('VERY_SHORT_HISTORY')
        if paths is None:
            if calibration:raise ValueError('DIRECT_CUMULATIVE_CALIBRATION_UNSUPPORTED: needs a separately validated cumulative adjustment')
            sums=backend['cumulative_quantiles'];quantiles=np.empty((0,len(alphas)))
            point=backend['point'];paths_for_output=[]
        else:
            if not np.isfinite(paths).all() or (paths<0).any():raise ValueError('Invalid forecast paths')
            if calibration:
                paths=adjust_paths(paths,alphas,calibration,method=method,frequency=frequency,origin=cutoff,config=config,key=series_key(sku,location))
                uncertainty+=('; empirical_cumulative_upper_adjustment' if calibration.get('kind')=='cumulative_upper_per_period_shift' else '; empirical_marginal_quantile_adjustment')
                backend['point']=paths.mean(axis=0)
            cumulative=np.cumsum(paths,axis=1)
            quantiles=np.quantile(paths,alphas,axis=0,method='inverted_cdf').T
            sums=np.quantile(cumulative,alphas,axis=0,method='inverted_cdf').T
            point=backend.get('point',paths.mean(axis=0));paths_for_output=paths.tolist()
        if (np.diff(sums,axis=0)<-1e-8).any() or (np.diff(sums,axis=1)<-1e-8).any():raise ValueError('CUMULATIVE_RECONCILIATION_FAILURE')
        historic=values[np.isfinite(values)]
        extreme=bool(len(historic) and np.mean(point)>10*max(1,float(historic[-52:].mean())))
        series.append({**entry,'status':'FORECAST','frequency':frequency,'period_starts':[timestamp(v).isoformat() for v in periods[:-1]],
            'period_ends':[timestamp(v).isoformat() for v in periods[1:]],'business_timezone':zone,
            'point':np.asarray(point).tolist(),'paths':paths_for_output,'horizon_quantiles':quantiles.tolist(),
            'scenario_mean':np.mean(paths,axis=0).tolist() if paths is not None else None,
            'cumulative_quantiles':sums.tolist(),'method':method,'usable_observations':usable,'missing_periods':gaps,
            'censored_periods':censored,'uncertainty_method':uncertainty,'historical_block_support':support,
            'tail_support':[{'alpha':float(a),'historical_blocks':support,
                'expected_tail_blocks':float(support*min(a,1-a)),
                'warning':'TAIL_SUPPORT_BELOW_ONE_BLOCK' if support*min(a,1-a)<1 else 'OVERLAPPING_BLOCKS_NOT_INDEPENDENT'} for a in alphas],
            'calibration_status':'HISTORICAL_ADJUSTMENT_UNVERIFIED_ON_FINAL_TEST' if calibration else 'NOT_ESTABLISHED','fallback_reason':fallback,
            'calibration_artifact_id':calibration.get('artifact_id') if calibration else None,
            'planning_eligible':backend.get('planning_eligible',True),'model_metadata':backend.get('metadata',{}) if method in NEURAL_METHODS else {},
            'adaptive_diagnostics':backend.get('metadata') if method=='adaptive' else None,
            'raw_cumulative_quantiles':np.asarray(backend.get('raw_cumulative_quantiles',sums)).tolist(),
            'reconciliation':backend.get('reconciliation',{'method':'joint_nonnegative_path_sums'}),
            'training_last_period_end':max((r['period_end'] for r in selected),default=None),
            'demand_profile':demand_profile(values),'prior_validation':validation,'anomaly_flags':['EXTREME_RELATIVE_TO_HISTORY'] if extreme else [],
            'note':('Direct cumulative forecasts have no identified joint paths and cannot be used for planning.' if paths is None else
                    'Nonnegative joint scenarios preserve cumulative horizon order. Historical/residual sampling does not guarantee calibration, service, or latent demand recovery.')})
    manifest=runtime_manifest()
    checkpoints=[s['model_metadata'] for s in series if s.get('model_metadata')]
    if checkpoints:
        manifest['model_checkpoint']=checkpoints[0]
        manifest['model_note']='Explicit local offline CPU checkpoint; no default promotion or calibration guarantee.'
    return ForecastBundle(cutoff.isoformat(),horizon,series,config,manifest=manifest)
