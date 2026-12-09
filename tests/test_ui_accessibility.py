"""Sequential upload semantics behind the browser accessibility reproducer."""
import json
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/'tests/fixtures/phase2'


def uploaded(path):
    blob=path.read_bytes()
    return SimpleNamespace(name=path.name,size=len(blob),getvalue=lambda:blob)


class SequentialProfileTests(unittest.TestCase):
    def setUp(self):
        self.files=[uploaded(FIXTURE/name) for name in ('sales.csv','inventory.csv','supplier.csv','orders.csv','receipts.csv')]
        self.settings={'profile':json.loads((FIXTURE/'profile.json').read_text()),'rules':json.loads((FIXTURE/'rules.json').read_text())}
        self.profile=None

    def uploader(self,label,*args,**kwargs):
        if label=='Source files':return self.files
        if label=='Saved mapping profile (optional)':return self.profile
        return None

    def supply_profile(self,settings=None):
        blob=json.dumps(settings or self.settings).encode()
        self.profile=SimpleNamespace(getvalue=lambda:blob)

    def open(self):
        app=AppTest.from_file(str(ROOT/'app.py')).run(timeout=30)
        next(r for r in app.radio if r.label=='Workflow').set_value('Phase 2 import and planning').run(timeout=30)
        self.assertFalse(app.exception)
        return app

    def test_source_then_profile_restores_semantics_and_forecasts(self):
        with patch('streamlit.file_uploader',side_effect=self.uploader):
            app=self.open()
            self.assertFalse(app.session_state['p2_complete'])
            self.assertEqual(app.session_state['p2_uom'],'')
            self.supply_profile();app.run(timeout=30)
            self.assertFalse(app.exception)
            self.assertTrue(app.session_state['p2_complete'])
            self.assertEqual(app.session_state['p2_uom'],'piece')
            self.assertEqual(app.session_state['p2_location'],'A')
            self.assertFalse(app.session_state['p2_confirm'])
            self.assertTrue(next(b for b in app.button if b.label=='Validate and import').disabled)
            next(c for c in app.checkbox if c.label.startswith('I reviewed')).check().run(timeout=30)
            next(b for b in app.button if b.label=='Validate and import').click().run(timeout=30)
            for _ in range(100):
                if 'p2_job' not in app.session_state:break
                time.sleep(.03);app.run(timeout=30)
            self.assertNotIn('p2_job',app.session_state)
            self.assertFalse(app.error)
            data=app.session_state['p2_dataset']
            self.assertTrue(all(r['coverage'] for r in data['demand_periods']))
            self.assertEqual(data['products'][0]['base_uom'],'piece')
            # Check usable observations, not merely whether an upload succeeded.
            from stockzero.forecasting import forecast
            result=forecast(data,8,as_of='2026-12-07')
            self.assertEqual(result.series[0]['status'],'FORECAST')
            self.assertEqual(result.series[0]['usable_observations'],24)

    def test_same_profile_preserves_edits_new_content_requires_review(self):
        with patch('streamlit.file_uploader',side_effect=self.uploader):
            app=self.open();self.supply_profile();app.run(timeout=30)
            next(c for c in app.checkbox if c.label.startswith('Each supplied period')).uncheck().run(timeout=30)
            next(t for t in app.text_input if t.label.startswith('Confirmed base unit')).set_value('kg quantum').run(timeout=30)
            next(c for c in app.checkbox if c.label.startswith('I reviewed')).check().run(timeout=30)
            app.run(timeout=30)
            self.assertFalse(app.session_state['p2_complete'])
            self.assertEqual(app.session_state['p2_uom'],'kg quantum')
            self.assertTrue(app.session_state['p2_confirm'])
            app.session_state['p2_reviewed']='stale approval'
            changed=json.loads(json.dumps(self.settings));changed['rules']['base_uom']='carton';changed['rules']['hidden_rows']='include'
            self.supply_profile(changed);app.run(timeout=30)
            self.assertFalse(app.exception)
            self.assertTrue(app.session_state['p2_complete'])
            self.assertEqual(app.session_state['p2_uom'],'carton')
            self.assertEqual(app.session_state['p2_hidden_rows'],'include')
            self.assertFalse(app.session_state['p2_confirm'])
            self.assertNotIn('p2_reviewed',app.session_state)

    def test_invalid_profile_rule_type_is_shown_without_crashing(self):
        with patch('streamlit.file_uploader',side_effect=self.uploader):
            app=self.open();changed=json.loads(json.dumps(self.settings));changed['rules']['complete_extract']='yes'
            self.supply_profile(changed);app.run(timeout=30)
            self.assertFalse(app.exception)
            self.assertTrue(any('SAVED_PROFILE_RULE_TYPE' in e.value for e in app.error))


if __name__=='__main__':unittest.main()
