from io import BytesIO
import unittest
import json
import openpyxl
from stockzero.forecasting import forecast
from stockzero.forecasting.ui_contract import configured_controls,method_identity
from stockzero.replenishment.policy import plan_replenishment
from stockzero.reporting import review_plan,export_workbook
from stockzero.worker import run
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


class ForecastUIContractTests(unittest.TestCase):
    def test_selected_controls_cannot_be_overridden_by_advanced_json(self):
        base={'method':'adaptive','frequency':'W','timezone':'UTC','manual':{}}
        for extra in ({'method':'empirical'},{'fallback_method':'empirical'},{'manual':{'x':1}}):
            with self.assertRaisesRegex(ValueError,'FORECAST_SETTING_CONFLICT'):configured_controls(base,extra)
        self.assertEqual(configured_controls(base,{'adaptive_alpha':.3})['method'],'adaptive')
        with self.assertRaisesRegex(ValueError,'MUST_BE_OBJECT'):configured_controls(base,[])

    def test_actual_worker_and_reviewed_excel_identify_adaptive(self):
        data=fixture();config=configured_controls({'method':'adaptive'}, {'n_paths':64})
        value=run({'action':'forecast','payload':{'dataset':data.to_dict(),'horizon':4,'config':config,'as_of':ORIGIN}})
        from stockzero.forecasting import ForecastBundle
        bundle=ForecastBundle(**value);identity=method_identity(bundle)
        self.assertEqual(identity['requested_method'],'adaptive');self.assertEqual(identity['actual_methods'],['adaptive'])
        self.assertTrue(all(s['requested_method']=='adaptive' for s in bundle.series))
        plan=review_plan(plan_replenishment(data,bundle,POLICY),'test','Verified selected backend')
        book=openpyxl.load_workbook(BytesIO(export_workbook(plan,bundle,data)))
        fields={r[1].value:r[2].value for r in book['Assumptions_Manifest'] if len(r)>2}
        self.assertEqual(fields['forecast.config.method'],'adaptive')
        self.assertEqual(fields['forecast.identity.requested_method'],'adaptive')
        self.assertEqual(json.loads(fields['forecast.identity.actual_methods']),['adaptive'])

    def test_ineligible_method_does_not_become_another_backend(self):
        data=fixture();bundle=forecast(data,4,{'method':'seasonal'},ORIGIN)
        self.assertEqual(method_identity(bundle)['actual_methods'],[])
        self.assertTrue(all(s['status']=='NO_FORECAST' for s in bundle.series))
        chosen=forecast(data,4,{'method':'seasonal','fallback_method':'mean4'},ORIGIN)
        self.assertEqual(method_identity(chosen)['actual_methods'],['mean4'])
        self.assertTrue(chosen.series[0]['fallback_reason'])
