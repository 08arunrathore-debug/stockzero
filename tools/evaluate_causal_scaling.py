"""Guarded, frozen, paired weekly experiment; no selection on the holdout.

RAW and ORIGIN_SCALED use identical training rows, observed history, model
checkpoint and economics. The latter changes only causal item scaling. The
six reserved M5 cases remain a separate cohort from the sixteen reused cases;
they are additional historical windows, not independent new retail datasets.
The parent launches one child at a time and each child frees RAW before fitting
ORIGIN_SCALED. No live protection-horizon models or policy selector run here.
"""

import argparse
import gc
import importlib.util
from importlib import metadata
import json
import math
from pathlib import Path
import shutil
import sys
import time

import numpy as np
import pandas as pd
import psutil

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.retest_workbooks import canonical_id, digest, ground_truth_metadata, monitor, snapshot_code


METHODS = ('RAW', 'ORIGIN_SCALED')
PACKAGES = ('torch', 'tabicl', 'numpy', 'pandas', 'openpyxl', 'duckdb', 'scikit-learn', 'psutil')


def package_versions():
    versions = {}
    for package in PACKAGES:
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def collect_inputs(study, original_study):
    """Select input overlays without overwriting any original workbook."""
    study = Path(study).resolve()
    original_study = Path(original_study).resolve()
    inventory = json.loads((original_study / 'inventory.json').read_text())
    result = []
    for item in inventory:
        if item['classification'] != 'canonical_input':
            continue
        relative = item['path']
        candidates = [study / 'inputs_corrected' / relative,
                      original_study / 'inputs_corrected' / relative,
                      original_study / 'inputs_original' / relative]
        source = next((p for p in candidates if p.is_file()), None)
        if source is None:
            raise ValueError(f'Input workbook unavailable: {relative}')
        result.append({'workbook': relative, 'group': 'reused16', 'path': source,
                       'currency': 'GBP' if 'uci_window_' in relative else 'USD',
                       'date_format': 'mdy' if relative.endswith('messy_sales_export.xlsx') else 'auto'})
    for source in sorted((study / 'reserved_inputs').rglob('*.xlsx')):
        relative = str(source.relative_to(study))
        result.append({'workbook': relative, 'group': 'reserved6', 'path': source,
                       'currency': 'USD', 'date_format': 'auto'})
    return result


def freeze_experiment_code(study, phase, engine_source, harness_source=None):
    """First invocation freezes; later runs verify and reuse that exact code."""
    code_dir = Path(study) / f'{phase}_code'
    manifest_path = code_dir / 'code_manifest.json'
    if manifest_path.exists():
        saved = json.loads(manifest_path.read_text())
        for relative, expected in saved['files'].items():
            path = code_dir / relative
            if not path.is_file() or digest(path) != expected:
                raise ValueError(f'Frozen experiment code changed: {relative}')
        return code_dir, saved
    code_dir.mkdir(parents=True, exist_ok=True)
    engine_source = Path(engine_source).resolve()
    files = snapshot_code(engine_source, code_dir)
    # Explicitly include the wrapper even when the engine imports it through a
    # factory rather than a direct, statically discoverable import statement.
    files.update(snapshot_code(engine_source.parent / 'causal_model_scaling.py', code_dir))
    tools_dir = code_dir / 'tools'
    tools_dir.mkdir(parents=True, exist_ok=True)
    harness_source = Path(harness_source or __file__).resolve()
    for source in (harness_source, ROOT / 'tools/retest_workbooks.py'):
        target = tools_dir / source.name
        if target.exists() and digest(target) != digest(source):
            raise ValueError(f'Refusing to overwrite frozen experiment code: {target}')
        shutil.copy2(source, target)
        files[str(target.relative_to(code_dir))] = digest(target)
    saved = {'engine_file': engine_source.name, 'harness_file': 'tools/evaluate_causal_scaling.py',
             'files': files}
    manifest_path.write_text(json.dumps(saved, indent=2))
    return code_dir, saved


def evaluation_demand(test, workbook, *, allow_ground_truth=False):
    """Use a complete truth sidecar only for scoring, never features or fits."""
    truth_path = Path(workbook).with_name(Path(workbook).stem + '_ground_truth.csv')
    if not allow_ground_truth:
        return test.actual_units.to_numpy(float), 'observed sales'
    if not truth_path.is_file():
        raise ValueError('Declared synthetic fixture requires its ground-truth sidecar')
    truth = pd.read_csv(truth_path, dtype={'sku': str}, parse_dates=['week_date'], keep_default_na=False)
    if not {'sku', 'week_date', 'true_demand'} <= set(truth):
        raise ValueError('Ground truth must provide sku, week_date and true_demand')
    if (truth[['sku', 'week_date', 'true_demand']].isna().any().any()
            or truth.sku.str.strip().eq('').any() or truth.duplicated(['sku', 'week_date']).any()):
        raise ValueError('Ground truth contains missing or duplicate SKU/week rows')
    values = pd.to_numeric(truth.true_demand, errors='coerce').to_numpy(float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError('Ground truth demand must be finite and nonnegative')
    truth = truth.assign(true_demand=values)
    merged = test[['sku', 'week_date']].merge(truth[['sku', 'week_date', 'true_demand']],
        on=['sku', 'week_date'], how='left', validate='one_to_one', sort=False)
    if len(merged) != len(test) or merged.true_demand.isna().any():
        raise ValueError('Ground truth does not cover every holdout SKU/week')
    return merged.true_demand.to_numpy(float), 'synthetic true demand'


def target_summary(actual, target, cu, co):
    actual, target, cu, co = np.broadcast_arrays(*[np.asarray(v, float) for v in (actual, target, cu, co)])
    available = np.isfinite(target)
    if any(not np.isfinite(v).all() or (v < 0).any() for v in (actual, cu, co)) or (target[available] < 0).any():
        raise ValueError('Scoring demand, targets and costs must be finite and nonnegative')
    if np.isinf(target).any():
        raise ValueError('Targets must be finite or NaN when a baseline is unavailable')
    shortage = float(np.maximum(0., actual[available] - target[available]).dot(cu[available]))
    holding = float(np.maximum(0., target[available] - actual[available]).dot(co[available]))
    if not math.isfinite(shortage + holding):
        raise ValueError('Simulated cost exceeds the finite numeric range')
    return {'rows': int(available.sum()), 'shortage_cost': shortage, 'holding_cost': holding,
            'cost': shortage + holding,
            'coverage': float(np.mean(actual[available] <= target[available])) if available.any() else None,
            'strict_coverage': float(np.mean(actual[available] < target[available])) if available.any() else None}


def quantile_summary(actual, quantiles, alphas):
    actual = np.asarray(actual, float)
    quantiles = np.asarray(quantiles, float)
    median_index = int(np.flatnonzero(np.asarray(alphas) == .5)[0])
    error = quantiles[:, median_index] - actual
    return {'point_accuracy': {'mae': float(np.abs(error).mean()), 'mean_error': float(error.mean()),
            'wape': float(np.abs(error).sum() / actual.sum()) if actual.sum() else None},
        'calibration': {str(float(alpha)): {
            'coverage': float(np.mean(actual <= quantiles[:, i])),
            'strict_coverage': float(np.mean(actual < quantiles[:, i])),
            'mean_pinball_loss': float(np.maximum(alpha * (actual - quantiles[:, i]),
                (alpha - 1) * (actual - quantiles[:, i])).mean()), 'rows': len(actual)}
            for i, alpha in enumerate(alphas)}}


def run_child(job_path):
    """Fit only on an explicit job; parent alone invokes this entry point."""
    job = json.loads(Path(job_path).read_text())
    code_dir = Path(job['engine']).parent
    sys.path.insert(0, str(code_dir))
    for relative, expected in job['identity']['code_sha256'].items():
        if digest(code_dir / relative) != expected:
            raise ValueError(f'Frozen code hash changed before child fit: {relative}')
    if digest(job['input']) != job['identity']['input_sha256'] or digest(job['checkpoint']) != job['identity']['checkpoint_sha256']:
        raise ValueError('Input/checkpoint changed after parent recorded identity')
    truth = ground_truth_metadata(Path(job['input'])) if job['allow_ground_truth'] else None
    if (truth['sha256'] if truth else None) != job['identity']['ground_truth_sha256']:
        raise ValueError('Ground truth changed after parent recorded identity')
    spec = importlib.util.spec_from_file_location('frozen_scaling_engine', job['engine'])
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    from causal_model_scaling import CausalScaledRegressor
    from demand_policy import empirical_cumulative_policy
    sales, econ = engine.load_workbook(job['input'], date_format=job['date_format'])
    dates = sorted(sales.week_date.unique())
    if len(dates) < 61:
        raise ValueError('Experiment requires 53 training plus eight holdout weeks')
    cutoff = pd.Timestamp(dates[-8])
    train_panel = engine.build_global_panel(sales.loc[sales.week_date < cutoff], econ, stockout_mode='reported')
    train = train_panel.loc[(train_panel.week_date >= dates[52]) & ~train_panel.suspected_stockout].copy()
    panel = engine.build_global_panel(sales, econ, stockout_mode='reported')
    test = panel.loc[(panel.week_date >= cutoff) & panel.actual_units.notna()].copy()
    if train.empty or test.empty:
        raise ValueError('No uncensored training or holdout rows')
    if train.week_date.max() >= cutoff:
        raise ValueError('Training rows cross the holdout cutoff')
    # No oracle is read until after features and labels have been constructed.
    actual, scoring_basis = evaluation_demand(test, job['input'], allow_ground_truth=job['allow_ground_truth'])
    ratio = test.Unit_Margin_Stockout_Cost.to_numpy(float) / (
        test.Unit_Margin_Stockout_Cost.to_numpy(float) + test.Weekly_Holding_Cost.to_numpy(float))
    cu = test.Unit_Margin_Stockout_Cost.to_numpy(float)
    co = test.Weekly_Holding_Cost.to_numpy(float)
    histories = {sku: group.sort_values('week_date') for sku, group in sales.groupby('sku')}
    normal, empirical = [], []
    for row, critical in zip(test.itertuples(), ratio):
        past = histories[row.sku]
        past = past.loc[past.week_date < row.week_date]
        normal.append(engine.safety_stock_target(past.units_sold.to_numpy(float), critical))
        clean, _ = engine.cleaned_history(past.units_sold.to_numpy(float),
            past.stockout.to_numpy() if 'stockout' in past else None)
        estimate = empirical_cumulative_policy(clean.to_numpy(float), 1, float(critical))
        empirical.append(estimate['target'] if estimate['target'] is not None else np.nan)
    normal, empirical = np.asarray(normal), np.asarray(empirical)
    available = np.isfinite(empirical)
    from tabicl import TabICLRegressor
    kwargs = dict(device='cpu', n_estimators=4, kv_cache=False, batch_size=1,
                  model_path=job['checkpoint'], allow_auto_download=False, n_jobs=1, random_state=42)
    output_dir = Path(job['output_dir'])
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {'identity': job['identity'], 'workbook': job['workbook'], 'group': job['group'],
        'currency': job['currency'], 'scoring_basis': scoring_basis, 'rows': len(test),
        'training_rows': len(train), 'training_last_label': str(train.week_date.max().date()),
        'holdout_start': str(cutoff.date()), 'holdout_end': str(pd.Timestamp(dates[-1]).date()),
        'baselines': {'four_week_normal': target_summary(actual, normal, cu, co),
                      'matched_empirical': target_summary(actual, empirical, cu, co)}, 'methods': {},
        'note': 'Paired fixed experiment, no holdout-based selection. Weekly linear target loss is not PO profit. '
                'Reused public-data windows overlap, and sales need not equal uncensored demand.'}
    for method in METHODS:
        started = time.monotonic()
        base = TabICLRegressor(**kwargs)
        model = base if method == 'RAW' else CausalScaledRegressor(base, engine.FEATURES)
        try:
            engine.fit_demand_model(model, train, train.actual_units)
            quantiles = engine.predict_quantiles(model, test)
        finally:
            del model, base
            gc.collect()
        target = np.array([engine.selected_quantile(q, float(cr)) for q, cr in zip(quantiles, ratio)])
        short = np.maximum(0., actual - target) * cu
        over = np.maximum(0., target - actual) * co
        detail = pd.DataFrame({'sku': test.sku.to_numpy(), 'week': test.week_date.to_numpy(),
            'recorded_sales': test.actual_units.to_numpy(float), 'scoring_demand': actual,
            'stockout': test.suspected_stockout.to_numpy(bool), 'critical_ratio': ratio,
            'history_scale_52w': test.history_scale_52w.to_numpy(float),
            'shortage_coefficient': cu, 'holding_coefficient': co,
            'selected_target': target, 'shortage_cost': short, 'holding_cost': over,
            'normal_target': normal, 'empirical_target': empirical})
        for i, alpha in enumerate(engine.ALPHAS):
            detail[f'Q{alpha:g}'] = quantiles[:, i]
        detail.to_csv(output_dir / f'{method}_forecasts.csv', index=False, float_format='%.17g')
        per_sku = []
        for sku, rows in detail.groupby('sku', sort=True):
            s = rows.scoring_demand.to_numpy(float)
            c_u = rows.shortage_coefficient.to_numpy(float)
            c_o = rows.holding_coefficient.to_numpy(float)
            per_sku.append({'sku': str(sku),
                'model': target_summary(s, rows.selected_target, c_u, c_o),
                'normal': target_summary(s, rows.normal_target, c_u, c_o),
                'empirical': target_summary(s, rows.empirical_target, c_u, c_o),
                'mean_demand': float(s.mean()), 'mean_target': float(rows.selected_target.mean()),
                'median_mae': float(np.abs(rows['Q0.5'].to_numpy(float) - s).mean())})
        report['methods'][method] = {
            **quantile_summary(actual, quantiles, engine.ALPHAS),
            'target_cost': target_summary(actual, target, cu, co),
            'matched_empirical_rows_cost': target_summary(actual[available], target[available], cu[available], co[available]),
            'fit_predict_seconds': round(time.monotonic() - started, 3), 'per_sku': per_sku}
        print(json.dumps({'method': method, 'cost': report['methods'][method]['target_cost']['cost'],
                          'rows': len(test)}), flush=True)
    (output_dir / 'metrics.json').write_text(json.dumps(report, indent=2, allow_nan=False))


def validate_artifacts(output_dir, identity):
    """Reconcile saved forecasts, paired inputs, and scalar score summaries."""
    output_dir = Path(output_dir)
    metrics_path = output_dir / 'metrics.json'
    report = json.loads(metrics_path.read_text())
    if report['identity'] != identity:
        raise ValueError('Result identity does not match the requested frozen experiment')
    frames = {}
    for method in METHODS:
        detail = pd.read_csv(output_dir / f'{method}_forecasts.csv', dtype={'sku': str})
        if len(detail) != report['rows'] or detail.duplicated(['sku', 'week']).any():
            raise ValueError('Forecast rows are missing or duplicated')
        q_columns = [column for column in detail if column.startswith('Q')]
        q = detail[q_columns].to_numpy(float)
        if q.shape[1] != 25 or not np.isfinite(q).all() or (q < 0).any() or (np.diff(q, axis=1) < -1e-6).any():
            raise ValueError('Saved probability quantiles are invalid')
        actual, target = detail.scoring_demand.to_numpy(float), detail.selected_target.to_numpy(float)
        if not np.isfinite(target).all() or (target < 0).any():
            raise ValueError('Saved model targets must be finite and nonnegative')
        cu, co = detail.shortage_coefficient.to_numpy(float), detail.holding_coefficient.to_numpy(float)
        expected = target_summary(actual, target, cu, co)
        recorded = report['methods'][method]['target_cost']
        for key in ('cost', 'shortage_cost', 'holding_cost'):
            if not math.isclose(expected[key], recorded[key], abs_tol=1e-6, rel_tol=1e-10):
                raise ValueError(f'{method} {key} does not reconcile')
        np.testing.assert_allclose(detail.shortage_cost, np.maximum(0., actual - target) * cu, rtol=1e-10, atol=1e-8)
        np.testing.assert_allclose(detail.holding_cost, np.maximum(0., target - actual) * co, rtol=1e-10, atol=1e-8)
        for column, key in (('normal_target', 'four_week_normal'), ('empirical_target', 'matched_empirical')):
            baseline = target_summary(actual, detail[column].to_numpy(float), cu, co)
            if not math.isclose(baseline['cost'], report['baselines'][key]['cost'], abs_tol=1e-6, rel_tol=1e-10):
                raise ValueError('Baseline does not reconcile with forecast rows')
        frames[method] = detail
    shared = [column for column in frames['RAW'] if not column.startswith('Q') and column not in
              ('selected_target', 'shortage_cost', 'holding_cost')]
    pd.testing.assert_frame_equal(frames['RAW'][shared], frames['ORIGIN_SCALED'][shared])
    return report


def artifacts(output_dir):
    return [Path(output_dir) / 'metrics.json', *[Path(output_dir) / f'{method}_forecasts.csv' for method in METHODS]]


def can_resume(prior, identity, output_dir):
    if not prior or prior.get('return_code') != 0 or prior.get('validation_success') is not True or prior.get('identity') != identity:
        return False
    for path in artifacts(output_dir):
        if not path.is_file() or prior.get('artifact_sha256', {}).get(path.name) != digest(path):
            return False
    try:
        validate_artifacts(output_dir, identity)
    except Exception:
        return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-root', type=Path, default=ROOT / 'output/improvement_20261206')
    parser.add_argument('--original-study', type=Path, default=ROOT / 'output/retest_20261205')
    parser.add_argument('--phase', default='weekly_scaling')
    parser.add_argument('--engine', type=Path, default=ROOT / '2_stockzero_engine.py')
    parser.add_argument('--checkpoint', type=Path, default=ROOT / 'models/tabicl-regressor-v2-20260212.ckpt')
    parser.add_argument('--protocol', type=Path, help='Declared experiment JSON; defaults to study/EXPERIMENT_PROTOCOL.json')
    parser.add_argument('--only', action='append', help='Workbook substring; repeat to select several cases')
    parser.add_argument('--group', choices=['all', 'reused16', 'reserved6'], default='all')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--max-rss-mib', type=int, default=1400)
    parser.add_argument('--min-free-mib', type=int, default=250)
    parser.add_argument('--child-job', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child_job:
        run_child(args.child_job)
        return
    study = args.study_root.resolve()
    experiment_path = (args.protocol or study / 'EXPERIMENT_PROTOCOL.json').resolve()
    if not experiment_path.is_file():
        raise ValueError(f'Declare the experiment before fitting: {experiment_path}')
    experiment = json.loads(experiment_path.read_text())
    if not isinstance(experiment, dict) or not experiment:
        raise ValueError('Experiment declaration must be a nonempty JSON object')
    if not args.checkpoint.is_file():
        raise ValueError('Explicit offline checkpoint is unavailable')
    inputs = collect_inputs(study, args.original_study)
    selected = [item for item in inputs if (args.group == 'all' or item['group'] == args.group)
                and (not args.only or any(part in item['workbook'] for part in args.only))]
    if not selected:
        raise ValueError('No matching workbook inputs')
    phase = study / args.phase
    phase.mkdir(parents=True, exist_ok=True)
    code_dir, code = freeze_experiment_code(study, args.phase, args.engine)
    frozen_experiment = code_dir / experiment_path.name
    if frozen_experiment.exists() and digest(frozen_experiment) != digest(experiment_path):
        raise ValueError('Experiment declaration changed after code freeze; use a separate declared phase')
    if not frozen_experiment.exists():
        shutil.copy2(experiment_path, frozen_experiment)
    versions = package_versions()
    checkpoint_hash = digest(args.checkpoint)
    manifest_path = phase / 'runs.json'
    existing = json.loads(manifest_path.read_text()).get('runs', []) if manifest_path.exists() else []
    runs = {run['workbook']: run for run in existing}
    config = {'estimators': 4, 'cache': False, 'batch_size': 1, 'threads': 1, 'random_state': 42,
        'holdout_weeks': 8, 'warmup_weeks': 52, 'stockout_mode': 'reported', 'offline': True,
        'methods': list(METHODS), 'packages': versions, 'python': sys.version,
        'max_rss_mib': args.max_rss_mib, 'min_free_mib': args.min_free_mib}

    def save():
        payload = {'phase': args.phase, 'experiment': experiment, 'code_sha256': code['files'],
            'run_config': config, 'runs': list(runs.values()),
            'note': 'Separate reused16 and reserved6. This paired weekly experiment does not select a method or validate operational PO profit.'}
        temporary = manifest_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(payload, indent=2, allow_nan=False))
        temporary.replace(manifest_path)

    for item in selected:
        workbook = item['path'].resolve()
        allow_truth = item['workbook'].endswith('messy_sales_export.xlsx')
        truth = ground_truth_metadata(workbook) if allow_truth else None
        if allow_truth and truth is None:
            raise ValueError(f'Synthetic ground-truth sidecar unavailable: {workbook}')
        identity = {'input_sha256': digest(workbook), 'ground_truth_sha256': truth['sha256'] if truth else None,
            'checkpoint_sha256': checkpoint_hash, 'code_sha256': code['files'], 'run_config': config,
            'experiment_sha256': digest(experiment_path), 'currency': item['currency'],
            'date_format': item['date_format'], 'group': item['group'],
            'scoring_basis': 'synthetic true demand' if truth else 'observed sales'}
        destination = phase / canonical_id(item['workbook'])
        destination.mkdir(parents=True, exist_ok=True)
        if args.resume and can_resume(runs.get(item['workbook']), identity, destination):
            print(json.dumps({'resumed': item['workbook']}), flush=True)
            continue
        if psutil.virtual_memory().available < max(500, args.min_free_mib) * 1024**2:
            raise RuntimeError('Insufficient free memory to start the next sequential model run')
        for stale in artifacts(destination):
            stale.unlink(missing_ok=True)
        job = {key: item[key] for key in ('workbook', 'group', 'currency', 'date_format')}
        job.update(input=str(workbook), checkpoint=str(args.checkpoint.resolve()),
            engine=str(code_dir / code['engine_file']), output_dir=str(destination), identity=identity,
            allow_ground_truth=allow_truth)
        job_path = destination / 'job.json'
        job_path.write_text(json.dumps(job, indent=2))
        log = destination / 'run.log'
        command = [sys.executable, str(code_dir / code['harness_file']), '--child-job', str(job_path)]
        print(json.dumps({'starting': item['workbook'], 'group': item['group']}), flush=True)
        result = monitor(command, log, args.max_rss_mib, args.min_free_mib)
        result.update(workbook=item['workbook'], group=item['group'], input=str(workbook), ground_truth=truth,
                      identity=identity, output_dir=str(destination), validation_success=False,
                      validation_errors=[], artifact_sha256={})
        if result['return_code'] == 0:
            try:
                report = validate_artifacts(destination, identity)
                result['summary'] = {method: {'target_cost': report['methods'][method]['target_cost'],
                    'point_accuracy': report['methods'][method]['point_accuracy']} for method in METHODS}
                result['baselines'] = report['baselines']
                result['rows'] = report['rows']
                result['validation_success'] = True
            except Exception as exc:
                result['validation_errors'].append(f'{type(exc).__name__}: {exc}')
        else:
            result['validation_errors'].append(f'Child exited with code {result["return_code"]}')
        for artifact in artifacts(destination):
            if artifact.is_file():
                result['artifact_sha256'][artifact.name] = digest(artifact)
        if not result['validation_success']:
            result['error_tail'] = log.read_text()[-2500:] if log.is_file() else ''
        runs[item['workbook']] = result
        save()
        print(json.dumps({key: result[key] for key in ('workbook', 'return_code', 'validation_success',
            'peak_rss_mib', 'wall_seconds', 'stopped_reason')}), flush=True)
        if not result['validation_success']:
            raise SystemExit(f'Stopped after failed experiment run: {item["workbook"]}; see {log}')
    failures = [item['workbook'] for item in selected if not runs[item['workbook']].get('validation_success')]
    if failures:
        raise SystemExit(f'Invalid experiment outputs: {failures}')


if __name__ == '__main__':
    main()
