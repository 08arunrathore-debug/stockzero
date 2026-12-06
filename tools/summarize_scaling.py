"""Summarize the frozen paired scaling experiment without fitting a model.

Historical figures are context; fresh RAW versus ORIGIN_SCALED is the paired
comparison. Currency totals sum scenario losses, including overlapping public
data windows, and cannot be interpreted as operating profit or unique savings.
"""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.evaluate_causal_scaling import METHODS, artifacts, digest, quantile_summary, validate_artifacts
from tools.summarize_retests import MODEL_COST, dataset_group

ALPHAS = [.001, .005, .01, .02, .03, .05, .1, .15, .2, .25, .3, .4,
          .5, .6, .7, .75, .8, .85, .9, .95, .97, .98, .99, .995, .999]


def _path(value):
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def _close(left, right, label):
    if left is None or right is None:
        if left is not None or right is not None:
            raise ValueError(f'{label} does not reconcile')
    elif (not isinstance(left, (int, float)) or isinstance(left, bool)
          or not math.isfinite(left) or not math.isclose(left, right, abs_tol=1e-7, rel_tol=1e-9)):
        raise ValueError(f'{label} does not reconcile')


def validated_report(run, manifest):
    """Verify recorded artifact hashes, runner balances and quantile summaries."""
    if run.get('return_code') != 0 or run.get('validation_success') is not True:
        raise ValueError(f'Experiment run did not pass: {run.get("workbook")}')
    identity = run['identity']
    if (identity.get('code_sha256') != manifest['code_sha256']
            or identity.get('run_config') != manifest['run_config']
            or identity.get('group') != run['group']):
        raise ValueError('Run identity differs from the frozen experiment')
    if digest(_path(run['input'])) != identity['input_sha256']:
        raise ValueError('Input workbook hash changed')
    truth = run.get('ground_truth')
    if (truth is None) != (identity.get('ground_truth_sha256') is None):
        raise ValueError('Ground-truth provenance is incomplete')
    if truth and digest(_path(truth['path'])) != identity.get('ground_truth_sha256'):
        raise ValueError('Ground-truth artifact hash changed')
    destination = _path(run['output_dir'])
    for path in artifacts(destination):
        if not path.is_file() or run.get('artifact_sha256', {}).get(path.name) != digest(path):
            raise ValueError(f'Experiment artifact hash mismatch: {path}')
    report = validate_artifacts(destination, identity)
    for key in ('workbook', 'group'):
        if report.get(key) != run[key]:
            raise ValueError(f'Result {key} differs from manifest')
    for key in ('currency', 'scoring_basis'):
        if report.get(key) != identity[key]:
            raise ValueError(f'Result {key} differs from run identity')
    q_columns = [f'Q{alpha:g}' for alpha in ALPHAS]
    for method in METHODS:
        detail = pd.read_csv(destination / f'{method}_forecasts.csv', dtype={'sku': str})
        if [c for c in detail if c.startswith('Q')] != q_columns:
            raise ValueError('Saved quantile grid differs from the frozen grid')
        quantiles = detail[q_columns].to_numpy(float)
        ratio = detail.critical_ratio.to_numpy(float)
        if not np.isfinite(ratio).all() or (ratio < 0).any() or (ratio > 1).any():
            raise ValueError('Critical ratios must be finite probabilities')
        expected = np.array([0. if r == 0 else np.interp(r, ALPHAS, q)
                             for r, q in zip(ratio, quantiles)])
        np.testing.assert_allclose(detail.selected_target, expected, rtol=1e-9, atol=1e-7,
                                   err_msg='Targets do not match the saved probability quantiles')
        calculated = quantile_summary(detail.scoring_demand.to_numpy(float), quantiles, ALPHAS)
        for key, value in calculated['point_accuracy'].items():
            _close(report['methods'][method]['point_accuracy'][key], value, f'{method} {key}')
        for alpha, values in calculated['calibration'].items():
            for key, value in values.items():
                _close(report['methods'][method]['calibration'][alpha][key], value,
                       f'{method} Q{alpha} {key}')
    return report


def historical_context(original_study):
    """Read prior validated model costs; never treat repriced figures as paired."""
    path = Path(original_study) / 'revised_all/runs.json'
    if not path.is_file():
        return {}
    result = {}
    for run in json.loads(path.read_text()).get('runs', []):
        if run.get('validation_success') is not True or run.get('return_code') != 0:
            continue
        output = _path(run['output'])
        metrics = output.with_name(output.stem + '_metrics.json')
        if (not output.is_file() or not metrics.is_file()
                or digest(output) != run.get('output_sha256')
                or digest(metrics) != run.get('metrics_sha256')):
            raise ValueError(f'Historical result artifact changed: {run["workbook"]}')
        saved = json.loads(metrics.read_text())
        cost = saved['weekly_simulated_costs'][MODEL_COST]
        if not math.isfinite(cost) or cost < 0:
            raise ValueError('Invalid historical model cost')
        result[run['workbook']] = {'cost': cost, 'currency': saved['currency'],
            'input_sha256': run['input_sha256'], 'checkpoint_sha256': run['checkpoint_sha256']}
    return result


def scenario_row(run, report, historical=None):
    raw, scaled = (report['methods'][name] for name in METHODS)
    row = {'workbook': run['workbook'], 'cohort': run['group'],
        'dataset': dataset_group(run['workbook']) if run['group'] == 'reused16' else 'M5 reserved (20 SKUs)',
        'currency': report['currency'], 'rows': report['rows'], 'scoring_basis': report['scoring_basis'],
        'historical_model_cost': None, 'historical_same_input_and_checkpoint': None,
        'historical_note': 'No earlier result for this exact workbook.',
        'raw_cost': raw['target_cost']['cost'], 'scaled_cost': scaled['target_cost']['cost'],
        'normal_cost': report['baselines']['four_week_normal']['cost'],
        'empirical_cost': report['baselines']['matched_empirical']['cost'],
        'empirical_rows': report['baselines']['matched_empirical']['rows'],
        'raw_cost_on_empirical_rows': raw['matched_empirical_rows_cost']['cost'],
        'scaled_cost_on_empirical_rows': scaled['matched_empirical_rows_cost']['cost'],
        'raw_median_mae': raw['point_accuracy']['mae'], 'scaled_median_mae': scaled['point_accuracy']['mae'],
        'raw_shortage_cost': raw['target_cost']['shortage_cost'], 'raw_holding_cost': raw['target_cost']['holding_cost'],
        'scaled_shortage_cost': scaled['target_cost']['shortage_cost'], 'scaled_holding_cost': scaled['target_cost']['holding_cost'],
        'raw_requested_quantile_coverage': raw['target_cost']['coverage'],
        'scaled_requested_quantile_coverage': scaled['target_cost']['coverage'],
        'raw_p95_coverage': raw['calibration']['0.95']['coverage'],
        'scaled_p95_coverage': scaled['calibration']['0.95']['coverage'],
        'raw_p99_coverage': raw['calibration']['0.99']['coverage'],
        'scaled_p99_coverage': scaled['calibration']['0.99']['coverage'],
        'raw_p99_pinball_loss': raw['calibration']['0.99']['mean_pinball_loss'],
        'scaled_p99_pinball_loss': scaled['calibration']['0.99']['mean_pinball_loss'],
        'wall_seconds': run.get('wall_seconds'), 'peak_rss_mib': run.get('peak_rss_mib'),
        'artifact_validation': 'passed'}
    if historical:
        if historical['currency'] != report['currency']:
            raise ValueError('Historical comparison currency differs')
        same = (historical['input_sha256'] == run['identity']['input_sha256']
                and historical['checkpoint_sha256'] == run['identity']['checkpoint_sha256'])
        row.update(historical_model_cost=historical['cost'], historical_same_input_and_checkpoint=same,
                   historical_note='Context only: source code/configuration differs; fresh RAW is the paired control.' if same
                   else 'Context only: historical workbook/economics or checkpoint differs; do not interpret as a model-only comparison.')
    return row


def aggregate(rows, keys):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[key] for key in keys)].append(row)
    result = []
    for identity, values in sorted(groups.items()):
        result.append({**dict(zip(keys, identity)), 'cases': len(values),
            **{name: math.fsum(row[name] for row in values)
               for name in ('raw_cost','scaled_cost','normal_cost','empirical_cost',
                            'raw_cost_on_empirical_rows','scaled_cost_on_empirical_rows')},
            'scaled_wins_vs_raw': sum(row['scaled_cost'] < row['raw_cost'] for row in values),
            'scaled_wins_vs_normal': sum(row['scaled_cost'] < row['normal_cost'] for row in values),
            'scaled_wins_vs_empirical': sum(row['scaled_cost_on_empirical_rows'] < row['empirical_cost'] for row in values),
            'raw_wins_vs_normal': sum(row['raw_cost'] < row['normal_cost'] for row in values),
            'raw_wins_vs_empirical': sum(row['raw_cost_on_empirical_rows'] < row['empirical_cost'] for row in values)})
    return result


def weekly_gate(rows, protocol, complete):
    gate = protocol['default_activation_gate']
    reserved = [row for row in rows if row['cohort'] == 'reserved6']
    currencies = {row['currency'] for row in reserved}
    if len(currencies) > 1:
        raise ValueError('Reserved total-cost gate cannot aggregate different currencies')
    wins = sum(row['scaled_cost'] < row['raw_cost'] for row in reserved)
    raw = math.fsum(row['raw_cost'] for row in reserved)
    scaled = math.fsum(row['scaled_cost'] for row in reserved)
    unbounded = any(row['raw_cost'] == 0 and row['scaled_cost'] > 0 for row in reserved)
    increases = [(row['scaled_cost'] - row['raw_cost']) / row['raw_cost']
                 for row in reserved if row['raw_cost'] > 0]
    worst = None if unbounded else max([0., *increases])
    checks = {'reserved_count': len(reserved) == gate['reserved_cases'],
        'strict_cost_wins': wins >= gate['reserved_strict_cost_wins_minimum'],
        'reserved_total_below_raw': scaled < raw,
        'worst_relative_increase': not unbounded and worst <= gate['worst_reserved_relative_cost_increase_maximum'],
        'quantile_integrity': True}
    state = ('passed' if all(checks.values()) else 'failed') if complete else 'not_evaluated_incomplete'
    return {'weekly_state': state, 'checks': checks, 'reserved_strict_cost_wins': wins,
        'reserved_cases': len(reserved), 'currency': next(iter(currencies), None),
        'reserved_raw_total': raw, 'reserved_scaled_total': scaled,
        'worst_reserved_relative_cost_increase': worst, 'relative_increase_unbounded': unbounded,
        'formula_integration': 'unknown', 'full_horizon_integration': 'unknown',
        'default_activation': 'pending_formula_and_full_horizon_integration' if state == 'passed'
                             else 'failed_weekly_gate' if state == 'failed' else 'not_evaluated_incomplete',
        'note': 'Weekly results alone cannot authorize default activation or establish purchase-order profit. The predeclared formula/full-horizon integration checks remain pending.'}


def summarize(study, original_study, phase='weekly_scaling', allow_partial=False):
    study, original_study = Path(study).resolve(), Path(original_study).resolve()
    manifest = json.loads((study / phase / 'runs.json').read_text())
    protocol_path = study / 'EXPERIMENT_PROTOCOL.json'
    protocol = json.loads(protocol_path.read_text())
    if protocol != manifest['experiment']:
        raise ValueError('Protocol differs from the frozen experiment declaration')
    identifiers = [run['workbook'] for run in manifest['runs']]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError('Duplicate workbook scenarios in experiment manifest')
    counts = {group: sum(run['group'] == group for run in manifest['runs'])
              for group in ('reused16', 'reserved6')}
    if any(run['group'] not in counts for run in manifest['runs']):
        raise ValueError('Unexpected experiment cohort')
    expected = {'reused16': protocol['reused_cases'], 'reserved6': protocol['default_activation_gate']['reserved_cases']}
    names = {Path(run['workbook']).stem for run in manifest['runs'] if run['group'] == 'reserved6'}
    expected_names = set(protocol['reserved_case_names'])
    if not names <= expected_names or any(counts[key] > expected[key] for key in counts):
        raise ValueError('Scenario identities/counts differ from the predeclared cohorts')
    complete = counts == expected and names == expected_names
    if not complete and not allow_partial:
        raise ValueError(f'Complete experiment requires {expected}; found {counts}. Use --allow-partial only for an explicitly partial report.')
    historical = historical_context(original_study)
    rows = []
    for run in manifest['runs']:
        if run['identity'].get('experiment_sha256') != digest(protocol_path):
            raise ValueError('Run protocol hash differs from the declaration')
        report = validated_report(run, manifest)
        rows.append(scenario_row(run, report, historical.get(run['workbook'])))
    rows.sort(key=lambda row: (row['cohort'], row['currency'], row['workbook']))
    summary = {'status': 'complete' if complete else 'partial_explicitly_requested',
        'scenario_counts': counts, 'expected_counts': expected,
        'group_results': aggregate(rows, ('cohort','dataset','currency')),
        'currency_totals': aggregate(rows, ('currency',)),
        'cohort_currency_totals': aggregate(rows, ('cohort','currency')),
        'gate': weekly_gate(rows, protocol, complete),
        'protocol_sha256': digest(protocol_path), 'manifest_sha256': digest(study / phase / 'runs.json'),
        'note': 'All figures are simulated one-week target losses. Totals keep currencies separate but include overlapping public-data windows; these are not independent businesses, operational profit, or realized savings.',
        'scenarios': rows}
    destination = study / phase
    if rows:
        with (destination / 'summary.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
    (destination / 'summary.json').write_text(json.dumps(summary, indent=2, allow_nan=False))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-root', type=Path, default=ROOT / 'output/improvement_20261206')
    parser.add_argument('--original-study', type=Path, default=ROOT / 'output/retest_20261205')
    parser.add_argument('--phase', default='weekly_scaling')
    parser.add_argument('--allow-partial', action='store_true')
    args = parser.parse_args(argv)
    result = summarize(args.study_root, args.original_study, args.phase, args.allow_partial)
    print(json.dumps({key: result[key] for key in ('status','scenario_counts','gate')}, indent=2))


if __name__ == '__main__':
    main()
