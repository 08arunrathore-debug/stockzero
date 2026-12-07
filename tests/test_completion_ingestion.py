"""Generated heterogeneous source layouts and conservative profile drift tests."""
from copy import deepcopy
from datetime import datetime
from io import BytesIO
import unittest

import openpyxl

from stockzero.ingestion.readers import read_tables
from stockzero.ingestion.pipeline import normalize_sources, inspect_sources, headers, suggest_mappings, bind_profile_evidence
from stockzero.ingestion.profiles import profile_drift

RULES={'single_location_confirmed':True,'single_location_id':'West','base_uom':'piece',
       'complete_extract':True,'frequency':'W'}


def book_source(build):
    book=openpyxl.Workbook();sheet=book.active;sheet.title='Export';build(sheet)
    stream=BytesIO();book.save(stream);book.close()
    return ('regional.xlsx',stream.getvalue())


def mapping(columns=None,**selection):
    return {'schema_version':'2.0','confirmed':True,'tables':[{'source_name':'regional.xlsx','sheet':'Export',
        'target':'demand_periods','header_row':1,'columns':columns or {'sku_id':'SKU','period_start':'Week','quantity':'Units'},**selection}]}


class ImportCompletionTests(unittest.TestCase):
    def test_saved_profile_rechecks_completeness_and_filter_meanings(self):
        source=('vendor.csv',b'SKU,Week,Units\n001,2026-11-30,3\n')
        table=inspect_sources([source])['tables'][0]
        selection={'source_name':'vendor.csv','sheet':'CSV','target':'demand_periods','header_row':1,
            'columns':{'sku_id':'SKU','period_start':'Week','quantity':'Units'}}
        bound=bind_profile_evidence(table,selection,RULES)
        self.assertTrue(profile_drift(table,bound,{**RULES,'complete_extract':False}))
        self.assertTrue(profile_drift(table,bound,{**RULES,'exclude_contains':['TOTAL']}))
        self.assertFalse(profile_drift(table,bound,RULES))

    def test_preview_and_full_import_use_same_merged_multilevel_headers(self):
        def build(sheet):
            sheet.append(['Stock Report']);sheet.append(['Identity',None,'Sales',None])
            sheet.merge_cells('A2:B2');sheet.merge_cells('C2:D2')
            sheet.append(['SKU','Warehouse','Week','Units'])
            sheet.append(['001','west',datetime(2026,11,30),7])
        source=book_source(build)
        preview=inspect_sources([source])['tables'][0];full=read_tables(source)[0]
        select={'header_row':2,'header_rows':2,'range':'A2:D4'}
        first=headers({**preview,'rows':preview['preview']},select)[0]
        second=headers(full,select)[0]
        self.assertEqual(first,second)
        self.assertEqual(first,['Identity / SKU','Identity / Warehouse','Sales / Week','Sales / Units'])
        self.assertFalse(preview['metadata_partial'])
        profile=mapping({'sku_id':first[0],'location_id':first[1],'period_start':first[2],'quantity':first[3]},**select)
        data=normalize_sources([source],profile,RULES)
        self.assertEqual((data['demand_periods'][0]['sku_id'],data['demand_periods'][0]['fulfilled_sales']),('001',7))
        self.assertEqual(data.provenance[0]['reconciliation']['records'][0]['status'],'accepted')
        self.assertEqual(data['demand_periods'][0]['source_details'][0]['columns']['quantity'],'D4')

    def test_vertical_merged_header_propagates_only_its_declared_range(self):
        table={'rows':[['SKU','Sales',None],[None,'Week','Qty'],['001','2026-11-30',2]],
               'merged_ranges':['A1:A2','B1:C1']}
        self.assertEqual(headers(table,{'header_row':1,'header_rows':2})[0],['SKU','Sales / Week','Sales / Qty'])
        # xlrd's half-open tuple representation is accepted by the shared function too.
        table['merged_ranges']=[(0,2,0,1),(0,1,1,3)]
        self.assertEqual(headers(table,{'header_row':1,'header_rows':2})[0],['SKU','Sales / Week','Sales / Qty'])

    def test_hidden_rows_require_explicit_include_or_exclude(self):
        def build(sheet):
            sheet.append(['SKU','Week','Units']);sheet.append(['A','2026-11-23',3]);sheet.append(['A','2026-11-30',7])
            sheet.row_dimensions[3].hidden=True
        source=book_source(build)
        inspected=inspect_sources([source])['tables'][0]
        self.assertEqual(inspected['hidden_rows'],[3])
        blocked=normalize_sources([source],mapping(),RULES)
        self.assertTrue(any(issue['code']=='HIDDEN_ROW_CONFIRMATION_REQUIRED' for issue in blocked.warnings))
        included=normalize_sources([source],mapping(),{**RULES,'hidden_rows':'include'})
        excluded=normalize_sources([source],mapping(),{**RULES,'hidden_rows':'exclude'})
        self.assertEqual(sum(r['fulfilled_sales'] for r in included['demand_periods']),10)
        self.assertEqual(sum(r['fulfilled_sales'] for r in excluded['demand_periods']),3)
        recon=excluded.provenance[0]['reconciliation']
        self.assertEqual((recon['excluded_records'],recon['excluded_signed_quantity']),(1,'7'))
        self.assertTrue(recon['quantity_balanced'])

    def test_hidden_mapped_columns_fail_safe(self):
        def build(sheet):
            sheet.append(['SKU','Week','Units']);sheet.append(['A','2026-11-30',3]);sheet.column_dimensions['C'].hidden=True
        source=book_source(build)
        self.assertEqual(inspect_sources([source])['tables'][0]['hidden_columns'],[3])
        with self.assertRaisesRegex(ValueError,'HIDDEN_MAPPED_COLUMN'):
            normalize_sources([source],mapping(),RULES)
        allowed=normalize_sources([source],mapping(),{**RULES,'hidden_columns':'include'})
        self.assertEqual(allowed['demand_periods'][0]['fulfilled_sales'],3)

    def test_profile_detects_type_unit_and_semantic_drift_and_allows_review(self):
        original=('vendor.csv',b'SKU,Week,Units,Currency,UOM\n001,2026-11-30,3,INR,piece\n')
        selection={'source_name':'vendor.csv','sheet':'CSV','target':'demand_periods','header_row':1,
            'columns':{'sku_id':'SKU','period_start':'Week','quantity':'Units','currency':'Currency','uom':'UOM'}}
        table=inspect_sources([original])['tables'][0]
        bound=bind_profile_evidence(table,selection,RULES)
        profile={'schema_version':'2.0','confirmed':True,'tables':[bound]}
        self.assertEqual(normalize_sources([original],profile,RULES)['demand_periods'][0]['fulfilled_sales'],3)
        changed=('vendor.csv',original[1].replace(b'INR,piece',b'USD,case'))
        with self.assertRaisesRegex(ValueError,'PROFILE_DRIFT.*unit/currency'):
            normalize_sources([changed],profile,RULES)
        changed_type=('vendor.csv',original[1].replace(b',3,INR',b',unknown,INR'))
        with self.assertRaisesRegex(ValueError,'PROFILE_DRIFT.*quantity'):
            normalize_sources([changed_type],profile,RULES)
        with self.assertRaisesRegex(ValueError,'PROFILE_DRIFT.*interpretation'):
            normalize_sources([original],profile,{**RULES,'quantity_factor':12})
        reviewed=deepcopy(profile);reviewed['tables'][0]['profile_review_confirmed']=True
        data=normalize_sources([changed],reviewed,RULES)
        self.assertTrue(data.provenance[0]['profile_drift_review'])
        self.assertEqual(data['demand_periods'][0]['currency'],'USD')

    def test_profile_migration_requires_source_review_and_preserves_ids(self):
        from stockzero.ingestion.profiles import migrate_profile
        source=('vendor.csv',b'SKU,Week,Units\n001,2026-11-30,3\n')
        old={'schema_version':'1.0','confirmed':True,'tables':[{'source_name':'vendor.csv','sheet':'CSV',
            'target':'demand_periods','columns':{'sku_id':'SKU','period_start':'Week','quantity':'Units'}}]}
        inspection=inspect_sources([source])
        with self.assertRaisesRegex(ValueError,'REVIEW_REQUIRED'):migrate_profile(old,inspection,RULES)
        migrated=migrate_profile(old,inspection,RULES,confirmed=True)
        self.assertEqual(old['schema_version'],'1.0')
        self.assertEqual(migrated['tables'][0]['migrated_from_profile_version'],'1.0')
        self.assertEqual(normalize_sources([source],migrated,RULES)['products'][0]['sku_id'],'001')
        with self.assertRaisesRegex(ValueError,'STRUCTURE'):
            migrate_profile({'tables':[{'legacy_sheet':'unknown'}]},inspection,RULES,confirmed=True)

    def test_multilevel_structural_drift_caught_when_first_header_unchanged(self):
        def build(sheet):
            sheet.append(['SKU','Sales',None]);sheet.merge_cells('B1:C1')
            sheet.append([None,'Week','Units']);sheet.append(['001','2026-11-30',2])
        source=book_source(build);table=inspect_sources([source])['tables'][0]
        select=mapping({'sku_id':'SKU','period_start':'Sales / Week','quantity':'Sales / Units'},header_rows=2)['tables'][0]
        bound=bind_profile_evidence(table,select,RULES)
        # Another header level or changed merge is part of structural evidence even if level one matches.
        changed=deepcopy(table);changed['merged_ranges']=[]
        from stockzero.ingestion.profiles import profile_drift
        self.assertTrue(profile_drift(changed,bound,RULES))

    def test_multiple_tables_repeated_headers_and_reconciliation(self):
        def build(sheet):
            for row in [['Regional report'],['SKU','Week','Units'],['A','2026-11-23',3],
                        ['SKU','Week','Units'],['A','2026-11-30',4],[],['Other region'],
                        ['SKU','Week','Units'],['B','2026-11-30',9]]:sheet.append(row)
        source=book_source(build);inspection=inspect_sources([source])['tables'][0]
        self.assertIn(2,[c['header_row'] for c in inspection['table_candidates']])
        self.assertIn(8,[c['header_row'] for c in inspection['table_candidates']])
        profile=mapping(header_row=2,range='A2:C5');profile['tables'].append({**profile['tables'][0], 'header_row':8,'range':'A8:C9'})
        data=normalize_sources([source],profile,{**RULES,'allow_repeated_headers':True})
        self.assertEqual(sum(r['fulfilled_sales'] for r in data['demand_periods']),16)
        self.assertEqual(data.provenance[0]['reconciliation']['excluded_records'],1)
        self.assertTrue(all(r['reconciliation']['record_counts_balanced'] for r in data.provenance))

    def test_row_coverage_and_native_frequency_are_not_overwritten_by_defaults(self):
        source=('periods.csv',b'SKU,Date,Qty,Covered,Frequency\n001,2026-11-30,4,false,D\n001,2026-12-01,5,true,D\n')
        profile={'confirmed':True,'tables':[{'source_name':'periods.csv','sheet':'CSV','target':'demand_periods',
            'columns':{'sku_id':'SKU','period_start':'Date','quantity':'Qty','coverage':'Covered','frequency':'Frequency'}}]}
        data=normalize_sources([source],profile,{**RULES,'frequency':'W','complete_extract':True})
        self.assertEqual([(r['frequency'],r['coverage']) for r in data['demand_periods']],[('D',False),('D',True)])
        profile['tables'][0]['target']='sales_events';profile['tables'][0]['columns']['event_at']=profile['tables'][0]['columns'].pop('period_start')
        event_data=normalize_sources([source],profile,RULES)
        self.assertEqual([(r['frequency'],r['coverage']) for r in event_data['demand_periods']],[('D',False),('D',True)])

    def test_zero_unit_conversion_cannot_turn_measured_stock_or_sales_into_zero(self):
        source=('sales.csv',b'SKU,Week,Units\n001,2026-11-30,3\n')
        profile={'confirmed':True,'tables':[{'source_name':'sales.csv','sheet':'CSV','target':'demand_periods',
            'columns':{'sku_id':'SKU','period_start':'Week','quantity':'Units'}}]}
        data=normalize_sources([source],profile,{**RULES,'quantity_factor':0})
        self.assertFalse(data['demand_periods'])
        self.assertIn('INVALID_UOM_CONVERSION',[i['code'] for i in data.warnings])
        profile['tables'][0]['target']='inventory_snapshots'
        profile['tables'][0]['columns']={'sku_id':'SKU','as_of':'Week','on_hand':'Units'}
        data=normalize_sources([source],profile,{**RULES,'quantity_factors':{'on_hand':0}})
        self.assertFalse(data['inventory_snapshots'])
        self.assertIn('INVALID_UOM_CONVERSION',[i['code'] for i in data.warnings])

    def test_mapped_business_timezone_controls_date_and_native_bucket(self):
        source=('daily.csv',b'SKU,Date,Qty,Zone\n001,2026-12-01,4,Asia/Kolkata\n')
        profile={'confirmed':True,'tables':[{'source_name':'daily.csv','sheet':'CSV','target':'demand_periods',
            'columns':{'sku_id':'SKU','period_start':'Date','quantity':'Qty','business_timezone':'Zone'}}]}
        data=normalize_sources([source],profile,{**RULES,'frequency':'D','timezone':'UTC'})
        row=data['demand_periods'][0]
        self.assertEqual((row['period_start'],row['period_end']),('2026-11-30T18:30:00+00:00','2026-12-01T18:30:00+00:00'))
        self.assertEqual(row['business_timezone'],'Asia/Kolkata')
        self.assertEqual(data['locations'][0]['timezone'],'Asia/Kolkata')

    def test_json_supplier_tiers_and_boolean_identifiers(self):
        source=('terms.csv',b'SKU,Supplier,Lead,Tiers\n001,S,1,"[{""min_qty"":12,""unit_price"":""0.8""}]"\n')
        profile={'confirmed':True,'tables':[{'source_name':'terms.csv','sheet':'CSV','target':'supplier_items',
            'columns':{'sku_id':'SKU','supplier_id':'Supplier','lead':'Lead','price_tiers':'Tiers'},
            'defaults':{'unit_price':'1','currency':'INR'}}]}
        data=normalize_sources([source],profile,RULES)
        self.assertEqual(data['supplier_items'][0]['price_tiers'][0]['min_qty'],12)
        source=book_source(lambda sheet:(sheet.append(['SKU','Week','Units']),sheet.append([True,'2026-11-30',2])))
        invalid=normalize_sources([source],mapping(),RULES)
        self.assertFalse(invalid['demand_periods'])
        self.assertTrue(any(issue['code']=='INVALID_IDENTIFIER' for issue in invalid.warnings))

    def test_future_rejected_row_does_not_block_an_earlier_origin(self):
        from stockzero.ingestion.validation import validate_dataset
        source=('sales.csv',b'SKU,Week,Units,Known\n001,2026-11-30,3,2026-12-07\n001,2027-01-04,broken,2027-01-11\n')
        profile={'confirmed':True,'tables':[{'source_name':'sales.csv','sheet':'CSV','target':'demand_periods',
            'columns':{'sku_id':'SKU','period_start':'Week','quantity':'Units','known_at':'Known'}}]}
        data=normalize_sources([source],profile,RULES)
        self.assertTrue(validate_dataset(data,'forecast','2026-12-07').valid)
        self.assertFalse(validate_dataset(data,'forecast','2027-01-11').valid)
        error=next(issue for issue in data.warnings if issue['severity']=='ERROR')
        self.assertEqual(error['known_at'],'2027-01-11T00:00:00+00:00')

    def test_invalid_optional_source_field_rejected_with_coordinates(self):
        source=('inventory.csv',b'SKU,Date,Stock,Reserved\n001,2026-12-07,5,nope\n')
        profile={'confirmed':True,'tables':[{'source_name':'inventory.csv','sheet':'CSV','target':'inventory_snapshots',
            'columns':{'sku_id':'SKU','as_of':'Date','on_hand':'Stock','reserved':'Reserved'}}]}
        data=normalize_sources([source],profile,RULES)
        self.assertFalse(data['inventory_snapshots'])
        error=next(issue for issue in data.warnings if issue['severity']=='ERROR')
        self.assertEqual((error['source_name'],error['sheet'],error['row'],error['field'],error['column']),('inventory.csv','CSV',2,'reserved','D2'))
        self.assertEqual(data.provenance[0]['reconciliation']['records'][0]['status'],'rejected')


if __name__=='__main__':unittest.main()
