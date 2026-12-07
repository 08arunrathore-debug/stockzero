"""Optional, offline CPU TabICL backends for canonical native-period demand.

Marginal quantiles are not joint paths. For planning we explicitly estimate a
rank copula from complete historical blocks (Schaake-shuffle construction).
This preserves empirical rank dependence, not a guarantee of future dependence
or calibrated tails. Direct cumulative regression remains forecast-only.
"""
import gc
from collections import deque
from hashlib import sha256
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata

NEURAL_METHODS = ('tabicl_regression', 'tabicl_native', 'tabicl_direct')


class IneligibleForecast(ValueError):
    """A named eligibility failure; never an instruction to replace a model."""


def model_settings(config):
    path = Path(config.get('model_path', '')).expanduser()
    if not path.is_file():
        raise IneligibleForecast('LOCAL_CHECKPOINT_REQUIRED: set model_path to an existing checkpoint')
    estimators = config.get('estimators', 4)
    jobs = config.get('n_jobs', 1)
    batch = config.get('batch_size', 1)
    if any(isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= limit
           for v, limit in ((estimators, 16), (jobs, 4), (batch, 4))):
        raise ValueError('CPU_MODEL_RESOURCE_LIMIT: estimators1..16, n_jobs1..4, batch_size1..4')
    cache = config.get('cache', False)
    if not (cache is False or cache is True or cache == 'repr'):
        raise ValueError('MODEL_CACHE_INVALID: choose false, repr, or true')
    return {'device': 'cpu', 'model_path': str(path.resolve()), 'allow_auto_download': False,
            'n_estimators': estimators, 'kv_cache': cache, 'n_jobs': jobs,
            'batch_size': batch, 'random_state': int(config.get('seed', 42)),
            'use_amp': False, 'use_fa3': False}


def _checkpoint_manifest(settings):
    path = Path(settings['model_path'])
    digest = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return {'backend_package': 'tabicl', 'package_version': metadata.version('tabicl'),
            'checkpoint_filename': path.name, 'checkpoint_sha256': digest.hexdigest(),
            'offline': True, 'device': 'cpu', 'estimators': settings['n_estimators'],
            'cache': settings['kv_cache'], 'n_jobs': settings['n_jobs'],
            'batch_size': settings['batch_size'], 'seed': settings['random_state'],
            'features_version': 'canonical-native-lags-v1'}


def feature_row(values, at, horizon, frequency):
    """Only a prefix is accepted; no economics or future covariates are needed."""
    y = np.asarray(values, float)
    known = y[np.isfinite(y)]
    if not len(known):
        raise IneligibleForecast('NO_USABLE_FEATURE_HISTORY')
    recent = known[-12:]
    fill = float(np.mean(recent))
    scale = 1.0 + float(np.mean(known[-52:]))
    date = pd.Timestamp(at)
    row = {'horizon': horizon, 'history_periods': len(y), 'history_scale': scale,
           'trend_index': len(y), 'month_sin': np.sin(2*np.pi*date.month/12),
           'month_cos': np.cos(2*np.pi*date.month/12),
           'weekday_sin': np.sin(2*np.pi*date.day_of_week/7),
           'weekday_cos': np.cos(2*np.pi*date.day_of_week/7)}
    seasonal = {'D': 7, 'W': 52, 'MS': 12}[frequency]
    for lag in sorted({1, 2, 4, 8, 12, seasonal}):
        value = y[-lag] if len(y) >= lag else np.nan
        row[f'lag_{lag}'] = (float(value) if np.isfinite(value) else fill)/scale
        row[f'lag_{lag}_missing'] = int(not np.isfinite(value))
    for window in (4, 12):
        part = y[-window:]
        part = part[np.isfinite(part)]
        row[f'mean_{window}'] = (float(np.mean(part)) if len(part) else fill)/scale
        row[f'std_{window}'] = (float(np.std(part)) if len(part) else 0)/scale
        row[f'known_{window}'] = len(part)
    return row, scale


def training_frame(values, dates, horizon, frequency, direct=False, max_rows=2048):
    """Each label ends before the run's origin, including cumulative labels.

    Pool horizons in one tabular fit. Normalize each label with that row's
    strictly historical scale; final-origin inversion uses final historical scale.
    """
    y = np.asarray(values, float)
    features, labels, bounds = (deque(maxlen=max_rows) for _ in range(3))
    for origin in range(8, len(y)):
        if not np.isfinite(y[:origin]).any():
            continue
        for step in range(1, min(horizon, len(y)-origin)+1):
            target = y[origin:origin+step] if direct else y[origin+step-1:origin+step]
            if not np.isfinite(target).all():
                continue
            row, scale = feature_row(y[:origin], dates[origin], step, frequency)
            features.append(row); labels.append(float(target.sum())/scale)
            bounds.append((origin, origin+step-1))
    if len(features) < max(16, 2*horizon):
        raise IneligibleForecast('INSUFFICIENT_COMPLETE_TRAINING_LABELS')
    # Bounded recent-origin buffer avoids materializing O(history*horizon) rows.
    return pd.DataFrame(list(features)), np.asarray(labels), list(bounds)


def historical_copula_paths(values, marginal_quantiles, alphas, n_paths=256, seed=42,
                            lookback=156):
    """Shuffle model marginals using paired ranks of historical demand blocks.

    Finite quantile grids do not identify distribution tails. Values outside the
    supplied grid use its boundary quantile and are explicitly labeled as such.
    No independent sampling of marginal quantiles and no arbitrary demand cap.
    """
    quantiles = np.asarray(marginal_quantiles, float)
    horizon = len(quantiles)
    y = np.asarray(values, float)[-max(lookback, horizon):]
    if len(y) < horizon:
        raise IneligibleForecast('NO_COMPLETE_DEPENDENCE_BLOCKS')
    blocks = np.lib.stride_tricks.sliding_window_view(y, horizon)
    blocks = blocks[np.isfinite(blocks).all(axis=1)]
    if len(blocks) < 8:
        raise IneligibleForecast('INSUFFICIENT_DEPENDENCE_SUPPORT: eight complete blocks required')
    ranks = np.column_stack([rankdata(blocks[:, j], method='ordinal') for j in range(horizon)])
    # Ties contain no observed rank information. Random shared row permutation
    # avoids manufacturing a monotonic dependence from ordinal tie ordering.
    rng = np.random.default_rng(seed)
    for column in range(horizon):
        for value in np.unique(blocks[:, column]):
            mask = np.flatnonzero(blocks[:, column] == value)
            ranks[mask, column] = rng.permutation(ranks[mask, column])
    uniforms = (ranks-.5)/len(blocks)
    count = min(n_paths, len(blocks))
    chosen = rng.choice(len(blocks), count, replace=False)
    paths = np.column_stack([np.interp(uniforms[chosen, j], alphas, quantiles[j])
                             for j in range(horizon)])
    return paths, len(blocks)


def _validate_quantiles(values, horizon, alphas):
    result = np.asarray(values, float)
    if result.shape != (horizon, len(alphas)) or not np.isfinite(result).all():
        raise ValueError('INVALID_NEURAL_QUANTILE_SHAPE_OR_VALUE')
    if (np.diff(result, axis=1) < -1e-7).any():
        raise ValueError('NEURAL_QUANTILES_CROSS')
    return np.maximum(0, result)  # Demand support is nonnegative, not capped above.


def neural_forecast(values, dates, future, horizon, frequency, method, config, alphas, seed):
    settings = model_settings(config)
    y = np.asarray(values, float)
    if np.isfinite(y).sum() < 24:
        raise IneligibleForecast('NEURAL_HISTORY_TOO_SHORT: at least24 usable native periods required')
    if len(y) > int(config.get('max_neural_history', 2048)):
        raise IneligibleForecast('NEURAL_HISTORY_RESOURCE_LIMIT: explicitly choose a bounded historical window')
    manifest = _checkpoint_manifest(settings)
    if config.get('expected_checkpoint_sha256') and config['expected_checkpoint_sha256']!=manifest['checkpoint_sha256']:
        raise IneligibleForecast('CHECKPOINT_SHA256_MISMATCH')
    try:
        if method == 'tabicl_native':
            try:
                from tabicl import TabICLForecaster
            except ImportError as exc:
                raise IneligibleForecast('TABICL_FORECAST_EXTRAS_REQUIRED: install requirements-forecast-lock.txt') from exc
            model = TabICLForecaster(max_context_length=len(y), tabicl_config=settings)
            # Use explicit native wall-clock timestamps, including calendar months;
            # UTC offset changes must not turn daily dates into irregular periods.
            context = pd.DataFrame({'timestamp': pd.DatetimeIndex(dates).tz_localize(None), 'target': y})
            future_frame = pd.DataFrame({'timestamp': pd.DatetimeIndex(future).tz_localize(None)})
            prediction = model.predict_df(context, future_df=future_frame, quantiles=list(alphas))
            if 'timestamp' not in prediction.columns:
                prediction = prediction.reset_index()
            if list(pd.to_datetime(prediction['timestamp'])) != list(future_frame.timestamp):
                raise ValueError('NEURAL_FORECAST_TIMESTAMP_MISMATCH')
            quantiles = _validate_quantiles(prediction[[str(a) if str(a) in prediction else a for a in alphas]].to_numpy(), horizon, alphas)
            native_point = np.maximum(0, prediction['target'].to_numpy(float))
            manifest['features_version'] = f"TabICLForecaster-{manifest['package_version']}-temporal-defaults"
        else:
            from tabicl import TabICLRegressor
            maximum = int(config.get('max_train_rows', 512))
            if not 32 <= maximum <= 8192:
                raise ValueError('TRAINING_ROW_RESOURCE_LIMIT: max_train_rows32..8192')
            features, target, bounds = training_frame(y, dates, horizon, frequency,
                                                      method == 'tabicl_direct', maximum)
            model = TabICLRegressor(**settings)
            model.fit(features, target)
            pairs = [feature_row(y, future[0], i+1, frequency) for i in range(horizon)]
            query = pd.DataFrame([row for row, _ in pairs], columns=features.columns)
            scale = pairs[0][1]
            predicted = model.predict(query, output_type=['mean','quantiles'], alphas=list(alphas))
            quantiles = _validate_quantiles(np.asarray(predicted['quantiles'])*scale, horizon, alphas)
            native_point = np.maximum(0, np.asarray(predicted['mean'], float)*scale)
            manifest.update(training_rows=len(features), last_label_position=max(b[1] for b in bounds),
                            last_feature_origin_position=max(b[0] for b in bounds),
                            transformation='strict-origin mean scale1+historical mean; not promoted legacy scaler')
    finally:
        # One model lifetime per series, never retain cached models between fits.
        if 'model' in locals():
            del model
        gc.collect()
    if not np.isfinite(native_point).all():
        raise ValueError('INVALID_NEURAL_POINT_VALUES')
    if method == 'tabicl_direct':
        raw = quantiles.copy()
        # Isotonic envelope is a transparent conservative cumulative reconciliation;
        # it does not fabricate temporal paths or establish calibration.
        quantiles = np.maximum.accumulate(quantiles, axis=0)
        point = np.maximum.accumulate(native_point)
        return {'paths': None, 'cumulative_quantiles': quantiles, 'raw_cumulative_quantiles': raw,
                'point': np.diff(np.r_[0, point]), 'metadata': manifest,
                'uncertainty': 'direct_cumulative_quantiles_no_joint_paths', 'support': 0,
                'planning_eligible': False,
                'reconciliation': {'method': 'nondecreasing_cumulative_envelope',
                                   'adjusted_cells': int(np.count_nonzero(raw != quantiles))}}
    paths, support = historical_copula_paths(y, quantiles, alphas, int(config.get('n_paths', 256)), seed,
                                           int(config.get('dependence_lookback', 156)))
    return {'paths': paths, 'point': native_point, 'marginal_model_quantiles': quantiles,
            'metadata': manifest, 'support': support, 'planning_eligible': True,
            'uncertainty': 'historical_rank_copula_model_marginals_grid_bounded_tails'}
