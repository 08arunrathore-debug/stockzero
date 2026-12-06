"""Evaluate prior-only method selection on frozen, previously run raw forecasts.

Only the extra pre-holdout calibration models are fitted. Original neural
outputs are copied, never overwritten. This is an experimental policy test.
"""
import argparse
import importlib.util
from importlib import metadata
import json
import math
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.retest_workbooks import digest, monitor, snapshot_code, validate_order


def load_engine(path):
    spec = importlib.util.spec_from_file_location('frozen_policy_engine', path)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    return engine


def apply_one(study, relative, checkpoint, phase='selected_policy'):
    import pandas as pd
    # Import the frozen selector/application; their data helpers match the raw engine.
    code = study/f'{phase}_code'
    sys.path.insert(0, str(code))
    from policy_selection import select_horizon_methods
    from policy_application import apply_policy
    from tabicl import TabICLRegressor
    original = json.loads((study/'revised_all/runs.json').read_text())
    row = next(r for r in original['runs'] if r['workbook'] == relative)
    for name, expected in original['code_sha256'].items():
        if digest(study/'revised_all_code'/name) != expected:
            raise ValueError('Frozen raw model code changed')
    engine = load_engine(study/'revised_all_code/2_stockzero_engine.py')
    workbook = study/'inputs_corrected'/relative
    if not workbook.exists():
        workbook = study/'inputs_original'/relative
    if digest(workbook) != row['input_sha256'] or digest(checkpoint) != row['checkpoint_sha256']:
        raise ValueError('Input/checkpoint no longer matches raw run')
    raw = ROOT/row['output']
    metrics_path = raw.with_name(raw.stem+'_metrics.json')
    if digest(raw) != row['output_sha256'] or digest(metrics_path) != row['metrics_sha256']:
        raise ValueError('Raw forecast artifacts changed')
    sales, econ = engine.load_workbook(workbook, date_format=row['date_format'])
    dates = sorted(sales.week_date.unique())
    cutoff = pd.Timestamp(dates[-row['run_config']['holdout_weeks']])
    kwargs = dict(device='cpu', n_estimators=4, kv_cache=False, batch_size=1,
                  model_path=str(checkpoint), allow_auto_download=False)
    decisions = select_horizon_methods(engine, sales, econ, cutoff, dates[52], 1,
                                      lambda: TabICLRegressor(**kwargs))
    target = study/phase/raw.name
    shutil.copy2(raw, target)
    metrics = json.loads(metrics_path.read_text())
    metrics['scoring_basis'] = row['scoring_basis']
    apply_policy(engine, sales, econ, target, metrics, decisions, policy='prior')
    print(json.dumps({'workbook':relative, 'selected_policy':metrics['selected_policy']}), flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--study-root', type=Path, default=ROOT/'output/retest_20261205')
    p.add_argument('--checkpoint', type=Path, default=ROOT/'models/tabicl-regressor-v2-20260212.ckpt')
    p.add_argument('--one', help=argparse.SUPPRESS)
    p.add_argument('--phase',default='selected_policy',help='Use a new phase name when changing frozen selection code')
    p.add_argument('--resume', action='store_true')
    args = p.parse_args(argv)
    study, checkpoint = args.study_root.resolve(), args.checkpoint.resolve()
    if Path(args.phase).name != args.phase or args.phase in ('.','..'):
        raise ValueError('Phase must be one directory name')
    if args.one:
        return apply_one(study, args.one, checkpoint, args.phase)
    raw_manifest = json.loads((study/'revised_all/runs.json').read_text())
    for package, expected in raw_manifest['packages'].items():
        if metadata.version(package) != expected:
            raise ValueError(f'Package {package} differs from the raw run; use the locked environment')
    if digest(checkpoint) != raw_manifest['checkpoint_sha256']:
        raise ValueError('Checkpoint differs from the raw model run')
    code_dir = study/f'{args.phase}_code'
    code_hashes = snapshot_code(ROOT/'policy_application.py', code_dir)
    code_hashes[Path(__file__).name] = digest(__file__)
    for name in set(code_hashes) & set(raw_manifest['code_sha256']):
        if code_hashes[name] != raw_manifest['code_sha256'][name]:
            raise ValueError(f'Forecast dependency {name} changed; cannot reuse these raw predictions')
    script_copy=code_dir/Path(__file__).name
    if script_copy.exists() and digest(script_copy)!=digest(__file__):
        raise RuntimeError('Phase code is frozen; select a new --phase name')
    shutil.copy2(__file__,script_copy)
    dest = study/args.phase
    dest.mkdir(parents=True, exist_ok=True)
    manifest_path = dest/'runs.json'
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    identity = {'selection_code_sha256':code_hashes,
                'raw_manifest_sha256':digest(study/'revised_all/runs.json')}
    prior_rows = {r['workbook']:r for r in previous.get('runs', [])} if all(previous.get(k) == v for k,v in identity.items()) else {}
    manifest = {**{k:v for k,v in raw_manifest.items() if k!='runs'}, **identity,
                'phase':args.phase, 'note':'Extra prior-only calibration fits; raw model forecasts reused from immutable revised_all artifacts.', 'runs':[]}
    for raw in raw_manifest['runs']:
        if not raw.get('validation_success'):
            raise ValueError('Cannot apply a policy to a failed raw run')
        output = dest/Path(raw['output']).name
        metrics_path = output.with_name(output.stem+'_metrics.json')
        prior = prior_rows.get(raw['workbook'])
        if args.resume and prior and prior.get('validation_success') and output.exists() and metrics_path.exists() and digest(output)==prior.get('output_sha256') and digest(metrics_path)==prior.get('metrics_sha256'):
            result = prior
        else:
            output.unlink(missing_ok=True)
            metrics_path.unlink(missing_ok=True)
            log = output.with_suffix('.log')
            print(json.dumps({'starting_policy':raw['workbook']}),flush=True)
            measured = monitor([sys.executable, str(Path(__file__).resolve()), '--study-root',str(study),
                '--checkpoint',str(checkpoint),'--phase',args.phase,'--one',raw['workbook']], log, 1400, 250)
            result = {**raw, **measured, 'output':str(output), 'log':str(log),
                      'validation_success':False, 'validation_errors':[]}
            if measured['return_code'] != 0 or not metrics_path.exists():
                result['validation_errors'].append('Prior policy worker failed; see log')
            else:
                metrics = json.loads(metrics_path.read_text())
                result['selected_policy'] = metrics['selected_policy']
                check = validate_order(output, metrics['weekly_simulated_costs'])
                result['formula_validation'] = check
                result['validation_errors'].extend(check['errors'])
                import openpyxl
                wb = openpyxl.load_workbook(output, read_only=True, data_only=True)
                try:
                    cost = sum(float(r[17])+float(r[18]) for r in wb['Backtest_Detail'].iter_rows(min_row=2,values_only=True))
                    if not math.isclose(cost,metrics['selected_policy']['weekly_cost'],abs_tol=1e-6,rel_tol=1e-10):
                        result['validation_errors'].append('Selected row costs do not reconcile')
                finally:
                    wb.close()
                result['validation_success'] = not result['validation_errors']
                result['output_sha256'] = digest(output)
                result['metrics_sha256'] = digest(metrics_path)
        manifest['runs'].append(result)
        manifest_path.write_text(json.dumps(manifest,indent=2))
        print(json.dumps({'policy_completed':raw['workbook'],'valid':result['validation_success'],
                          'selected_cost':result.get('selected_policy',{}).get('weekly_cost')}),flush=True)
        if not result['validation_success']:
            raise RuntimeError(f"Policy test failed: {raw['workbook']}")
    return manifest


if __name__ == '__main__':
    main()
