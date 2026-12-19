import unittest
import numpy as np
from stockzero.forecasting.baselines import point_forecast,block_paths

class AdvancedForecastTests(unittest.TestCase):
    def test_constant_and_zero(self):
        for method in ('robust_ses','causal_blend'):
            np.testing.assert_allclose(point_forecast([10.]*40,4,method),10)
            np.testing.assert_allclose(point_forecast([0.]*40,4,method),0)
    def test_isolated_outlier_and_observed_shift(self):
        stable=[10.]*40
        self.assertLess(point_forecast(stable+[1000.],1,'robust_ses')[0],12)
        self.assertGreater(point_forecast(stable+[50.]*20,1,'robust_ses')[0],40)
    def test_missing_is_not_zero(self):
        for method in ('robust_ses','causal_blend'):
            with self.assertRaises(ValueError):point_forecast([10.]*20+[np.nan],4,method)
    def test_future_perturbation_cannot_change_prefix_prediction(self):
        from stockzero.forecasting.robust import blend_details
        details=blend_details(np.arange(1,61,dtype=float),4)
        self.assertAlmostEqual(sum(details['weights'].values()),1)
        self.assertLess(details['last_label_position'],60)
        y=np.arange(1,81,dtype=float)
        for method in ('robust_ses','causal_blend'):
            before=point_forecast(y[:60],4,method)
            y[60:]=100000
            np.testing.assert_array_equal(before,point_forecast(y[:60],4,method))
            paths,kind,support=block_paths(y[:60],4,method,lookback=12)
            self.assertTrue(np.isfinite(paths).all())
            self.assertTrue((paths>=0).all())
            self.assertGreater(support,4)
            self.assertEqual(kind,'fixed_origin_multistep_residual_vectors')
