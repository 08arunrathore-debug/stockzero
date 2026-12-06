import importlib.util
import json
import copy
import hashlib
import inspect
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
import pandas as pd

spec=importlib.util.spec_from_file_location('diagnostic',Path(__file__).resolve().parents[1]/'validate_closed_loop.py')
mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

class ClosedLoopTests(unittest.TestCase):
    def test_origin_scaling_uses_positive_causal_scales_from_own_fulfilled_history(self):
        dates = pd.date_range('2024-01-01', periods=64, freq='7D')
        sales = pd.DataFrame({'sku':'A', 'week_date':dates, 'units_sold':10.})
        econ = pd.DataFrame([{'SKU':'A', 'Unit_Cost':1., 'Unit_Margin_Stockout_Cost':4.,
                              'Weekly_Holding_Cost':.2, 'Lead_Time_Weeks':2, 'On_Hand_Stock':0.}])
        truth = pd.DataFrame({'sku':'A', 'week_date':dates, 'true_demand':100.}).set_index(['sku','week_date'])
        scaled_inputs, base_inputs, fitted_targets = [], [], []
        real_wrapper = mod.CausalScaledRegressor

        class RecordingWrapper(real_wrapper):
            def fit(self, frame, target, **kwargs):
                scaled_inputs.append(('fit', frame.copy(deep=True)))
                return super().fit(frame, target, **kwargs)

            def predict(self, frame, **kwargs):
                scaled_inputs.append(('predict', frame.copy(deep=True)))
                return super().predict(frame, **kwargs)

        class FakeRegressor:
            def __init__(self, **kwargs):
                pass

            def fit(self, frame, target):
                base_inputs.append(frame.copy(deep=True))
                fitted_targets.append(target.to_numpy(float))
                self.target = float(target.mean())

            def predict(self, frame, **kwargs):
                base_inputs.append(frame.copy(deep=True))
                return np.full((len(frame), len(mod.engine.ALPHAS)), self.target)

        checkpoint_contents = b'checkpoint identity only; no model loading in this test'
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / 'checkpoint.ckpt'
            checkpoint.write_bytes(checkpoint_contents)
            with patch.object(mod, 'TabICLRegressor', FakeRegressor), \
                    patch.object(mod, 'CausalScaledRegressor', RecordingWrapper):
                result = mod.run_closed_loop(sales, econ, truth, dates[-8:], dates[52],
                                             str(checkpoint), model_scaling='origin')
        self.assertTrue(scaled_inputs)
        for _, frame in scaled_inputs:
            self.assertTrue(np.isfinite(frame.history_scale_52w).all())
            self.assertTrue((frame.history_scale_52w > 0).all())
            # True demand is 100, but available prior sales are 10. Censored
            # simulated sales do not make future demand available as a scale.
            np.testing.assert_allclose(frame.history_scale_52w, 11.)
        predictions = [frame for stage, frame in scaled_inputs if stage == 'predict']
        self.assertEqual(predictions[1].raw_lag_1.iloc[0], 0.)
        self.assertEqual(predictions[1].censored_count_4w.iloc[0], 1)
        self.assertEqual(predictions[1].lag_1_missing.iloc[0], 1)
        for frame in base_inputs:
            self.assertIn('log_history_scale', frame)
            self.assertNotIn('history_scale_52w', frame)
        self.assertEqual(len(fitted_targets), 2)
        np.testing.assert_allclose(fitted_targets[0], 20. / 11.)
        np.testing.assert_allclose(fitted_targets[1], 30. / 11.)
        self.assertEqual(result['model_scaling'], 'origin')
        self.assertTrue(all(row['model_scaling'] == 'origin'
                            for row in result['direct_horizon_training']))
        self.assertGreater(result['runtime_seconds'], 0)
        self.assertIn('tabicl', result['packages'])
        self.assertEqual(result['model_checkpoint']['sha256'], hashlib.sha256(checkpoint_contents).hexdigest())
        self.assertTrue(result['model_checkpoint']['available'])
        for policy in result['results'].values():
            self.assertTrue(policy['inventory_conservation']['passed'])
        unavailable = mod.feature_row('A', dates[-1], [0., 0.], econ.iloc[0], [True, True])
        self.assertEqual(unavailable['history_scale_52w'], 1.)

    def test_scaling_is_opt_in_and_invalid_mode_fails_before_model_creation(self):
        self.assertEqual(inspect.signature(mod.run_closed_loop).parameters['model_scaling'].default, 'none')
        self.assertEqual(inspect.signature(mod.main).parameters['model_scaling'].default, 'none')
        with patch.object(mod, 'TabICLRegressor') as regressor, self.assertRaisesRegex(ValueError, 'Model scaling'):
            mod.run_closed_loop(None, None, None, None, None, 'unused', model_scaling='invalid')
        regressor.assert_not_called()

    def test_features_match_engine_at_next_forecast_origin(self):
        dates=pd.date_range('2024-01-01',periods=60,freq='7D')
        values=[20.]*57+[0.,0.,24.]
        sales=pd.DataFrame({'sku':'A','week_date':dates,'units_sold':values})
        econ=pd.DataFrame([{'SKU':'A','Unit_Cost':10.,'Unit_Margin_Stockout_Cost':4.,'Weekly_Holding_Cost':.2,'Lead_Time_Weeks':2,'On_Hand_Stock':5}])
        expected=mod.engine.build_global_panel(sales,econ,include_next=True).iloc[-1]
        actual=mod.feature_row('A',dates[-1]+pd.Timedelta(weeks=1),values,econ.iloc[0])
        for key in mod.engine.FEATURES:
            if isinstance(actual[key],str): self.assertEqual(actual[key],expected[key])
            elif pd.isna(actual[key]): self.assertTrue(pd.isna(expected[key]))
            else: self.assertAlmostEqual(actual[key],expected[key],msg=key)

    def test_reported_stockout_features_match_engine(self):
        dates = pd.date_range('2024-01-01', periods=60, freq='7D')
        values = [20.] * 57 + [0., 0., 4.]
        flags = [False] * 59 + [True]
        sales = pd.DataFrame({'sku':'A', 'week_date':dates, 'units_sold':values, 'stockout':flags})
        econ = pd.DataFrame([{'SKU':'A', 'Unit_Cost':10., 'Unit_Margin_Stockout_Cost':4.,
                              'Weekly_Holding_Cost':.2, 'Lead_Time_Weeks':2, 'On_Hand_Stock':5}])
        expected = mod.engine.build_global_panel(sales, econ, include_next=True).iloc[-1]
        actual = mod.feature_row('A', dates[-1]+pd.Timedelta(weeks=1), values, econ.iloc[0], flags)
        for key in mod.engine.FEATURES:
            if isinstance(actual[key], str):
                self.assertEqual(actual[key], expected[key])
            else:
                self.assertAlmostEqual(actual[key], expected[key], msg=key)
        self.assertEqual(actual['raw_lag_1'], 4.)
        self.assertEqual(actual['lag_1_missing'], 1)
        self.assertEqual(actual['zero_count_4w'], 2)

    def test_direct_labels_own_sales_flags_and_single_live_model(self):
        dates = pd.date_range('2024-01-01', periods=64, freq='7D')
        sales = pd.DataFrame({'sku':'A', 'week_date':dates, 'units_sold':10.})
        econ = pd.DataFrame([{'SKU':'A', 'Unit_Cost':1., 'Unit_Margin_Stockout_Cost':4.,
                              'Weekly_Holding_Cost':.2, 'Lead_Time_Weeks':2, 'On_Hand_Stock':0.}])
        truth = pd.DataFrame({'sku':'A', 'week_date':dates, 'true_demand':100.}).set_index(['sku','week_date'])

        class FakeRegressor:
            active = 0
            max_active = 0
            labels = []
            features = []

            def __init__(self, **kwargs):
                type(self).active += 1
                type(self).max_active = max(type(self).max_active, type(self).active)

            def fit(self, features, labels):
                self.target = float(labels.mean())
                type(self).labels.append(labels.to_numpy().copy())

            def predict(self, features, **kwargs):
                type(self).features.append(features.copy())
                return np.full((len(features), len(mod.engine.ALPHAS)), self.target)

            def __del__(self):
                type(self).active -= 1

        original_simulator = mod.simulate_inventory
        with patch.object(mod, 'TabICLRegressor', FakeRegressor), \
                patch.object(mod, 'simulate_inventory', wraps=original_simulator) as simulator:
            result = mod.run_closed_loop(sales, econ, truth, dates[-8:], dates[52], 'unused')
        self.assertEqual(FakeRegressor.max_active, 1)
        self.assertEqual(FakeRegressor.active, 0)
        self.assertEqual([float(labels[0]) for labels in FakeRegressor.labels], [20., 30.])
        for training in result['direct_horizon_training']:
            self.assertLess(pd.Timestamp(training['latest_label_end']), dates[-8])
        # The first unmet sale is observed as zero and explicitly censored;
        # old backlog fulfilment or saved historical sales cannot enter here.
        next_features = FakeRegressor.features[1].iloc[0]
        self.assertEqual(next_features.raw_lag_1, 0.)
        self.assertEqual(next_features.censored_count_4w, 1)
        self.assertEqual(next_features.lag_1_missing, 1)
        self.assertTrue(all(call.kwargs['shortage_mode'] == 'lost_sales'
                            for call in simulator.call_args_list))
        self.assertTrue(all(value['lost_sales'] > 0 for value in result['results'].values()))
        for value in result['results'].values():
            self.assertAlmostEqual(value['cost'], value['shortage_cost'] + value['holding_cost'])
            self.assertAlmostEqual(value['demand_units'], value['fulfilled_units'] + value['lost_sales'])
            self.assertAlmostEqual(value['starting_on_hand'] + value['total_receipts'],
                                   value['fulfilled_units'] + value['ending_on_hand'])
            self.assertAlmostEqual(value['total_ordered'],
                                   value['total_receipts'] + value['outstanding_orders'])
            self.assertTrue(value['inventory_conservation']['passed'])
            self.assertEqual(value['inventory_conservation']['sku_ledgers'], 1)
            self.assertEqual(value['inventory_conservation']['periods'], 8)

    def test_randomized_lost_sales_ledgers_conserve_stock_orders_and_demand(self):
        rng = np.random.default_rng(176)
        for starting_stock in (0., 31.5, 400.):
            rows = [dict(week=index, lead_weeks=int(rng.integers(1, 5)),
                         on_hand=starting_stock, unit_margin=3., holding_cost=.1,
                         target=float(rng.integers(0, 200)), demand=float(rng.integers(0, 100)))
                    for index in range(100)]
            ledger = mod.simulate_inventory(rows, 'target', shortage_mode='lost_sales')
            audit = mod.audit_lost_sales_ledger(ledger, starting_stock)
            self.assertTrue(audit['passed'])
            self.assertEqual(audit['periods'], 100)
            self.assertEqual(audit['errors'], [])
            self.assertAlmostEqual(audit['starting_on_hand'] + audit['total_receipts'],
                                   audit['total_fulfilled'] + audit['ending_on_hand'])
            self.assertAlmostEqual(audit['total_ordered'],
                                   audit['total_receipts'] + audit['outstanding_orders'])

    def test_ledger_audit_rejects_corrupted_balances(self):
        rows = [dict(week=index, lead_weeks=1, on_hand=10., unit_margin=3.,
                     holding_cost=.1, target=20., demand=5.) for index in range(4)]
        valid = mod.simulate_inventory(rows, 'target', shortage_mode='lost_sales')
        fields = {'on_hand':'physical_stock', 'open_orders':'order_pipeline',
                  'demand':'demand', 'cost':'cost_components'}
        for field, balance in fields.items():
            changed = copy.deepcopy(valid)
            changed[1][field] += 1.
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, balance):
                mod.audit_lost_sales_ledger(changed, 10.)
        changed = copy.deepcopy(valid)
        changed[1]['received'] = float('nan')
        with self.assertRaisesRegex(ValueError, 'conservation'):
            mod.audit_lost_sales_ledger(changed, 10.)
        changed = copy.deepcopy(valid)
        changed[1]['backorders'] = 1.
        with self.assertRaisesRegex(ValueError, 'backlog'):
            mod.audit_lost_sales_ledger(changed, 10.)

    def test_replay_uses_direct_horizons_and_keeps_oracle_adjustment_out_of_orders(self):
        policy_spec = importlib.util.spec_from_file_location(
            'policy_diagnostic', Path(__file__).resolve().parents[1]/'validate_policies.py')
        policy = importlib.util.module_from_spec(policy_spec)
        policy_spec.loader.exec_module(policy)
        dates = pd.date_range('2024-01-01', periods=88, freq='7D')
        sales = pd.DataFrame({'sku':'A', 'week_date':dates, 'units_sold':10.})
        truth = pd.DataFrame({'sku':'A', 'week_date':dates, 'true_demand':100.})
        econ = pd.DataFrame([{'SKU':'A', 'Unit_Cost':1., 'Unit_Margin_Stockout_Cost':4.,
                              'Weekly_Holding_Cost':.2, 'Lead_Time_Weeks':2, 'On_Hand_Stock':0.}])
        fitted_labels = []
        targets_seen = []

        class FakeRegressor:
            def fit(self, features, labels):
                self.target = float(labels.mean())
                fitted_labels.append(labels.to_numpy().copy())

            def predict(self, features, **kwargs):
                return np.full((len(features), len(policy.engine.ALPHAS)), self.target)

        original_simulator = policy.simulate_inventory

        def simulate(rows, target_column, **kwargs):
            self.assertEqual(kwargs['shortage_mode'], 'lost_sales')
            targets_seen.append((target_column, [row[target_column] for row in rows]))
            return original_simulator(rows, target_column, **kwargs)

        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(policy.engine, 'load_workbook', return_value=(sales, econ)), \
                patch.object(policy.pd, 'read_csv', return_value=truth), \
                patch.object(policy, '_regressor', side_effect=lambda _:FakeRegressor()), \
                patch.object(policy, 'simulate_inventory', side_effect=simulate):
            output = Path(temporary)/'result.json'
            policy.run('synthetic.xlsx', 'unused', output)
            result = json.loads(output.read_text())
        self.assertEqual(len(result['windows']), 3)
        # One-week calibration model and direct two/three-week order models.
        self.assertEqual([float(labels[0]) for labels in fitted_labels], [10., 20., 30.] * 3)
        for window in result['windows']:
            for training in window['direct_horizon_training'].values():
                self.assertLess(pd.Timestamp(training['latest_label_end']),
                                pd.Timestamp(window['holdout_start']))
            diagnostic = window['oracle_calibration_diagnostic']['0.5']
            self.assertEqual(diagnostic['raw_coverage'], 0.)
            self.assertEqual(diagnostic['oracle_adjusted_coverage'], 1.)
        # The truth-assisted calibration raises quantiles to 100, but the
        # actual policy quantities remain unadjusted direct cumulative values.
        for name, targets in targets_seen:
            self.assertTrue(all(value == (20. if name == 'model_lead' else 30.)
                                for value in targets))

if __name__ == '__main__': unittest.main()
