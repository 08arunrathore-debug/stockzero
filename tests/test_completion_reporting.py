"""Workbook checks independently read materialized prices and model provenance."""
from io import BytesIO
from copy import deepcopy
import unittest

from openpyxl import load_workbook
from stockzero.forecasting import forecast
from stockzero.reporting import export_workbook,review_plan
from stockzero.replenishment.policy import plan_replenishment
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


class CompletionReportingTests(unittest.TestCase):
    def test_selected_discount_purchase_unit_price_and_checkpoint_export(self):
        data=fixture(demand=24,stock=0,lead=0,pack=12)
        data['supplier_items'][0].update(purchase_to_base=12,purchase_uom='case',
            purchase_unit_price='12',unit_price='1',
            price_tiers=[{'min_qty':24,'purchase_unit_price':'6'}])
        bundle=forecast(data,8,as_of=ORIGIN)
        bundle.manifest['model_checkpoint']={'checkpoint_sha256':'abc123','offline':True}
        bundle.series[0]['model_metadata']={'checkpoint_sha256':'abc123','package_version':'2.2.0'}
        plan=review_plan(plan_replenishment(data,bundle,POLICY),'operator','Checked discount terms')
        blob=export_workbook(plan,bundle,data)
        book=load_workbook(BytesIO(blob),data_only=False)
        sheet=book['Purchase_Recommendations'];headers={c.value:c.column for c in sheet[5]}
        self.assertEqual(sheet.cell(6,headers['feasible_qty']).value,24)
        self.assertEqual(sheet.cell(6,headers['purchase_qty']).value,2)
        self.assertEqual(sheet.cell(6,headers['purchase_unit_price']).value,6)
        self.assertEqual(sheet.cell(6,headers['estimated_total']).value,12)
        values={row[1].value:row[2].value for row in book['Assumptions_Manifest'].iter_rows(min_row=6)}
        self.assertEqual(values['forecast.runtime.model_checkpoint.checkpoint_sha256'],'abc123')
        self.assertEqual(values['forecast.model.001|A.package_version'],'2.2.0')
        self.assertFalse(any(c.data_type=='f' for s in book for row in s for c in row))
        book.close()
        other=deepcopy(bundle);other.manifest['model_checkpoint']['checkpoint_sha256']='different'
        with self.assertRaisesRegex(ValueError,'EXPORT_FORECAST_MISMATCH'):
            export_workbook(plan,other,data)
        other=deepcopy(data);other.tables['products'][0]['description']='changed'
        with self.assertRaisesRegex(ValueError,'EXPORT_DATASET_MISMATCH'):
            export_workbook(plan,bundle,other)


if __name__=='__main__':unittest.main()
