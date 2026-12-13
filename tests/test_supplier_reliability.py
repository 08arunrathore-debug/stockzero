import unittest
from stockzero.replenishment.reliability import lead_reliability


class SupplierReliabilityTests(unittest.TestCase):
    def fixture(self):return [{'order_id':'a','elapsed_days':2,'completed':True},{'order_id':'b','elapsed_days':4,'completed':True},{'order_id':'c','elapsed_days':5,'completed':False}]
    def test_no_assumption_never_fabricates_late_probability(self):
        r=lead_reliability(self.fixture(),deadline_days=3)
        self.assertIsNone(r['late_probability']);self.assertTrue(r['completion_selection_warning'])
        self.assertEqual(r['completed_only_mean_days'],3)

    def test_censored_km_matches_hand_reference_and_refuses_extrapolation(self):
        r=lead_reliability(self.fixture(),deadline_days=3,independent_censoring_confirmed=True)
        self.assertAlmostEqual(r['late_probability'],2/3)
        self.assertEqual(r['median_lead_days'],4)
        self.assertAlmostEqual(r['restricted_mean_days'],2+2*2/3+1/3)
        self.assertFalse(r['unrestricted_population_mean_identified'])
        beyond=lead_reliability(self.fixture(),deadline_days=6,independent_censoring_confirmed=True)
        self.assertIsNone(beyond['late_probability']);self.assertFalse(beyond['deadline_supported'])

    def test_all_open_and_duplicate_or_invalid_records_are_explicit(self):
        r=lead_reliability([{'order_id':'a','elapsed_days':3,'completed':False}],independent_censoring_confirmed=True)
        self.assertIsNone(r['median_lead_days']);self.assertEqual(r['tail_probability_at_last_followup'],1)
        for rows in (self.fixture()+self.fixture(),[{'order_id':'x','elapsed_days':True,'completed':True}],[[]]):
            with self.assertRaises(ValueError):lead_reliability(rows,independent_censoring_confirmed=True)

    def test_mixed_suppliers_cannot_be_pooled_silently(self):
        rows=self.fixture();rows[0]['supplier_id']='A';rows[1]['supplier_id']='B'
        with self.assertRaisesRegex(ValueError,'HOMOGENEOUS'):lead_reliability(rows)

    def test_canonical_partial_receipts_and_future_versions_remain_causal(self):
        from stockzero.domain.schemas import CanonicalDataset
        from stockzero.replenishment.reliability import supplier_history
        start='2026-12-01T00:00:00Z'
        order={'po_line_id':'p','sku_id':'001','location_id':'A','supplier_id':'S','ordered_qty':10,'order_at':start,'known_at':start,'status':'OPEN'}
        receipts=[{'receipt_id':'a','po_line_id':'p','receipt_at':'2026-12-02T00:00:00Z','accepted_qty':5},
                  {'receipt_id':'b','po_line_id':'p','receipt_at':'2026-12-05T00:00:00Z','accepted_qty':5}]
        data=CanonicalDataset(tables={'purchase_order_lines':[order],'receipts':receipts})
        early=supplier_history(data,'2026-12-04')['suppliers'][0]['evidence']
        self.assertEqual((early['completed_orders'],early['right_censored_orders']),(0,1))
        later=supplier_history(data,'2026-12-06')['suppliers'][0]['evidence']
        self.assertEqual(later['completed_only_mean_days'],4)
        data['purchase_order_lines'].append({**order,'known_at':'2026-12-07T00:00:00Z','cancelled_qty':10,'effective_from':'2026-12-03T00:00:00Z'})
        self.assertEqual(supplier_history(data,'2026-12-04')['suppliers'][0]['evidence'],early)
