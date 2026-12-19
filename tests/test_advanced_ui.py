import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
class AdvancedUITests(unittest.TestCase):
    def setUp(self):
        from stockzero.storage import LocalStore
        self.folder=TemporaryDirectory();self.store=LocalStore(self.folder.name)
        self.store_patch=patch("stockzero.storage.LocalStore",lambda:self.store);self.store_patch.start()
    def tearDown(self):
        self.store_patch.stop();self.folder.cleanup()
    def app(self):
        return AppTest.from_string('from stockzero.advanced_ui import render_advanced_tools\nrender_advanced_tools()').run(timeout=20)
    def test_continuous_confirmation_and_stale_result(self):
        app=self.app();self.assertFalse(app.exception)
        self.assertTrue(app.button[0].disabled)
        app.text_input[0].input('SYNTHETIC_TEST_SUPPLIER').run()
        app.checkbox[0].check().run();app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertIn('advanced_result_continuous review',app.session_state)
        next(x for x in app.text_input if x.label=='Proposal reviewer').input('SYNTHETIC_REVIEWER').run()
        next(x for x in app.text_input if x.label=='Proposal review notes').input('Synthetic test only').run()
        next(x for x in app.button if x.label=='Record proposal review').click().run()
        self.assertIn('review',app.session_state['advanced_result_continuous review'])
        app.number_input[0].set_value(50).run()
        self.assertNotIn('advanced_result_continuous review',app.session_state)
    def test_batch_and_supplier_inputs_have_confirmation_gates(self):
        app=self.app()
        for option in ['Batch expiry','Supplier comparison','Location transfers']:
            app.selectbox[0].select(option).run()
            self.assertFalse(app.exception)
            self.assertTrue(app.button[0].disabled)

    def test_shadow_records_require_a_real_reviewed_plan(self):
        app=AppTest.from_string("from stockzero.advanced_ui import render_shadow_tools\nfrom stockzero.storage import LocalStore\nrender_shadow_tools(LocalStore())")
        app.session_state['p2_reviewed']='stale approval'
        app.run(timeout=20)
        self.assertFalse(app.exception)
        self.assertTrue(any('Review and export' in item.value for item in app.info))
        self.assertEqual(len(app.button),0)
