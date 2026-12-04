import unittest
import numpy as np
import pandas as pd

from calibration_validation import apply_offsets, diagnostics, residual_offsets, split_boundaries


class CalibrationTests(unittest.TestCase):
    def test_offsets_use_calibration_and_quantiles_stay_ordered(self):
        truth = np.array([2, 4, 6, 8])
        predictions = np.tile([3., 5.], (4, 1))
        offsets = residual_offsets(truth, predictions, [.5, .9])
        future = np.array([[1., 2.], [9., 10.]])
        result = apply_offsets(future, offsets)
        self.assertTrue(np.all(result >= 0))
        self.assertTrue(np.all(np.diff(result, axis=1) >= 0))
        np.testing.assert_array_equal(result, apply_offsets(future, residual_offsets(truth, predictions, [.5, .9])))

    def test_coverage_and_pinball_with_temporal_clusters(self):
        result = diagnostics([0., 2., 3., 6.], np.array([[1.], [1.], [4.], [4.]]), [.5], [1, 1, 2, 2], ['a', 'b', 'a', 'b'], bootstrap=100)['0.5']
        self.assertEqual(result['coverage'], .5)
        self.assertEqual(result['mean_pinball_loss'], .625)
        self.assertEqual(result['min_sku_coverage'], 0)
        self.assertEqual(result['max_sku_coverage'], 1)
        self.assertEqual(result['weekly_cluster_bootstrap_95_interval'], [.5, .5])

    def test_empty_or_mismatched_calibration_rejected(self):
        with self.assertRaises(ValueError):
            residual_offsets([], np.empty((0, 1)), [.5])
        with self.assertRaises(ValueError):
            apply_offsets(np.ones((2, 3)), np.ones(2))

    def test_window_boundaries_keep_calibration_before_holdout(self):
        dates = pd.date_range('2024-01-01', periods=100, freq='7D')
        cal_start, holdout_start, holdout_end = split_boundaries(dates, 8, 8)
        self.assertEqual(cal_start, dates[76])
        self.assertEqual(holdout_start, dates[84])
        self.assertEqual(holdout_end, dates[91])
        with self.assertRaises(ValueError):
            split_boundaries(dates[:60], 0, 8)
        with self.assertRaises(ValueError):
            split_boundaries(dates, 0, 0)
