"""Forecast-only API with joint nonnegative paths and explicit fallbacks."""
from dataclasses import dataclass,field
from hashlib import sha256
import json

import numpy as np
import pandas as pd
from stockzero.domain.schemas import CanonicalDataset,quanta,serialize,timestamp,series_key
from stockzero.ingestion.validation import demand_as_of,known_rows
from .baselines import block_paths,select_prior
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


def forecast(history,horizon,config=None,as_of=None):
    config=config or {};horizon=quanta(horizon,'horizon',positive=True)
    if horizon>104:raise ValueError('FORECAST_HORIZON_LIMIT: maximum104 native periods')
    cutoff=timestamp(as_of)
    dataset=history if isinstance(history,CanonicalDataset) else CanonicalDataset(tables={'demand_periods':list(history)})
    rows=demand_as_of(dataset,cutoff)
    keys={(r['sku_id'],r['location_id']) for r in rows} | {(r['sku_id'],r['location_id']) for r in known_rows(dataset['inventory_snapshots'],cutoff,'as_of')}
    keys.update((i['sku_id'],i['location_id']) for i in dataset.warnings if isinstance(i,dict) and i.get('severity')=='ERROR' and i.get('sku_id') and i.get('location_id') and (not i.get('known_at') or timestamp(i['known_at'])<=cutoff))
    keys=sorted(keys)
    if len(keys)>int(config.get('max_series',1000)):raise ValueError('SERIES_RESOURCE_LIMIT')
    alphas=np.asarray(config.get('alphas',[.1,.5,.9,.95,.99]),float)
    if alphas.ndim!=1 or not len(alphas) or not np.isfinite(alphas).all() or (alphas<=0).any() or (alphas>=1).any() or (np.diff(alphas)<=0).any():
        raise ValueError('Quantile grid must increase strictly within (0,1)')
    n_paths=quanta(config.get('n_paths',256),'n_paths',positive=True)
    if n_paths>1024 or len(keys)*horizon*max(n_paths,int(config.get('lookback',52)))>int(config.get('max_path_cells',2_000_000)):
        raise ValueError('PATH_RESOURCE_LIMIT')
    series=[]
    for sku,location in keys:
        selected=sorted([r for r in rows if (r['sku_id'],r['location_id'])==(sku,location)],key=lambda r:timestamp(r['period_start']))
        entry={'sku_id':sku,'location_id':location,'origin':cutoff.isoformat(),'alphas':alphas.tolist()}
        error_issues=[i for i in dataset.warnings if isinstance(i,dict) and i.get('severity')=='ERROR' and (not i.get('known_at') or timestamp(i['known_at'])<=cutoff) and (not i.get('sku_id') or i.get('sku_id')==sku) and (not i.get('location_id') or i.get('location_id')==location)]
        if error_issues:
            series.append({**entry,'status':'NO_FORECAST','reason_codes':['UNRESOLVED_IMPORT_ERROR']});continue
        if not selected:
            manual=config.get('manual',{}).get(series_key(sku,location))
            if manual is None:
                series.append({**entry,'status':'NO_FORECAST','reason_codes':['NO_USABLE_HISTORY']});continue
            selected=[];frequency=config.get('frequency','W');values=np.array([]);gaps=0;censored=0
        else:
            frequencies={r['frequency'] for r in selected}
            if len(frequencies)!=1:raise ValueError('MIXED_FREQUENCY: no silent monthly/weekly conversion')
            frequency=frequencies.pop()
            dates=[timestamp(r['period_start']) for r in selected]
            if len(dates)!=len(set(dates)):raise ValueError('DUPLICATE_PERIOD')
            freq={'D':'D','W':'7D','MS':'MS'}.get(frequency)
            if freq is None:raise ValueError('Unsupported native frequency')
            zone=selected[0].get('business_timezone','UTC')
            local_cutoff=pd.Timestamp(cutoff).tz_convert(zone)
            local_first=pd.Timestamp(dates[0]).tz_convert(zone)
            if local_cutoff.time()!=local_first.time() or (frequency=='W' and local_cutoff.weekday()!=local_first.weekday()) or (frequency=='MS' and local_cutoff.day!=1):
                raise ValueError('ORIGIN_NOT_ALIGNED: plan at a native period boundary; no partial-period allocation')
            index=pd.date_range(local_first,local_cutoff,freq=freq,inclusive='left')
            if len(index)>int(config.get('max_history_periods',10000)):
                raise ValueError('HISTORY_RESOURCE_LIMIT')
            mapped={timestamp(r['period_start']):r for r in selected}
            values=[];gaps=0;censored=0
            for date in index:
                r=mapped.get(date.to_pydatetime())
                if r is None or r.get('coverage') is not True:values.append(np.nan);gaps+=1
                elif r.get('availability_state') in ('OBSERVED_STOCKOUT','SUSPECTED_STOCKOUT'):values.append(np.nan);censored+=1
                else:values.append(float(quanta(r['fulfilled_sales'])))
            values=np.asarray(values,float)
            manual=config.get('manual',{}).get(series_key(sku,location))
        usable=int(np.isfinite(values).sum())
        method=config.get('method','empirical');validation={};fallback=[]
        if manual is not None:
            points=np.repeat(float(manual),horizon) if np.isscalar(manual) else np.asarray(manual,float)
            if points.shape!=(horizon,) or not np.isfinite(points).all() or (points<0).any():raise ValueError('Manual forecast must be nonnegative and match horizon')
            paths=points[None,:];uncertainty='manual_no_distribution';support=0;method='manual'
        elif not usable:
            series.append({**entry,'status':'NO_FORECAST','reason_codes':['NO_USABLE_HISTORY']});continue
        else:
            season=quanta(config.get('season_period',{'W':52,'D':7,'MS':12}[frequency]),'season_period',positive=True)
            if season>1000 or not 1<=int(config.get('lookback',52))<=1000:raise ValueError('HISTORY_WINDOW_RESOURCE_LIMIT')
            if method=='auto':
                method,validation=select_prior(values,['empirical','mean4','last','ses','sba','tsb','seasonal'],
                    horizon=min(horizon,int(config.get('selection_horizon',horizon))),alpha=float(config.get('selection_alpha',.5)),season=season)
                fallback.append('EXPERIMENTAL_PRIOR_SELECTION')
            seed=int.from_bytes(sha256(f"{config.get('seed',42)}:{sku}:{location}".encode()).digest()[:4],'little')
            try:paths,uncertainty,support=block_paths(values,horizon,method,seed,n_paths,int(config.get('lookback',52)),float(config.get('smoothing_alpha',.1)),season)
            except ValueError:
                if method not in ('last','mean4','ses','sba','tsb','seasonal','empirical'):raise
                fallback.append('METHOD_INELIGIBLE');method='empirical'
                paths,uncertainty,support=block_paths(values,horizon,method,seed,n_paths)
            if usable<8:fallback.append('VERY_SHORT_HISTORY')
        if not np.isfinite(paths).all() or (paths<0).any():raise ValueError('Invalid forecast paths')
        cumulative=np.cumsum(paths,axis=1)
        quantiles=np.quantile(paths,alphas,axis=0,method='inverted_cdf').T
        sums=np.quantile(cumulative,alphas,axis=0,method='inverted_cdf').T
        if (np.diff(sums,axis=0)<-1e-8).any() or (np.diff(sums,axis=1)<-1e-8).any():raise ValueError('CUMULATIVE_RECONCILIATION_FAILURE')
        freq={'W':'7D','D':'D','MS':'MS'}[frequency]
        zone=selected[0].get('business_timezone','UTC') if selected else config.get('timezone','UTC')
        periods=pd.date_range(pd.Timestamp(cutoff).tz_convert(zone),periods=horizon+1,freq=freq)
        historic=values[np.isfinite(values)]
        extreme=bool(len(historic) and paths.mean()>10*max(1,float(historic[-52:].mean())))
        series.append({**entry,'status':'FORECAST','frequency':frequency,'period_starts':[timestamp(v).isoformat() for v in periods[:-1]],
            'period_ends':[timestamp(v).isoformat() for v in periods[1:]],'business_timezone':zone,
            'point':paths.mean(axis=0).tolist(),'paths':paths.tolist(),'horizon_quantiles':quantiles.tolist(),
            'cumulative_quantiles':sums.tolist(),'method':method,'usable_observations':usable,'missing_periods':gaps,
            'censored_periods':censored,'uncertainty_method':uncertainty,'historical_block_support':support,
            'calibration_status':'NOT_ESTABLISHED','fallback_reason':fallback,
            'training_last_period_end':max((r['period_end'] for r in selected),default=None),
            'prior_validation':validation,'anomaly_flags':['EXTREME_RELATIVE_TO_HISTORY'] if extreme else [],
            'note':'Nonnegative joint scenarios preserve cumulative horizon order. Historical/residual sampling does not guarantee calibration, service, or latent demand recovery.'})
    return ForecastBundle(cutoff.isoformat(),horizon,series,config,manifest=runtime_manifest())
