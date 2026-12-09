"""Reviewed service exports preserve results and large confirmed assumptions."""
from copy import deepcopy
from io import BytesIO
import json
import unittest
import openpyxl

from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.reporting import review_plan,export_workbook
from stockzero.domain.contracts import validate_contracts
from tests.test_phase2_planning import fixture,POLICY,ORIGIN
from tests.test_advanced_scenario_policy import spec


class ScenarioExportTests(unittest.TestCase):
    def test_fill_service_columns_match_reviewed_plan(self):
        data=fixture(stock=0,lead=0,pack=1);bundle=forecast(data,8,as_of=ORIGIN)
        line_policy={**POLICY,'target_metric':'fill_rate','service_target':.9}
        plan=review_plan(plan_replenishment(data,bundle,line_policy),'Tester','Confirmed unit and objective')
        book=openpyxl.load_workbook(BytesIO(export_workbook(plan,bundle,data)))
        try:
            ws=book['Purchase_Recommendations'];head={c.value:c.column for c in ws[5]}
            for field in ('target_metric','requested_service_target','scenario_fill_rate','scenario_cycle_service','scenario_target_met'):
                self.assertEqual(ws.cell(6,head[field]).value,plan.lines[0][field])
            self.assertEqual(ws.cell(6,head['target_metric']).value,'fill_rate')
        finally:book.close()

    def test_large_joint_assumptions_roundtrip_losslessly_in_numbered_manifest_parts(self):
        data=fixture(stock=0,lead=0,pack=1);bundle=forecast(data,8,as_of=ORIGIN)
        cases=[{'path_index':i%len(bundle.series[0]['paths']),'lead_days':0,'next_review_lead_days':0} for i in range(700)]
        assumption=spec(bundle,cases)
        plan=review_plan(plan_replenishment(data,bundle,{**POLICY,'joint_demand_lead_scenarios':assumption,'max_joint_scenarios':2}),
                         'Tester','Explicit bounded stress cases')
        book=openpyxl.load_workbook(BytesIO(export_workbook(plan,bundle,data)))
        try:
            rows={r[0]:r[1] for r in book['Assumptions_Manifest'].iter_rows(min_row=6,min_col=2,max_col=3,values_only=True)}
            prefix='policy.joint_demand_lead_scenarios.cases.part.'
            parts=[rows[k] for k in sorted(rows) if k.startswith(prefix)]
            self.assertGreater(len(parts),1)
            self.assertEqual(json.loads(''.join(parts)),cases)
            self.assertTrue(all(len(v)<=32767 for v in rows.values() if isinstance(v,str)))
        finally:book.close()

    def test_authoritative_policy_json_preserves_dot_containing_keys(self):
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN)
        policy={**POLICY,'audit.note':'literal','audit':{'note':'nested'}}
        plan=review_plan(plan_replenishment(data,bundle,policy),'Tester','Exact policy review')
        book=openpyxl.load_workbook(BytesIO(export_workbook(plan,bundle,data)))
        try:
            rows={r[0]:r[1] for r in book['Assumptions_Manifest'].iter_rows(min_row=6,min_col=2,max_col=3,values_only=True)}
            restored=json.loads(rows['authoritative.policy_json'])
            self.assertEqual(restored['audit.note'],'literal')
            self.assertEqual(restored['audit']['note'],'nested')
        finally:book.close()

    def test_canonical_policy_accepts_valid_spec_and_rejects_noninteger_lead(self):
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN)
        assumption=spec(bundle,[{'path_index':0,'lead_days':7,'next_review_lead_days':7}])
        data['planning_policies'].append({'sku_id':'001','location_id':'A','lead_time_mode':'joint','joint_demand_lead_scenarios':assumption})
        self.assertEqual(validate_contracts(data),[])
        data['planning_policies'][0]['joint_demand_lead_scenarios']['cases'][0]['lead_days']='7'
        errors=validate_contracts(data)
        self.assertTrue(any('SCENARIO_INTEGER_REQUIRED' in i.message for i in errors))


if __name__=='__main__':unittest.main()
