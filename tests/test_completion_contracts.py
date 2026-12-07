"""Independent contract fixtures: no model predictions or planner internals."""
from copy import deepcopy
from decimal import Decimal
import unittest

from stockzero.domain.schemas import CanonicalDataset
from stockzero.domain.contracts import CONTRACTS, validate_record, validate_contracts, table_fields
from stockzero.ingestion.validation import validate_dataset


class CanonicalCompletionTests(unittest.TestCase):
    def test_all_fourteen_tables_have_reusable_contracts(self):
        self.assertEqual(set(CONTRACTS), set(CanonicalDataset().tables))
        self.assertIn('price_tiers', table_fields('supplier_items'))
        self.assertNotIn('source_details', table_fields('products'))
        with self.assertRaisesRegex(ValueError, 'record objects'):
            CanonicalDataset(tables={'products': ['invalid']})

    def test_optional_present_fields_are_typed_without_defaulting_nulls(self):
        valid = {'sku_id':'001', 'location_id':'west', 'as_of':'2026-12-07', 'on_hand':0,
                 'reserved':None, 'stock_basis':'physical'}
        self.assertEqual(validate_record('inventory_snapshots',valid), [])
        self.assertIsNone(valid['reserved'])
        for field, value in [('reserved','1.5'), ('unusable', True), ('on_hand', 'NaN'), ('known_at','nonsense')]:
            row={**valid,field:value}
            issues=validate_record('inventory_snapshots', row)
            self.assertTrue(any(issue.field==field for issue in issues), (field,issues))

    def test_source_coordinates_and_bad_optional_calendar(self):
        row={'sku_id':'a', 'supplier_id':'s','lead':2, 'holidays':['2026-13-01'],
             'source_refs':['digest:Terms!R14'], 'source_details':[{'source_name':'vendor.xlsx',
             'sheet':'Terms','row':14,'columns':{'holidays':'J14'}}]}
        issue=validate_record('supplier_items',row)[0]
        self.assertEqual((issue.source_name,issue.sheet,issue.row,issue.column,issue.field),
                         ('vendor.xlsx','Terms',14,'J14','holidays'))
        for field,value in [('timezone','Fake/Zone'),('order_weekdays',[True]),('receive_weekdays',[]),
                             ('cutoff','17:00:00+01:00'),('purchase_to_base',0),('confirmed','true')]:
            bad={**row,'holidays':[],field:value}
            self.assertTrue(validate_record('supplier_items',bad), field)

    def test_exact_ids_and_authoritative_dimensions(self):
        dataset=CanonicalDataset(tables={'products':[{'sku_id':'001','base_uom':'piece'}, {'sku_id':'a','base_uom':'piece'}, {'sku_id':'A','base_uom':'piece'}],
            'inventory_snapshots':[{'sku_id':'1','location_id':'L','as_of':'2026-12-07','on_hand':0}]})
        issues=validate_contracts(dataset)
        self.assertTrue(any(issue.code=='UNKNOWN_REFERENCE' and issue.field=='sku_id' for issue in issues))
        self.assertEqual([row['sku_id'] for row in dataset['products']],['001','a','A'])
        sparse=CanonicalDataset(tables={'inventory_snapshots':[{'sku_id':'001','location_id':'L','as_of':'2026-12-07','on_hand':0}]})
        self.assertEqual(validate_contracts(sparse),[])
        self.assertTrue(validate_contracts(sparse,strict_references=True))

    def test_receipts_reference_balance_and_versions(self):
        order={'sku_id':'001','location_id':'L','supplier_id':'S','po_line_id':'P|1','order_at':'2026-11-01',
               'known_at':'2026-11-01','ordered_qty':10,'cancelled_qty':1}
        dataset=CanonicalDataset(tables={'purchase_order_lines':[order], 'receipts':[
            {'receipt_id':'R1','po_line_id':'P|1','receipt_at':'2026-11-03','accepted_qty':4},
            {'receipt_id':'R2','po_line_id':'P|1','receipt_at':'2026-11-05','accepted_qty':5}]})
        self.assertEqual(validate_contracts(dataset),[])
        dataset['receipts'][1]['accepted_qty']=6
        self.assertIn('PO_BALANCE_VIOLATION',[i.code for i in validate_contracts(dataset)])
        dataset['purchase_order_lines'][0]['overreceipt_approved']=True
        self.assertEqual(validate_contracts(dataset),[])
        dataset['receipts'].append({'receipt_id':'bad','po_line_id':'other','receipt_at':'2026-11-05','accepted_qty':1})
        self.assertIn('UNKNOWN_PO_REFERENCE',[i.code for i in validate_contracts(dataset)])
        dataset['purchase_order_lines'].append({**order,'sku_id':'different'})
        self.assertIn('PO_LINE_ID_COLLISION',[i.code for i in validate_contracts(dataset)])

    def test_effective_intervals_conflicts_and_future_invariance(self):
        term={'sku_id':'001','supplier_id':'S','lead':1,'effective_from':'2026-01-01','effective_to':'2026-07-01'}
        second={**term,'effective_from':'2026-07-01','effective_to':None}
        dataset=CanonicalDataset(tables={'supplier_items':[term,second]})
        self.assertEqual(validate_contracts(dataset),[])
        dataset['supplier_items'][1]['effective_from']='2026-06-30'
        self.assertIn('OVERLAPPING_EFFECTIVE_TERMS',[i.code for i in validate_contracts(dataset)])
        dataset['supplier_items'][1]['known_at']='2027-01-01'
        self.assertEqual(validate_contracts(dataset,'2026-12-07'),[])
        dataset['supplier_items'][1]['lead']='broken'
        self.assertEqual(validate_contracts(dataset,'2026-12-07'),[])

    def test_malformed_optional_values_report_without_crashing_quality(self):
        rows=[{'sku_id':'001','location_id':'L','period_start':'2026-11-30','period_end':'2026-12-07',
               'fulfilled_sales':1,'frequency':'W','coverage':True}]
        dataset=CanonicalDataset(tables={'demand_periods':rows,
            'inventory_snapshots':[{'sku_id':'001','location_id':'L','as_of':'broken','on_hand':1}]})
        quality=validate_dataset(dataset,'basic','2026-12-07')
        self.assertFalse(quality.valid)
        self.assertIn('INVALID_FIELD',[issue.code for issue in quality.issues])
        self.assertFalse(quality.capabilities['001|L']['flags'])

    def test_malformed_lineage_and_immutable_versions_are_actionable(self):
        row={'sku_id':'a','base_uom':'piece','source_details':['bad']}
        self.assertIn('INVALID_FIELD',[i.code for i in validate_record('products',row)])
        event={'sku_id':'a','location_id':'L','event_at':'2026-11-01','event_type':'SALE','qty_base':3,'source_event_id':'s'}
        cancel={**event,'source_event_id':'c','linked_event_id':'s','event_type':'CANCEL','event_at':'2026-11-02','qty_base':4}
        data=CanonicalDataset(tables={'sales_events':[event,cancel]})
        self.assertIn('OVER_CANCEL',[i.code for i in validate_contracts(data)])
        commitment={'sku_id':'a','location_id':'L','commitment_id':'C','due_at':'2026-12-08','open_qty':3,'known_at':'2026-12-01'}
        data=CanonicalDataset(tables={'customer_commitments':[commitment,{**commitment,'sku_id':'b','known_at':'2026-12-02'}]})
        self.assertIn('IDENTITY_REBINDING',[i.code for i in validate_contracts(data)])

    def test_quantities_money_and_additional_supplier_contracts(self):
        base={'sku_id':'001','supplier_id':'S','lead':0,'unit_price':'1.25','currency':'JPY',
              'price_tiers':[{'min_qty':12,'unit_price':'1.0'},{'min_qty':24,'unit_price':'.9'}],
              'price_tier_scope':'order_total'}
        self.assertEqual(validate_record('supplier_items',base),[])
        for tiers in ([{'min_qty':0,'unit_price':1}], [{'min_qty':12,'unit_price':1},{'min_qty':12,'unit_price':'.8'}],
                      [{'min_qty':12,'unit_price':1,'purchase_unit_price':12}],
                      [{'min_qty':12,'unit_price':1},{'min_qty':24,'unit_price':2}]):
            self.assertTrue(validate_record('supplier_items',{**base,'price_tiers':tiers}))
        economics={'sku_id':'001','currency':'INR','unit_cost':'0.1234567890123456789012345678901234567890123'}
        self.assertTrue(validate_record('economics',economics))
        self.assertTrue(validate_record('demand_periods',{'sku_id':'001','location_id':'L','period_start':'2026-11-30',
            'period_end':'2026-12-07','fulfilled_sales':10,'returns':2,'net_sales':9,'frequency':'W','coverage':True}))


if __name__=='__main__': unittest.main()
