"""Reproduce all local input workbooks sequentially using frozen code and data.

Generated purchase orders and raw transaction workbooks are inventoried separately;
they are not demand-engine inputs. Results are simulated costs, not measured savings.
"""
import argparse
import ast
import hashlib
from importlib import metadata
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import openpyxl
import psutil

ROOT = Path(__file__).resolve().parents[1]
COST_KEYS = ('Plain 4-week sales average', '4-week average plus cost-aware safety stock', 'TabICL cost-aware')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_id(relative):
    return str(relative).replace('/', '__').replace('.xlsx', '')


def ground_truth_metadata(workbook):
    path = workbook.with_name(workbook.stem + '_ground_truth.csv')
    return {'path': str(path.resolve()), 'sha256': digest(path)} if path.exists() else None


def can_resume(prior, identity, output, metrics_path):
    """Reuse only validated artifacts produced with the complete same identity."""
    if not prior or prior.get('return_code') != 0 or prior.get('validation_success') is not True:
        return False
    if any(key not in prior or prior[key] != value for key, value in identity.items()):
        return False
    for path, key in ((output, 'output_sha256'), (metrics_path, 'metrics_sha256')):
        if not path.is_file() or not prior.get(key) or digest(path) != prior[key]:
            return False
    return True


def old_metrics_for(relative):
    p = Path(relative)
    if p.name == 'messy_sales_export.xlsx':
        return Path('output/synthetic_cache_false_metrics.json')
    if p.parent == Path('data') and p.stem.startswith('uci_window_'):
        return Path('output') / f'{p.stem}_po_metrics.json'
    if p.parent == Path('output/m5_expanded'):
        return p.parent / 'results' / f'{p.stem}_po_metrics.json'
    if p.parent == Path('outputs/stockzero_regional_samples'):
        return p.parent / 'results' / f'{p.stem}_po_metrics.json'
    return None


def validate_order(path, expected_costs=None):
    """Check formula references and reconcile row-level cost totals independently."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        ws = wb['Purchase_Order']
        count = 0
        errors = []
        estimated_order_total = 0.0
        for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
            if not row or row[0] is None:
                continue
            count += 1
            has_inventory_position = len(row) >= 11
            expected_qty = (f'=MAX(0,ROUNDUP(E{i}-F{i}-J{i}+K{i},0))' if has_inventory_position
                            else f'=MAX(0,ROUNDUP(E{i}-F{i},0))')
            if row[6] != expected_qty:
                errors.append(f'G{i}: unexpected order formula {row[6]!r}')
            if row[8] != f'=G{i}*H{i}':
                errors.append(f'I{i}: unexpected total formula {row[8]!r}')
            operands = (4, 5, 7, 9, 10) if has_inventory_position else (4, 5, 7)
            if any(not isinstance(row[j], (int, float)) or not math.isfinite(row[j]) for j in operands):
                errors.append(f'row {i}: nonnumeric quantity/cost operand')
            else:
                position = row[5] + (row[9] - row[10] if has_inventory_position else 0)
                estimated_order_total += max(0, math.ceil(row[4] - position)) * row[7]
        reconciliation = None
        if 'Backtest_Detail' in wb.sheetnames:
            detail = list(wb['Backtest_Detail'].iter_rows(min_row=2, values_only=True))
            reconciliation = {
                'rows': len(detail),
                'baseline_cost': sum(float(r[9]) + float(r[10]) for r in detail),
                'model_cost': sum(float(r[11]) + float(r[12]) for r in detail),
            }
            if expected_costs is not None:
                for label, key in (('baseline_cost', COST_KEYS[1]), ('model_cost', COST_KEYS[2])):
                    if not math.isclose(reconciliation[label], expected_costs[key], rel_tol=1e-10, abs_tol=1e-6):
                        errors.append(f'Backtest_Detail {label} does not reconcile with metrics')
        elif expected_costs is not None:
            errors.append('Missing Backtest_Detail sheet for cost reconciliation')
        if not count:
            errors.append('Purchase_Order contains no SKU rows')
        return {'sku_count': count, 'formula_count': 2 * count, 'errors': errors,
                'independently_computed_purchase_total': estimated_order_total,
                'backtest_reconciliation': reconciliation,
                'note': 'References and numeric operands checked; Excel formula cached values are not assumed recalculated.'}
    finally:
        wb.close()


def snapshot_code(source, destination):
    """Freeze engine plus recursively imported local modules without importing Torch."""
    destination.mkdir(parents=True, exist_ok=True)
    pending = [Path(source).resolve()]
    copied = {}
    while pending:
        path = pending.pop()
        if path.name in copied:
            continue
        target = destination / path.name
        if target.exists() and digest(target) != digest(path):
            raise RuntimeError(f'Refusing to overwrite frozen code {target}')
        if path != target:
            shutil.copy2(path, target)
        copied[path.name] = digest(target)
        tree = ast.parse(path.read_text())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(x.name.split('.')[0] for x in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split('.')[0])
        for name in names:
            local = path.parent / f'{name}.py'
            if local.exists() and local.name not in copied:
                pending.append(local)
    return copied


def monitor(command, log_path, max_rss_mib, min_free_mib):
    env = os.environ.copy()
    env.update(OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1',
               NUMEXPR_NUM_THREADS='1', PYTHONUNBUFFERED='1',
               PYTHONPATH=str(Path(command[1]).parent))
    start = time.monotonic()
    peak = 0
    stopped = None
    with log_path.open('w') as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                   env=env, cwd=ROOT, start_new_session=True)
        parent = psutil.Process(process.pid)
        while process.poll() is None:
            try:
                group = [parent, *parent.children(recursive=True)]
                rss = sum(p.memory_info().rss for p in group if p.is_running())
                peak = max(peak, rss)
                if rss > max_rss_mib * 1024**2:
                    stopped = 'rss_limit'
                if psutil.virtual_memory().available < min_free_mib * 1024**2:
                    stopped = 'system_free_memory_limit'
                if stopped:
                    for p in reversed(group):
                        try:
                            p.kill()
                        except psutil.Error:
                            pass
                    break
            except psutil.Error:
                pass
            time.sleep(.25)
        code = process.wait()
    return {'return_code': code, 'peak_rss_mib': round(peak / 1024**2, 1),
            'wall_seconds': round(time.monotonic() - start, 2), 'stopped_reason': stopped}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--phase', required=True)
    p.add_argument('--study-root', type=Path, default=ROOT / 'output/retest_20261205')
    p.add_argument('--engine', type=Path, default=ROOT / '2_stockzero_engine.py')
    p.add_argument('--inputs-root', type=Path)
    p.add_argument('--checkpoint', type=Path, default=ROOT / 'models/tabicl-regressor-v2-20260212.ckpt')
    p.add_argument('--max-rss-mib', type=int, default=1400)
    p.add_argument('--min-free-mib', type=int, default=250)
    p.add_argument('--estimators', type=int, default=4)
    p.add_argument('--model-scaling', choices=['none', 'origin'], default='none')
    p.add_argument('--order-policy', choices=['model', 'empirical', 'prior'], default='model')
    p.add_argument('--only', help='Optional input path or stem substring; supports focused reruns')
    p.add_argument('--resume', action='store_true', help='Reuse validated runs only when configuration, inputs, sidecars and artifacts match')
    args = p.parse_args(argv)
    study = args.study_root.resolve()
    phase = study / args.phase
    phase.mkdir(parents=True, exist_ok=True)
    code_dir = study / f'{args.phase}_code'
    hashes = snapshot_code(args.engine, code_dir)
    frozen_engine = code_dir / args.engine.name
    inventory = json.loads((study / 'inventory.json').read_text())
    checkpoint_hash = digest(args.checkpoint)
    package_versions = {}
    for name in ('torch', 'tabicl', 'numpy', 'pandas', 'openpyxl', 'duckdb', 'scikit-learn', 'psutil'):
        try:
            package_versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            package_versions[name] = None
    manifest_path = phase / 'runs.json'
    existing = json.loads(manifest_path.read_text()).get('runs', []) if manifest_path.exists() else []
    # Keep unselected entries intact, including their original provenance fields.
    results = {x['workbook']: x for x in existing}
    selected = []

    def save_manifest():
        payload = {'phase': args.phase, 'code_sha256': hashes,
                   'checkpoint_sha256': checkpoint_hash, 'packages': package_versions,
                   'estimators': args.estimators, 'cache': False, 'threads': 1,
                   'model_scaling':args.model_scaling, 'order_policy':args.order_policy,
                   'max_rss_mib': args.max_rss_mib, 'min_free_mib': args.min_free_mib,
                   'runs': list(results.values())}
        temporary = manifest_path.with_suffix('.json.tmp')
        temporary.write_text(json.dumps(payload, indent=2))
        temporary.replace(manifest_path)

    for item in inventory:
        if item['classification'] != 'canonical_input':
            continue
        relative = item['path']
        if args.only and args.only not in relative:
            continue
        original = study / 'inputs_original' / relative
        preferred = args.inputs_root.resolve() / relative if args.inputs_root else original
        workbook = preferred if preferred.exists() else original
        name = canonical_id(relative)
        output = phase / f'{name}_po.xlsx'
        metrics_path = output.with_name(output.stem + '_metrics.json')
        input_hash = digest(workbook)
        truth = ground_truth_metadata(workbook)
        currency = 'GBP' if 'uci_window_' in relative else 'USD'
        date_format = 'mdy' if relative.endswith('messy_sales_export.xlsx') else 'auto'
        config = {'estimators': args.estimators, 'packages': package_versions,
                  'cache': False, 'threads': 1, 'holdout_weeks': 8, 'offline': True,
                  'currency': currency, 'date_format': date_format,
                  'model_scaling':args.model_scaling, 'order_policy':args.order_policy,
                  'max_rss_mib': args.max_rss_mib, 'min_free_mib': args.min_free_mib,
                  'python': sys.version, 'python_executable': sys.executable}
        identity = {'input_sha256': input_hash, 'code_sha256': hashes,
                    'checkpoint_sha256': checkpoint_hash, 'run_config': config,
                    'ground_truth_sha256': truth['sha256'] if truth else None,
                    'scoring_basis': 'synthetic true demand' if truth else 'observed sales'}
        prior = results.get(relative)
        selected.append(relative)
        if args.resume and can_resume(prior, identity, output, metrics_path):
            print(json.dumps({'resumed': relative}), flush=True)
            continue
        if psutil.virtual_memory().available < max(500, args.min_free_mib) * 1024**2:
            raise RuntimeError('Insufficient free RAM to safely begin next run')
        command = [sys.executable, str(frozen_engine), str(workbook), '--output', str(output),
                   '--currency', currency, '--date-format', date_format, '--model-path', str(args.checkpoint.resolve()),
                   '--offline', '--cache', 'false', '--estimators', str(args.estimators)]
        # Preserve the ability to reproduce older engine snapshots that predate
        # these optional policies. Nondefault requests still require support.
        if args.model_scaling != 'none':
            command.extend(['--model-scaling', args.model_scaling])
        if args.order_policy != 'model':
            command.extend(['--order-policy', args.order_policy])
        log = phase / f'{name}.log'
        print(json.dumps({'starting': relative, 'phase': args.phase}), flush=True)
        # A successful process must create fresh artifacts, not inherit a stale run.
        for stale in (output, metrics_path):
            stale.unlink(missing_ok=True)
        result = monitor(command, log, args.max_rss_mib, args.min_free_mib)
        result.update(identity)
        result.update(workbook=relative, ground_truth=truth,
                      currency=currency, date_format=date_format,
                      output=str(output.resolve().relative_to(ROOT.resolve())), log=str(log.resolve().relative_to(ROOT.resolve())),
                      input_changed_from_original=input_hash != digest(original),
                      validation_success=False, validation_errors=[])
        current = None
        if result['return_code'] != 0:
            result['validation_errors'].append(f"Engine exited with code {result['return_code']}")
        else:
            for artifact in (output, metrics_path):
                if not artifact.is_file():
                    result['validation_errors'].append(f'Missing artifact: {artifact.name}')
            if not result['validation_errors']:
                try:
                    current = json.loads(metrics_path.read_text())
                    costs = current['weekly_simulated_costs']
                    if any(not isinstance(costs[key], (int, float)) or not math.isfinite(costs[key])
                           for key in COST_KEYS):
                        raise ValueError('Missing or non-finite simulated costs')
                    if current.get('currency') != currency or current.get('holdout_weeks') != 8:
                        raise ValueError('Metric currency or holdout does not match requested configuration')
                    if current.get('model_scaling', 'none') != args.model_scaling or current.get('selected_policy',{}).get('policy','model') != args.order_policy:
                        raise ValueError('Metric scaling or order policy does not match requested configuration')
                    result['weekly_simulated_costs'] = costs
                    result['calibration'] = {a: v for a, v in current.get('calibration', {}).items() if a in ('0.5', '0.95', '0.99')}
                    result['sku_level_comparison'] = current.get('sku_level_comparison')
                    result['formula_validation'] = validate_order(output, costs)
                    result['validation_errors'].extend(result['formula_validation']['errors'])
                except Exception as exc:
                    result['validation_errors'].append(f'{type(exc).__name__}: {exc}')
        for artifact, key in ((output, 'output_sha256'), (metrics_path, 'metrics_sha256')):
            if artifact.is_file():
                result[key] = digest(artifact)
        result['validation_success'] = not result['validation_errors']
        if result['validation_success']:
            old_rel = old_metrics_for(relative)
            old_path = study / 'saved_metrics' / old_rel if old_rel else None
            if old_path and old_path.exists():
                old = json.loads(old_path.read_text())
                currency_matches = old.get('currency') == currency
                holdout_matches = old.get('holdout_weeks') == 8
                result['saved_comparison'] = {
                    'source': str(old_rel), 'currency_matches': currency_matches,
                    'holdout_weeks_matches': holdout_matches,
                    'same_input_hash_recorded_by_old_run': None,
                    'scoring_basis': identity['scoring_basis'],
                    'warning': 'Old runs did not record input hashes or all code/dependency versions. Matched currency and scoring basis are descriptive comparisons, not guaranteed controlled reruns.',
                    'old_costs': old.get('weekly_simulated_costs'),
                    'cost_difference': {k: current['weekly_simulated_costs'][k] - old['weekly_simulated_costs'][k]
                                        for k in COST_KEYS if k in old.get('weekly_simulated_costs', {})}
                    if currency_matches and holdout_matches else None,
                }
            else:
                result['saved_comparison'] = {'status': 'unavailable', 'reason': 'No matching old metric file'}
        else:
            result['error_tail'] = log.read_text()[-2500:] if log.exists() else ''
        results[relative] = result
        save_manifest()
        print(json.dumps({k: result[k] for k in ('workbook', 'return_code', 'validation_success', 'peak_rss_mib', 'wall_seconds', 'stopped_reason')}), flush=True)
        if result['stopped_reason']:
            raise SystemExit('Stopped safely due to resource limit; subsequent inputs were not attempted')
    if not selected:
        raise SystemExit('No matching canonical input workbooks')
    failures = [name for name in selected if not results[name].get('validation_success')]
    if failures:
        raise SystemExit(f'{len(failures)} run(s) failed process or artifact validation; see {manifest_path}')


if __name__ == '__main__':
    main()
