from decimal import Decimal
import unittest
from stockzero.ingestion.pipeline import parse_number,normalize_sources


class LocaleIngestionTests(unittest.TestCase):
    def test_confirmed_indian_and_international_groups(self):
        indian={'number_grouping':'indian','thousands_separator':','}
        for text,expected in [('1,23,456.75','123456.75'),('12,34,56,789','123456789'),('1,234','1234')]:
            self.assertEqual(parse_number(text,indian),Decimal(expected))
        for text in ('123,456','1,234,567','1,2,345.00','1,23,456.7,5'):
            with self.assertRaises(ValueError):parse_number(text,indian)
        self.assertEqual(parse_number('1.234.567,89',{'thousands_separator':'.','decimal_separator':','}),Decimal('1234567.89'))
        with self.assertRaises(ValueError):parse_number('1,23,456',{'thousands_separator':','})

    def test_accounting_parentheses_never_imply_unconfirmed_return(self):
        with self.assertRaises(ValueError):parse_number('(1,234)',{'thousands_separator':','})
        self.assertEqual(parse_number('(1,234.50)',{'thousands_separator':',','negative_parentheses':True}),Decimal('-1234.50'))
        for text in ('(-12)','(+12)','(12','12)'):
            with self.assertRaises(ValueError):parse_number(text,{'negative_parentheses':True})
        for rules in ({'number_grouping':'auto'},{'negative_parentheses':'yes'},{'decimal_separator':'e'}):
            with self.assertRaises(ValueError):parse_number('12',rules)

    def test_locale_source_reconciliation_and_exact_alias(self):
        source=('regional.csv',b'SKU,Date,Qty\nOLD,2026-11-30,"1,23,456"\nOLD,2026-11-30,"(12)"\n')
        mapping={'confirmed':True,'tables':[{'source_name':'regional.csv','sheet':'CSV','target':'sales_events','columns':{'sku_id':'SKU','event_at':'Date','quantity':'Qty'}}]}
        rules={'number_grouping':'indian','thousands_separator':',','negative_parentheses':True,'negative_quantity':'RETURN','single_location_confirmed':True,'single_location_id':'A','frequency':'W','base_uom':'piece','complete_extract':True,'sku_crosswalk':{'OLD':'001'}}
        data=normalize_sources([source],mapping,rules)
        self.assertEqual(data['sales_events'][0]['sku_id'],'001')
        self.assertEqual(data['sales_events'][0]['sku_raw'],'OLD')
        self.assertEqual([r['qty_base'] for r in data['sales_events']],[123456,12])
        self.assertEqual(data['sales_events'][1]['event_type'],'RETURN')
        rec=data.provenance[0]['reconciliation']
        self.assertTrue(rec['record_counts_balanced']);self.assertEqual(Decimal(str(rec['source_signed_quantity'])),Decimal(123444))
