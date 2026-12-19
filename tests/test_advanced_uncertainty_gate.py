import unittest
from stockzero.forecasting.reliability import coverage_evidence,purchasing_uncertainty_gate
class UncertaintyEvidenceTests(unittest.TestCase):
    def rows(self):
        return [dict(series_key='A',method='empirical',horizon=4,origin=f'2026-01-{i+1:02}',
          label_known_at='2026-02-01',alpha=.9,actual=i,target=8) for i in range(10)]
    def test_no_independence_fiction(self):
        result=coverage_evidence(self.rows(),origin='2026-02-01')['coverage'][0]
        self.assertEqual(result['observed_coverage'],.9)
        self.assertIsNone(result['effective_independent_observations'])
        self.assertIsNone(result['wilson_95_interval'])
        independent=coverage_evidence(self.rows(),origin='2026-02-01',independent_replicates_confirmed=True)['coverage'][0]
        self.assertEqual(independent['effective_independent_observations'],10)
        self.assertLess(independent['wilson_95_interval'][0],.9)
    def test_future_and_duplicates_rejected(self):
        with self.assertRaises(ValueError):coverage_evidence(self.rows(),origin='2026-01-31')
        with self.assertRaises(ValueError):coverage_evidence(self.rows()*2,origin='2026-02-01')
    def test_purchasing_receives_uncertainty(self):
        gate=purchasing_uncertainty_gate(dict(calibration_status='NOT_ESTABLISHED',censored_periods=4,
          tail_support=[{'expected_tail_blocks':.2}]))
        self.assertEqual(gate['status'],'REVIEW_REQUIRED')
        self.assertIn('CENSORED_DEMAND_NOT_IDENTIFIED',gate['reason_codes'])
        self.assertFalse(gate['verified_service_probability'])
