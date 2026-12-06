"""Regional sample costs must retain precision without rewriting input history."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import openpyxl
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'tools' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


regional = load_tool('prepare_regional_samples')
overlay = load_tool('prepare_precision_overlay')


def write_sample(path, precise=False, changed_sales=False):
    workbook = openpyxl.Workbook()
    sales = workbook.active
    sales.title = 'Sales_Export'
    sales.append(['Week_Date', 'SKU_Code', 'Units_Sold'])
    for number, date in enumerate(pd.date_range('2020-01-06', periods=8, freq='7D')):
        sales.append([date.to_pydatetime(), 'A', number + int(changed_sales)])
    economics = workbook.create_sheet('SKU_Economics')
    economics.append(['SKU', 'Unit_Cost', 'Unit_Margin_Stockout_Cost', 'Weekly_Holding_Cost',
                      'Lead_Time_Weeks', 'On_Hand_Stock'])
    economics.append(['A', .632 if precise else .63, .948 if precise else .95,
                      .00948 if precise else .009, 2, 3.25 if precise else 3])
    notes = workbook.create_sheet('Source_Notes')
    notes.append(['Description', 'Source semantics must not silently change'])
    workbook.save(path)
    workbook.close()


class RegionalPrecisionTests(unittest.TestCase):
    def test_original_generator_does_not_read_archive_at_import(self):
        with patch('zipfile.ZipFile') as archive:
            load_tool('prepare_regional_samples')
        archive.assert_not_called()

    def test_monetary_precision_does_not_round_subcent_holding_away(self):
        cost, margin, holding = regional.assumed_economics(1.58)
        self.assertAlmostEqual(cost, .632)
        self.assertAlmostEqual(margin, .948)
        self.assertAlmostEqual(holding, .00948)
        self.assertNotEqual(holding, .009)
        self.assertAlmostEqual(margin / (margin + holding), 100 / 101)
        self.assertGreater(regional.assumed_economics(.01)[2], 0)

    def test_inventory_rounding_and_lead_are_preserved_separately(self):
        row = regional.sample_economics('A', 1.58, [12.25] * 88 + [900] * 8)
        self.assertEqual(row[0], 'A')
        self.assertEqual(row[4:], [2, 12])
        self.assertAlmostEqual(row[3], .00948)

    def test_invalid_prices_fail_instead_of_entering_economics(self):
        for value in (0, -1, float('nan'), float('inf'), True, 'bad'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                regional.assumed_economics(value)

    def test_overlay_changes_only_monetary_values(self):
        with tempfile.TemporaryDirectory() as directory:
            original, reference, destination = [Path(directory) / name
                                                for name in ('old.xlsx', 'precise.xlsx', 'overlay.xlsx')]
            write_sample(original)
            write_sample(reference, precise=True)
            old_hash = overlay.digest(original)
            evidence = overlay.correct_regional_economics(original, reference, destination)
            self.assertEqual(overlay.digest(original), old_hash)
            sales, economics = overlay._frames(destination)
            self.assertAlmostEqual(economics.Weekly_Holding_Cost.iloc[0], .00948)
            self.assertEqual(economics.On_Hand_Stock.iloc[0], 3)
            self.assertEqual(economics.Lead_Time_Weeks.iloc[0], 2)
            self.assertEqual(sales.Units_Sold.tolist(), list(range(8)))
            self.assertTrue(evidence['nonmonetary_inputs_unchanged'])
            self.assertAlmostEqual(evidence['monetary_max_absolute_change']['Weekly_Holding_Cost'], .00048)
            workbook = openpyxl.load_workbook(destination)
            self.assertEqual(workbook['SKU_Economics']['D2'].number_format, '"$"#,##0.000000')
            workbook.close()

    def test_reference_sales_mismatch_or_original_destination_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            original, reference, destination = [Path(directory) / name
                                                for name in ('old.xlsx', 'precise.xlsx', 'overlay.xlsx')]
            write_sample(original)
            write_sample(reference, precise=True, changed_sales=True)
            with self.assertRaisesRegex(ValueError, 'calendar or sales'):
                overlay.correct_regional_economics(original, reference, destination)
            self.assertFalse(destination.exists())
            with self.assertRaisesRegex(ValueError, 'must not overwrite'):
                overlay.correct_regional_economics(original, reference, original)


if __name__ == '__main__':
    unittest.main()
