from decimal import Decimal
from io import BytesIO
import unittest
import openpyxl

from stockzero.ingestion.pipeline import inspect_sources,suggest_mappings,normalize_sources
from stockzero.ingestion.readers import read_tables,ImportLimits


class AdvancedMappingTests(unittest.TestCase):
    def test_confirmed_table_range_prevents_cross_table_type_contamination(self):
        source=('x.csv',b'Note,SKU,Date,Qty\nrow,001,2026-11-30,2\n\nNote,SKU,Date,Qty\nrow,002,2026-11-30,99\n')
        inspection=inspect_sources([source],settings={'ragged_csv':'pad_trailing'})
        p=suggest_mappings(inspection,target='sales_events',table_range='B1:D2')['tables'][0]
        self.assertEqual(p['header_row'],1)
        self.assertEqual({k:p['suggestions'][k]['source_column'] for k in ('sku_id','event_at','quantity')},{'sku_id':'SKU','event_at':'Date','quantity':'Qty'})
        self.assertTrue(all(p['suggestions'][k]['preselect'] for k in ('sku_id','event_at','quantity')))

    def test_locale_confirmation_resolves_abstention_without_guessing(self):
        source=('source.csv',b'SKU,Date,Qty\n001,2026-11-30,"1,23,456"\n001,2026-11-30,24\n')
        inspection=inspect_sources([source])
        plain=suggest_mappings(inspection,target='sales_events')['tables'][0]['suggestions']
        self.assertFalse(plain['quantity']['preselect'])
        rules={'thousands_separator':',','number_grouping':'indian'}
        configured=suggest_mappings(inspection,target='sales_events',format_rules=rules)['tables'][0]['suggestions']
        self.assertTrue(configured['quantity']['preselect'])
        mapping={'confirmed':True,'tables':[{'source_name':'source.csv','sheet':'CSV','target':'sales_events',
            'columns':{k:configured[k]['source_column'] for k in ('sku_id','event_at','quantity')}}]}
        data=normalize_sources([source],mapping,{**rules,'single_location_confirmed':True,'single_location_id':'A','frequency':'W','base_uom':'unit'})
        self.assertEqual(sum(r['qty_base'] for r in data['sales_events']),123480)
        self.assertEqual(data['products'][0]['sku_id'],'001')
        self.assertTrue(data.provenance[0]['reconciliation']['record_counts_balanced'])

    def test_ambiguous_dates_and_competing_identifiers_still_abstain(self):
        source=('x.csv',b'SKU,Item Code,Date,Qty\n001,002,01/02/2026,4\n')
        p=suggest_mappings(inspect_sources([source]),target='sales_events')['tables'][0]['suggestions']
        self.assertFalse(p['sku_id']['preselect']);self.assertFalse(p['event_at']['preselect'])
        configured=suggest_mappings(inspect_sources([source]),target='sales_events',format_rules={'date_format':'dmy'})['tables'][0]['suggestions']
        self.assertTrue(configured['event_at']['preselect']);self.assertFalse(configured['sku_id']['preselect'])

    def test_ragged_padding_preserves_all_cells_and_resource_bounds(self):
        source=('x.csv',b'Export note\nSKU,Date,Qty\n001,2026-11-30,7\n002,2026-11-30,9,do not discard\n')
        with self.assertRaisesRegex(ValueError,'RAGGED_CSV'):read_tables(source)
        table=read_tables(source,{'ragged_csv':'pad_trailing'})[0]
        self.assertEqual(len(table['rows']),4)
        self.assertEqual(table['rows'][0],['Export note',None,None,None])
        self.assertEqual(table['rows'][-1][-1],'do not discard')
        self.assertEqual(table['padded_row_count'],3)
        with self.assertRaisesRegex(ValueError,'CELL_RESOURCE_LIMIT'):
            read_tables(source,{'ragged_csv':'pad_trailing'},ImportLimits(cells=12))

    def test_multilevel_leaf_aliases_and_target_context(self):
        book=openpyxl.Workbook();ws=book.active
        ws.append(['Inventory',None,None]);ws.merge_cells('A1:C1')
        ws.append(['Material number','Stock date','Stock quantity'])
        ws.append(['0007','2026-11-30',12]);stream=BytesIO();book.save(stream);book.close()
        p=suggest_mappings(inspect_sources([('x.xlsx',stream.getvalue())]),target='inventory_snapshots',header_rows=2)['tables'][0]
        self.assertEqual((p['header_row'],p['header_rows']),(1,2))
        self.assertTrue(all(p['suggestions'][k]['preselect'] for k in ('sku_id','as_of','on_hand')))
        self.assertNotIn('quantity',p['suggestions'])

    def test_inspection_settings_are_explicit_and_profiles_notice_semantics(self):
        source=('x.csv',b'note\nSKU,Date,Qty\n001,2026-11-30,2\n')
        with self.assertRaises(ValueError):inspect_sources([source])
        result=inspect_sources([source],settings={'ragged_csv':'pad_trailing'})
        self.assertEqual(result['tables'][0]['padded_row_count'],1)
        from stockzero.ingestion.profiles import SEMANTIC_RULES
        self.assertIn('ragged_csv',SEMANTIC_RULES)
        for kwargs in ({'target':'invented'},{'header_rows':0},{'format_rules':[]}):
            with self.assertRaises(ValueError):suggest_mappings(result,**kwargs)
