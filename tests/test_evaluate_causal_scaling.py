import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from tools import evaluate_causal_scaling as experiment


ALPHAS = [.001, .005, .01, .02, .03, .05, .1, .15, .2, .25, .3, .4,
          .5, .6, .7, .75, .8, .85, .9, .95, .97, .98, .99, .995, .999]


class CausalScalingExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def test_input_overlay_priority_and_reserved_cohort_stay_separate(self):
        old, new = self.root / 'old', self.root / 'new'
        self.write(old / 'inventory.json', json.dumps([
            {'path': 'data/A.xlsx', 'classification': 'canonical_input'},
            {'path': 'data/B.xlsx', 'classification': 'canonical_input'},
            {'path': 'data/C.xlsx', 'classification': 'canonical_input'},
            {'path': 'data/po.xlsx', 'classification': 'generated_purchase_order'},
        ]))
        self.write(old / 'inputs_original/data/A.xlsx', 'original A')
        self.write(old / 'inputs_corrected/data/A.xlsx', 'old corrected A')
        self.write(new / 'inputs_corrected/data/A.xlsx', 'new corrected A')
        self.write(old / 'inputs_original/data/B.xlsx', 'original B')
        self.write(old / 'inputs_corrected/data/B.xlsx', 'corrected B')
        self.write(old / 'inputs_original/data/C.xlsx', 'original C')
        self.write(new / 'reserved_inputs/R.xlsx', 'reserved')
        entries = experiment.collect_inputs(new, old)
        self.assertEqual([item['group'] for item in entries], ['reused16'] * 3 + ['reserved6'])
        self.assertEqual([item['path'].read_text() for item in entries],
                         ['new corrected A', 'corrected B', 'original C', 'reserved'])
        self.assertNotIn('data/po.xlsx', [item['workbook'] for item in entries])

    def test_code_is_frozen_once_and_tampering_is_rejected(self):
        source = self.root / 'source'
        engine = self.write(source / 'engine.py', 'import local_dependency\n')
        self.write(source / 'local_dependency.py', 'VALUE = 1\n')
        self.write(source / 'causal_model_scaling.py', 'VALUE = 2\n')
        harness = self.write(self.root / 'harness.py', '# frozen harness\n')
        study = self.root / 'study'
        directory, frozen = experiment.freeze_experiment_code(study, 'paired', engine, harness)
        self.assertIn('local_dependency.py', frozen['files'])
        self.assertIn('causal_model_scaling.py', frozen['files'])
        engine.write_text('CHANGED = True\n')
        repeated, same = experiment.freeze_experiment_code(study, 'paired', engine, harness)
        self.assertEqual(repeated, directory)
        self.assertEqual(same, frozen)
        self.assertEqual((directory / 'engine.py').read_text(), 'import local_dependency\n')
        (directory / 'local_dependency.py').write_text('VALUE = 999\n')
        with self.assertRaisesRegex(ValueError, 'Frozen experiment code changed'):
            experiment.freeze_experiment_code(study, 'paired', engine, harness)

    def test_truth_is_test_only_opt_in_and_preserves_string_skus(self):
        workbook = self.root / 'fixture.xlsx'
        test = pd.DataFrame({'sku': ['001', '002'],
                             'week_date': pd.to_datetime(['2020-01-06', '2020-01-06']),
                             'actual_units': [2., 3.]})
        truth = pd.DataFrame({'sku': ['001', '002'], 'week_date': ['2020-01-06'] * 2,
                              'true_demand': [20., 30.]})
        sidecar = workbook.with_name('fixture_ground_truth.csv')
        truth.to_csv(sidecar, index=False)
        observed, basis = experiment.evaluation_demand(test, workbook)
        np.testing.assert_array_equal(observed, [2., 3.])
        self.assertEqual(basis, 'observed sales')
        actual, basis = experiment.evaluation_demand(test, workbook, allow_ground_truth=True)
        np.testing.assert_array_equal(actual, [20., 30.])
        self.assertEqual(basis, 'synthetic true demand')
        for invalid in (truth.iloc[[0]], pd.concat([truth, truth.iloc[[0]]]),
                        truth.assign(true_demand=[20., np.inf]), truth.assign(true_demand=[20., -1.])):
            invalid.to_csv(sidecar, index=False)
            with self.subTest(invalid=repr(invalid)), self.assertRaises(ValueError):
                experiment.evaluation_demand(test, workbook, allow_ground_truth=True)
        sidecar.unlink()
        with self.assertRaisesRegex(ValueError, 'requires its ground-truth'):
            experiment.evaluation_demand(test, workbook, allow_ground_truth=True)

    def make_artifacts(self):
        destination = self.root / 'artifacts'
        destination.mkdir()
        identity = {'input_sha256': 'frozen', 'run_config': {'estimators': 4}}
        actual = np.array([10., 20.])
        cu, co = np.array([2., 2.]), np.array([.2, .2])
        normal, empirical = np.array([15., 15.]), np.array([13., 23.])
        report = {'identity': identity, 'rows': 2,
                  'baselines': {'four_week_normal': experiment.target_summary(actual, normal, cu, co),
                                'matched_empirical': experiment.target_summary(actual, empirical, cu, co)},
                  'methods': {}}
        for method, targets in (('RAW', [12., 25.]), ('ORIGIN_SCALED', [11., 24.])):
            target = np.array(targets)
            data = pd.DataFrame({'sku': ['A', 'B'], 'week': ['2020-01-06'] * 2,
                'recorded_sales': actual, 'scoring_demand': actual, 'stockout': False,
                'critical_ratio': cu / (cu + co), 'history_scale_52w': [5., 10.],
                'shortage_coefficient': cu, 'holding_coefficient': co,
                'selected_target': target, 'shortage_cost': np.maximum(0., actual - target) * cu,
                'holding_cost': np.maximum(0., target - actual) * co,
                'normal_target': normal, 'empirical_target': empirical})
            for alpha in ALPHAS:
                data[f'Q{alpha:g}'] = target * alpha
            data.to_csv(destination / f'{method}_forecasts.csv', index=False)
            report['methods'][method] = {'target_cost': experiment.target_summary(actual, target, cu, co)}
        (destination / 'metrics.json').write_text(json.dumps(report))
        return destination, identity

    def test_saved_forecasts_reconcile_and_resume_requires_complete_identity(self):
        destination, identity = self.make_artifacts()
        experiment.validate_artifacts(destination, identity)
        prior = {'identity': identity, 'return_code': 0, 'validation_success': True,
            'artifact_sha256': {path.name: experiment.digest(path) for path in experiment.artifacts(destination)}}
        self.assertTrue(experiment.can_resume(prior, identity, destination))
        self.assertFalse(experiment.can_resume(prior, {'input_sha256': 'changed'}, destination))
        self.assertFalse(experiment.can_resume({**prior, 'return_code': 1}, identity, destination))
        with (destination / 'RAW_forecasts.csv').open('a') as stream:
            stream.write('\n')
        self.assertFalse(experiment.can_resume(prior, identity, destination))

    def test_saved_cost_and_paired_input_corruption_are_detected(self):
        destination, identity = self.make_artifacts()
        path = destination / 'RAW_forecasts.csv'
        original = pd.read_csv(path)
        original.assign(holding_cost=[100., 200.]).to_csv(path, index=False)
        with self.assertRaises(AssertionError):
            experiment.validate_artifacts(destination, identity)
        original.assign(recorded_sales=[99., 20.]).to_csv(path, index=False)
        with self.assertRaises(AssertionError):
            experiment.validate_artifacts(destination, identity)

    def test_failed_child_persists_failure_and_preserves_unselected_runs(self):
        study, old = self.root / 'study', self.root / 'old'
        self.write(study / 'EXPERIMENT_PROTOCOL.json', json.dumps({'hypothesis': 'declared before fit'}))
        self.write(study / 'weekly_scaling/runs.json', json.dumps({'runs': [
            {'workbook': 'keep.xlsx', 'validation_success': True, 'identity': 'unchanged'}]}))
        workbook = self.write(self.root / 'input.xlsx', 'input')
        checkpoint = self.write(self.root / 'checkpoint.ckpt', 'weights')
        code = study / 'weekly_scaling_code'
        code.mkdir()
        fake_code = {'engine_file': 'engine.py', 'harness_file': 'tools/evaluate_causal_scaling.py', 'files': {}}
        item = {'workbook': 'fail.xlsx', 'group': 'reused16', 'path': workbook,
                'currency': 'USD', 'date_format': 'auto'}
        with patch.object(experiment, 'collect_inputs', return_value=[item]), \
             patch.object(experiment, 'freeze_experiment_code', return_value=(code, fake_code)), \
             patch.object(experiment, 'monitor', return_value={'return_code': 1, 'peak_rss_mib': 10.,
                          'wall_seconds': .1, 'stopped_reason': 'rss_limit'}):
            with self.assertRaisesRegex(SystemExit, 'failed experiment run'):
                experiment.main(['--study-root', str(study), '--original-study', str(old),
                                 '--checkpoint', str(checkpoint)])
        runs = json.loads((study / 'weekly_scaling/runs.json').read_text())['runs']
        self.assertEqual(runs[0], {'workbook': 'keep.xlsx', 'validation_success': True, 'identity': 'unchanged'})
        self.assertEqual(runs[1]['workbook'], 'fail.xlsx')
        self.assertFalse(runs[1]['validation_success'])
        self.assertEqual(runs[1]['stopped_reason'], 'rss_limit')


if __name__ == '__main__':
    unittest.main()
