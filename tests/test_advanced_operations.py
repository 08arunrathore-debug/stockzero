import unittest
from stockzero.replenishment.advanced import Batch,project_fefo,continuous_review,transfer_proposals
from stockzero.replenishment.constraints import SupplierRule

class AdvancedOperationsTests(unittest.TestCase):
    def test_position_and_pack(self):
        result=continuous_review(on_hand=8,outstanding=4,reserved=3,backlog=2,reorder_point=7,
          policy='sS',order_up_to=20,rule=SupplierRule('S',pack_size=6,confirmed=True),confirmed=True)
        self.assertEqual(result['inventory_position'],7)
        self.assertEqual(result['decision']['feasible_qty'],18)
    def test_fefo_expiry_and_future_receipts(self):
        batches=[Batch('later',10,'2026-01-03','2026-01-10',2),Batch('early',5,'2026-01-01','2026-01-04',3)]
        result=project_fefo(batches,[{'at':'2026-01-02','quantity':7},{'at':'2026-01-04','quantity':4}],as_of='2026-01-01',confirmed=True)
        self.assertEqual(result['fulfilled'],9);self.assertEqual(result['unmet'],2)
        self.assertEqual(result['events'][0]['allocations'][0]['batch_id'],'early')
        self.assertTrue(result['conserved'])
    def test_expiry_at_boundary(self):
        result=project_fefo([Batch('x',5,'2026-01-01','2026-01-02',3)],
          [{'at':'2026-01-02','quantity':2}],as_of='2026-01-01',confirmed=True)
        self.assertEqual(result['expired_units'],5);self.assertEqual(result['expiry_loss'],'15')
        self.assertEqual(result['unmet'],2)
    def test_transfers_do_not_double_allocate(self):
        lanes=[dict(sku_id='X',from_location='A',to_location=d,lead_days=2,unit_cost=1,capacity=9) for d in ['B','C']]
        result=transfer_proposals({('X','A'):10},{('X','B'):8,('X','C'):8},lanes,as_of='2026-01-01',currency='INR',confirmed=True)
        self.assertEqual(sum(p['quantity'] for p in result['proposals']),10)
        self.assertEqual(sum(result['uncovered_needs'].values()),6)
    def test_explicit_gates(self):
        with self.assertRaises(ValueError):project_fefo([],[],as_of='2026-01-01')
        with self.assertRaises(ValueError):transfer_proposals({}, {}, [],as_of='2026-01-01',currency='INR')
    def test_configurable_segments_do_not_change_policy(self):
        from stockzero.replenishment.diagnostics import segment_inventory
        rows=[dict(sku_id=str(i),location_id='L',currency='INR',annual_usage_units=v,
          unit_cost=1,demand_periods=[10]*8,complete_uncensored_demand=True) for i,v in enumerate([60,30,10])]
        result=segment_inventory(rows,annual_basis_confirmed=True,abc_thresholds=(.5,.85),
          xyz_thresholds=(.2,.8),service_targets={'AX':.99})
        self.assertEqual([r['abc'] for r in result['items']],['A','B','C'])
        self.assertEqual(result['items'][0]['suggested_service_target'],.99)
        self.assertFalse(result['automatic_policy_changed'])
        with self.assertRaises(ValueError):segment_inventory(rows,annual_basis_confirmed=True,abc_thresholds=(.9,.8))

    def test_terminal_expiry_and_shelf_life_cap(self):
        from stockzero.replenishment.advanced import constrain_perishable_order
        result=project_fefo([Batch('x',5,'2026-01-01','2026-01-03',2)],[],as_of='2026-01-01',through='2026-01-04',confirmed=True)
        self.assertEqual(result['expired_units'],5)
        decision=constrain_perishable_order(10,SupplierRule('S',pack_size=6,confirmed=True),receipt_at='2026-01-01',
          expires_at='2026-01-03',demand_before_expiry=[{'at':'2026-01-02','quantity':10},{'at':'2026-01-03','quantity':100}],confirmed=True)
        self.assertEqual(decision['shelf_life_quantity_cap'],10)
        self.assertEqual(decision['decision']['feasible_qty'],0)

    def test_cost_ratio_is_period_confirmed_and_not_clipped(self):
        from stockzero.replenishment.diagnostics import segment_inventory
        item=dict(sku_id='S',location_id='L',currency='INR',annual_usage_units=100,unit_cost=2,
          cost_basis_confirmed=True,cost_horizon_days=14,shortage_cost_per_unit=99,overage_cost_per_unit=1)
        result=segment_inventory([item],annual_basis_confirmed=True)
        self.assertEqual(result['items'][0]['cost_ratio_target'],'0.99')
        item.pop('cost_horizon_days')
        with self.assertRaises(KeyError):segment_inventory([item],annual_basis_confirmed=True)
