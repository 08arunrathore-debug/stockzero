"""Confirmed reader semantics must apply before the UI previews a source."""
import json,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from streamlit.testing.v1 import AppTest

class ConfirmedReaderUITests(unittest.TestCase):
    def test_saved_encoding_is_used_for_preview_and_exact_import(self):
        root=Path(__file__).resolve().parents[1];fixture=root/'tests/fixtures/phase2'
        source=b'SKU,Warehouse,Week,Sold\nCAF\xc9,A,2026-06-22,8\n'
        profile=json.loads((fixture/'profile.json').read_text());profile['tables']=profile['tables'][:1]
        rules={**json.loads((fixture/'rules.json').read_text()),'encoding':'cp1252'}
        blob=json.dumps({'profile':profile,'rules':rules}).encode()
        def uploader(label,*args,**kwargs):
            if label=='Source files':return [SimpleNamespace(name='sales.csv',size=len(source),getvalue=lambda:source)]
            if label=='Saved mapping profile (optional)':return SimpleNamespace(getvalue=lambda:blob)
            return None
        with patch('streamlit.file_uploader',side_effect=uploader):
            app=AppTest.from_file(str(root/'app.py')).run(timeout=30)
            next(x for x in app.radio if x.label=='Workflow').set_value('Phase 2 import and planning').run(timeout=30)
            self.assertFalse(app.exception);self.assertFalse(app.error)
            next(x for x in app.checkbox if x.label.startswith('I reviewed')).check().run(timeout=30)
            next(x for x in app.button if x.label=='Validate and import').click().run(timeout=30)
            for _ in range(100):
                if 'p2_job' not in app.session_state:break
                time.sleep(.03);app.run(timeout=30)
            self.assertFalse(app.exception);self.assertFalse(app.error)
            self.assertEqual(app.session_state['p2_dataset']['demand_periods'][0]['sku_id'],'CAFÉ')
