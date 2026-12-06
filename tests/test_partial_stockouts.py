import importlib.util
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('partial_stockout_stress', ROOT/'tools/test_partial_stockouts.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class PartialStockoutStressTests(unittest.TestCase):
    def make_source(self, study):
        dates = pd.date_range('2024-01-01', periods=64, freq='7D')
        records, truth_records = [], []
        for sku in ('A','B'):
            for index, date in enumerate(dates):
                injected = index == 55
                records.append({'Week_Date':date, 'SKU_Code':sku, 'Units_Sold':0. if injected else 50.})
                truth_records.append({'week_date':date, 'sku':sku, 'true_demand':50.,
                                      'injected_stockout':injected})
        sales = pd.DataFrame(records)
        truth = pd.DataFrame(truth_records)
        economics = pd.DataFrame([{'SKU':sku, 'Unit_Cost':1., 'Unit_Margin_Stockout_Cost':4.,
                                   'Weekly_Holding_Cost':.02, 'Lead_Time_Weeks':2,
                                   'On_Hand_Stock':5.} for sku in ('A','B')])
        directory = study/'inputs_original/data'
        directory.mkdir(parents=True)
        workbook = directory/'messy_sales_export.xlsx'
        truth_path = directory/'messy_sales_export_ground_truth.csv'
        with pd.ExcelWriter(workbook, engine='openpyxl') as writer:
            sales.to_excel(writer, sheet_name='Sales_Export', index=False)
            economics.to_excel(writer, sheet_name='SKU_Economics', index=False)
        truth.to_csv(truth_path, index=False)
        return dates, sales, truth, economics, workbook, truth_path

    def test_positive_partial_flags_preserve_truth_and_original_files(self):
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory)
            dates, original_sales, original_truth, original_econ, source, truth_source = self.make_source(study)
            original_hash, truth_hash = mod.digest(source), mod.digest(truth_source)
            generated = mod.generate_stress_case(study, loader_path=ROOT/'2_stockzero_engine.py')
            self.assertEqual(generated['partial_stockout_rows'], 2)
            self.assertEqual(generated['positive_flagged_rows'], 2)
            self.assertEqual(generated['all_flagged_rows'], 4)
            self.assertEqual(mod.digest(source), original_hash)
            self.assertEqual(mod.digest(truth_source), truth_hash)
            exported = pd.read_excel(generated['workbook'], sheet_name=None)
            truth = pd.read_csv(generated['ground_truth'], parse_dates=['week_date'])
            pd.testing.assert_series_equal(truth.true_demand, original_truth.true_demand, check_dtype=False)
            pd.testing.assert_frame_equal(exported['SKU_Economics'], original_econ, check_dtype=False)
            sales = exported['Sales_Export']
            self.assertTrue(pd.api.types.is_datetime64_any_dtype(sales.Week_Date))
            merged = sales.merge(original_sales, on=['Week_Date','SKU_Code'], suffixes=('', '_source'))
            changed = merged.Units_Sold.ne(merged.Units_Sold_source)
            self.assertEqual(int(changed.sum()), 2)
            self.assertTrue((merged.loc[changed,'Units_Sold'] == 17.).all())
            self.assertTrue(merged.loc[changed,'Stockout'].all())
            self.assertTrue(merged.loc[changed,'Week_Date'].isin(dates[-8:]).all())
            self.assertEqual(truth.injected_stockout.sum(), 4)
            self.assertEqual(truth.source_injected_stockout.sum(), 2)

    def test_censored_or_incomplete_cumulative_training_blocks_are_excluded(self):
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory)
            dates, *_ = self.make_source(study)
            generated = mod.generate_stress_case(study, loader_path=ROOT/'2_stockzero_engine.py')
            engine = mod._load_engine(ROOT/'2_stockzero_engine.py')
            sales, economics = engine.load_workbook(generated['workbook'])
            cutoff = dates[-8]
            panel = engine.build_global_panel(sales[sales.week_date < cutoff], economics)
            training = engine.cumulative_training_frame(panel, 3, dates[52])
            # Origins 53-55 would contain a known week55 stockout or extend
            # beyond fit time. Only origin52's complete 52..54 block remains.
            self.assertEqual(len(training), 2)
            self.assertTrue(training.week_date.eq(dates[52]).all())
            np.testing.assert_allclose(training.cumulative_demand, 150.)
            self.assertTrue((training.week_date+pd.Timedelta(weeks=2) < cutoff).all())
            self.assertTrue(training.censored_count_4w.eq(0).all())


if __name__ == '__main__':
    unittest.main()
