import importlib.util
import inspect
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from policy_selection import select_horizon_methods


spec = importlib.util.spec_from_file_location(
    'selection_test_engine', Path(__file__).resolve().parents[1] / '2_stockzero_engine.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


class ConstantModel:
    def __init__(self, weekly_target, fitted):
        self.weekly_target = weekly_target
        self.fitted = fitted

    def fit(self, frame, target):
        # Test histories have ten units before calibration. Infer which direct
        # horizon was fitted without reading future calibration/test outcomes.
        self.horizon = int(round(float(np.mean(target)) / 10))
        self.fitted.append({'rows': len(frame), 'labels': np.asarray(target).copy()})
        return self

    def predict(self, frame, *, output_type, alphas):
        return np.full((len(frame), len(alphas)), self.weekly_target * self.horizon)


class PolicySelectionTests(unittest.TestCase):
    def setUp(self):
        self.dates = pd.date_range('2023-01-02', periods=90, freq='7D')
        self.cutoff = self.dates[82]
        self.calibration_start = self.dates[74]
        self.sales = pd.concat([
            pd.DataFrame({'week_date': self.dates, 'sku': sku,
                          'units_sold': np.where(self.dates >= self.calibration_start, 20., 10.),
                          'stockout': False})
            for sku in ('A', 'B', 'C')
        ], ignore_index=True)
        self.econ = pd.DataFrame([
            {'SKU': sku, 'Unit_Cost': 1., 'Unit_Margin_Stockout_Cost': 1.,
             'Weekly_Holding_Cost': 1., 'Lead_Time_Weeks': 1, 'On_Hand_Stock': 0.}
            for sku in ('A', 'B', 'C')])

    def select(self, weekly_target, *, sales=None, econ=None, first_training_week=None):
        fitted = []
        result = select_horizon_methods(
            engine, self.sales if sales is None else sales,
            self.econ if econ is None else econ, self.cutoff,
            self.dates[52] if first_training_week is None else first_training_week,
            1, lambda: ConstantModel(weekly_target, fitted))
        return result, fitted

    def test_bad_model_selects_empirical_using_same_prior_rows(self):
        result, fitted = self.select(100)
        self.assertEqual(set(result), {1, 2})
        self.assertEqual(len(fitted), 2)
        for horizon, decision in result.items():
            with self.subTest(horizon=horizon):
                self.assertEqual(decision['selected_method'], 'empirical')
                self.assertGreater(decision['prior_costs']['model'], decision['prior_costs']['empirical'])
                self.assertEqual(decision['rows'], 3 * (9 - horizon))
                self.assertEqual(decision['weeks'], 9 - horizon)

    def test_good_model_selects_model_on_earlier_window(self):
        result, _ = self.select(20)
        for decision in result.values():
            self.assertEqual(decision['selected_method'], 'model')
            self.assertEqual(decision['prior_costs']['model'], 0)
            self.assertGreater(decision['prior_costs']['empirical'], 0)

    def test_holdout_values_and_flags_cannot_change_selection(self):
        expected, _ = self.select(20)
        changed = self.sales.copy()
        changed.loc[changed.week_date >= self.cutoff, 'units_sold'] = 1000000
        changed.loc[changed.week_date >= self.cutoff, 'stockout'] = True
        actual, _ = self.select(20, sales=changed)
        self.assertEqual(actual, expected)
        # No sidecar/uncensored oracle can be supplied to this API.
        self.assertNotIn('ground_truth', inspect.signature(select_horizon_methods).parameters)
        self.assertNotIn('true_demand', inspect.signature(select_horizon_methods).parameters)

    def test_labels_end_before_fit_and_final_holdout_boundaries(self):
        result, _ = self.select(20)
        for decision in result.values():
            self.assertLess(pd.Timestamp(decision['last_training_label_end']), self.calibration_start)
            self.assertLess(pd.Timestamp(decision['last_calibration_label_end']), self.cutoff)
            self.assertTrue(decision['decision_before_holdout'])
            self.assertEqual(decision['calibration_end_exclusive'], str(self.cutoff.date()))

    def test_tie_defaults_to_empirical(self):
        constant = self.sales.assign(units_sold=10.)
        result, _ = self.select(10, sales=constant)
        for decision in result.values():
            self.assertEqual(decision['prior_costs'], {'model': 0., 'empirical': 0.})
            self.assertEqual(decision['selected_method'], 'empirical')
            self.assertEqual(decision['reason'], 'prior_cost_tie_defaults_to_empirical')

    def test_first_training_week_after_calibration_never_fits_model(self):
        result, fitted = self.select(20, first_training_week=self.cutoff)
        self.assertEqual(fitted, [])
        for decision in result.values():
            self.assertEqual(decision['selected_method'], 'empirical')
            self.assertEqual(decision['training_rows'], 0)
            self.assertIsNone(decision['last_training_label_end'])
            self.assertEqual(decision['reason'], 'no_complete_precalibration_training_labels')

    def test_horizon_specific_cohort_and_small_support_fallback(self):
        economics = self.econ.copy()
        economics['Lead_Time_Weeks'] = [1, 1, 7]
        result, fitted = self.select(20, econ=economics)
        self.assertEqual(set(result), {1, 2, 8})
        self.assertEqual(result[1]['cohort_skus'], ['A', 'B', 'C'])
        self.assertEqual(result[2]['cohort_skus'], ['A', 'B'])
        self.assertEqual(result[8]['cohort_skus'], ['C'])
        self.assertEqual(result[8]['rows'], 1)
        self.assertEqual(result[8]['weeks'], 1)
        self.assertIsNone(result[8]['prior_costs']['model'])
        self.assertEqual(result[8]['selected_method'], 'empirical')
        self.assertEqual(len(fitted), 2)

    def test_censored_calibration_blocks_are_excluded_from_both_methods(self):
        flagged = self.sales.copy()
        flagged.loc[(flagged.sku == 'A') & (flagged.week_date == self.dates[77]), 'stockout'] = True
        result, _ = self.select(20, sales=flagged)
        self.assertEqual(result[1]['rows'], 23)
        self.assertEqual(result[2]['rows'], 19)

    def test_insufficient_earlier_calendar_defaults_without_model(self):
        only_later = self.sales[self.sales.week_date >= self.calibration_start].copy()
        result, fitted = self.select(20, sales=only_later)
        self.assertEqual(fitted, [])
        self.assertTrue(all(d['selected_method'] == 'empirical' for d in result.values()))


if __name__ == '__main__':
    unittest.main()
