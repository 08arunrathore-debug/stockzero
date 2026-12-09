"""Security and losslessness checks for large reviewed manifest strings."""
from io import BytesIO
import json
import unittest
import openpyxl

from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.reporting import review_plan,export_workbook
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


def exported_manifest(value):
    data=fixture(stock=100,pack=1)
    bundle=forecast(data,8,as_of=ORIGIN)
    plan=plan_replenishment(data,bundle,{**POLICY,'audit_payload':value})
    reviewed=review_plan(plan,'Independent reviewer','Inspect exact chunked assumptions')
    return openpyxl.load_workbook(BytesIO(export_workbook(reviewed,bundle,data)),data_only=False)


class ScenarioFinalAuditTests(unittest.TestCase):
    def test_formula_like_chunk_boundary_remains_literal_and_reassembles(self):
        original='x'*30000+'=1+1'
        book=exported_manifest(original)
        try:
            manifest=book['Assumptions_Manifest']
            chunks={key.value:value for key,value in manifest.iter_rows(min_row=6,min_col=2,max_col=3)
                    if str(key.value).startswith('policy.audit_payload.part.')}
            self.assertEqual(len(chunks),2)
            self.assertEqual(chunks['policy.audit_payload.part.0002'].value,'=1+1')
            self.assertEqual(chunks['policy.audit_payload.part.0002'].data_type,'s')
            self.assertEqual(''.join(chunks[key].value for key in sorted(chunks)),original)
            self.assertFalse(any(cell.data_type=='f' for sheet in book for row in sheet for cell in row))
        finally:book.close()

    def test_structured_control_characters_roundtrip_through_json_chunks(self):
        original=[{'evidence':'\x00'+('x'*40000),'quoted':'=HYPERLINK("invalid","literal")'}]
        book=exported_manifest(original)
        try:
            chunks={key:value for key,value in book['Assumptions_Manifest'].iter_rows(min_row=6,min_col=2,max_col=3,values_only=True)
                    if str(key).startswith('policy.audit_payload.part.')}
            self.assertGreater(len(chunks),1)
            self.assertEqual(json.loads(''.join(chunks[key] for key in sorted(chunks))),original)
            self.assertTrue(all(len(value)<=32767 for value in chunks.values()))
        finally:book.close()


if __name__=='__main__':unittest.main()

class ScenarioJsonIntakeTests(unittest.TestCase):
    def test_spreadsheet_json_rejects_duplicate_keys_and_nonfinite_numbers(self):
        import csv
        import io
        from stockzero.ingestion.pipeline import normalize_sources
        from tests.test_advanced_scenario_policy import spec
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN)
        valid=json.dumps(spec(bundle,[{'path_index':0,'lead_days':7,'next_review_lead_days':7}]))
        profile={'confirmed':True,'tables':[{'source_name':'policy.csv','sheet':'CSV','target':'planning_policies',
            'columns':{'sku_id':'SKU','joint_demand_lead_scenarios':'Spec'}}]}
        rules={'single_location_confirmed':True,'single_location_id':'A'}
        for payload,accepted in ((valid,True),
            (valid.replace('"lead_days": 7','"lead_days": 999, "lead_days": 7'),False),
            (valid.replace('"lead_days": 7','"lead_days": NaN'),False)):
            stream=io.StringIO();writer=csv.writer(stream)
            writer.writerow(['SKU','Spec']);writer.writerow(['001',payload])
            imported=normalize_sources([('policy.csv',stream.getvalue().encode())],profile,rules)
            with self.subTest(payload=payload):
                self.assertEqual(len(imported['planning_policies']),int(accepted))
                self.assertEqual(any(w['code']=='INVALID_JSON_FIELD' for w in imported.warnings),not accepted)
