import unittest

import numpy as np

from horizon_coherence import reconcile_cumulative_quantiles


class HorizonCoherenceTests(unittest.TestCase):
    def test_unweighted_minimum_squared_adjustment(self):
        projected, meta = reconcile_cumulative_quantiles({1: [[10.]], 2: [[4.]], 3: [[12.]]})
        np.testing.assert_array_equal([projected[h][0, 0] for h in (1, 2, 3)], [7., 7., 12.])
        self.assertEqual(meta['raw_violations'], 1)
        self.assertEqual(meta['changed_cell_count'], 2)
        self.assertEqual(meta['max_absolute_adjustment'], 3.)
        # This is the unique least-squares minimizer for the violating pair.
        minimum = (7.-10.)**2 + (7.-4.)**2
        for level in np.linspace(0, 12, 25):
            self.assertLessEqual(minimum, (level-10.)**2 + (level-4.)**2)

    def test_weighted_pair_and_multiple_pooled_blocks(self):
        result, _ = reconcile_cumulative_quantiles({1: [[10.]], 3: [[4.]]}, weights={1: 3., 3: 1.})
        self.assertEqual(result[1][0, 0], 8.5)
        self.assertEqual(result[3][0, 0], 8.5)
        result, _ = reconcile_cumulative_quantiles({1: [[8.]], 2: [[6.]], 3: [[1.]], 4: [[12.]]})
        np.testing.assert_array_equal([result[h][0, 0] for h in range(1, 5)], [5., 5., 5., 12.])

    def test_preserves_probability_order_and_rows_stay_independent(self):
        rng = np.random.default_rng(504)
        inputs = {h: np.sort(rng.uniform(0, 100, size=(30, 25)), axis=1)
                  for h in (1, 2, 4, 8)}
        weights = {1: 1., 2: 4., 4: .5, 8: 2.}
        result, _ = reconcile_cumulative_quantiles(inputs, weights)
        stacked = np.stack([result[h] for h in sorted(result)])
        self.assertTrue((np.diff(stacked, axis=0) >= 0).all())
        self.assertTrue((np.diff(stacked, axis=2) >= 0).all())
        changed = {h: array.copy() for h, array in inputs.items()}
        changed[2][1] = np.sort(changed[2][1] * 100.)
        again, _ = reconcile_cumulative_quantiles(changed, weights)
        for h in inputs:
            np.testing.assert_array_equal(result[h][0], again[h][0])
            np.testing.assert_array_equal(result[h][2:], again[h][2:])

    def test_already_coherent_single_horizon_and_no_mutation(self):
        inputs = {3: np.array([[0., 1., 1.], [3., 4., 5.]]),
                  1: np.array([[0., 0., 1.], [2., 3., 4.]])}
        copies = {h: array.copy() for h, array in inputs.items()}
        result, meta = reconcile_cumulative_quantiles(inputs)
        repeated, repeated_meta = reconcile_cumulative_quantiles(inputs)
        self.assertEqual(meta, repeated_meta)
        self.assertEqual(meta['changed_cell_count'], 0)
        for h in inputs:
            np.testing.assert_array_equal(inputs[h], copies[h])
            np.testing.assert_array_equal(result[h], repeated[h])
            self.assertFalse(np.shares_memory(result[h], inputs[h]))
        single, meta = reconcile_cumulative_quantiles({4: inputs[3]})
        np.testing.assert_array_equal(single[4], inputs[3])
        self.assertEqual(meta['raw_violations'], 0)

    def test_extreme_finite_inputs_do_not_overflow_weighted_mean(self):
        result, _ = reconcile_cumulative_quantiles(
            {1: [[1e308]], 2: [[0.]]}, weights={1: 1e308, 2: 1e308})
        self.assertEqual(result[1][0, 0], 5e307)
        self.assertEqual(result[2][0, 0], 5e307)
        result,_=reconcile_cumulative_quantiles({1:[[1e308]],2:[[0.]]},weights={1:1e-308,2:1e308})
        self.assertAlmostEqual(result[1][0,0]/1e-308,1.)

    def test_invalid_inputs_are_rejected(self):
        invalid_forecasts = [
            {}, [], {True: [[1.]]}, {0: [[1.]]}, {1.5: [[1.]]},
            {1: [1.]}, {1: np.empty((0, 1))}, {1: [['bad']]},
            {1: [[float('nan')]]}, {1: [[float('inf')]]}, {1: [[-1.]]},
            {1: [[2., 1.]]}, {1: [[1.]], 2: [[1., 2.]]},
        ]
        for invalid in invalid_forecasts:
            with self.subTest(forecasts=invalid), self.assertRaises(ValueError):
                reconcile_cumulative_quantiles(invalid)
        for weights in ({}, {2: 1}, {1: 1, 2: 1}, {1: 0}, {1: -1},
                        {1: float('nan')}, {1: float('inf')}, {1: True}, [1]):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                reconcile_cumulative_quantiles({1: [[1.]]}, weights)


if __name__ == '__main__':
    unittest.main()
