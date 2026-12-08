from copy import deepcopy
from datetime import timedelta
from io import BytesIO
import json
from decimal import Decimal
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
import unittest

import numpy as np
import openpyxl
import pandas as pd
from streamlit.testing.v1 import AppTest

from stockzero.cli import main
from stockzero.domain.schemas import CanonicalDataset,timestamp
from stockzero.forecasting import forecast
from stockzero.forecasting.transforms import CausalLogQuantileRegressor
from stockzero.ingestion.pipeline import normalize_sources
from stockzero.ingestion.readers import read_tables
from stockzero.jobs import LocalJob
from stockzero.replenishment.policy import plan_replenishment
from stockzero.reporting import verify_plan
from stockzero.storage import read_json,write_json
from tests.test_phase2_planning import fixture,POLICY,ORIGIN

ROOT=Path(__file__).resolve().parents[1];FIXTURE=ROOT/'tests/fixtures/phase2'

class Phase2WorkflowTests(unittest.TestCase):
    def test_real_biff_xls_and_error_fixture(self):
        tables=read_tables(FIXTURE/'Formate.xls')
        self.assertEqual([t['sheet'] for t in tables],['Blätt1','ÖÄÜ','Blätt3','Formate'])
        self.assertEqual(tables[0]['rows'][1][1].date().isoformat(),'2005-02-23')
        self.assertEqual(tables[2]['rows'][0][0],100)
        with self.assertRaisesRegex(ValueError,'EXCEL_ERROR_CELL'):read_tables(FIXTURE/'formula_test_sjmachin.xls')
    def test_multifile_cli_import_to_reviewed_export(self):
        sources=[str(FIXTURE/name) for name in ('sales.csv','inventory.csv','supplier.csv','orders.csv','receipts.csv')]
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);data=folder/'dataset.json';bundle=folder/'forecast.json';plan=folder/'plan.json';book=folder/'draft.xlsx'
            self.assertEqual(main(['import',*sources,'--profile',str(FIXTURE/'profile.json'),'--rules',str(FIXTURE/'rules.json'),'--output',str(data)]),0)
            dataset=read_json(data)
            self.assertEqual(len(dataset['tables']['demand_periods']),24)
            self.assertEqual(dataset['tables']['supplier_items'][0]['unit_price'],'0.5')
            self.assertTrue(all(p['reconciliation']['record_counts_balanced'] for p in dataset['provenance']))
            self.assertEqual(main(['forecast',str(data),'--as-of',ORIGIN,'--horizon','8','--output',str(bundle)]),0)
            self.assertEqual(main(['plan',str(data),'--forecast',str(bundle),'--policy',str(FIXTURE/'policy.json'),'--output',str(plan)]),0)
            line=read_json(plan)['lines'][0]
            self.assertEqual((line['feasible_qty'],line['purchase_qty'],Decimal(line['estimated_total'])),(12,'1',Decimal(6)))
            self.assertEqual(main(['export',str(plan),'--forecast',str(bundle),'--dataset',str(data),'--reviewer','test','--reason','checked fixture','--output',str(book)]),0)
            self.assertTrue(book.is_file());self.assertTrue(book.with_suffix('.manifest.json').is_file())

    def test_budget_replanning_is_reprojected_and_reverified(self):
        data=fixture(demand=100,stock=0,lead=0,pack=10)
        policy={**POLICY,'budgets':{'INR':25},'allocation_utility':'avoided uncovered pieces','allow_partial':True}
        plan=plan_replenishment(data,forecast(data,8,as_of=ORIGIN),policy)
        self.assertEqual(plan.lines[0]['feasible_qty'],50)
        self.assertEqual(plan.lines[0]['status'],'PARTIAL');verify_plan(plan)
        self.assertEqual(plan.projections[0]['fulfilled'],50)
        policy.pop('allocation_utility');blocked=plan_replenishment(data,forecast(data,8,as_of=ORIGIN),policy)
        self.assertEqual(blocked.lines[0]['feasible_qty'],0);verify_plan(blocked)

    def test_worker_success_cancellation_and_timeout_cleanup(self):
        data=fixture();job=LocalJob('forecast',{'dataset':data.to_dict(),'horizon':8,'config':{},'as_of':ORIGIN})
        for _ in range(3000):
            if job.poll() is not None:break
            time.sleep(.01)
        value,metrics=job.result();self.assertEqual(value['series'][0]['status'],'FORECAST');self.assertFalse(job.folder.exists())
        job=LocalJob('forecast',{'dataset':data.to_dict(),'horizon':8,'config':{},'as_of':ORIGIN});job.cancel();folder=job.folder
        with self.assertRaisesRegex(ValueError,'USER_CANCELLED'):job.result()
        self.assertFalse(folder.exists())
        job=LocalJob('forecast',{'dataset':data.to_dict(),'horizon':8,'config':{},'as_of':ORIGIN},timeout=.001)
        time.sleep(.01);job.poll()
        with self.assertRaisesRegex(ValueError,'TIME_LIMIT'):job.result()

    def test_log_transform_only_inverse_quantiles(self):
        class Model:
            def fit(self,x,y):self.y=y
            def predict(self,x,**kwargs):return np.tile([0,np.log(2),np.log(3)],(len(x),1))
        base=Model();model=CausalLogQuantileRegressor(base,['sku','lag_1'])
        frame=pd.DataFrame({'sku':['A','B'],'lag_1':[10.,40.],'history_scale_52w':[10.,20.]})
        model.fit(frame,pd.Series([10.,40.]));np.testing.assert_allclose(base.y,[np.log(2),np.log(3)])
        np.testing.assert_allclose(model.predict(frame,output_type='quantiles'),[[0,10,20],[0,20,40]])
        with self.assertRaisesRegex(ValueError,'mean'):model.predict(frame,output_type='mean')

    def test_phase2_ui_opens_without_breaking_legacy(self):
        app=AppTest.from_file(str(ROOT/'app.py')).run(timeout=30)
        next(r for r in app.radio if r.label=='Workflow').set_value('Phase 2 import and planning').run(timeout=30)
        self.assertFalse(app.exception)
        self.assertTrue(any('Upload sales history' in item.value for item in app.info))
        next(r for r in app.radio if r.label=='Workflow').set_value('Weekly TabICL').run(timeout=30)
        self.assertFalse(app.exception)
        self.assertTrue(any(b.label=='Run forecast' for b in app.button))

    def test_phase2_ui_multifile_to_reviewed_download(self):
        def uploaded(path):
            blob=path.read_bytes()
            return SimpleNamespace(name=path.name,size=len(blob),getvalue=lambda:blob)
        settings=json.dumps({'profile':read_json(FIXTURE/'profile.json'),'rules':read_json(FIXTURE/'rules.json')}).encode()
        files=[uploaded(FIXTURE/n) for n in ('sales.csv','inventory.csv','supplier.csv','orders.csv','receipts.csv')]
        def uploader(label,*args,**kwargs):
            if label=='Source files':return files
            if label=='Saved mapping profile (optional)':return SimpleNamespace(getvalue=lambda:settings)
            return None
        def finish(app):
            for _ in range(80):
                if 'p2_job' not in app.session_state:break
                time.sleep(.03);app.run(timeout=30)
            self.assertNotIn('p2_job',app.session_state)
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
        with patch('streamlit.file_uploader',side_effect=uploader):
            app=AppTest.from_file(str(ROOT/'app.py')).run(timeout=30)
            next(r for r in app.radio if r.label=='Workflow').set_value('Phase 2 import and planning').run(timeout=30)
            next(c for c in app.checkbox if c.label.startswith('I reviewed')).check().run(timeout=30)
            next(b for b in app.button if b.label=='Validate and import').click().run(timeout=30);finish(app)
            self.assertEqual(len(app.session_state['p2_dataset']['demand_periods']),24)
            next(t for t in app.text_input if t.label.startswith('Planning origin')).set_value(ORIGIN).run(timeout=30)
            next(b for b in app.button if b.label=='Forecast imported history').click().run(timeout=30);finish(app)
            next(m for m in app.multiselect if m.label=='Confirmed absent records').set_value(['customer_commitments']).run(timeout=30)
            next(b for b in app.button if b.label=='Plan and revalidate quantities').click().run(timeout=30);finish(app)
            self.assertEqual(app.session_state['p2_plan'].lines[0]['feasible_qty'],12)
            next(t for t in app.text_input if t.label=='Local reviewer').set_value('UI test').run(timeout=30)
            next(t for t in app.text_input if t.label=='Review notes').set_value('Checked synthetic example').run(timeout=30)
            next(b for b in app.button if b.label=='Record review and prepare draft export').click().run(timeout=30)
            self.assertFalse(app.exception);self.assertIn('p2_reviewed',app.session_state)

if __name__=='__main__':unittest.main()
