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

    def test_known_flags_preserve_real_zeros_and_mask_positive_censored_sales(self):
        sales = self.sales.copy()
        sales['stockout'] = False
        sales.loc[53:54, 'units_sold'] = 0
        sales.loc[55, ['units_sold', 'stockout']] = [7, True]
        panel = engine.build_global_panel(sales, self.econ, True).set_index('week_date')
        self.assertFalse(panel.loc[self.dates[53], 'suspected_stockout'])
        self.assertFalse(panel.loc[self.dates[54], 'suspected_stockout'])
        self.assertTrue(panel.loc[self.dates[55], 'suspected_stockout'])
        self.assertEqual(panel.loc[self.dates[55], 'lag_1'], 0)
        self.assertTrue(np.isnan(panel.loc[self.dates[56], 'lag_1']))
        self.assertAlmostEqual(panel.loc[self.dates[56], 'ma_4w'], 20 / 3)

    def test_known_stockout_features_ignore_future_flags(self):
        sales = self.sales.copy()
        sales['stockout'] = False
        changed = sales.copy()
        changed.loc[55:, 'stockout'] = True
        before = engine.build_global_panel(sales, self.econ)
        after = engine.build_global_panel(changed, self.econ)
        columns = engine.FEATURES + ['baseline_raw_ma4']
        pd.testing.assert_frame_equal(before.loc[before.week_date <= self.dates[55], columns].reset_index(drop=True),
                                      after.loc[after.week_date <= self.dates[55], columns].reset_index(drop=True))
        self.assertTrue(np.isnan(after.loc[after.week_date == self.dates[56], 'lag_1'].iloc[0]))

    def test_stockout_flags_require_explicit_values(self):
        from io import BytesIO
        for bad in (None, '', 'unknown', 2, -1, .5):
            with self.subTest(value=bad):
                sales = self.sales.rename(columns={'week_date':'Week_Date', 'sku':'SKU_Code', 'units_sold':'Units_Sold'}).copy()
                sales['Stockout'] = pd.Series([False] * len(sales), dtype=object)
                sales.loc[20, 'Stockout'] = bad
                data = BytesIO()
                with pd.ExcelWriter(data) as writer:
                    sales.to_excel(writer, sheet_name='Sales_Export', index=False)
                    self.econ.to_excel(writer, sheet_name='SKU_Economics', index=False)
                with self.assertRaisesRegex(ValueError, 'Stockout must be explicitly'):
                    engine.load_workbook(BytesIO(data.getvalue()))

    def test_safety_stock_changes_with_cost_ratio(self):
        history = [10, 20, 30, 40]
        median = engine.safety_stock_target(history, .5)
        high = engine.safety_stock_target(history, .97)
        higher = engine.safety_stock_target(history, .99)
        self.assertAlmostEqual(median, 25)
        self.assertGreater(high, median)
        self.assertGreater(higher, high)

    def test_missing_sheet_reports_available_names(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sales.xlsx'
            wb = openpyxl.Workbook(); wb.active.title = 'My Sales'; wb.save(path)
            with self.assertRaisesRegex(ValueError, 'Missing sheet: Sales_Export.*My Sales'):
                engine.load_workbook(path)

    def test_reject_missing_economics_sku(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'missing_sku.xlsx'
            sales = self.sales.rename(columns={'week_date':'Week_Date','sku':'SKU_Code','units_sold':'Units_Sold'})
            economics = self.econ.copy()
            economics.loc[0,'SKU'] = None
            with pd.ExcelWriter(path) as writer:
                sales.to_excel(writer, sheet_name='Sales_Export', index=False)
                economics.to_excel(writer, sheet_name='SKU_Economics', index=False)
            with self.assertRaisesRegex(ValueError, 'missing SKU'):
                engine.load_workbook(path)

    def test_ambiguous_dates_require_explicit_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'dates.xlsx'
            sales=self.sales.rename(columns={'week_date':'Week_Date','sku':'SKU_Code','units_sold':'Units_Sold'}).copy()
            sales['Week_Date']=sales.Week_Date.dt.strftime('%d/%m/%Y')
            with pd.ExcelWriter(path) as writer:
                sales.to_excel(writer,sheet_name='Sales_Export',index=False)
                self.econ.to_excel(writer,sheet_name='SKU_Economics',index=False)
            with self.assertRaisesRegex(ValueError, 'Ambiguous date'):
                engine.load_workbook(path)
            result,_=engine.load_workbook(path,date_format='dmy')
            self.assertEqual(result.week_date.iloc[0], self.dates[0])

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
    def test_explicit_stockout_excludes_censored_training_targets_and_is_reported(self):
        import json
        import sys
        import types
        import openpyxl
        from unittest.mock import patch
        fitted = []
        class FakeRegressor:
            def __init__(self, **kwargs): pass
            def fit(self, features, target):
                fitted.append(target.to_numpy().tolist())
                return self
            def predict(self, features, output_type, alphas):
                return np.tile(np.linspace(20, 30, len(alphas)), (len(features), 1))
        dates = pd.date_range('2023-01-02', periods=62, freq='7D')
        sales = pd.DataFrame({'Week_Date':dates, 'SKU_Code':'A', 'Units_Sold':20, 'Stockout':False})
        sales.loc[52, 'Stockout'] = True
        sales.loc[52, 'Units_Sold'] = 7
        sales.loc[53, 'Units_Sold'] = 0
        sales.loc[60, 'Stockout'] = True
        econ = pd.DataFrame([{'SKU':'A','Unit_Cost':10,'Unit_Margin_Stockout_Cost':5,'Weekly_Holding_Cost':.2,'Lead_Time_Weeks':2,'On_Hand_Stock':3}])
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'sales.xlsx'; output = Path(tmp)/'po.xlsx'
            with pd.ExcelWriter(source) as writer:
                sales.to_excel(writer, sheet_name='Sales_Export', index=False)
                econ.to_excel(writer, sheet_name='SKU_Economics', index=False)
            with patch.dict(sys.modules, {'tabicl':types.SimpleNamespace(TabICLRegressor=FakeRegressor)}):
                engine.run_stockzero(str(source), 8, output)
            self.assertEqual(fitted[0], [0.0])
            self.assertNotIn(7, fitted[1])
            self.assertIn(0, fitted[1])
            metrics = json.loads(output.with_name('po_metrics.json').read_text())
            self.assertEqual(metrics['stockout_handling'], 'provided weekly stockout flags')
            self.assertEqual(metrics['observed_sales_excluding_stockouts']['excluded_rows'], 1)
            self.assertEqual(metrics['observed_sales_excluding_stockouts']['rows'], 7)
            self.assertEqual(metrics['sku_level_comparison']['sku_count'], 1)
            wb = openpyxl.load_workbook(output)
            self.assertEqual(wb['Backtest_Detail']['E1'].value, 'Provided Stockout')
            self.assertEqual(wb['SKU_Backtest'].max_row, 2)
            self.assertEqual(wb['Backtest_Summary']['B14'].value, 'provided weekly stockout flags')
            wb.close()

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
            self.assertEqual(wb['Purchase_Order']['G2'].value, '=MAX(0,ROUNDUP(E2-F2-J2+K2,0))')
            self.assertIn('assumed zero', wb['Backtest_Summary']['B12'].value)
            self.assertEqual(wb['Backtest_Summary']['B2'].value, str((dates[-1]+pd.Timedelta(weeks=1)).date()))

    def test_currency_formats_and_validation(self):
        import json
        import sys
        import types
        import openpyxl
        from unittest.mock import patch
        from currencies import resolve_currency

        class FakeRegressor:
            def __init__(self, **kwargs): pass
            def fit(self, features, target): return self
            def predict(self, features, output_type, alphas):
                return np.tile(np.linspace(20, 30, len(alphas)), (len(features), 1))

        for code in ('US', 'USDD', '1NR', 'éur'):
            with self.assertRaises(ValueError): resolve_currency(code, 'X')
        for symbol in ('', 'bad"symbol', 'bad\nsymbol'):
            with self.assertRaises(ValueError): resolve_currency('CHF', symbol)
        self.assertEqual(resolve_currency('inr').symbol, '₹')
        self.assertEqual(resolve_currency('JPY').decimal_places, 0)
        dates = pd.date_range('2023-01-02', periods=62, freq='7D')
        sales = pd.DataFrame({'Week_Date':dates,'SKU_Code':'A','Units_Sold':20})
        econ = pd.DataFrame([{'SKU':'A','Unit_Cost':10,'Unit_Margin_Stockout_Cost':5,'Weekly_Holding_Cost':.2,'Lead_Time_Weeks':2,'On_Hand_Stock':3}])
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'sales.xlsx'
            with pd.ExcelWriter(source) as writer:
                sales.to_excel(writer,sheet_name='Sales_Export',index=False)
                econ.to_excel(writer,sheet_name='SKU_Economics',index=False)
            for code, symbol in [('INR',None), ('JPY',None), ('CHF','Fr')]:
                with self.subTest(code=code):
                    output = Path(tmp)/f'{code}.xlsx'
                    with patch.dict(sys.modules, {'tabicl':types.SimpleNamespace(TabICLRegressor=FakeRegressor)}):
                        engine.run_stockzero(str(source), 8, output, currency=code, currency_symbol=symbol)
                    selected = resolve_currency(code, symbol)
                    wb = openpyxl.load_workbook(output)
                    po = wb['Purchase_Order']; summary = wb['Backtest_Summary']
                    self.assertIn(code, po['H1'].value)
                    self.assertIn(selected.symbol, po['H1'].value)
                    self.assertEqual(po['H2'].number_format, selected.excel_format)
                    self.assertEqual(po['I2'].number_format, selected.excel_format)
                    self.assertEqual(po['I2'].value, '=G2*H2')
                    self.assertEqual(po['G2'].value, '=MAX(0,ROUNDUP(E2-F2-J2+K2,0))')
                    self.assertEqual(summary['B4'].value, code)
                    self.assertEqual(summary['B5'].value, selected.symbol)
                    self.assertEqual(summary['B7'].number_format, selected.excel_format)
                    self.assertEqual(summary['B10'].number_format, selected.excel_format)
                    metrics = json.loads(output.with_name(output.stem+'_metrics.json').read_text())
                    self.assertEqual((metrics['currency'],metrics['currency_symbol']), (code,selected.symbol))

    def test_low_service_ratio_and_unrounded_purchase_order_target(self):
        import json
        import sys
        import types
        import openpyxl
        from unittest.mock import patch

        class FakeRegressor:
            def __init__(self, **kwargs): pass
            def fit(self, features, target): return self
            def predict(self, features, output_type, alphas):
                return np.tile(np.array(alphas) * 100 + .04, (len(features), 1))

        dates = pd.date_range('2023-01-02', periods=62, freq='7D')
        sales = pd.DataFrame({'Week_Date':dates, 'SKU_Code':'A', 'Units_Sold':20})
        econ = pd.DataFrame([{'SKU':'A', 'Unit_Cost':10, 'Unit_Margin_Stockout_Cost':1,
                              'Weekly_Holding_Cost':9, 'Lead_Time_Weeks':1, 'On_Hand_Stock':0}])
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'sales.xlsx'; output=Path(tmp)/'po.xlsx'
            with pd.ExcelWriter(source) as writer:
                sales.to_excel(writer,sheet_name='Sales_Export',index=False)
                econ.to_excel(writer,sheet_name='SKU_Economics',index=False)
            with patch.dict(sys.modules, {'tabicl':types.SimpleNamespace(TabICLRegressor=FakeRegressor)}):
                engine.run_stockzero(str(source), 8, output)
            wb=openpyxl.load_workbook(output); po=wb['Purchase_Order']
            self.assertAlmostEqual(po['C2'].value, .1)
            self.assertAlmostEqual(po['D2'].value, 50.04)
            self.assertAlmostEqual(po['E2'].value, 10.04)
            self.assertEqual(po['E2'].number_format, '0.0')
            self.assertEqual(po['G2'].value, '=MAX(0,ROUNDUP(E2-F2-J2+K2,0))')
            self.assertEqual(wb['Backtest_Summary']['A10'].value, 'Cost-aware baseline minus TabICL')
            self.assertEqual(wb['Backtest_Detail'].max_row, 9)
            metrics=json.loads(output.with_name(output.stem+'_metrics.json').read_text())
            for name, breakdown in metrics['weekly_cost_breakdown'].items():
                self.assertAlmostEqual(sum(breakdown.values()), metrics['weekly_simulated_costs'][name])
            self.assertAlmostEqual(engine.protection_target(50.04, 10.04, 1),10.04)

    def test_inventory_position_and_review_period(self):
        import json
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
        sales = pd.DataFrame({'Week_Date': dates, 'SKU_Code': 'A', 'Units_Sold': 20})
        base = {'SKU':'A', 'Unit_Cost':10, 'Unit_Margin_Stockout_Cost':5,
                'Weekly_Holding_Cost':.2, 'Lead_Time_Weeks':2, 'On_Hand_Stock':3}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'sales.xlsx'
            def write_source(econ):
                with pd.ExcelWriter(source) as writer:
                    sales.to_excel(writer, sheet_name='Sales_Export', index=False)
                    pd.DataFrame([econ]).to_excel(writer, sheet_name='SKU_Economics', index=False)

            write_source({**base, 'Open_Orders': 9})
            with self.assertRaisesRegex(ValueError, 'both Open_Orders and Backorders'):
                engine.load_workbook(source)
            for value in (None, -1):
                write_source({**base, 'Open_Orders': value, 'Backorders': 4})
                with self.assertRaisesRegex(ValueError, 'Invalid economics'):
                    engine.load_workbook(source)
            write_source({**base, 'open_orders': 9, 'backorders': 4})
            targets = []
            for review in (0, 1):
                output = Path(tmp) / f'po{review}.xlsx'
                with patch.dict(sys.modules, {'tabicl':types.SimpleNamespace(TabICLRegressor=FakeRegressor)}):
                    engine.run_stockzero(str(source), 8, output, review_period_weeks=review)
                wb = openpyxl.load_workbook(output)
                po = wb['Purchase_Order']
                self.assertEqual((po['J2'].value, po['K2'].value), (9, 4))
                self.assertEqual(po['G2'].value, '=MAX(0,ROUNDUP(E2-F2-J2+K2,0))')
                targets.append(po['E2'].value)
                metrics = json.loads(output.with_name(output.stem+'_metrics.json').read_text())
                self.assertEqual(metrics['purchase_order_policy']['review_period_weeks'], review)
                self.assertEqual(metrics['purchase_order_policy']['inventory_position_source'], 'provided')
            self.assertGreater(targets[1], targets[0])
            for invalid in (-1, 2, 0.0, True):
                with self.assertRaisesRegex(ValueError, 'Review period'):
                    engine.run_stockzero(str(source), review_period_weeks=invalid)

if __name__ == '__main__':
    unittest.main()
