from copy import deepcopy
import unittest
from stockzero.policy_metrics import summarize_policy_run


class PolicyMetricsTests(unittest.TestCase):
    def fixture(self):
        return {'evaluation':'SIMULATED_SCENARIO','conservation_passed':True,'ledger':[
            {'sku_id':'A','location_id':'L','conservation_passed':True,'demand':10,'fulfilled':8,'immediately_unmet':2,'on_hand':0,'pipeline':4,'backlog':0},
            {'sku_id':'A','location_id':'L','conservation_passed':True,'demand':0,'fulfilled':0,'immediately_unmet':0,'on_hand':4,'pipeline':0,'backlog':0}],
            'decisions':[{'sku_id':'A','location_id':'L','feasible_qty':4,'status':'FEASIBLE'},{'sku_id':'A','location_id':'L','feasible_qty':0,'status':'FEASIBLE'}],
            'scheduled_order_journal':[{'event':'PROPOSAL_CREATED'},{'event':'ORDER_PLACED'}],
            'costs_by_currency':{'INR':{'total':'10'},'USD':{'total':'2'}}}
    def test_exact_service_order_frequency_and_stability_reference(self):
        r=summarize_policy_run(self.fixture());s=r['series'][0]
        self.assertEqual(s['fill_rate'],.8);self.assertEqual(s['mean_period_end_on_hand'],2)
        self.assertEqual(s['stockout_periods'],1);self.assertEqual(s['proposal_quantity_std'],2)
        self.assertEqual(r['actual_placed_order_lines'],1);self.assertEqual(set(r['costs_by_currency']),{'INR','USD'})
        self.assertIsNone(r['working_capital']);self.assertFalse(r['customer_savings_verified'])
    def test_nonconserved_ledger_cannot_be_reported_as_valid(self):
        r=self.fixture();r['ledger'][0]['conservation_passed']=False
        with self.assertRaisesRegex(ValueError,'UNCONSERVED'):summarize_policy_run(r)
