import unittest

import numpy as np

from demand_policy import direct_sum_targets, empirical_cumulative_policy, historical_cumulative_samples


class DemandPolicyTests(unittest.TestCase):
    def test_direct_labels_align_to_forecast_origin_and_keep_incomplete_tail(self):
        np.testing.assert_allclose(direct_sum_targets([10, 20, 30], 2), [30, 50, np.nan], equal_nan=True)
        np.testing.assert_allclose(direct_sum_targets([10, 20, 30], 1), [10, 20, 30])
        np.testing.assert_allclose(direct_sum_targets([10, 20, 30], 4), [np.nan] * 3, equal_nan=True)

    def test_fit_cutoff_cannot_include_partially_future_labels(self):
        all_sales = [10, 20, 30, 40, 10000]
        fitted = direct_sum_targets(all_sales[:3], 2)
        self.assertTrue(np.isnan(fitted[2]))
        np.testing.assert_allclose(fitted[:2], [30, 50])
        # The caller must truncate before label construction. Origin-only
        # slicing would wrongly reveal 30+40 for the final training origin.
        self.assertEqual(direct_sum_targets(all_sales, 2)[2], 70)

    def test_censored_gaps_do_not_join_nonconsecutive_weeks(self):
        values = [10, 20, 30, 40, 50]
        flags = [False, False, True, False, False]
        expected = [30, np.nan, np.nan, 90, np.nan]
        np.testing.assert_allclose(direct_sum_targets(values, 2, censored=flags), expected, equal_nan=True)
        np.testing.assert_array_equal(historical_cumulative_samples(values, 2, censored=flags), [30, 90])
        np.testing.assert_array_equal(values, [10, 20, 30, 40, 50])

    def test_historical_quantile_uses_complete_cumulative_paths(self):
        policy = empirical_cumulative_policy([10, 20, 30], 2, .75)
        self.assertEqual(policy['target'], 50)
        self.assertEqual(policy['complete_windows'], 2)
        self.assertEqual(policy['nonoverlapping_windows'], 1)
        self.assertTrue(any('overlap' in note for note in policy['warnings']))
        # Sum-of-weekly-quantiles and square-root scaling are not substituted.
        self.assertEqual(empirical_cumulative_policy([0, 100, 0, 100], 2, .99)['target'], 100)

    def test_inverse_ecdf_minimizes_sample_newsvendor_loss(self):
        samples = np.array([0., 1., 10., 100.])
        ratio = .7
        target = empirical_cumulative_policy(samples, 1, ratio)['target']
        self.assertEqual(target, 10)
        def cost(x):
            return np.sum(ratio * np.maximum(samples - x, 0) + (1 - ratio) * np.maximum(x - samples, 0))
        self.assertLessEqual(cost(target), min(cost(x) for x in np.linspace(0, 100, 1001)))

    def test_intermittent_sales_and_finite_tail_support(self):
        values = [0, 0, 20, 0, 0, 0, 40, 0]
        policy = empirical_cumulative_policy(values, 2, .99)
        self.assertEqual(policy['target'], 40)
        self.assertEqual(policy['complete_windows'], 7)
        self.assertEqual(policy['nonoverlapping_windows'], 4)
        self.assertLess(policy['nominal_tail_observations'], 1)
        self.assertTrue(any('extreme-quantile' in note for note in policy['warnings']))
        self.assertEqual(empirical_cumulative_policy(values, 2, 0)['target'], 0)
        self.assertEqual(empirical_cumulative_policy(values, 2, 1)['target'], 40)

    def test_no_complete_history_means_no_fabricated_target(self):
        for values in ([], [1], [np.nan, 3], [1, np.nan, 2]):
            with self.subTest(values=values):
                result = empirical_cumulative_policy(values, 2, .95)
                self.assertIsNone(result['target'])
                self.assertEqual(result['status'], 'insufficient_history')
                self.assertEqual(result['complete_windows'], 0)

    def test_lookback_discards_old_complete_paths(self):
        values = [10000, 10000, 10, 20, 30]
        result = empirical_cumulative_policy(values, 2, .99, lookback_weeks=3)
        self.assertEqual(result['target'], 50)
        self.assertEqual(result['history_weeks'], 3)
        self.assertEqual(result['complete_windows'], 2)

    def test_censored_metadata_and_nonoverlap_count(self):
        result = empirical_cumulative_policy([10] * 8, 2, .5, censored=[0, 0, 1, 0, 0, 0, 0, 0])
        self.assertEqual(result['censored_or_missing_weeks'], 1)
        self.assertEqual(result['complete_windows'], 5)
        self.assertEqual(result['nonoverlapping_windows'], 3)
        self.assertEqual(result['target'], 20)

    def test_invalid_scalar_array_and_flags_are_rejected(self):
        for values in (5, [[1, 2]], [-1, 2], [1, np.inf], [1, -np.inf], ['invalid']):
            with self.subTest(values=values), self.assertRaises(ValueError):
                direct_sum_targets(values, 2)
        for ratio in (np.nan, np.inf, -.1, 1.1, True, [0.5], '0.5'):
            with self.subTest(ratio=ratio), self.assertRaises(ValueError):
                empirical_cumulative_policy([10, 20], 1, ratio)
        for horizon in (0, -1, 1.2, True, [2], np.inf):
            with self.subTest(horizon=horizon), self.assertRaises(ValueError):
                direct_sum_targets([10, 20], horizon)
        for flags in ([False], [False, None], ['false', 'true'], [0, 2], [[0, 1]]):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                direct_sum_targets([10, 20], 2, censored=flags)
        for lookback in (0, -1, True, 1.5):
            with self.subTest(lookback=lookback), self.assertRaises(ValueError):
                historical_cumulative_samples([10, 20], 2, lookback_weeks=lookback)
        with self.assertRaisesRegex(ValueError, 'finite numeric range'):
            direct_sum_targets([1e308, 1e308], 2)


if __name__ == '__main__':
    unittest.main()
