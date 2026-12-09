"""Opt-in historical quantile adjustment with explicit split provenance.

This empirical residual adjustment is not distribution-free conformal coverage:
serial dependence, overlapping labels, nonstationarity and sparse tails matter.
It cannot fit itself against a live forecast's unknown outcomes.
"""
from hashlib import sha256
import json
import numpy as np
from scipy.stats import rankdata
from stockzero.domain.schemas import timestamp, serialize, series_key


def config_fingerprint(config):
    base = {k: v for k, v in config.items() if k not in ('calibration','calibration_by_series')}
    return sha256(json.dumps(serialize(base), sort_keys=True, allow_nan=False).encode()).hexdigest()


def fit_quantile_adjustment(evaluation, *, min_rows=20):
    """Fit ONLY a declared calibration partition, never a final-test report."""
    if evaluation.get('partition') != 'calibration':
        raise ValueError('CALIBRATION_PARTITION_REQUIRED')
    if not 8 <= min_rows <= 10000:
        raise ValueError('CALIBRATION_SUPPORT_LIMIT')
    detail = evaluation.get('marginal_detail', [])
    if not detail:
        raise ValueError('NO_MARGINAL_CALIBRATION_ROWS')
    keys={series_key(r['sku_id'],r['location_id']) for r in detail}
    if len(keys)!=1:
        raise ValueError('CALIBRATION_REQUIRES_ONE_SERIES: do not pool incompatible demand scales')
    methods = {r['method'] for r in detail}
    frequencies = {r['frequency'] for r in detail}
    if len(methods) != 1 or len(frequencies) != 1:
        raise ValueError('CALIBRATION_REQUIRES_ONE_METHOD_AND_FREQUENCY')
    alphas = sorted({r['alpha'] for r in detail})
    horizon = max(r['horizon'] for r in detail)
    offsets, counts = [], []
    for step in range(1, horizon+1):
        row_offsets, row_counts = [], []
        for alpha in alphas:
            errors = [r['actual_recorded_sales']-r['target'] for r in detail
                      if r['horizon'] == step and r['alpha'] == alpha]
            if len(errors) < min_rows:
                raise ValueError(f'INSUFFICIENT_CALIBRATION_SUPPORT: horizon{step} alpha{alpha}')
            row_offsets.append(float(np.quantile(errors, alpha, method='inverted_cdf')))
            row_counts.append(len(errors))
        offsets.append(row_offsets); counts.append(row_counts)
    known_by = max(timestamp(r['label_known_at']) for r in detail)
    result = {'schema_version': '1.0', 'method': next(iter(methods)), 'series_key':next(iter(keys)),
              'frequency': next(iter(frequencies)), 'horizon': horizon, 'alphas': alphas,
              'offsets': offsets, 'counts': counts, 'known_by': known_by.isoformat(),
              'config_fingerprint': config_fingerprint(evaluation['config']),
              'partition': 'calibration', 'evaluation_origins': evaluation['origins'],
              'label_basis': evaluation['basis'],
              'approach': 'empirical marginal quantile residual adjustment',
              'coverage_guarantee': False,
              'tail_support_warning': any(min(c) < 1/min(a, 1-a) for a, c in
                                          zip(alphas, np.asarray(counts).T)),
              'note': 'Separate final test required; overlapping calibration labels are dependent.'}
    result['artifact_id'] = sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


def adjust_paths(paths, alphas, artifact, *, method, frequency, origin, config, key):
    """Preserve the existing joint rank template after marginal adjustments."""
    paths = np.asarray(paths, float)
    if artifact.get('schema_version') != '1.0' or artifact.get('partition') != 'calibration':
        raise ValueError('INVALID_CALIBRATION_ARTIFACT')
    contents={k:v for k,v in artifact.items() if k!='artifact_id'}
    if artifact.get('artifact_id')!=sha256(json.dumps(contents,sort_keys=True).encode()).hexdigest():
        raise ValueError('CALIBRATION_ARTIFACT_HASH_MISMATCH')
    if timestamp(artifact['known_by']) > timestamp(origin):
        raise ValueError('FUTURE_CALIBRATION_LABELS')
    if artifact.get('series_key')!=key:
        raise ValueError('CALIBRATION_SERIES_MISMATCH')
    if artifact.get('method') != method or artifact.get('frequency') != frequency:
        raise ValueError('CALIBRATION_MODEL_OR_FREQUENCY_MISMATCH')
    if artifact.get('config_fingerprint') != config_fingerprint(config):
        raise ValueError('CALIBRATION_CONFIG_MISMATCH: frozen model settings changed')
    if artifact.get('horizon') != paths.shape[1] or list(artifact.get('alphas', [])) != list(alphas):
        raise ValueError('CALIBRATION_HORIZON_OR_QUANTILE_MISMATCH')
    if artifact.get('kind')=='cumulative_upper_per_period_shift':
        shift=float(artifact.get('per_period_shift',float('nan')))
        if not np.isfinite(shift) or shift<0:raise ValueError('INVALID_CUMULATIVE_CALIBRATION_SHIFT')
        return paths+shift
    offsets = np.asarray(artifact.get('offsets'), float)
    if offsets.shape != (paths.shape[1], len(alphas)) or not np.isfinite(offsets).all():
        raise ValueError('INVALID_CALIBRATION_OFFSETS')
    quantiles = np.quantile(paths, alphas, axis=0, method='inverted_cdf').T
    adjusted = np.maximum.accumulate(np.maximum(0, quantiles+offsets), axis=1)
    # Method average retains tied values; identical demand paths stay identical.
    uniforms = np.column_stack([(rankdata(paths[:, j], method='average')-.5)/len(paths)
                                 for j in range(paths.shape[1])])
    result = np.column_stack([np.interp(uniforms[:, j], alphas, adjusted[j])
                               for j in range(paths.shape[1])])
    return result


def fit_cumulative_adjustment(evaluation,*,alpha=.9,min_rows=20):
    """Fit a coherent upper-target shift from a separate past partition.

    One nonnegative per-period offset shifts each H-step path sum by H*offset.
    Select disjoint full-horizon calibration windows; never calibrate on final
    outcomes. The finite-rank correction is not a serial/shift coverage promise.
    """
    if evaluation.get('partition')!='calibration':raise ValueError('CALIBRATION_PARTITION_REQUIRED')
    if isinstance(alpha,bool) or not np.isfinite(alpha) or not .5<alpha<1:raise ValueError('CUMULATIVE_UPPER_ALPHA_REQUIRED')
    if type(min_rows) is not int or not 8<=min_rows<=10000:raise ValueError('CALIBRATION_SUPPORT_LIMIT')
    detail=evaluation.get('detail',[])
    if not detail:raise ValueError('NO_CUMULATIVE_CALIBRATION_ROWS')
    keys={series_key(r['sku_id'],r['location_id']) for r in detail}
    methods={r['method'] for r in detail};frequencies={r['frequency'] for r in detail}
    if len(keys)!=1 or len(methods)!=1 or len(frequencies)!=1:raise ValueError('CUMULATIVE_CALIBRATION_REQUIRES_ONE_SERIES_METHOD_FREQUENCY')
    grid=sorted({r['alpha'] for r in detail})
    if alpha not in grid:raise ValueError('CALIBRATION_ALPHA_NOT_IN_GRID')
    horizon=max(r['horizon'] for r in detail)
    candidates={};seen=set()
    for row in detail:
        identity=(row['origin'],row['horizon'],row['alpha'])
        if identity in seen:raise ValueError('DUPLICATE_CALIBRATION_LABEL')
        seen.add(identity)
        if row['alpha']==alpha:candidates.setdefault(row['origin'],{})[row['horizon']]=row
    selected=[];previous_end=None
    for origin,rows in sorted(candidates.items(),key=lambda p:timestamp(p[0])):
        if set(rows)!=set(range(1,horizon+1)):continue
        end=max(timestamp(r['label_known_at']) for r in rows.values())
        if timestamp(origin)>=end:raise ValueError('INVALID_CALIBRATION_LABEL_TIME')
        if previous_end is None or timestamp(origin)>=previous_end:
            selected.append((origin,rows));previous_end=end
    count=len(selected);rank=int(np.ceil((count+1)*alpha))
    if count<min_rows or rank>count:raise ValueError('INSUFFICIENT_DISJOINT_CUMULATIVE_CALIBRATION_SUPPORT')
    shifts=[]
    for step in range(1,horizon+1):
        scores=np.asarray([(r[step]['actual_recorded_sales']-r[step]['target'])/step for _,r in selected],float)
        if not np.isfinite(scores).all():raise ValueError('INVALID_CUMULATIVE_CALIBRATION_VALUES')
        shifts.append(float(np.sort(scores)[rank-1]))
    result={'schema_version':'1.0','kind':'cumulative_upper_per_period_shift','partition':'calibration',
        'method':next(iter(methods)),'series_key':next(iter(keys)),'frequency':next(iter(frequencies)),
        'horizon':horizon,'alphas':grid,'target_alpha':alpha,'per_period_shift':max(0.,*shifts),
        'disjoint_windows':count,'finite_sample_rank':rank,'expected_upper_tail_windows':count*(1-alpha),
        'tail_support_warning':count*(1-alpha)<20,'evaluation_origins':[o for o,_ in selected],
        'known_by':max(timestamp(r['label_known_at']) for _,rows in selected for r in rows.values()).isoformat(),
        'config_fingerprint':config_fingerprint(evaluation['config']),
        'approach':'Disjoint fixed-origin cumulative upper-target correction with coherent nonnegative path shift',
        'coverage_guarantee':False,'label_basis':evaluation.get('basis'),
        'note':'Nonoverlap does not prove independence. Separate final validation and inventory-cost checks required.'}
    result['artifact_id']=sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
    return result
