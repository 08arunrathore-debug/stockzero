import importlib.util
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

spec = importlib.util.spec_from_file_location('engine', Path(__file__).resolve().parents[1] / '2_stockzero_engine.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.dates = pd.date_range('2023-01-02', periods=60, freq='7D')
        self.sales = pd.DataFrame({'week_date': self.dates, 'sku': 'A', 'units_sold': 20.})
        self.econ = pd.DataFrame([{'SKU':'A','Unit_Cost':10., 'Unit_Margin_Stockout_Cost':5., 'Weekly_Holding_Cost':.2, 'Lead_Time_Weeks':2, 'On_Hand_Stock':3}])

    def test_features_do_not_depend_on_future_sales(self):
        changed = self.sales.copy()
        changed.loc[55:, 'units_sold'] = [0, 0, 100, 100, 100]
        a = engine.build_global_panel(self.sales, self.econ, True)
        b = engine.build_global_panel(changed, self.econ, True)
        cols = engine.FEATURES + ['baseline_raw_ma4']
        pd.testing.assert_frame_equal(a.loc[a.week_date <= self.dates[55], cols].reset_index(drop=True), b.loc[b.week_date <= self.dates[55], cols].reset_index(drop=True))
        self.assertEqual(b.week_date.max(), self.dates[-1] + pd.Timedelta(weeks=1))
        self.assertEqual(b.iloc[-1].lag_1, 100)

    def test_stockout_history_and_cost(self):
        clean, flags = engine.cleaned_history([20]*8 + [0,0,20])
        self.assertEqual(flags.sum(), 2)
        self.assertTrue(np.isnan(clean.iloc[8]))
        self.assertEqual(engine.compute_inventory_cost(np.array([10,2]),np.array([5,5]),np.array([3,3]),np.array([1,1])),18)

    def test_safety_stock_changes_with_cost_ratio(self):
        history = [10, 20, 30, 40]
        median = engine.safety_stock_target(history, .5)
        high = engine.safety_stock_target(history, .97)
        higher = engine.safety_stock_target(history, .99)
        self.assertAlmostEqual(median, 25)
        self.assertGreater(high, median)
        self.assertGreater(higher, high)

    def test_reject_duplicate_week(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'bad.xlsx'
            sales = pd.concat([self.sales, self.sales.iloc[[0]]]).rename(columns={'week_date':'Week_Date','sku':'SKU_Code','units_sold':'Units_Sold'})
            with pd.ExcelWriter(path) as writer:
                sales.to_excel(writer,sheet_name='Sales_Export',index=False)
                self.econ.to_excel(writer,sheet_name='SKU_Economics',index=False)
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                engine.load_workbook(path)

class PipelineTests(unittest.TestCase):
    def test_export_uses_next_week_and_live_formulas(self):
        import sys
        import types
        import openpyxl
        from unittest.mock import patch
        class FakeRegressor:
            def __init__(self, **kwargs): pass
            def fit(self, features, target): return self
            def predict(self, features, output_type, alphas):
                return np.tile(np.linspace(20, 30, len(alphas)), (len(features), 1))
        dates = pd.date_range('2023-01-02', periods=62, freq='7D')
        sales = pd.DataFrame({'Week_Date':dates,'SKU_Code':'A','Units_Sold':20})
        econ = pd.DataFrame([{'SKU':'A','Unit_Cost':10,'Unit_Margin_Stockout_Cost':5,'Weekly_Holding_Cost':.2,'Lead_Time_Weeks':2,'On_Hand_Stock':3}])
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'sales.xlsx'; output = Path(tmp)/'po.xlsx'
            with pd.ExcelWriter(source) as writer:
                sales.to_excel(writer,sheet_name='Sales_Export',index=False)
                econ.to_excel(writer,sheet_name='SKU_Economics',index=False)
            with patch.dict(sys.modules, {'tabicl':types.SimpleNamespace(TabICLRegressor=FakeRegressor)}):
                engine.run_stockzero(str(source), 8, output)
            wb = openpyxl.load_workbook(output)
            self.assertEqual(wb['Purchase_Order']['G2'].value, '=MAX(0,ROUNDUP(E2-F2,0))')
            self.assertEqual(wb['Backtest_Summary']['B2'].value, str((dates[-1]+pd.Timedelta(weeks=1)).date()))

if __name__ == '__main__':
    unittest.main()
