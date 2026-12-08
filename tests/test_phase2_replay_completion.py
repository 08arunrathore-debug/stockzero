from copy import deepcopy
from datetime import timedelta
import unittest

from stockzero.domain.schemas import timestamp
from stockzero.replenishment.projection import InventoryState,project_inventory,remaining_supply
from stockzero.simulation import replay_history
from stockzero.domain.contracts import validate_contracts
from stockzero.replenishment.lead_time import empirical_leads
from tests.test_phase2_planning import fixture,ORIGIN
from tests.test_phase2_reporting_simulation import actuals


class ReplayCompletionTests(unittest.TestCase):
    def test_amendments_and_cancel_reversal_exact_pipeline(self):
        data=fixture(stock=10)
        base={'po_line_id':'p','sku_id':'001','location_id':'A','order_at':'2026-12-01','ordered_qty':10,'eta':'2026-12-20'}
        data['purchase_order_lines'].extend([base,
            {**base,'known_at':'2026-12-08','ordered_qty':15},
            {**base,'known_at':'2026-12-10','ordered_qty':15,'cancelled_qty':4},
            {**base,'known_at':'2026-12-12','ordered_qty':13,'cancelled_qty':1}])
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-11','accepted_qty':5})
        result=replay_history(data,actuals([8,4]),{'demand_basis':'synthetic_uncensored'})
        first=result['ledger'][0]
        # 10 + 5 increase - 2 reduction - 4 cancel + 3 reversal - 5 receipt = 7.
        self.assertEqual((first['pipeline'],first['ordered_qty_increased'],first['ordered_qty_reduced'],first['po_cancellation_reversed']),(7,5,2,3))
        self.assertEqual(result['ending'][0]['on_hand'],3)
        self.assertEqual(len(result['order_revision_journal']),3)
        self.assertTrue(result['conservation_passed'])

    def test_closed_cancelled_order_can_reopen_and_receive(self):
        data=fixture(stock=0)
        base={'po_line_id':'p','sku_id':'001','location_id':'A','order_at':'2026-12-01','ordered_qty':10,'cancelled_qty':10,'status':'CANCELLED'}
        data['purchase_order_lines'].extend([base,{**base,'known_at':'2026-12-08','cancelled_qty':0,'status':'OPEN'}])
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-09','accepted_qty':10})
        result=replay_history(data,actuals([0]),{'demand_basis':'synthetic_uncensored'})
        self.assertEqual((result['ledger'][0]['pipeline'],result['ending'][0]['on_hand']),(0,10))
        self.assertEqual(result['ledger'][0]['po_cancellation_reversed'],10)

    def test_revision_same_time_receipt_and_effective_future(self):
        data=fixture(stock=0)
        base={'po_line_id':'p','sku_id':'001','location_id':'A','order_at':'2026-12-01','ordered_qty':10,'eta':'2026-12-20'}
        data['purchase_order_lines'].extend([base,{**base,'known_at':'2026-12-06','effective_from':'2026-12-09','ordered_qty':15}])
        self.assertEqual(remaining_supply(data,'001','A',ORIGIN)[0][0]['qty'],10)
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-09','accepted_qty':12})
        result=replay_history(data,actuals([0]),{'demand_basis':'synthetic_uncensored'})
        self.assertEqual(result['ledger'][0]['pipeline'],3)
        self.assertEqual(result['ending'][0]['on_hand'],12)

    def test_invalid_revision_cannot_consume_received_units(self):
        demand=[{'at':ORIGIN,'end':'2026-12-14','quantity':0}]
        events=[{'kind':'receipt','at':None,'qty':5,'po_line_id':'p','initial_pipeline':True},
            {'kind':'revise_po','at':'2026-12-08','qty':1,'po_line_id':'p','ordered_delta':0,'cancelled_delta':2}]
        with self.assertRaisesRegex(ValueError,'BALANCE_VIOLATION'):project_inventory(InventoryState(0),events,demand)

    def test_effective_version_order_agrees_with_live_pipeline(self):
        data=fixture(stock=0)
        base={'po_line_id':'p','sku_id':'001','location_id':'A','order_at':'2026-12-01','ordered_qty':10,'eta':'2026-12-20'}
        data['purchase_order_lines'].extend([base,
            {**base,'known_at':'2026-12-02','effective_from':'2026-12-10','ordered_qty':20},
            {**base,'known_at':'2026-12-05','effective_from':'2026-12-08','ordered_qty':15}])
        self.assertEqual(remaining_supply(data,'001','A','2026-12-09')[0][0]['qty'],15)
        self.assertEqual(remaining_supply(data,'001','A','2026-12-11')[0][0]['qty'],20)
        result=replay_history(data,actuals([0]),{'demand_basis':'synthetic_uncensored'})
        self.assertEqual(result['ledger'][0]['pipeline'],20)
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-11','accepted_qty':20})
        self.assertFalse([i for i in validate_contracts(data,'2026-12-12') if i.severity=='ERROR'])
        self.assertEqual(empirical_leads(data['purchase_order_lines'],data['receipts'],'2026-12-12',1)['completed_observations'],1)

    def test_future_effective_cancellation_does_not_change_current_order(self):
        data=fixture(stock=0)
        base={'po_line_id':'p','sku_id':'001','location_id':'A','order_at':'2026-12-01','ordered_qty':10,'eta':'2026-12-20'}
        data['purchase_order_lines'].extend([base,{**base,'known_at':'2026-12-06','cancelled_at':'2026-12-10','cancelled_qty':5}])
        self.assertEqual(remaining_supply(data,'001','A',ORIGIN)[0][0]['qty'],10)
        self.assertEqual(remaining_supply(data,'001','A','2026-12-11')[0][0]['qty'],5)

    def test_paired_transfer_partial_and_in_transit(self):
        data=fixture(stock=10)
        data['inventory_snapshots'].append({**data['inventory_snapshots'][0],'location_id':'B','on_hand':0})
        data['inventory_movements'].extend([
            {'movement_id':'out','sku_id':'001','location_id':'A','counterpart_location_id':'B','transfer_id':'t','event_at':'2026-12-08','movement_type':'TRANSFER_OUT','qty_base':5},
            {'movement_id':'in','sku_id':'001','location_id':'B','counterpart_location_id':'A','transfer_id':'t','event_at':'2026-12-10','movement_type':'TRANSFER_IN','qty_base':3}])
        rows=actuals([0])+[{**r,'location_id':'B'} for r in actuals([0])]
        result=replay_history(data,rows,{'demand_basis':'synthetic_uncensored','require_transfer_pairs':True})
        transfer=result['transfer_reconciliation'][0]
        self.assertEqual((transfer['dispatched'],transfer['received'],transfer['ending_in_transit']),(5,3,2))
        self.assertTrue(result['transfer_reconciliation_passed'])
        self.assertEqual(sum(r['on_hand'] for r in result['ending'])+transfer['ending_in_transit'],10)
        data['inventory_movements'][1]['qty_base']=6
        with self.assertRaisesRegex(ValueError,'EXCEEDS_DISPATCH'):replay_history(data,rows,{'demand_basis':'synthetic_uncensored'})

    def test_unlinked_transfer_is_explicit_and_strict_mode_blocks(self):
        data=fixture(stock=10)
        data['inventory_movements'].append({'movement_id':'t','sku_id':'001','location_id':'A','event_at':'2026-12-08','movement_type':'TRANSFER_OUT','qty_base':2})
        result=replay_history(data,actuals([0]),{'demand_basis':'synthetic_uncensored'})
        self.assertFalse(result['transfer_reconciliation_passed'])
        with self.assertRaisesRegex(ValueError,'TRANSFER_RECONCILIATION_REQUIRED'):
            replay_history(data,actuals([0]),{'demand_basis':'synthetic_uncensored','require_transfer_pairs':True})


if __name__=='__main__':unittest.main()
