import importlib.util
import inspect
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np
import openpyxl
import pandas as pd

from causal_model_scaling import CausalScaledRegressor
from policy_selection import select_horizon_methods


spec = importlib.util.spec_from_file_location(
    'model_scaling_integration_engine', Path(__file__).resolve().parents[1] / '2_stockzero_engine.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


class RecordingRegressor:
    fits = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def fit(self, frame, target):
        RecordingRegressor.fits.append((frame.copy(deep=True), target.copy(deep=True)))
        # Constant-SKU fixtures let this fake learn the direct cumulative
        # horizon from transformed labels without reading any future demand.
        self.horizon = float(np.median(np.asarray(target) / frame.lag_1.to_numpy(float)))
        return self

    def predict(self, frame, output_type, alphas):
        return np.repeat((frame.lag_1.to_numpy(float) * self.horizon)[:, None], len(alphas), axis=1)


class ModelScalingIntegrationTests(unittest.TestCase):
    def setUp(self):
        RecordingRegressor.fits = []
        self.dates = pd.date_range('2023-01-02', periods=88, freq='7D')
        self.sales = pd.concat([pd.DataFrame({
            'week_date': self.dates, 'sku': sku, 'units_sold': units, 'stockout': False})
            for sku, units in (('A', 10.), ('B', 20.), ('C', 100.))], ignore_index=True)
        self.econ = pd.DataFrame([{'SKU': sku, 'Unit_Cost': 3.,
            'Unit_Margin_Stockout_Cost': 5., 'Weekly_Holding_Cost': .2,
            'Lead_Time_Weeks': 1, 'On_Hand_Stock': 0.} for sku in ('A', 'B', 'C')])
        self.fake_tabicl = {'tabicl': types.SimpleNamespace(TabICLRegressor=RecordingRegressor)}

    def workbook(self, directory):
        source = Path(directory) / 'sales.xlsx'
        with pd.ExcelWriter(source) as writer:
            self.sales.rename(columns={'week_date': 'Week_Date', 'sku': 'SKU_Code',
                'units_sold': 'Units_Sold', 'stockout': 'Stockout'}).to_excel(
                writer, sheet_name='Sales_Export', index=False)
            self.econ.to_excel(writer, sheet_name='SKU_Economics', index=False)
        return source

    def test_factory_wraps_only_explicit_origin_and_keeps_keyword_configuration(self):
        with patch.dict(sys.modules, self.fake_tabicl):
            raw = engine.make_demand_model(device='cpu', n_estimators=4)
            scaled = engine.make_demand_model('origin', device='cpu', n_estimators=4)
        self.assertIsInstance(raw, RecordingRegressor)
        self.assertIsInstance(scaled, CausalScaledRegressor)
        self.assertEqual(scaled.base_model.kwargs, raw.kwargs)
        self.assertEqual(inspect.signature(engine.run_stockzero).parameters['model_scaling'].default, 'none')
        with self.assertRaisesRegex(ValueError, 'Model scaling'):
            engine.make_demand_model('automatic')
        with self.assertRaisesRegex(ValueError, 'Model scaling'):
            engine.run_stockzero('does-not-exist.xlsx', model_scaling='invalid')

    def test_four_main_fit_paths_use_origin_metadata_and_restore_export_units(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = self.workbook(temporary)
            output = Path(temporary) / 'scaled.xlsx'
            with patch.dict(sys.modules, self.fake_tabicl):
                engine.run_stockzero(source, output_path=output, model_scaling='origin')
            self.assertEqual(len(RecordingRegressor.fits), 4)
            for frame, target in RecordingRegressor.fits:
                self.assertIn('log_history_scale', frame)
                self.assertNotIn('history_scale_52w', frame)
                self.assertTrue((frame.lag_1 < 1).all())
                self.assertTrue(np.isfinite(target).all())
            metrics = json.loads(output.with_name('scaled_metrics.json').read_text())
            self.assertEqual(metrics['model_scaling'], 'origin')
            self.assertIn('preceding 52 calendar weeks', metrics['model_scaling_rule'])
            self.assertEqual(metrics['purchase_order_policy']['status'], 'draft_unverified_inventory_timing')
            wb = openpyxl.load_workbook(output)
            rows = list(wb['Purchase_Order'].iter_rows(min_row=2, values_only=True))
            for index, (row, expected) in enumerate(zip(rows, (20., 40., 200.)), 2):
                self.assertAlmostEqual(row[4], expected)
                self.assertEqual(row[6], f'=MAX(0,ROUNDUP(E{index}-F{index}-J{index}+K{index},0))')
            summary = {row[0]: row[1] for row in wb['Backtest_Summary'].iter_rows(values_only=True)}
            self.assertEqual(summary['Model scaling'], 'origin')
            self.assertIn('unverified', summary['Order draft status'])
            wb.close()

    def test_default_preserves_raw_features_and_original_units(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = self.workbook(temporary)
            output = Path(temporary) / 'raw.xlsx'
            with patch.dict(sys.modules, self.fake_tabicl):
                engine.run_stockzero(source, output_path=output)
            self.assertEqual(len(RecordingRegressor.fits), 4)
            for frame, _ in RecordingRegressor.fits:
                self.assertNotIn('log_history_scale', frame)
                self.assertNotIn('history_scale_52w', frame)
                self.assertEqual(set(frame.lag_1), {10., 20., 100.})
            metrics = json.loads(output.with_name('raw_metrics.json').read_text())
            self.assertEqual(metrics['model_scaling'], 'none')
            self.assertIn('No origin scaling', metrics['model_scaling_rule'])

    def test_prior_models_use_same_origin_scaling_as_test_and_live_models(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = self.workbook(temporary)
            output = Path(temporary) / 'prior.xlsx'
            with patch.dict(sys.modules, self.fake_tabicl):
                engine.run_stockzero(source, output_path=output, order_policy='prior', model_scaling='origin')
            # Two prior horizons, then weekly and cumulative backtest/live.
            self.assertEqual(len(RecordingRegressor.fits), 6)
            for frame, _ in RecordingRegressor.fits:
                self.assertIn('log_history_scale', frame)
                self.assertTrue((frame.lag_1 < 1).all())
            metrics = json.loads(output.with_name('prior_metrics.json').read_text())
            self.assertEqual(metrics['model_scaling'], 'origin')
            self.assertEqual(metrics['selected_policy']['policy'], 'prior')

    def test_scaled_prior_choice_ignores_holdout_values_and_supports_old_engine_api(self):
        # A frozen caller without fit_demand_model still uses declared model
        # inputs, including causal scale metadata.
        old_api = types.SimpleNamespace(**{name: getattr(engine, name) for name in (
            'FEATURES', 'build_global_panel', 'cumulative_training_frame', 'cleaned_history',
            'compute_inventory_cost', 'predict_quantiles', 'selected_quantile')})
        cutoff = self.dates[-8]
        changed = self.sales.copy()
        changed.loc[changed.week_date >= cutoff, ['units_sold', 'stockout']] = [100000., True]
        with patch.dict(sys.modules, self.fake_tabicl):
            first = select_horizon_methods(old_api, self.sales, self.econ, cutoff, self.dates[52],
                1, lambda: engine.make_demand_model('origin'))
            second = select_horizon_methods(old_api, changed, self.econ, cutoff, self.dates[52],
                1, lambda: engine.make_demand_model('origin'))
        self.assertEqual(first, second)
        self.assertEqual(len(RecordingRegressor.fits), 4)
        self.assertTrue(all('log_history_scale' in frame for frame, _ in RecordingRegressor.fits))

    def test_inconsistent_live_horizon_is_marked_per_sku_without_changing_target(self):
        class InconsistentRegressor(RecordingRegressor):
            def predict(self, frame, output_type, alphas):
                values = super().predict(frame, output_type, alphas)
                return values * .25 if self.horizon > 1.5 else values
        fake = {'tabicl': types.SimpleNamespace(TabICLRegressor=InconsistentRegressor)}
        with tempfile.TemporaryDirectory() as temporary:
            source = self.workbook(temporary)
            output = Path(temporary) / 'inconsistent.xlsx'
            with patch.dict(sys.modules, fake):
                engine.run_stockzero(source, output_path=output, model_scaling='origin')
            metrics = json.loads(output.with_name('inconsistent_metrics.json').read_text())
            live = metrics['cumulative_horizon_consistency']['live']
            self.assertEqual(live['inconsistent_requested_target_count'], 3)
            self.assertEqual(live['inconsistent_requested_target_skus'], ['A', 'B', 'C'])
            wb = openpyxl.load_workbook(output)
            rows = list(wb['Purchase_Order'].iter_rows(min_row=2, values_only=True))
            for row, expected in zip(rows, (5., 10., 50.)):
                self.assertAlmostEqual(row[4], expected)
                self.assertIn('Horizon inconsistency: review before ordering', row[13])
            wb.close()


if __name__ == '__main__':
    unittest.main()
