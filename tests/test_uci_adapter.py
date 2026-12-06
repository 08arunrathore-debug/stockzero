"""Keep simulated economics precise and UCI selection strictly pre-holdout."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import openpyxl
import pandas as pd


MODULE_PATH = Path(__file__).resolve().parents[1] / "3_prepare_uci_retail.py"
spec = importlib.util.spec_from_file_location("prepare_uci_retail", MODULE_PATH)
uci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uci)


def sample_transactions():
    weeks = pd.date_range("2020-01-06", periods=96, freq="W-MON")
    cutoff = weeks[-8]
    rows = []
    # The 41st product has huge holdout sales but must not displace a training product.
    for number in range(41):
        for week in weeks:
            holdout = week >= cutoff
            rows.append({"Invoice": "123", "StockCode": str(10000 + number),
                         "Country": "United Kingdom", "Quantity": 100000 if number == 40 and holdout else 41 - number,
                         "Price": 1000.0 if holdout else 0.5, "InvoiceDate": week})
    return pd.DataFrame(rows), weeks


class UCIAdapterTests(unittest.TestCase):
    def test_import_does_not_read_source_workbook(self):
        with patch("pandas.read_excel") as reader:
            new_spec = importlib.util.spec_from_file_location("uci_import_check", MODULE_PATH)
            module = importlib.util.module_from_spec(new_spec)
            new_spec.loader.exec_module(module)
        reader.assert_not_called()

    def test_subcent_holding_cost_is_not_rounded_away(self):
        top = pd.DataFrame({"StockCode": ["10000", "10001"], "med_price": [.5, .99]})
        econ = uci.build_assumed_economics(top)
        self.assertAlmostEqual(econ.loc[0, "Weekly_Holding_Cost"], .003)
        self.assertAlmostEqual(econ.loc[1, "Unit_Cost"], .396)
        ratio = econ.loc[0, "Unit_Margin_Stockout_Cost"] / (
            econ.loc[0, "Unit_Margin_Stockout_Cost"] + econ.loc[0, "Weekly_Holding_Cost"])
        self.assertAlmostEqual(ratio, .9900990099009901)
        # Changes to economics cannot silently alter assumed stock or lead times.
        rng = np.random.default_rng(7)
        np.testing.assert_array_equal(econ["Lead_Time_Weeks"], rng.choice([1, 2, 3], size=2))
        np.testing.assert_array_equal(econ["On_Hand_Stock"], rng.integers(20, 200, size=2))

    def test_rejects_invalid_median_prices_and_nonfinite_source(self):
        for price in (np.nan, np.inf, -np.inf, 0, -1, "bad"):
            with self.subTest(price=price), self.assertRaisesRegex(ValueError, "finite and strictly positive"):
                uci.build_assumed_economics(pd.DataFrame({"StockCode": ["10000"], "med_price": [price]}))
        raw, _ = sample_transactions()
        raw["Quantity"] = raw["Quantity"].astype(float)
        raw.loc[0, "Quantity"] = np.inf
        with self.assertRaisesRegex(ValueError, "must be finite"):
            uci.clean_transactions(raw)

    def test_holdout_cannot_change_selection_or_price_estimate(self):
        raw, weeks = sample_transactions()
        clean = uci.clean_transactions(raw)
        sales, econ, cutoff, last_week = uci.build_window(clean, weeks, 0)
        self.assertEqual(cutoff, weeks[-8])
        self.assertEqual(last_week, weeks[-1])
        self.assertEqual(len(econ), 40)
        self.assertNotIn("10040", econ.SKU.tolist())
        self.assertEqual(len(sales), 96 * 40)
        np.testing.assert_allclose(econ.Unit_Cost, .2)
        np.testing.assert_allclose(econ.Weekly_Holding_Cost, .003)

    def test_saved_workbook_retains_subcent_cost_in_separate_directory(self):
        raw, _ = sample_transactions()
        frames = {uci.SOURCE_SHEETS[0]: raw.iloc[:2000], uci.SOURCE_SHEETS[1]: raw.iloc[2000:]}
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory) / "corrected"
            with patch.object(uci.pd, "read_excel", return_value=frames):
                paths = uci.prepare_workbooks("original_source.xlsx", output_dir, offsets=[0])
            self.assertEqual(paths, [output_dir / "uci_window_00.xlsx"])
            workbook = openpyxl.load_workbook(paths[0], data_only=True)
            sheet = workbook["SKU_Economics"]
            self.assertAlmostEqual(sheet["E2"].value, .003)
            self.assertEqual(sheet["E2"].number_format, '"£"#,##0.000000')
            workbook.close()

    def test_cli_keeps_offsets_and_accepts_source_and_output_overrides(self):
        with patch.object(uci, "prepare_workbooks", return_value=[]) as prepare:
            uci.main(["--input", "source.xlsx", "--output-dir", "corrected", "--offsets", "8", "16"])
        prepare.assert_called_once_with(Path("source.xlsx"), Path("corrected"), [8, 16])


if __name__ == "__main__":
    unittest.main()
