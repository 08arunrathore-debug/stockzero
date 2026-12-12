import unittest
import numpy as np
from stockzero.forecasting.baselines import point_forecast,block_paths
from stockzero.forecasting.diagnostics import demand_profile
from stockzero.forecasting import forecast
from stockzero.domain.schemas import CanonicalDataset
from stockzero.evaluation import point_metrics
from tests.test_completion_forecasting import history


class ForecastCandidateTests(unittest.TestCase):
    def test_holt_exact_linear_reference_and_damping(self):
        np.testing.assert_allclose(point_forecast(np.arange(10,30),3,'holt'),[30,31,32])
        damped=point_forecast(np.arange(10,30),5,'damped')
        self.assertTrue(np.all(np.diff(damped)>0));self.assertTrue(np.all(np.diff(np.diff(damped))<0))
        with self.assertRaisesRegex(ValueError,'complete'):point_forecast([1,np.nan,3],3,'damped')

    def test_combination_is_exact_equal_weight_reference(self):
        y=[0,1,2,3,20]
        expected=np.mean([point_forecast(y,4,m) for m in ('last','mean4','ses')],axis=0)
        np.testing.assert_allclose(point_forecast(y,4,'ensemble'),expected)

    def test_profiles_do_not_treat_censoring_as_zero(self):
        self.assertEqual(demand_profile([])['pattern'],'cold_start')
        self.assertEqual(demand_profile([0]*16)['pattern'],'observed_zero')
        self.assertEqual(demand_profile([5]*16)['pattern'],'smooth')
        self.assertEqual(demand_profile([0,0,0,5]*8)['pattern'],'intermittent')
        missing=demand_profile([0,np.nan,5]*8)
        self.assertIsNone(missing['adi']);self.assertEqual(missing['pattern'],'incomplete_or_censored')
        self.assertTrue(demand_profile([5]*12+[20]*4)['level_change']['review_flag'])

    def test_new_methods_have_coherent_causal_horizon_paths(self):
        rows=history(list(range(10,90)));origin=rows[64]['period_start']
        data=CanonicalDataset(tables={'demand_periods':rows})
        for method in ('holt','damped','ensemble'):
            a=forecast(data,4,{'method':method},origin)
            self.assertEqual(a.series[0]['method'],method)
            sums=np.cumsum(a.series[0]['paths'],axis=1);self.assertTrue((np.diff(sums,axis=1)>=0).all())
            changed=history(list(range(10,90)))
            for r in changed[64:]:r['fulfilled_sales']=999999
            b=forecast(CanonicalDataset(tables={'demand_periods':changed}),4,{'method':method},origin)
            self.assertEqual(a.series,b.series)

    def test_rmse_matches_independent_reference(self):
        self.assertAlmostEqual(point_metrics([0,10],[2,6])['rmse'],np.sqrt(10))
