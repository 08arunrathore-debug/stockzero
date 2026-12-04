"""Out-of-sample synthetic quantile calibration diagnostics, never used for live orders.

A fixed model is trained before each calibration period; the correction uses only
prior calibration sales, then scores a later holdout against synthetic truth.
An oracle correction using uncensored truth is also reported for comparison.
"""
import argparse
import gc
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd

spec = importlib.util.spec_from_file_location('stockzero_engine', Path(__file__).with_name('2_stockzero_engine.py'))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


def residual_offsets(truth, predicted, alphas):
    """Fit pooled additive residual quantiles using calibration observations only."""
    truth = np.asarray(truth, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    alphas = np.asarray(alphas, dtype=float)
    if truth.ndim != 1 or predicted.shape != (len(truth), len(alphas)) or not len(truth):
        raise ValueError('Invalid calibration shapes or empty calibration data')
    if not np.isfinite(truth).all() or not np.isfinite(predicted).all() or np.any((alphas <= 0) | (alphas >= 1)):
        raise ValueError('Calibration inputs must be finite and quantiles strictly between 0 and 1')
    return np.array([np.quantile(truth - predicted[:, i], alpha) for i, alpha in enumerate(alphas)])


def apply_offsets(predicted, offsets):
    predicted, offsets = np.asarray(predicted, float), np.asarray(offsets, float)
    if predicted.ndim != 2 or offsets.shape != (predicted.shape[1],):
        raise ValueError('Offsets do not match prediction columns')
    return np.maximum.accumulate(np.maximum(0, predicted + offsets), axis=1)


def split_boundaries(dates, offset, weeks):
    """Return strictly ordered prior calibration and subsequent holdout boundaries."""
    dates = pd.DatetimeIndex(dates)
    end = len(dates) - offset
    if weeks < 1 or offset < 0 or end > len(dates) or end - 2*weeks <= 52:
        raise ValueError('Need 53 training weeks plus calibration and holdout periods')
    if not dates.is_monotonic_increasing or dates.has_duplicates:
        raise ValueError('Dates must be unique and chronological')
    return dates[end-2*weeks], dates[end-weeks], dates[end-1]


def diagnostics(truth, predicted, alphas, weeks, skus, bootstrap=2000, seed=42):
    """Coverage, quantile loss and week-cluster resampling interval (descriptive)."""
    truth, predicted, alphas = np.asarray(truth, float), np.asarray(predicted, float), np.asarray(alphas, float)
    weeks, skus = np.asarray(weeks), np.asarray(skus)
    if predicted.shape != (len(truth), len(alphas)) or len(weeks) != len(truth) or len(skus) != len(truth) or not len(truth):
        raise ValueError('Invalid diagnostic shapes or empty data')
    if not np.isfinite(truth).all() or not np.isfinite(predicted).all():
        raise ValueError('Non-finite demand or prediction')
    unique_weeks = np.unique(weeks)
    rng = np.random.default_rng(seed)
    out = {}
    for i, alpha in enumerate(alphas):
        err = truth - predicted[:, i]
        hit = truth <= predicted[:, i]
        weekly_hits = [hit[weeks == week] for week in unique_weeks]
        samples = []
        for _ in range(bootstrap):
            draw = rng.integers(0, len(unique_weeks), len(unique_weeks))
            samples.append(np.concatenate([weekly_hits[j] for j in draw]).mean())
        sku_coverages = [float(hit[skus == sku].mean()) for sku in np.unique(skus)]
        out[str(float(alpha))] = {
            'coverage': float(hit.mean()),
            'coverage_error': float(hit.mean()-alpha),
            'weekly_cluster_bootstrap_95_interval': [float(v) for v in np.quantile(samples, [.025, .975])] if samples else None,
            'mean_pinball_loss': float(np.maximum(alpha*err, (alpha-1)*err).mean()),
            'min_sku_coverage': min(sku_coverages), 'max_sku_coverage': max(sku_coverages),
        }
    return out


def run(workbook, model_path, output, offsets=(16, 8, 0), weeks=8, estimators=4):
    from tabicl import TabICLRegressor
    sales, econ = engine.load_workbook(workbook, date_format='mdy')
    truth_path = Path(workbook).with_name(Path(workbook).stem + '_ground_truth.csv')
    truth = pd.read_csv(truth_path, parse_dates=['week_date'])
    if truth.duplicated(['sku', 'week_date']).any():
        raise ValueError('Duplicate synthetic truth rows')
    dates = pd.DatetimeIndex(sorted(sales.week_date.unique()))
    panel = engine.build_global_panel(sales, econ).merge(
        truth[['sku', 'week_date', 'true_demand']], on=['sku', 'week_date'], how='left', validate='one_to_one')
    if panel.true_demand.isna().any() or not np.isfinite(panel.true_demand).all():
        raise ValueError('Missing or invalid synthetic demand truth')
    results = []
    for offset in offsets:
        cal_start, test_start, test_end = split_boundaries(dates, offset, weeks)
        train_panel = engine.build_global_panel(sales[sales.week_date < cal_start], econ)
        train = train_panel[(train_panel.week_date >= dates[52]) & ~train_panel.suspected_stockout]
        # Recompute target flags as of calibration end. Using the full panel's
        # flags would peek into the first holdout week for the final cal week.
        known_panel = engine.build_global_panel(sales[sales.week_date < test_start], econ)
        cal = known_panel[known_panel.week_date >= cal_start].copy()
        cal = cal.merge(truth[['sku', 'week_date', 'true_demand']], on=['sku', 'week_date'], validate='one_to_one')
        test = panel[(panel.week_date >= test_start) & (panel.week_date <= test_end)]
        if train.empty or cal.empty or test.empty:
            raise ValueError('Training, calibration, and holdout must all contain rows')
        reg = TabICLRegressor(device='cpu', n_estimators=estimators, kv_cache='repr', model_path=str(model_path), allow_auto_download=False)
        reg.fit(train[engine.FEATURES], train.actual_units)
        q_cal = np.maximum(0, np.asarray(reg.predict(cal[engine.FEATURES], output_type='quantiles', alphas=engine.ALPHAS.tolist())))
        q_test = np.maximum(0, np.asarray(reg.predict(test[engine.FEATURES], output_type='quantiles', alphas=engine.ALPHAS.tolist())))
        del reg
        gc.collect()
        uncensored = ~cal.suspected_stockout.to_numpy()
        if not uncensored.any():
            raise ValueError('No calibration observations remain after suspected-stockout filtering')
        delta_observed = residual_offsets(cal.actual_units.to_numpy()[uncensored], q_cal[uncensored], engine.ALPHAS)
        delta_oracle = residual_offsets(cal.true_demand, q_cal, engine.ALPHAS)
        q_adjusted = apply_offsets(q_test, delta_observed)
        q_oracle = apply_offsets(q_test, delta_oracle)
        indices = [int(np.flatnonzero(engine.ALPHAS == x)[0]) for x in (.5, .9, .95)]
        args = (engine.ALPHAS[indices], test.week_date, test.sku)
        result = {'training_end': str((cal_start-pd.Timedelta(weeks=1)).date()),
                  'calibration_start': str(cal_start.date()), 'calibration_end': str((test_start-pd.Timedelta(weeks=1)).date()),
                  'holdout_start': str(test_start.date()), 'holdout_end': str(test_end.date()),
                  'training_rows': len(train), 'calibration_rows': len(cal), 'observed_calibration_rows': int(uncensored.sum()), 'holdout_rows': len(test),
                  'raw': diagnostics(test.true_demand, q_test[:, indices], *args),
                  'adjusted_observed_sales': diagnostics(test.true_demand, q_adjusted[:, indices], *args),
                  'adjusted_oracle_demand': diagnostics(test.true_demand, q_oracle[:, indices], *args)}
        results.append(result)
        print(json.dumps(result, indent=2), flush=True)
    result = {'description': 'One synthetic dataset; prior observed sales or oracle uncensored truth calibrate a model fixed before calibration, then uncensored truth scores a subsequent holdout. Oracle demand is unavailable in routine sales. No calibration is enabled in the app.',
              'limitations': 'Pooled residual quantiles assume transfer across SKUs and time, and are not a guaranteed conformal interval. Bootstrap resamples weeks, not independent datasets, and eight weeks cannot establish tail calibration; windows share training and calibration histories. Later features use sales observed before each forecast.', 'windows': results}
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(result, indent=2))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--workbook', default='data/messy_sales_export.xlsx')
    parser.add_argument('--model-path', default='models/tabicl-regressor-v2-20260212.ckpt')
    parser.add_argument('--output', default='output/calibration_validation.json')
    parser.add_argument('--estimators', type=int, default=4)
    args = parser.parse_args()
    run(args.workbook, args.model_path, args.output, estimators=args.estimators)
