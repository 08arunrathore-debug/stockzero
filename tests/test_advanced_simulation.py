import unittest
from stockzero.advanced_simulation import simulate_advanced
class AdvancedSimulationTests(unittest.TestCase):
    def truth(self):
        return [dict(demand=3,normal_capacity=5,backup_capacity=10,normal_delay=2,backup_delay=0,
          normal_delivered_cap=5,backup_delivered_cap=10) for _ in range(20)]
    def test_matched_policies_conserve_and_costs_not_double_counted(self):
        for policy in ('periodic_single','continuous_single','multi_supplier'):
            result=simulate_advanced(self.truth(),policy=policy,shelf_life=3)
            self.assertTrue(result['all_conserved']);self.assertEqual(len(result['ledger']),20)
            from decimal import Decimal
            m=result['metrics']
            self.assertEqual(Decimal(m['cash_and_penalty_total']),sum(Decimal(m[k]) for k in ('procurement_cost','holding_cost','shortage_cost')))
    def test_future_partial_receipt_does_not_change_earlier_decision(self):
        truth=self.truth();changed=self.truth();changed[0]['normal_delivered_cap']=0
        a=simulate_advanced(truth,policy='multi_supplier',opening=0)
        b=simulate_advanced(changed,policy='multi_supplier',opening=0)
        # Receipt at day 2 cannot change day-0 or day-1 orders.
        before=lambda result:[{k:v for k,v in r.items() if k not in ('received_qty','cancelled_qty')} for r in result['orders'] if r['day']<2]
        self.assertEqual(before(a),before(b))
    def test_expiry_writes_off_and_reconciles(self):
        truth=self.truth()
        for row in truth:row['demand']=0
        result=simulate_advanced(truth,policy='periodic_single',shelf_life=1,opening=10)
        self.assertGreaterEqual(result['metrics']['expired_units'],10)
        self.assertTrue(result['all_conserved'])
    def test_transfer_transit_and_network_conservation(self):
        from stockzero.advanced_simulation import simulate_transfers
        truth=[{'A':1,'B':3} for _ in range(24)]
        baseline=simulate_transfers(truth,enabled=False)
        result=simulate_transfers(truth,enabled=True)
        self.assertTrue(result['all_conserved'])
        self.assertGreater(result['fill_rate'],baseline['fill_rate'])
        b=[row for row in result['ledger'] if row['location']=='B']
        self.assertEqual(b[0]['arrived'],0);self.assertEqual(b[1]['arrived'],0)
        self.assertGreater(b[2]['arrived'],0)
