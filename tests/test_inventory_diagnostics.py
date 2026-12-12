from decimal import Decimal
import unittest
from stockzero.replenishment.diagnostics import eoq_reference,days_of_stock,explain_plan
from stockzero.replenishment.policy import plan_replenishment
from stockzero.forecasting import forecast
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


class InventoryDiagnosticsTests(unittest.TestCase):
    def test_eoq_exact_reference_and_assumption_guard(self):
        with self.assertRaisesRegex(ValueError,'ASSUMPTIONS'):eoq_reference(1000,20,4)
        result=eoq_reference(1000,20,4,assumptions_confirmed=True)
        self.assertEqual(Decimal(result['unconstrained_eoq']),100)
        self.assertEqual(Decimal(result['annual_ordering_plus_holding_cost']),400)
        self.assertFalse(result['automatic_purchase_recommendation'])

    def test_days_do_not_manufacture_infinite_or_uncensored_demand(self):
        self.assertIsNone(days_of_stock(10,0,30,complete_uncensored_confirmed=True)['days'])
        self.assertIsNone(days_of_stock(10,10,30)['days'])
        self.assertEqual(Decimal(days_of_stock(10,20,30,complete_uncensored_confirmed=True)['days']),15)

    def test_explanations_match_materialized_supplier_quantity_and_ledger(self):
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN);plan=plan_replenishment(data,bundle,POLICY)
        row=explain_plan(plan)['recommendations'][0]
        self.assertEqual(row['recommended_quantity'],plan.lines[0]['feasible_qty'])
        self.assertEqual(row['starting_usable_stock'],plan.projections[0]['start_on_hand'])
        self.assertEqual(row['supplier_id'],plan.lines[0]['supplier_id'])
        self.assertEqual(row['estimated_goods_cost'],plan.lines[0]['estimated_total'])
        self.assertFalse(row['automatic_supplier_action'])

    def test_segmentation_preserves_currency_and_equal_value_ties(self):
        from stockzero.replenishment.diagnostics import segment_inventory
        items=[{'sku_id':str(i),'location_id':'A','currency':currency,'annual_usage_units':10,'unit_cost':str(cost),'demand_periods':[5]*8,'complete_uncensored_demand':True} for i,(currency,cost) in enumerate([('INR',10),('INR',10),('USD',1)])]
        result=segment_inventory(items,annual_basis_confirmed=True)
        self.assertEqual([r['abc'] for r in result['items']],['A','A','A'])
        self.assertTrue(all(r['xyz']=='X' for r in result['items']))
        self.assertFalse(result['automatic_policy_changed'])

    def test_segmentation_refuses_unconfirmed_annual_values(self):
        from stockzero.replenishment.diagnostics import segment_inventory
        with self.assertRaisesRegex(ValueError,'CONFIRMATION'):segment_inventory([])

    def test_tampered_materialized_order_cannot_be_explained_as_valid(self):
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN);plan=plan_replenishment(data,bundle,POLICY)
        plan.lines[0]['feasible_qty']+=1
        with self.assertRaises(ValueError):explain_plan(plan)
