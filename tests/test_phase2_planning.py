from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import random
import unittest

from stockzero.domain.schemas import CanonicalDataset,timestamp
from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.replenishment.projection import InventoryState,project_inventory,remaining_supply
from tests.test_phase2_core import history

ORIGIN='2026-12-07'
POLICY={'mode':'advanced','service_target':.95,'review_periods':1,'commitment_strategy':'includes',
        'confirmed_absence':['purchase_order_lines','customer_commitments']}

def fixture(demand=8,stock=10,lead=7,pack=12):
    return CanonicalDataset(tables={
        'demand_periods':history([demand]*24),
        'products':[{'sku_id':'001','base_uom':'unit'}],
        'inventory_snapshots':[{'sku_id':'001','location_id':'A','as_of':ORIGIN,'known_at':ORIGIN,
                               'stock_basis':'physical','on_hand':stock}],
        'supplier_items':[{'sku_id':'001','location_id':'A','supplier_id':'S','confirmed':True,
                          'lead':lead,'lead_unit':'calendar_days','pack_size':pack,'order_multiple':pack,'moq':0,
                          'unit_price':'.50','currency':'INR'}]})

def planned(data,policy=None):
    return plan_replenishment(data,forecast(data,8,as_of=ORIGIN),policy or POLICY)

class Phase2ProjectionTests(unittest.TestCase):
    def test_dated_partial_receipts_not_early_credit(self):
        data=fixture()
        data['purchase_order_lines'].append({'po_line_id':'old','sku_id':'001','location_id':'A',
            'order_at':'2026-11-01','ordered_qty':20,'eta':'2026-12-21'})
        data['receipts'].append({'receipt_id':'r','po_line_id':'old','receipt_at':'2026-11-30','accepted_qty':8})
        events,issues=remaining_supply(data,'001','A',ORIGIN)
        self.assertEqual(events[0]['qty'],12);self.assertFalse(issues)
        plan=planned(data);line=plan.lines[0]
        self.assertEqual((line['raw_required_qty'],line['feasible_qty']),('6',12))
        self.assertEqual(plan.projections[-1]['pipeline'],12)
        self.assertEqual(plan.projections[0]['on_hand'],2)

    def test_prearrival_shortage_and_cancellation_conservation(self):
        plan=planned(fixture(stock=0))
        self.assertIn('SHORTAGE_BEFORE_NORMAL_RECEIPT',plan.lines[0]['reason_codes'])
        self.assertEqual(plan.lines[0]['feasible_qty'],12)
        self.assertEqual(plan.lines[0]['prearrival_shortage_units_mean'],8)

    def test_backorders_and_coarse_timing(self):
        events=[{'kind':'receipt','at':'2026-12-09','qty':10,'po_line_id':'p'}]
        demand=[{'at':ORIGIN,'end':'2026-12-14','quantity':5}]
        lost=project_inventory(InventoryState(0),events,demand)
        back=project_inventory(InventoryState(0),events,demand,shortage_mode='backorder')
        self.assertEqual((lost['ending_on_hand'],lost['ledger'][0]['lost_sales']),(10,5))
        self.assertEqual((back['ending_on_hand'],back['ending_backlog'],back['ledger'][0]['filled_backorders']),(5,0,5))

    def test_firm_demand_reservations_and_overrides(self):
        data=fixture(demand=10,stock=20,lead=0,pack=1)
        data['customer_commitments'].append({'commitment_id':'C','sku_id':'001','location_id':'A','due_at':ORIGIN,'known_at':ORIGIN,'open_qty':10})
        self.assertEqual(planned(data).lines[0]['feasible_qty'],0)
        data['inventory_snapshots'][0]['reserved']=5
        self.assertEqual(planned(data).lines[0]['reason_codes'],['RESERVATION_ACCOUNTING_CONFIRMATION_REQUIRED'])
        policy={**POLICY,'reservations_strategy':'commitments'}
        self.assertEqual(planned(data,policy).lines[0]['feasible_qty'],0)
        data=fixture(stock=0)
        policy={**POLICY,'overrides':{'001|A':{'quantity':13,'reason':'test'}}}
        self.assertEqual(planned(data,policy).lines[0]['reason_codes'],['OVERRIDE_VIOLATES_HARD_RULES'])
        policy['overrides']['001|A']['quantity']=24
        self.assertEqual(planned(data,policy).lines[0]['feasible_qty'],24)

    def test_future_terms_and_stock_cannot_change_plan(self):
        data=fixture();original=planned(data).lines
        data['inventory_snapshots'].append({**data['inventory_snapshots'][0],'on_hand':9999,'as_of':'2027-01-01','known_at':'2027-01-01'})
        data['supplier_items'].append({**data['supplier_items'][0],'pack_size':999,'effective_from':'2027-01-01','known_at':'2027-01-01'})
        self.assertEqual(original,planned(data).lines)
        data['supplier_items'].append({**data['supplier_items'][0],'supplier_id':'T'})
        self.assertEqual(planned(data).lines[0]['status'],'BLOCKED')
        self.assertEqual(planned(data,{**POLICY,'preferred_supplier_id':'S'}).lines[0]['feasible_qty'],12)

    def test_random_ledgers(self):
        rng=random.Random(78)
        for mode in ('lost_sales','backorder'):
            for _ in range(100):
                start=timestamp(ORIGIN);periods=[];events=[]
                for i in range(12):
                    at=start+timedelta(days=i);end=at+timedelta(days=1)
                    periods.append({'at':at,'end':end,'quantity':rng.randrange(30),'firm_qty':rng.randrange(10)})
                    events.append({'kind':'receipt','at':at,'qty':rng.randrange(30),'po_line_id':str(i)})
                result=project_inventory(InventoryState(rng.randrange(30)),events,periods,shortage_mode=mode)
                self.assertTrue(all(r['conservation_passed'] for r in result['ledger']))
                self.assertGreaterEqual(result['ending_on_hand'],0)

    def test_receipt_after_cancel_rejected_or_capped(self):
        events=[{'kind':'receipt','at':'2026-12-09','qty':10,'po_line_id':'p'},
                {'kind':'cancel_po','at':'2026-12-08','qty':4,'po_line_id':'p'}]
        demand=[{'at':ORIGIN,'end':'2026-12-14','quantity':3}]
        with self.assertRaisesRegex(ValueError,'Receipt exceeds'):project_inventory(InventoryState(2),events,demand)
        events[0]['cap_to_remaining']=True
        result=project_inventory(InventoryState(2),events,demand)
        self.assertEqual((result['ending_on_hand'],result['ending_pipeline']),(6,0))

    def test_versioned_commitments_conflicting_stock_and_po_keys(self):
        data=fixture(10,0,lead=0,pack=1)
        data['customer_commitments'].extend([
            {'commitment_id':'C','sku_id':'001','location_id':'A','known_at':'2026-12-01','due_at':ORIGIN,'open_qty':20},
            {'commitment_id':'C','sku_id':'001','location_id':'A','known_at':ORIGIN,'due_at':ORIGIN,'open_qty':30}])
        line=planned(data).lines[0]
        self.assertEqual(line['feasible_qty'],30)
        data['inventory_snapshots'].append({**data['inventory_snapshots'][0],'on_hand':99})
        self.assertEqual(planned(data).lines[0]['status'],'BLOCKED')
        data=fixture();data['purchase_order_lines'].extend([
            {'po_line_id':'P','sku_id':'001','location_id':'A','supplier_id':'S','order_at':'2026-12-01','ordered_qty':2,'eta':'2026-12-14'},
            {'po_line_id':'P','sku_id':'OTHER','location_id':'A','supplier_id':'T','order_at':'2026-12-01','ordered_qty':2,'eta':'2026-12-14'}])
        with self.assertRaisesRegex(ValueError,'ID_COLLISION'):remaining_supply(data,'001','A',ORIGIN)

    def test_manual_cold_start_remains_review_required(self):
        data=fixture(0,0,lead=0,pack=1);data.tables['demand_periods']=[]
        bundle=forecast(data,4,{'manual':{'001|A':5}},ORIGIN)
        line=plan_replenishment(data,bundle,POLICY).lines[0]
        self.assertEqual(line['feasible_qty'],5);self.assertEqual(line['status'],'REVIEW_REQUIRED')

if __name__=='__main__':unittest.main()
