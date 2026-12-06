import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from tools import evaluate_causal_scaling as runner
from tools import summarize_scaling as summary


class ScalingSummaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.study = Path(self.temporary.name) / 'study'
        self.old = Path(self.temporary.name) / 'old'
        (self.study / 'weekly_scaling').mkdir(parents=True)
        self.protocol = {'reused_cases': 16, 'reserved_case_names': [f'R{i}' for i in range(6)],
            'default_activation_gate': {'reserved_strict_cost_wins_minimum': 4,
                'reserved_cases': 6, 'reserved_total_cost_below_raw': True,
                'worst_reserved_relative_cost_increase_maximum': .1,
                'no_quantile_or_formula_integration_errors': True}}
        self.protocol_path = self.study / 'EXPERIMENT_PROTOCOL.json'
        self.protocol_path.write_text(json.dumps(self.protocol))
        self.manifest = {'experiment': self.protocol, 'code_sha256': {},
                         'run_config': {'estimators': 4}, 'runs': []}

    def add_run(self, name, cohort='reused16', currency='USD'):
        destination = self.study / 'weekly_scaling' / f'case{len(self.manifest["runs"])}'
        destination.mkdir()
        workbook = destination / 'input.xlsx'
        workbook.write_text('immutable input')
        identity = {'input_sha256': runner.digest(workbook), 'ground_truth_sha256': None,
            'checkpoint_sha256': 'fixed', 'code_sha256': {}, 'run_config': self.manifest['run_config'],
            'experiment_sha256': runner.digest(self.protocol_path), 'group': cohort,
            'currency': currency, 'scoring_basis': 'observed sales'}
        actual, cu, co = np.array([10., 20.]), np.array([2., 2.]), np.array([.2, .2])
        normal, empirical = np.array([15., 15.]), np.array([13., 23.])
        report = {'identity': identity, 'workbook': name, 'group': cohort, 'currency': currency,
            'scoring_basis': 'observed sales', 'rows': 2,
            'baselines': {'four_week_normal': runner.target_summary(actual, normal, cu, co),
                          'matched_empirical': runner.target_summary(actual, empirical, cu, co)},
            'methods': {}}
        for method, values in (('RAW', [12., 25.]), ('ORIGIN_SCALED', [11., 24.])):
            target = np.array(values)
            quantiles = np.repeat(target[:, None], len(summary.ALPHAS), axis=1)
            detail = pd.DataFrame({'sku': ['A', 'B'], 'week': ['2020-01-06'] * 2,
                'recorded_sales': actual, 'scoring_demand': actual, 'stockout': False,
                'critical_ratio': cu / (cu + co), 'history_scale_52w': [5., 10.],
                'shortage_coefficient': cu, 'holding_coefficient': co,
                'selected_target': target, 'shortage_cost': np.maximum(0, actual-target)*cu,
                'holding_cost': np.maximum(0, target-actual)*co,
                'normal_target': normal, 'empirical_target': empirical})
            for alpha in summary.ALPHAS:
                detail[f'Q{alpha:g}'] = target
            detail.to_csv(destination / f'{method}_forecasts.csv', index=False)
            report['methods'][method] = {
                **runner.quantile_summary(actual, quantiles, summary.ALPHAS),
                'target_cost': runner.target_summary(actual, target, cu, co),
                'matched_empirical_rows_cost': runner.target_summary(actual, target, cu, co)}
        (destination / 'metrics.json').write_text(json.dumps(report))
        run = {'return_code': 0, 'validation_success': True, 'workbook': name, 'group': cohort,
            'identity': identity, 'input': str(workbook), 'output_dir': str(destination),
            'ground_truth': None, 'wall_seconds': 1., 'peak_rss_mib': 10.,
            'artifact_sha256': {path.name: runner.digest(path) for path in runner.artifacts(destination)}}
        self.manifest['runs'].append(run)
        self.save()
        return run

    def save(self):
        (self.study / 'weekly_scaling/runs.json').write_text(json.dumps(self.manifest))

    def test_partial_is_explicit_and_currency_totals_stay_separate(self):
        self.add_run('data/uci_window_00.xlsx', currency='GBP')
        self.add_run('reserved_inputs/R0.xlsx', cohort='reserved6')
        with self.assertRaisesRegex(ValueError, 'Complete experiment'):
            summary.summarize(self.study, self.old)
        result = summary.summarize(self.study, self.old, allow_partial=True)
        self.assertEqual(result['status'], 'partial_explicitly_requested')
        self.assertEqual({row['currency'] for row in result['currency_totals']}, {'USD', 'GBP'})
        self.assertTrue(all(row['cases'] == 1 for row in result['currency_totals']))
        self.assertEqual(result['gate']['weekly_state'], 'not_evaluated_incomplete')
        self.assertEqual(result['gate']['formula_integration'], 'unknown')
        self.assertTrue((self.study / 'weekly_scaling/summary.csv').is_file())

    def test_hash_and_recomputed_metrics_detect_tampering(self):
        run = self.add_run('data/A.xlsx')
        path = Path(run['output_dir']) / 'RAW_forecasts.csv'
        original = path.read_text()
        path.write_text(original + '\n')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            summary.summarize(self.study, self.old, allow_partial=True)
        path.write_text(original)
        metrics = Path(run['output_dir']) / 'metrics.json'
        report = json.loads(metrics.read_text())
        report['methods']['RAW']['point_accuracy']['mae'] += 10
        metrics.write_text(json.dumps(report))
        run['artifact_sha256']['metrics.json'] = runner.digest(metrics)
        self.save()
        with self.assertRaisesRegex(ValueError, 'mae does not reconcile'):
            summary.summarize(self.study, self.old, allow_partial=True)

    def test_complete22_requires_named_cohorts_and_keeps_formula_gate_pending(self):
        for index in range(16):
            self.add_run(f'data/A{index}.xlsx')
        for index in range(6):
            self.add_run(f'reserved_inputs/R{index}.xlsx', cohort='reserved6')
        result = summary.summarize(self.study, self.old)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['scenario_counts'], {'reused16': 16, 'reserved6': 6})
        self.assertEqual(result['gate']['weekly_state'], 'passed')
        self.assertEqual(result['gate']['reserved_strict_cost_wins'], 6)
        self.assertEqual(result['gate']['default_activation'], 'pending_formula_and_full_horizon_integration')
        self.manifest['runs'][-1]['workbook'] = 'reserved_inputs/UNDECLARED.xlsx'
        self.save()
        with self.assertRaisesRegex(ValueError, 'predeclared'):
            summary.summarize(self.study, self.old)

    def test_reserved_worst_case_gate_cannot_be_hidden_by_total_improvement(self):
        rows = [{'cohort': 'reserved6', 'currency': 'USD', 'raw_cost': 10., 'scaled_cost': value}
                for value in (8., 8., 8., 8., 11.1, 11.1)]
        result = summary.weekly_gate(rows, self.protocol, complete=True)
        self.assertTrue(result['checks']['strict_cost_wins'])
        self.assertTrue(result['checks']['reserved_total_below_raw'])
        self.assertFalse(result['checks']['worst_relative_increase'])
        self.assertEqual(result['weekly_state'], 'failed')
        rows[-1]['raw_cost'] = 0.
        result = summary.weekly_gate(rows, self.protocol, complete=True)
        self.assertTrue(result['relative_increase_unbounded'])
        self.assertIsNone(result['worst_reserved_relative_cost_increase'])
        rows[-1]['currency'] = 'GBP'
        with self.assertRaisesRegex(ValueError, 'different currencies'):
            summary.weekly_gate(rows, self.protocol, complete=True)

    def test_historical_cost_is_labelled_context_when_inputs_differ(self):
        run = self.add_run('data/uci_window_00.xlsx', currency='GBP')
        report = summary.validated_report(run, self.manifest)
        row = summary.scenario_row(run, report, {'cost': 99., 'currency': 'GBP',
            'input_sha256': 'old rounded economics', 'checkpoint_sha256': 'fixed'})
        self.assertEqual(row['historical_model_cost'], 99.)
        self.assertFalse(row['historical_same_input_and_checkpoint'])
        self.assertIn('do not interpret', row['historical_note'])


if __name__ == '__main__':
    unittest.main()
