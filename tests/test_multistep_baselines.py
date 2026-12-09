"""Independent H-step error arithmetic for the cost-aware reference methods."""
import unittest
import numpy as np
from stockzero.forecasting.baselines import block_paths,point_forecast


class MultistepBaselineTests(unittest.TestCase):
    def test_mean4_errors_use_fixed_origin_for_whole_target_vector(self):
        y=np.arange(1.,25)
        paths,kind,support=block_paths(y,3,'mean4',n_paths=256,lookback=52)
        self.assertEqual(kind,'fixed_origin_multistep_residual_vectors')
        np.testing.assert_array_equal(paths[0],point_forecast(y,3,'mean4')+y[1:4]-y[0])
        np.testing.assert_allclose(np.diff(paths[0]),[1,1])
        self.assertEqual(support,21)

    def test_residual_lookback_does_not_erase_earlier_training_context(self):
        paths,_,support=block_paths(np.arange(1.,71),3,'mean4',lookback=8)
        self.assertEqual(support,6)
        # Latest point68.5 + future[63,64,65] - full-prefix mean60.5.
        np.testing.assert_array_equal(paths[0],[71.,72.,73.])

    def test_missing_target_periods_exclude_whole_error_vector(self):
        y=np.arange(1.,25);y[12]=np.nan
        paths,kind,support=block_paths(y,3,'mean4')
        self.assertEqual(support,18)
        self.assertTrue(np.isfinite(paths).all())

    def test_seasonal_residual_window_leaves_room_for_two_training_cycles(self):
        paths,kind,support=block_paths(np.tile([1.,2.,3.,4.],4),2,'seasonal',lookback=8,season=4)
        self.assertEqual(kind,'fixed_origin_multistep_residual_vectors')
        self.assertEqual(support,7)
        np.testing.assert_array_equal(paths,np.tile([1.,2.],(7,1)))

    def test_no_complete_horizon_does_not_create_fake_intervals(self):
        paths,kind,support=block_paths([1,2,3,4,5,6],5,'mean4')
        self.assertEqual(support,1)
        self.assertEqual(paths.shape,(1,5))
        self.assertEqual(kind,'deterministic_no_interval_support')


if __name__=='__main__':unittest.main()
