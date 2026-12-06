import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

import openpyxl

spec = importlib.util.spec_from_file_location('summarize_retests',
    Path(__file__).resolve().parents[1]/'tools/summarize_retests.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class RetestSummaryTests(unittest.TestCase):
    def manifest(self, root, phase, runs):
        path = root/phase/'runs.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {'phase':phase, 'checkpoint_sha256':'checkpoint', 'packages':{'tabicl':'pinned'},
                'estimators':4, 'cache':False, 'threads':1, 'runs':runs}
        path.write_text(json.dumps(data))

    def run_record(self, root, phase, workbook, cost=100., currency='USD', input_hash='same',
                   sku='A', actual=10., forecast=9.):
        output = root/phase/(workbook.replace('/', '__')+'_po.xlsx')
        output.parent.mkdir(parents=True, exist_ok=True)
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = 'Backtest_Detail'
        sheet.append(['SKU', 'Week', 'Scoring Demand', 'Model Median'])
        sheet.append([sku, '2024-01-01', actual, forecast])
        book.save(output)
        output.with_name(output.stem+'_metrics.json').write_text(json.dumps({
            'matched_empirical_baseline':{'rows':1, 'cost':90., 'model_cost_same_rows':cost},
            'purchase_order_policy':{'review_period_weeks':1}}))
        return {'workbook':workbook, 'return_code':0, 'validation_success':True,
                'currency':currency, 'input_sha256':input_hash, 'checkpoint_sha256':'checkpoint',
                'weekly_simulated_costs':{mod.MODEL_COST:cost, mod.NORMAL_COST:110.},
                'output':str(output), 'wall_seconds':2., 'peak_rss_mib':20.,
                'formula_validation':{'errors':[], 'formula_count':2, 'sku_count':1,
                    'backtest_reconciliation':{'rows':1}}}

    def test_failure_or_unknown_validation_never_becomes_a_known_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = 'data/messy_sales_export.xlsx'
            old = self.run_record(root, 'baseline', workbook)
            old.pop('validation_success')
            old.pop('formula_validation')
            revised = self.run_record(root, 'revised_all', workbook, cost=0.)
            revised['return_code'] = 1
            self.manifest(root, 'baseline', [old])
            self.manifest(root, 'revised_all', [revised])
            row, = mod.summarize(root)
        self.assertEqual(row['original_status'], 'unknown')
        self.assertEqual(row['revised_status'], 'failed')
        self.assertIsNone(row['original_model_cost'])
        self.assertIsNone(row['revised_model_cost'])
        self.assertIsNone(row['revised_minus_old_same_economics_pct'])
        self.assertIsNone(row['revised_matched_empirical_cost'])

    def test_legacy_baseline_requires_explicit_successful_formula_evidence(self):
        record = {'return_code':0, 'weekly_simulated_costs':{mod.MODEL_COST:1., mod.NORMAL_COST:2.},
                  'formula_validation':{'errors':[], 'formula_count':2, 'sku_count':1,
                      'backtest_reconciliation':{'rows':8}}}
        self.assertEqual(mod.run_status(record), 'passed_legacy_formula_validation')
        record['formula_validation']['errors'] = ['bad reference']
        self.assertEqual(mod.run_status(record), 'unknown')
        record['formula_validation']['errors'] = []
        record['formula_validation']['backtest_reconciliation'] = None
        self.assertEqual(mod.run_status(record), 'unknown')

    def test_uci_uses_old_code_on_same_corrected_economics(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = 'data/uci_window_00.xlsx'
            original = self.run_record(root, 'baseline', workbook, cost=40., currency='GBP', input_hash='original')
            control = self.run_record(root, 'precision_only', workbook, cost=200., currency='GBP', input_hash='corrected')
            revised = self.run_record(root, 'revised_all', workbook, cost=100., currency='GBP', input_hash='corrected')
            self.manifest(root, 'baseline', [original])
            self.manifest(root, 'revised_all', [revised])
            missing, = mod.summarize(root)
            self.assertEqual(missing['original_model_cost'], 40.)
            self.assertIsNone(missing['old_model_cost_same_economics'])
            self.assertIsNone(missing['revised_minus_old_same_economics_pct'])
            self.manifest(root, 'precision_only', [control])
            row, = mod.summarize(root)
        self.assertTrue(row['same_economics_comparable'])
        self.assertEqual(row['old_model_cost_same_economics'], 200.)
        self.assertEqual(row['revised_minus_old_same_economics_pct'], -50.)
        self.assertEqual(row['old_median_mae_same_economics'], 1.)
        self.assertEqual(row['revised_median_mae'], 1.)

    def test_different_input_or_scored_identity_blocks_delta(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = 'output/m5_expanded/CA_1_2016-02-22.xlsx'
            old = self.run_record(root, 'baseline', workbook, input_hash='old')
            revised = self.run_record(root, 'revised_all', workbook, input_hash='new')
            self.manifest(root, 'baseline', [old])
            self.manifest(root, 'revised_all', [revised])
            row, = mod.summarize(root)
            self.assertFalse(row['same_economics_comparable'])
            self.assertIsNone(row['revised_minus_old_same_economics_pct'])
            old['input_sha256'] = 'new'
            self.manifest(root, 'baseline', [old])
            revised = self.run_record(root, 'revised_all', workbook, input_hash='new', sku='B')
            self.manifest(root, 'revised_all', [revised])
            row, = mod.summarize(root)
        self.assertFalse(row['same_economics_comparable'])
        self.assertIn('scored_rows_sha256', row['comparison_note'])

    def test_join_is_exact_path_and_groups_do_not_mix_currency_or_cohort(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = ['output/m5_expanded/same.xlsx', 'outputs/stockzero_regional_samples/same.xlsx']
            old = [self.run_record(root, 'baseline', path) for path in paths]
            revised = [self.run_record(root, 'revised_all', path, cost=80.) for path in paths]
            self.manifest(root, 'baseline', old)
            self.manifest(root, 'revised_all', revised)
            rows = mod.summarize(root)
        self.assertEqual({row['workbook'] for row in rows}, set(paths))
        groups = mod.group_summaries(rows)
        self.assertEqual(len(groups), 2)
        clone = dict(rows[0], currency='GBP')
        groups = mod.group_summaries([rows[0], clone])
        self.assertEqual(len(groups), 2)
        self.assertEqual({group['currency'] for group in groups}, {'GBP', 'USD'})
        self.assertTrue(all(group['scenarios'] == 1 for group in groups))
        self.assertTrue(all(not any('total_cost' in key or 'sum_cost' in key for key in group)
                            for group in groups))

    def test_duplicate_manifest_identifier_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.manifest(root, 'baseline', [{'workbook':'A.xlsx'}, {'workbook':'A.xlsx'}])
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                mod.summarize(root)


if __name__ == '__main__':
    unittest.main()
