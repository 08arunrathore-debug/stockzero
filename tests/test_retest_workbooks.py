import importlib.util
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import openpyxl


spec = importlib.util.spec_from_file_location('retest_workbooks', Path(__file__).resolve().parents[1] / 'tools/retest_workbooks.py')
retest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retest)


class PurchaseOrderAuditTest(unittest.TestCase):
    def make_order(self, path, inventory_position):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Purchase_Order'
        ws.append(['SKU', 'Lead', 'CR', 'Median', 'Target', 'Onhand', 'Order', 'Cost', 'Total'] +
                  (['Open', 'Backlog'] if inventory_position else []))
        formula = '=MAX(0,ROUNDUP(E2-F2-J2+K2,0))' if inventory_position else '=MAX(0,ROUNDUP(E2-F2,0))'
        ws.append(['A', 2, .9, 8, 12.1, 5, formula, 2.5, '=G2*H2'] + ([3, 1] if inventory_position else []))
        wb.save(path)

    def test_current_and_historical_inventory_formulas(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'order.xlsx'
            for inventory_position, total in ((False, 20.0), (True, 15.0)):
                self.make_order(path, inventory_position)
                result = retest.validate_order(path)
                self.assertEqual(result['errors'], [])
                self.assertEqual(result['formula_count'], 2)
                self.assertEqual(result['independently_computed_purchase_total'], total)

    def test_incorrect_reference_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'order.xlsx'
            self.make_order(path, True)
            wb = openpyxl.load_workbook(path)
            wb['Purchase_Order']['G2'] = '=MAX(0,ROUNDUP(E3-F3-J3+K3,0))'
            wb.save(path)
            self.assertIn('unexpected order formula', retest.validate_order(path)['errors'][0])

    def test_nonfinite_operand_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'order.xlsx'
            self.make_order(path, True)
            wb = openpyxl.load_workbook(path)
            wb['Purchase_Order']['H2'] = 'unknown'
            wb.save(path)
            self.assertIn('nonnumeric quantity/cost', retest.validate_order(path)['errors'][0])


class RetestRunnerTest(unittest.TestCase):
    make_order = PurchaseOrderAuditTest.make_order

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.study = self.root / 'study'
        self.study.mkdir()
        self.engine = self.root / 'engine.py'
        self.engine.write_text('# A stub that is never executed by these tests.\n')
        self.checkpoint = self.root / 'model.ckpt'
        self.checkpoint.write_bytes(b'checkpoint')
        self.paths = ['data/a.xlsx', 'data/b.xlsx']
        for name in self.paths:
            path = self.study / 'inputs_original' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        (self.study / 'inventory.json').write_text(json.dumps([
            {'path': name, 'classification': 'canonical_input'} for name in self.paths]))
        self.argv = ['--phase', 'test', '--study-root', str(self.study),
                     '--engine', str(self.engine), '--checkpoint', str(self.checkpoint)]
        self.root_patch = patch.object(retest, 'ROOT', self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.versions = patch.object(retest.metadata, 'version', return_value='1.0')
        self.versions.start()
        self.addCleanup(self.versions.stop)
        self.memory = patch.object(retest.psutil, 'virtual_memory',
                                   return_value=SimpleNamespace(available=4 * 1024**3))
        self.memory.start()
        self.addCleanup(self.memory.stop)

    def successful_monitor(self, command, log_path, *_):
        output = Path(command[command.index('--output') + 1])
        self.make_order(output, True)
        wb = openpyxl.load_workbook(output)
        ws = wb.create_sheet('Backtest_Detail')
        ws.append([f'col{i}' for i in range(13)])
        ws.append([0] * 9 + [1, 0, 2, 0])
        wb.save(output)
        metrics = {'currency': 'USD', 'holdout_weeks': 8,
                   'model_scaling': command[command.index('--model-scaling') + 1] if '--model-scaling' in command else 'none',
                   'selected_policy': {'policy': command[command.index('--order-policy') + 1] if '--order-policy' in command else 'model'},
                   'weekly_simulated_costs': dict(zip(retest.COST_KEYS, (4.0, 1.0, 2.0)))}
        output.with_name(output.stem + '_metrics.json').write_text(json.dumps(metrics))
        log_path.write_text('Completed fake engine run.\n')
        return {'return_code': 0, 'peak_rss_mib': 10.0, 'wall_seconds': .1,
                'stopped_reason': None}

    def manifest(self):
        return json.loads((self.study / 'test/runs.json').read_text())

    def test_resume_requires_full_identity_and_both_intact_artifacts(self):
        with patch.object(retest, 'monitor', side_effect=self.successful_monitor):
            retest.main(self.argv)
        saved = self.manifest()['runs'][0]
        identity = {key: saved[key] for key in
                    ('input_sha256', 'code_sha256', 'checkpoint_sha256', 'run_config',
                     'ground_truth_sha256', 'scoring_basis')}
        output = self.root / saved['output']
        metrics = output.with_name(output.stem + '_metrics.json')
        self.assertTrue(retest.can_resume(saved, identity, output, metrics))
        for key, value in (('estimators', 8), ('packages', {'torch': 'different'}),
                           ('model_scaling', 'origin'), ('order_policy', 'prior')):
            changed = copy.deepcopy(identity)
            changed['run_config'][key] = value
            self.assertFalse(retest.can_resume(saved, changed, output, metrics))
        changed = dict(identity, ground_truth_sha256='new-sidecar-hash')
        self.assertFalse(retest.can_resume(saved, changed, output, metrics))
        invalid = dict(saved, validation_success=False)
        self.assertFalse(retest.can_resume(invalid, identity, output, metrics))
        incomplete = {k: v for k, v in saved.items() if k != 'ground_truth_sha256'}
        self.assertFalse(retest.can_resume(incomplete, identity, output, metrics))
        original_output = output.read_bytes()
        output.write_bytes(b'corrupt workbook')
        self.assertFalse(retest.can_resume(saved, identity, output, metrics))
        output.write_bytes(original_output)
        metrics.write_text('{}')
        self.assertFalse(retest.can_resume(saved, identity, output, metrics))
        metrics.unlink()
        self.assertFalse(retest.can_resume(saved, identity, output, metrics))

    def test_focus_rerun_preserves_other_entries_and_resume_skips_valid_outputs(self):
        with patch.object(retest, 'monitor', side_effect=self.successful_monitor):
            retest.main(self.argv)
        original = self.manifest()['runs']
        with patch.object(retest, 'monitor') as monitor:
            retest.main(self.argv + ['--resume'])
            monitor.assert_not_called()
        with patch.object(retest, 'monitor', side_effect=self.successful_monitor) as monitor:
            retest.main(self.argv + ['--only', 'data/a.xlsx', '--estimators', '8'])
            self.assertEqual(monitor.call_count, 1)
        saved = self.manifest()['runs']
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[1], original[1])
        self.assertEqual(saved[0]['run_config']['estimators'], 8)

    def test_scaling_and_policy_are_passed_recorded_and_mismatches_rejected(self):
        options = self.argv + ['--model-scaling','origin','--order-policy','prior']
        with patch.object(retest, 'monitor', side_effect=self.successful_monitor):
            retest.main(options)
        for row in self.manifest()['runs']:
            self.assertEqual(row['run_config']['model_scaling'], 'origin')
            self.assertEqual(row['run_config']['order_policy'], 'prior')
        def wrong_configuration(command, log_path, *limits):
            result = self.successful_monitor(command, log_path, *limits)
            output = Path(command[command.index('--output')+1])
            path = output.with_name(output.stem+'_metrics.json')
            metrics = json.loads(path.read_text())
            metrics['model_scaling'] = 'none'
            path.write_text(json.dumps(metrics))
            return result
        with patch.object(retest, 'monitor', side_effect=wrong_configuration):
            with self.assertRaisesRegex(SystemExit, '2 run\\(s\\) failed'):
                retest.main(options)
        self.assertTrue(all('scaling or order policy' in row['validation_errors'][0]
                            for row in self.manifest()['runs']))

    def test_legacy_engine_defaults_remain_reproducible(self):
        def legacy_monitor(command, log_path, *limits):
            self.assertNotIn('--model-scaling', command)
            self.assertNotIn('--order-policy', command)
            result = self.successful_monitor(command, log_path, *limits)
            output = Path(command[command.index('--output')+1])
            path = output.with_name(output.stem+'_metrics.json')
            metrics = json.loads(path.read_text())
            metrics.pop('model_scaling')
            metrics.pop('selected_policy')
            path.write_text(json.dumps(metrics))
            return result
        with patch.object(retest, 'monitor', side_effect=legacy_monitor):
            retest.main(self.argv)
        self.assertTrue(all(row['validation_success'] for row in self.manifest()['runs']))

    def test_basis_depends_on_sidecar_and_changed_sidecar_forces_rerun(self):
        truth = self.study / 'inputs_original/data/a_ground_truth.csv'
        truth.write_text('first ground truth')
        with patch.object(retest, 'monitor', side_effect=self.successful_monitor):
            retest.main(self.argv)
        first, second = self.manifest()['runs']
        self.assertEqual(first['date_format'], 'auto')
        self.assertEqual(first['scoring_basis'], 'synthetic true demand')
        self.assertEqual(first['ground_truth_sha256'], retest.digest(truth))
        self.assertEqual(second['scoring_basis'], 'observed sales')
        truth.write_text('different ground truth')
        with patch.object(retest, 'monitor', side_effect=self.successful_monitor) as monitor:
            retest.main(self.argv + ['--resume'])
            self.assertEqual(monitor.call_count, 1)
        truth.unlink()
        with patch.object(retest, 'monitor', side_effect=self.successful_monitor) as monitor:
            retest.main(self.argv + ['--resume'])
            self.assertEqual(monitor.call_count, 1)
        self.assertEqual(self.manifest()['runs'][0]['scoring_basis'], 'observed sales')

    def test_missing_metrics_and_formula_errors_fail_but_later_inputs_run(self):
        with patch.object(retest, 'monitor', side_effect=self.successful_monitor):
            retest.main(self.argv)

        def invalid_monitor(command, log_path, *limits):
            output = Path(command[command.index('--output') + 1])
            metrics = output.with_name(output.stem + '_metrics.json')
            # Old successful artifacts must not survive into the next run.
            self.assertFalse(output.exists())
            self.assertFalse(metrics.exists())
            result = self.successful_monitor(command, log_path, *limits)
            if 'data__a_po' in output.stem:
                metrics.unlink()
            else:
                wb = openpyxl.load_workbook(output)
                wb['Purchase_Order']['G2'] = '=E3-F3'
                wb.save(output)
            return result

        with patch.object(retest, 'monitor', side_effect=invalid_monitor) as monitor:
            with self.assertRaisesRegex(SystemExit, '2 run\\(s\\) failed'):
                retest.main(self.argv)
            self.assertEqual(monitor.call_count, 2)
        first, second = self.manifest()['runs']
        self.assertEqual(first['return_code'], 0)
        self.assertFalse(first['validation_success'])
        self.assertIn('Missing artifact:', first['validation_errors'][0])
        self.assertFalse(second['validation_success'])
        self.assertIn('unexpected order formula', second['validation_errors'][0])


if __name__ == '__main__':
    unittest.main()
