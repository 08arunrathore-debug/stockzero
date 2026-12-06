"""Regression checks for workbook-mapping interaction."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest

import openpyxl
from streamlit.testing.v1 import AppTest


def sample():
    workbook = openpyxl.Workbook()
    workbook.active.title = 'Sales_Export'
    workbook.active.append(['Week_Date', 'SKU_Code', 'Units_Sold'])
    workbook.active.append(['2024-01-01', 'A', 1])
    economy = workbook.create_sheet('SKU_Economics')
    economy.append(['SKU', 'Unit_Cost', 'Unit_Margin_Stockout_Cost', 'Weekly_Holding_Cost', 'Lead_Time_Weeks', 'On_Hand_Stock'])
    economy.append(['A', 1, 2, .1, 1, 2])
    data = BytesIO()
    workbook.save(data)
    return data.getvalue()


class AppMappingTests(unittest.TestCase):
    def test_model_worse_than_cost_aware_baseline_warns(self):
        import hashlib
        import json
        root = Path(__file__).resolve().parents[1]
        signature = hashlib.sha256(json.dumps({
            'upload': None, 'mappings': {}, 'currency_choice': 'USD',
            'currency_code': 'USD', 'currency_symbol': None, 'holdout': 8,
            'model_path': str(root / 'models' / 'tabicl-regressor-v2-20260212.ckpt'),
            'weekly_review': True, 'date_format': 'auto', 'order_policy':'model', 'model_scaling':'none',
        }, sort_keys=True).encode('utf-8')).hexdigest()
        app = AppTest.from_file(str(root / 'app.py')).run(timeout=30)
        app.session_state['result'] = {
            'run_signature': signature, 'workbook': b'example', 'log': '',
            'metrics': {'currency':'USD', 'currency_symbol':'$',
                        'sku_level_comparison': {'sku_count': 1, 'model_higher_cost_count': 1},
                        'observed_sales_excluding_stockouts': {'rows': 7, 'excluded_rows': 1, 'costs': {'TabICL cost-aware': 12}},
                        'weekly_simulated_costs': {'Plain 4-week sales average': 20,
                          '4-week average plus cost-aware safety stock': 10, 'TabICL cost-aware': 15}}
        }
        app.run(timeout=30)
        self.assertFalse(app.exception)
        self.assertTrue(any('higher simulated cost' in warning.value for warning in app.warning))
        self.assertTrue(any('1 of 1 SKUs' in caption.value for caption in app.caption))
        self.assertTrue(any('excluding 1 flagged SKU-weeks' in markdown.value for markdown in app.markdown))
        next(box for box in app.checkbox if 'Normalize demand' in box.label).check().run(timeout=30)
        self.assertFalse(app.exception)
        with self.assertRaises(KeyError):
            app.session_state['result']

    def test_stale_results_are_removed_and_mapping_widgets_rerun(self):
        file = SimpleNamespace(getvalue=sample)
        with patch('streamlit.file_uploader', return_value=file):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run(timeout=30)
            self.assertFalse(app.exception)
            self.assertFalse(next(button.disabled for button in app.button if button.label == 'Run forecast'))
            app.session_state['result'] = {'run_signature': 'different run'}
            app.run(timeout=30)
            self.assertFalse(app.exception)
            with self.assertRaises(KeyError):
                app.session_state['result']


if __name__ == '__main__':
    unittest.main()
