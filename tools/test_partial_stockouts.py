"""Generate and optionally run a known partial-stockout stress scenario.

This is a modified synthetic workbook, not an independent dataset and not one
of the 16 original rerun scenarios. Generation does not import or run Torch.
Only --run starts real baseline/revised model inference, sequentially, using
the frozen engines and the shared memory-guarded subprocess monitor.
"""
import argparse
import importlib.util
from importlib import metadata
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.retest_workbooks import COST_KEYS, digest, monitor, snapshot_code, validate_order


def _load_engine(path):
    spec = importlib.util.spec_from_file_location('partial_stockout_loader', path)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    return engine


def generate_stress_case(study, loader_path=None):
    study = Path(study).resolve()
    source = study/'inputs_original/data/messy_sales_export.xlsx'
    truth_path = source.with_name(source.stem+'_ground_truth.csv')
    if loader_path is None:
        loader_path = study/'baseline_code/2_stockzero_engine.py'
    loader_path = Path(loader_path).resolve()
    engine = _load_engine(loader_path)
    sales, economics = engine.load_workbook(source, date_format='mdy')
    truth = pd.read_csv(truth_path, parse_dates=['week_date'], dtype={'sku':str})
    if truth.duplicated(['sku', 'week_date']).any():
        raise ValueError('Ground truth contains duplicate SKU/week rows')
    if not np.isfinite(truth.true_demand.to_numpy(float)).all() or (truth.true_demand < 0).any():
        raise ValueError('Synthetic true demand must be finite and nonnegative')
    truth['source_injected_stockout'] = truth.injected_stockout.map(engine.parse_stockout_flag)
    combined = sales.merge(truth[['sku','week_date','true_demand','source_injected_stockout']],
                           on=['sku','week_date'], how='outer', validate='one_to_one', indicator=True)
    if not combined['_merge'].eq('both').all():
        raise ValueError('Original workbook and ground truth calendars do not match')
    combined = combined.drop(columns='_merge').sort_values(['sku','week_date']).reset_index(drop=True)
    holdout = sorted(combined.week_date.unique())[-8:]
    if len(holdout) < 8:
        raise ValueError('Stress case requires eight holdout weeks')
    combined['partial_stockout'] = False
    # One deterministic holdout observation per SKU; the stride spreads the
    # annotations across all eight weeks without consulting model predictions.
    for index, sku in enumerate(sorted(combined.sku.unique())):
        date = holdout[(index*3) % len(holdout)]
        mask = combined.sku.eq(sku) & combined.week_date.eq(date)
        demand = float(combined.loc[mask, 'true_demand'].iloc[0])
        fulfilled = float(math.floor(.35*demand))
        if not 0 < fulfilled < demand:
            raise ValueError(f'{sku}: selected true demand is too small for a positive integer partial sale')
        combined.loc[mask, 'units_sold'] = fulfilled
        combined.loc[mask, 'partial_stockout'] = True
    combined['Stockout'] = combined.source_injected_stockout | combined.partial_stockout
    annotations = combined[['sku','week_date','partial_stockout','Stockout']]
    stress_truth = truth.merge(annotations, on=['sku','week_date'], how='left', validate='one_to_one')
    stress_truth['injected_stockout'] = stress_truth.Stockout.astype(bool)
    stress_truth = stress_truth.drop(columns='Stockout')
    sales_export = combined[['week_date','sku','units_sold','Stockout']].rename(
        columns={'week_date':'Week_Date', 'sku':'SKU_Code', 'units_sold':'Units_Sold'})
    destination = study/'stress_inputs'
    destination.mkdir(parents=True, exist_ok=True)
    workbook = destination/'partial_stockouts.xlsx'
    stress_truth_path = destination/'partial_stockouts_ground_truth.csv'
    with pd.ExcelWriter(workbook, engine='openpyxl') as writer:
        sales_export.to_excel(writer, sheet_name='Sales_Export', index=False)
        economics.to_excel(writer, sheet_name='SKU_Economics', index=False)
    stress_truth.to_csv(stress_truth_path, index=False)
    manifest = {
        'scenario':'generated synthetic partial-stockout stress; separate from original16',
        'source_workbook':str(source), 'source_workbook_sha256':digest(source),
        'source_ground_truth':str(truth_path), 'source_ground_truth_sha256':digest(truth_path),
        'loader_path':str(loader_path), 'loader_sha256':digest(loader_path),
        'generator_sha256':digest(Path(__file__)),
        'workbook':str(workbook), 'input_sha256':digest(workbook),
        'ground_truth':str(stress_truth_path), 'ground_truth_sha256':digest(stress_truth_path),
        'rows':len(combined), 'sku_count':int(combined.sku.nunique()),
        'holdout_start':str(pd.Timestamp(holdout[0]).date()),
        'holdout_end':str(pd.Timestamp(holdout[-1]).date()),
        'partial_stockout_rows':int(combined.partial_stockout.sum()),
        'positive_flagged_rows':int((combined.Stockout & combined.units_sold.gt(0)).sum()),
        'all_flagged_rows':int(combined.Stockout.sum()),
        'original_injected_stockout_rows':int(combined.source_injected_stockout.sum()),
        'rule':'For each sorted SKU index i, change its final-eight-week observation at index (3*i)%8 '
               'to floor(0.35 * true_demand), and mark Stockout=True. Preserve every original injected '
               'stockout annotation. True demand and all other recorded sale values are unchanged. '
               'Week dates are typed Excel dates. No model predictions or prior evaluation costs select rows.',
    }
    (destination/'generation.json').write_text(json.dumps(manifest, indent=2))
    return manifest


def run_frozen_models(study, generated, checkpoint, max_rss_mib=1400, min_free_mib=250):
    """Run only on explicit request; preserve both variant artifacts separately."""
    study = Path(study).resolve()
    checkpoint = Path(checkpoint).resolve()
    if not checkpoint.is_file():
        raise ValueError(f'Offline checkpoint unavailable: {checkpoint}')
    workbook = Path(generated['workbook'])
    truth = Path(generated['ground_truth'])
    if digest(workbook) != generated['input_sha256'] or digest(truth) != generated['ground_truth_sha256']:
        raise ValueError('Stress input changed after generation')
    destination = study/'stress_results'
    destination.mkdir(parents=True, exist_ok=True)
    package_versions = {}
    for package in ('torch','tabicl','numpy','pandas','openpyxl','duckdb','scikit-learn','psutil'):
        try:
            package_versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            package_versions[package] = None
    runs = []
    manifest = {'scenario':generated['scenario'], 'generation':generated,
                'checkpoint_sha256':digest(checkpoint), 'packages':package_versions,
                'estimators':4, 'cache':False, 'threads':1, 'runs':runs}
    manifest_path = destination/'runs.json'
    for phase in ('baseline', 'revised_all'):
        frozen_source = study/f'{phase}_code/2_stockzero_engine.py'
        if not frozen_source.is_file():
            raise ValueError(f'Frozen engine unavailable: {frozen_source}')
        variant_dir = destination/phase
        variant_dir.mkdir(parents=True, exist_ok=True)
        code = snapshot_code(frozen_source, destination/f'{phase}_code')
        engine_path = destination/f'{phase}_code/2_stockzero_engine.py'
        output = variant_dir/'partial_stockouts_po.xlsx'
        metrics_path = output.with_name(output.stem+'_metrics.json')
        for stale in (output, metrics_path):
            stale.unlink(missing_ok=True)
        log = variant_dir/'engine.log'
        command = [sys.executable, str(engine_path), str(workbook), '--output', str(output),
                   '--currency','USD','--date-format','auto','--model-path',str(checkpoint),
                   '--offline','--cache','false','--estimators','4']
        print(json.dumps({'starting_stress_variant':phase}), flush=True)
        run = monitor(command, log, max_rss_mib, min_free_mib)
        run.update({'variant':phase, 'code_sha256':code, 'checkpoint_sha256':digest(checkpoint),
                    'input_sha256':generated['input_sha256'],
                    'ground_truth_sha256':generated['ground_truth_sha256'],
                    'currency':'USD', 'scoring_basis':'synthetic true demand', 'date_format':'auto',
                    'output':str(output), 'log':str(log),
                    'run_config':{'estimators':4,'cache':False,'threads':1,'holdout_weeks':8,
                                  'offline':True,'max_rss_mib':max_rss_mib,'min_free_mib':min_free_mib,
                                  'packages':package_versions},
                    'validation_success':False, 'validation_errors':[]})
        if run['return_code'] != 0:
            run['validation_errors'].append(f"Engine exited with code {run['return_code']}")
        elif not output.is_file() or not metrics_path.is_file():
            run['validation_errors'].append('Missing fresh purchase-order or metrics artifact')
        else:
            try:
                metrics = json.loads(metrics_path.read_text())
                costs = metrics['weekly_simulated_costs']
                if any(not isinstance(costs.get(key), (int,float)) or not math.isfinite(costs[key])
                       for key in COST_KEYS):
                    raise ValueError('Missing or non-finite weekly costs')
                if metrics.get('currency') != 'USD' or metrics.get('holdout_weeks') != 8:
                    raise ValueError('Wrong output currency or holdout length')
                run['weekly_simulated_costs'] = costs
                run['formula_validation'] = validate_order(output, costs)
                run['validation_errors'].extend(run['formula_validation']['errors'])
                for key in ('stockout_detection','point_accuracy','calibration','horizon_model_support',
                            'cumulative_protection_period','matched_empirical_baseline','sku_level_comparison'):
                    if key in metrics:
                        run[key] = metrics[key]
            except Exception as exc:
                run['validation_errors'].append(f'{type(exc).__name__}: {exc}')
        for artifact, key in ((output,'output_sha256'), (metrics_path,'metrics_sha256')):
            if artifact.exists():
                run[key] = digest(artifact)
        run['validation_success'] = not run['validation_errors']
        runs.append(run)
        manifest_path.write_text(json.dumps(manifest, indent=2))
        print(json.dumps({'stress_variant':phase,'return_code':run['return_code'],
                          'validation_success':run['validation_success'],
                          'weekly_simulated_costs':run.get('weekly_simulated_costs')}), flush=True)
        if not run['validation_success']:
            raise RuntimeError(f'Stress variant {phase} failed; stopping before another model run')
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-root', type=Path, default=ROOT/'output/retest_20261205')
    parser.add_argument('--run', action='store_true', help='Run both frozen real models sequentially after generation')
    parser.add_argument('--checkpoint', type=Path, default=ROOT/'models/tabicl-regressor-v2-20260212.ckpt')
    parser.add_argument('--max-rss-mib', type=int, default=1400)
    parser.add_argument('--min-free-mib', type=int, default=250)
    args = parser.parse_args(argv)
    generated = generate_stress_case(args.study_root)
    print(json.dumps(generated, indent=2), flush=True)
    if args.run:
        return run_frozen_models(args.study_root, generated, args.checkpoint, args.max_rss_mib, args.min_free_mib)
    return generated


if __name__ == '__main__':
    main()
