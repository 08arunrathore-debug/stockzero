import importlib.util
from io import BytesIO
from pathlib import Path
import unittest

import openpyxl

from workbook_import import SCHEMA, default_header, exact_column, header_candidates, mapped_workbook

spec = importlib.util.spec_from_file_location('engine', Path(__file__).resolve().parents[1] / '2_stockzero_engine.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


class WorkbookMappingTests(unittest.TestCase):
    def make_source(self):
        wb = openpyxl.Workbook()
        sales = wb.active
        sales.title = 'Sales report'
        sales.append(['Exported data'])
        sales.append(['Product', 'Count', 'Week', 'Unused'])
        from datetime import datetime, timedelta
        for index in range(62):
            sales.append(['A', index, datetime(2024, 1, 1) + timedelta(days=7 * index), 'ignored'])
        econ = wb.create_sheet('Products')
        econ.append(['Product', 'Cost', 'Margin', 'Weekly storage', 'Supplier weeks', 'Available'])
        econ.append(['A', 10, 5, .2, 2, 3])
        data = BytesIO()
        wb.save(data)
        return data.getvalue()

    def mapping(self):
        return {
            'Sales_Export': {'sheet':'Sales report', 'header_row':2,
                             'columns': dict(zip(SCHEMA['Sales_Export'], [3, 1, 2]))},
            'SKU_Economics': {'sheet':'Products', 'header_row':1,
                              'columns': dict(zip(SCHEMA['SKU_Economics'], [1, 2, 3, 4, 5, 6]))},
        }

    def test_mapping_produces_engine_compatible_data_without_inventing_values(self):
        output = mapped_workbook(self.make_source(), self.mapping())
        sales, economics = engine.load_workbook(BytesIO(output))
        self.assertEqual(len(sales), 62)
        self.assertEqual(sales.units_sold.iloc[-1], 61)
        self.assertEqual(economics.On_Hand_Stock.iloc[0], 3)
        self.assertEqual(sales.week_date.iloc[0].strftime('%Y-%m-%d'), '2024-01-01')

    def test_mapping_rejects_missing_and_duplicate_columns(self):
        mapping = self.mapping()
        mapping['SKU_Economics']['columns']['Unit_Cost'] = None
        with self.assertRaisesRegex(ValueError, 'Map every required column'):
            mapped_workbook(self.make_source(), mapping)
        mapping = self.mapping()
        mapping['Sales_Export']['columns']['Units_Sold'] = 1
        with self.assertRaisesRegex(ValueError, 'different source column'):
            mapped_workbook(self.make_source(), mapping)

    def test_optional_inventory_fields_are_preserved_as_a_pair(self):
        wb = openpyxl.load_workbook(BytesIO(self.make_source()))
        ws = wb['Products']
        ws['G1'], ws['H1'] = 'On order', 'Backlog'
        ws['G2'], ws['H2'] = 7, 2
        source = BytesIO()
        wb.save(source)
        mapping = self.mapping()
        mapping['SKU_Economics']['columns']['Open_Orders'] = 7
        with self.assertRaisesRegex(ValueError, 'both Open_Orders and Backorders'):
            mapped_workbook(source.getvalue(), mapping)
        mapping['SKU_Economics']['columns']['Backorders'] = 8
        _, economics = engine.load_workbook(BytesIO(mapped_workbook(source.getvalue(), mapping)))
        self.assertEqual((economics.Open_Orders.iloc[0], economics.Backorders.iloc[0]), (7, 2))

    def test_optional_stockout_mapping_preserves_complete_explicit_flags(self):
        wb = openpyxl.load_workbook(BytesIO(self.make_source()))
        ws = wb['Sales report']
        ws['E2'] = 'Out of stock this week'
        for row in range(3, 65):
            ws.cell(row, 5, row == 12)
        source = BytesIO()
        wb.save(source)
        mapping = self.mapping()
        mapping['Sales_Export']['columns']['Stockout'] = 5
        sales, _ = engine.load_workbook(BytesIO(mapped_workbook(source.getvalue(), mapping)))
        self.assertEqual(sales.stockout.sum(), 1)
        self.assertTrue(sales.stockout.iloc[9])
        self.assertFalse(sales.stockout.iloc[10])

        ws['E13'] = None
        source = BytesIO()
        wb.save(source)
        with self.assertRaisesRegex(ValueError, 'Stockout must be explicitly'):
            engine.load_workbook(BytesIO(mapped_workbook(source.getvalue(), mapping)))

    def test_only_unambiguous_exact_names_are_selected(self):
        wb = openpyxl.load_workbook(BytesIO(self.make_source()), read_only=True)
        try:
            candidates = header_candidates(wb['Sales report'])
            self.assertEqual(default_header(candidates, ['Product', 'Count', 'Week']), 2)
            self.assertIsNone(default_header(candidates, ['SKU_Code', 'Units_Sold']))
            self.assertEqual(exact_column({1:'SKU', 2:'sku'}, 'SKU'), None)
            self.assertEqual(exact_column({1:'SKU', 2:'product'}, 'SKU'), 1)
            self.assertEqual(exact_column({1:'Product'}, 'SKU_Code'), None)
        finally:
            wb.close()


if __name__ == '__main__':
    unittest.main()
