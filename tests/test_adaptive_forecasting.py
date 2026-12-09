"""Causal adaptation, partial-information updates and correct H-step errors."""
from copy import deepcopy
import unittest
import numpy as np
from stockzero.forecasting.adaptive import local_levels,adaptive_paths,selected_levels
from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


class AdaptiveForecastTests(unittest.TestCase):
    def test_recent_increase_changes_state_instead_of_pooling_old_level(self):
        y=np.r_[np.repeat(5.,48),np.repeat(25.,4)]
        result=adaptive_paths(y,2)
        self.assertGreater(result['point'][0],24)
        self.assertLessEqual(result['point'][0],25)
        self.assertTrue(result['planning_eligible'])
        self.assertGreater(np.quantile(result['paths'].sum(axis=1),.9),40)

    def test_lower_bound_updates_without_becoming_exact_residual_label(self):
        y=np.r_[np.repeat(5.,30),np.repeat(np.nan,4)]
        bound=np.r_[np.repeat(np.nan,30),[8,10,12,14]]
        result=adaptive_paths(y,2,bound)
        self.assertEqual(result['point'].tolist(),[14,14])
        self.assertEqual(result['metadata']['censored_updates'],4)
        self.assertFalse(result['metadata']['latent_demand_identified'])
        self.assertTrue(all(t+2<=30 for t in result['metadata']['residual_origins']))
        # We do not extrapolate lost units above the identified sales bound.
        self.assertTrue(np.array_equal(result['paths'],np.repeat([[14.,14.]],len(result['paths']),axis=0)))

    def test_prefix_states_never_use_later_exact_or_censored_values(self):
        y=np.arange(25,dtype=float);bounds=np.full(25,np.nan)
        left=local_levels(y,bounds)
        changed=y.copy();changed[16:]=999999
        self.assertTrue(np.array_equal(left[:17],local_levels(changed,bounds)[:17],equal_nan=True))
        changed[16:]=np.nan;bounds[16:]=999999
        self.assertTrue(np.array_equal(left[:17],local_levels(changed,bounds)[:17],equal_nan=True))

    def test_gain_selection_is_prefix_invariant(self):
        y=np.r_[np.arange(1.,40),np.repeat(90.,10)]
        left,choices=selected_levels(y)
        for origin in (10,24,40,45):
            prefix,gains=selected_levels(y[:origin])
            self.assertEqual(left[origin],prefix[-1])
            self.assertEqual(choices[origin],gains[-1])

    def test_residual_vectors_are_from_one_origin_not_updated_inside_horizon(self):
        y=np.arange(1,31,dtype=float)
        result=adaptive_paths(y,3,alpha=.5)
        levels=local_levels(y,alpha=.5)
        first=result['metadata']['residual_origins'][0]
        expected=np.maximum(0,result['point']+y[first:first+3]-levels[first])
        np.testing.assert_allclose(result['paths'][0],expected)
        self.assertGreater(expected[2]-expected[0],1.9)

    def test_sparse_horizon_uncertainty_blocks_service_orders(self):
        data=fixture(stock=0,lead=0,pack=1)
        bundle=forecast(data,24,{'method':'adaptive'},ORIGIN)
        entry=bundle.series[0]
        self.assertEqual(entry['status'],'FORECAST')
        self.assertFalse(entry['planning_eligible'])
        line=plan_replenishment(data,bundle,POLICY).lines[0]
        self.assertIn('INSUFFICIENT_MULTISTEP_UNCERTAINTY_SUPPORT',line['reason_codes'])

    def test_interface_uses_only_covered_stockout_bounds_and_never_claims_checkpoint(self):
        data=fixture(stock=0,lead=0,pack=1)
        data['demand_periods'][-1].update(fulfilled_sales=30,availability_state='OBSERVED_STOCKOUT')
        bundle=forecast(data,2,{'method':'adaptive'},ORIGIN)
        self.assertEqual(bundle.series[0]['point'],[30,30])
        self.assertEqual(bundle.series[0]['model_metadata'],{})
        self.assertIsNone(bundle.manifest['model_checkpoint'])
        self.assertIn('CENSORED_DEMAND_REMAINS_PARTIALLY_IDENTIFIED',plan_replenishment(data,bundle,POLICY).lines[0]['reason_codes'])
        data['demand_periods'][-1]['coverage']=False
        self.assertEqual(forecast(data,2,{'method':'adaptive'},ORIGIN).series[0]['point'],[8,8])

    def test_all_censored_history_has_point_bound_but_no_identified_distribution(self):
        data=fixture()
        for row in data['demand_periods']:row['availability_state']='OBSERVED_STOCKOUT'
        entry=forecast(data,2,{'method':'adaptive'},ORIGIN).series[0]
        self.assertEqual(entry['status'],'FORECAST');self.assertEqual(entry['point'],[8,8])
        self.assertFalse(entry['planning_eligible'])

    def test_history_validation_and_missingness_are_explicit(self):
        for y,bound in (([1],[1]),([-1],[np.nan]),([np.inf],[np.nan]),([1,2],[np.nan])):
            with self.assertRaises(ValueError):adaptive_paths(y,1,bound)
        for alpha in (True,0,-1,float('nan'),1.1):
            with self.assertRaises(ValueError):adaptive_paths([1]*20,2,alpha=alpha)
        y=np.r_[np.repeat(8.,20),[np.nan]*3]
        self.assertEqual(adaptive_paths(y,2)['metadata']['trailing_missing_periods'],3)


if __name__=='__main__':unittest.main()
