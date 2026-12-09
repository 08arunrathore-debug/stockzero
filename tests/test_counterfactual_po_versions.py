"""Inherited supply is exogenous execution, never hindsight policy input."""
from copy import deepcopy
from unittest.mock import patch
import unittest

from stockzero.ingestion.validation import latest_snapshot
from stockzero.replenishment.policy import plan_replenishment
from stockzero.replenishment.projection import remaining_supply
from stockzero.simulation import simulate,replay_history
from tests.test_phase2_planning import fixture,POLICY,ORIGIN
from tests.test_phase2_reporting_simulation import actuals

CONFIG={'demand_basis':'synthetic_uncensored','horizon':8,
        'exogenous_initial_po_changes_confirmed':True}


def order(**changes):
    return {'po_line_id':'p','sku_id':'001','location_id':'A','supplier_id':'S',
            'order_at':'2026-12-01','ordered_qty':10,'eta':'2026-12-30',**changes}


def run(data,values=(0,0),**config):
    return simulate(data,actuals(values),POLICY,{**CONFIG,**config})


class CounterfactualPOVersionTests(unittest.TestCase):
    def test_hand_ledger_amendments_and_cancellation_reversal_match_replay(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].extend([order(),order(known_at='2026-12-08',ordered_qty=15),
            order(known_at='2026-12-10',ordered_qty=15,cancelled_qty=4),
            order(known_at='2026-12-12',ordered_qty=13,cancelled_qty=1)])
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-11','accepted_qty':5})
        result=run(data)
        first=result['ledger'][0]
        self.assertEqual((first['start_pipeline'],first['ordered_qty_increased'],first['ordered_qty_reduced'],
                          first['cancelled_po'],first['po_cancellation_reversed'],first['received'],first['pipeline']),
                         (10,5,2,4,3,5,7))
        self.assertEqual([r['pipeline'] for r in result['ledger']],[7,7])
        self.assertEqual(result['ending'][0]['on_hand'],1005)
        self.assertEqual(len(result['initial_order_revision_journal']),3)
        replay=replay_history(data,actuals([0,0]),{'demand_basis':'synthetic_uncensored'})
        self.assertEqual(result['ledger'],replay['ledger'])
        self.assertTrue(result['conservation_passed'])

    def test_fully_cancelled_line_can_reopen_and_receive_same_time(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].extend([order(cancelled_qty=10,status='CANCELLED'),
            order(known_at='2026-12-08',ordered_qty=12,status='OPEN',cancelled_qty=0)])
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-08','accepted_qty':12})
        result=run(data)
        row=result['ledger'][0]
        self.assertEqual((row['start_pipeline'],row['ordered_qty_increased'],row['po_cancellation_reversed'],row['received'],row['pipeline']),
                         (0,2,10,12,0))
        self.assertEqual(result['ending'][0]['on_hand'],1012)

    def test_future_effective_cancel_uses_cancelled_at_not_announcement(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].extend([order(),order(known_at='2026-12-06',cancelled_at='2026-12-15',cancelled_qty=5)])
        result=run(data)
        self.assertEqual([r['cancelled_po'] for r in result['ledger']],[0,5])
        self.assertEqual([r['pipeline'] for r in result['ledger']],[10,5])
        self.assertEqual(result['initial_order_revision_journal'][0]['timing_basis'],'cancelled_at')

    def test_quantity_revision_and_receipt_on_boundary_are_counted_once_before_review(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].extend([order(),order(known_at='2026-12-06',effective_from='2026-12-14',ordered_qty=15)])
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-14','accepted_qty':12})
        observations=[]
        def inspect(current,bundle,policy,at):
            stock=latest_snapshot(current['inventory_snapshots'],'001','A',at)
            supply,_=remaining_supply(current,'001','A',at)
            observations.append((stock['on_hand'],sum(r['qty'] for r in supply)))
            return plan_replenishment(current,bundle,policy,at)
        with patch('stockzero.simulation.plan_replenishment',side_effect=inspect):result=run(data)
        self.assertEqual(observations,[(1000,10),(1012,3)])
        self.assertEqual([r['received'] for r in result['ledger']],[0,12])
        self.assertEqual([r['pipeline'] for r in result['ledger']],[10,3])
        self.assertEqual(result['ledger'][1]['ordered_qty_increased'],5)
        self.assertTrue(result['conservation_passed'])

    def test_origin_receipt_is_already_reconciled_into_snapshot(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].append(order())
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':ORIGIN,'accepted_qty':4})
        result=run(data)
        self.assertEqual(result['ledger'][0]['start_pipeline'],6)
        self.assertEqual(sum(r['received'] for r in result['ledger']),0)
        self.assertEqual(result['ending'][0]['on_hand'],1000)

    def test_receipt_closure_and_revision_reconcile_distinct_balances(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].extend([order(),order(known_at='2026-12-12',ordered_qty=12,cancelled_qty=1)])
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-10','accepted_qty':3,'closure_qty':2})
        result=run(data)
        row=result['ledger'][0]
        self.assertEqual((row['received'],row['cancelled_po'],row['ordered_qty_increased'],row['pipeline']),(3,3,2,6))
        self.assertEqual(result['ending'][0]['on_hand'],1003)

    def test_changes_require_explicit_exogeneity_confirmation(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].extend([order(),order(known_at='2026-12-10',cancelled_qty=4)])
        for confirmation in (None,False,1,'true'):
            with self.subTest(confirmation=confirmation),self.assertRaisesRegex(ValueError,'exogenous_initial_po_changes_confirmed'):
                run(data,exogenous_initial_po_changes_confirmed=confirmation)
        self.assertTrue(run(data)['conservation_passed'])

    def test_late_known_revision_changes_execution_without_hindsight_decision(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].append(order())
        baseline=run(data,(0,0,0))
        data['purchase_order_lines'].append(order(known_at='2026-12-16',effective_from='2026-12-08',ordered_qty=15))
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-10','known_at':'2026-12-12','accepted_qty':12})
        result=run(data,(0,0,0))
        self.assertEqual(result['decisions'][0],baseline['decisions'][0])
        self.assertEqual([r['pipeline'] for r in result['ledger']],[3,3,3])
        self.assertEqual(result['ledger'][0]['ordered_qty_increased'],5)
        # At the second review the received quantity exceeds the still-known
        # order quantity. It must block rather than learn the later amendment.
        self.assertEqual(result['decisions'][1]['status'],'BLOCKED')
        self.assertIn('PLANNING_INPUTS_INCOMPLETE',result['decisions'][1]['reason_codes'])
        self.assertNotEqual(result['decisions'][2]['status'],'BLOCKED')

    def test_future_evidence_and_policy_dependent_orders_cannot_change_earlier_decisions(self):
        data=fixture(stock=1000);data['purchase_order_lines'].append(order())
        before=run(data)
        changed=deepcopy(data)
        changed['purchase_order_lines'].extend([order(known_at='2027-01-01',ordered_qty='malformed'),
            order(po_line_id='future-policy',order_at='2026-12-09',known_at='2026-12-09',ordered_qty='malformed')])
        changed['receipts'].extend([{'receipt_id':'future','po_line_id':'p','receipt_at':'2027-01-01','accepted_qty':'malformed'},
            {'receipt_id':'future-policy','po_line_id':'future-policy','receipt_at':'2026-12-10','accepted_qty':'malformed'}])
        after=run(changed)
        self.assertEqual(before['ledger'],after['ledger'])
        self.assertEqual(before['decisions'],after['decisions'])

    def test_late_known_pre_origin_revision_or_receipt_requires_reconciliation(self):
        for table,row,reason in (
            ('purchase_order_lines',order(known_at='2026-12-10',effective_from='2026-12-05',ordered_qty=15),'LATE_KNOWN_INITIAL_ORDER'),
            ('receipts',{'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-05','known_at':'2026-12-10','accepted_qty':3},'LATE_KNOWN_INITIAL_RECEIPT')):
            data=fixture(stock=1000);data['purchase_order_lines'].append(order());data[table].append(row)
            with self.subTest(table=table),self.assertRaisesRegex(ValueError,reason):run(data)

    def test_malformed_visible_revision_and_order_identity_rebinding_fail_closed(self):
        cases=[(order(known_at='2026-12-10',ordered_qty='malformed'),'INVALID_INHERITED_PIPELINE'),
               (order(known_at='2026-12-10',sku_id='other'),'PO_LINE_ID_COLLISION'),
               (order(known_at='2026-12-10',order_at='2026-12-02'),'PLACEMENT_REBINDING')]
        for bad,reason in cases:
            data=fixture(stock=1000);data['purchase_order_lines'].extend([order(),bad])
            with self.subTest(reason=reason),self.assertRaisesRegex(ValueError,reason):run(data)

    def test_unreported_initial_order_cannot_silently_disappear_from_pipeline(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].append(order(known_at='2026-12-10'))
        with self.assertRaisesRegex(ValueError,'LATE_KNOWN_INITIAL_ORDER'):run(data)

    def test_intermediate_closed_status_requires_explicit_balance_even_if_later_reopened(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].extend([order(),order(known_at='2026-12-08',status='CLOSED'),order(known_at='2026-12-10')])
        with self.assertRaisesRegex(ValueError,'CLOSED_WITH_UNEXPLAINED_BALANCE'):run(data)

    def test_quantity_reduction_cannot_erase_received_units(self):
        data=fixture(stock=1000)
        data['purchase_order_lines'].extend([order(),order(known_at='2026-12-12',ordered_qty=3)])
        data['receipts'].append({'receipt_id':'r','po_line_id':'p','receipt_at':'2026-12-10','accepted_qty':4})
        with self.assertRaisesRegex(ValueError,'PO_BALANCE_VIOLATION|BELOW_RECEIVED'):run(data)


if __name__=='__main__':unittest.main()
