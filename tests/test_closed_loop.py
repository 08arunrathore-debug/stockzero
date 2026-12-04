import importlib.util
import unittest
from pathlib import Path
import numpy as np
import pandas as pd

spec=importlib.util.spec_from_file_location('diagnostic',Path(__file__).resolve().parents[1]/'validate_closed_loop.py')
mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

class ClosedLoopTests(unittest.TestCase):
    def test_features_match_engine_at_next_forecast_origin(self):
        dates=pd.date_range('2024-01-01',periods=60,freq='7D')
        values=[20.]*57+[0.,0.,24.]
        sales=pd.DataFrame({'sku':'A','week_date':dates,'units_sold':values})
        econ=pd.DataFrame([{'SKU':'A','Unit_Cost':10.,'Unit_Margin_Stockout_Cost':4.,'Weekly_Holding_Cost':.2,'Lead_Time_Weeks':2,'On_Hand_Stock':5}])
        expected=mod.engine.build_global_panel(sales,econ,include_next=True).iloc[-1]
        actual=mod.feature_row('A',dates[-1]+pd.Timedelta(weeks=1),values,econ.iloc[0])
        for key in mod.engine.FEATURES:
            if isinstance(actual[key],str): self.assertEqual(actual[key],expected[key])
            elif pd.isna(actual[key]): self.assertTrue(pd.isna(expected[key]))
            else: self.assertAlmostEqual(actual[key],expected[key],msg=key)

if __name__ == '__main__': unittest.main()
