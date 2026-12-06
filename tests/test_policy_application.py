import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

import openpyxl
import pandas as pd

from policy_application import apply_policy

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('application_engine', ROOT/'2_stockzero_engine.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


class PolicyApplicationTests(unittest.TestCase):
    def fixture(self, path):
        wb = openpyxl.Workbook()
        ws = wb.active; ws.title='Purchase_Order'
        ws.append([str(i) for i in range(14)])
        ws.append(['A',1,.9,10.,100.,5.,'=MAX(0,ROUNDUP(E2-F2-J2+K2,0))',2.,'=G2*H2',0.,0.,2,20,'tail'])
        detail=wb.create_sheet('Backtest_Detail')
        detail.append([str(i) for i in range(16)])
        detail.append(['A','2024-01-01',10.,12.,False,.9,10.,20.,100.,0.,8.,0.,88.,10.,4.,0.])
        protection=wb.create_sheet('Protection_Backtest')
        protection.append([str(i) for i in range(9)])
        protection.append(['A','2024-01-01',2,22.,100.,20.,.9,50,False])
        summary=wb.create_sheet('Backtest_Summary'); summary.append(['Metric','Value'])
        wb.save(path); wb.close()
        sales = pd.DataFrame({'sku':['A']*60,'week_date':pd.date_range('2022-01-03',periods=60,freq='7D'),'units_sold':[10.]*60})
        econ = pd.DataFrame({'SKU':['A'],'Unit_Margin_Stockout_Cost':[2.], 'Weekly_Holding_Cost':[1.]})
        metrics={'currency':'INR','currency_symbol':'₹','purchase_order_policy':{},'weekly_simulated_costs':{'raw':88.}}
        return sales,econ,metrics

    def test_prior_decisions_apply_without_changing_raw_evidence_or_formulas(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'po.xlsx'; sales,econ,metrics=self.fixture(path)
            decisions={h:{'selected_method':'empirical','decision_before_holdout':True,
                'prior_costs':{'model':4.,'empirical':2.},'rows':24,'weeks':6,
                'calibration_start':'2023-01-01','calibration_end':'2023-02-05',
                'last_training_label_end':'2022-12-25','reason':'lower prior cost'} for h in (1,2)}
            result=apply_policy(engine,sales,econ,path,metrics,decisions)
            self.assertEqual(result['selected_policy']['weekly_cost'],4.)
            self.assertEqual(result['selected_policy']['protection_coverage'],0.)
            self.assertEqual(result['weekly_simulated_costs'],{'raw':88.})
            wb=openpyxl.load_workbook(path)
            try:
                self.assertEqual(wb['Purchase_Order']['E2'].value,20.)
                self.assertEqual(wb['Purchase_Order']['O2'].value,100.)
                self.assertEqual(wb['Purchase_Order']['Q2'].value,'empirical')
                self.assertEqual(wb['Purchase_Order']['G2'].value,'=MAX(0,ROUNDUP(E2-F2-J2+K2,0))')
                self.assertEqual(wb['Purchase_Order']['I2'].value,'=G2*H2')
                self.assertEqual(wb['Backtest_Detail']['I2'].value,100.)
                self.assertEqual(wb['Backtest_Detail']['Q2'].value,10.)
                self.assertIn('₹',wb['Backtest_Detail']['R2'].number_format)
            finally:
                wb.close()
            self.assertEqual(json.loads(path.with_name('po_metrics.json').read_text())['selected_policy']['weekly_method'],'empirical')

    def test_explicit_model_does_not_choose_cheaper_holdout_method(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'po.xlsx'; sales,econ,metrics=self.fixture(path)
            result=apply_policy(engine,sales,econ,path,metrics,policy='model')
            self.assertEqual(result['selected_policy']['weekly_cost'],88.)
            self.assertEqual(result['selected_policy']['weekly_method'],'model')

    def test_invalid_or_unverified_choice_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'po.xlsx'; sales,econ,metrics=self.fixture(path)
            for decisions in ({}, {2:{'selected_method':'empirical','decision_before_holdout':False}},
                              {2:{'selected_method':'oracle','decision_before_holdout':True}}):
                with self.assertRaises(ValueError):
                    apply_policy(engine,sales,econ,path,metrics,decisions)

    def test_switching_methods_keeps_original_model_target_and_one_audit_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'po.xlsx'; sales,econ,metrics=self.fixture(path)
            apply_policy(engine,sales,econ,path,metrics,policy='empirical')
            apply_policy(engine,sales,econ,path,metrics,policy='model')
            wb=openpyxl.load_workbook(path)
            try:
                self.assertEqual(wb['Purchase_Order']['E2'].value,100.)
                self.assertEqual(wb['Purchase_Order']['O2'].value,100.)
                self.assertEqual(wb.sheetnames.count('Policy_Selection'),1)
                labels=[r[0] for r in wb['Backtest_Summary'].iter_rows(values_only=True)]
                self.assertEqual(labels.count('Order policy'),1)
            finally:
                wb.close()


if __name__ == '__main__':
    unittest.main()
