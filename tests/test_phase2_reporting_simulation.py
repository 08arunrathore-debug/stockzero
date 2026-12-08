from copy import deepcopy
from datetime import timedelta
from io import BytesIO
from pathlib import Path
import tempfile
import os
import unittest

import openpyxl

from stockzero.domain.schemas import timestamp
from stockzero.forecasting import forecast
from stockzero.reporting import export_workbook,review_plan
from stockzero.replenishment.policy import plan_replenishment
from stockzero.simulation import simulate
from stockzero.storage import LocalStore,read_json,write_json
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


def actuals(values):
    begin=timestamp(ORIGIN)
    return [{'sku_id':'001','location_id':'A','period_start':(begin+timedelta(weeks=i)).isoformat(),
             'period_end':(begin+timedelta(weeks=i+1)).isoformat(),'quantity':v,'frequency':'W'} for i,v in enumerate(values)]


class ReportingSimulationTests(unittest.TestCase):
    def test_review_export_same_quantities_and_inr_literal_strings(self):
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN);plan=plan_replenishment(data,bundle,POLICY)
        with self.assertRaisesRegex(ValueError,'CURRENT_REVIEW'):export_workbook(plan,bundle,data)
        reviewed=review_plan(plan,'operator','Verified terms and stock')
        reviewed.assumptions.append('=HYPERLINK("https://invalid.example","attack")')
        with self.assertRaisesRegex(ValueError,'CURRENT_REVIEW'):export_workbook(reviewed,bundle,data)
        reviewed=review_plan(reviewed,'operator','Rechecked changed manifest')
        blob=export_workbook(reviewed,bundle,data)
        book=openpyxl.load_workbook(BytesIO(blob),data_only=False)
        self.assertEqual(len(book.sheetnames),7)
        sheet=book['Purchase_Recommendations'];headers={c.value:c.column for c in sheet[5]}
        self.assertEqual(sheet.cell(6,headers['feasible_qty']).value,12)
        self.assertEqual(sheet.cell(6,headers['estimated_total']).value,6)
        self.assertIn('₹',sheet.cell(6,headers['estimated_total']).number_format)
        self.assertFalse(any(c.data_type=='f' for s in book for row in s for c in row))
        book.close()
        reviewed.lines[0]['feasible_qty']=13
        with self.assertRaisesRegex(ValueError,'QUANTITY|MISMATCH'):export_workbook(reviewed)

    def test_private_atomic_store_and_idempotence(self):
        with tempfile.TemporaryDirectory() as folder:
            store=LocalStore(Path(folder)/'records');store.save('profiles','same',{'schema_version':'2.0','value':1})
            store.save('profiles','same',{'schema_version':'2.0','value':1})
            self.assertEqual(store.list('profiles'),['same'])
            if os.name!='nt':self.assertEqual((Path(folder)/'records'/'profiles'/'same.json').stat().st_mode&0o777,0o600)
            with self.assertRaises(ValueError):store.load('profiles','../../bad')
            store.delete('profiles','same');self.assertEqual(store.list('profiles'),[])
            path=Path(folder)/'bad.json';path.write_text('{"x":1,"x":2}')
            with self.assertRaisesRegex(ValueError,'DUPLICATE'):read_json(path)

    def test_simulator_shared_planner_feedback_and_terminal(self):
        data=fixture(stock=0);truth=actuals([8]*6)
        config={'demand_basis':'synthetic_uncensored','horizon':8,
                'costs':{'001|A':{'currency':'INR','holding_per_period':'.1','shortage_penalty':'5'}},
                'terminal_values':{'001|A':{'currency':'INR','backlog_cost':'2','salvage_per_unit':'.2','pipeline_value_per_unit':'.1'}}}
        result=simulate(data,truth,POLICY,config)
        self.assertTrue(result['conservation_passed']);self.assertEqual(len(result['ledger']),6)
        self.assertEqual(result['decisions'][0]['feasible_qty'],plan_replenishment(data,forecast(data,8,as_of=ORIGIN),POLICY).lines[0]['feasible_qty'])
        expected=sum(r['fulfilled'] for r in result['ledger'][:2])+sum(r['fulfilled_sales'] for r in data['demand_periods'])
        self.assertEqual(result['history_trace'][2]['history_sales'],expected)
        rerun=simulate(data,truth,POLICY,config)
        self.assertEqual(result['ledger'],rerun['ledger']);self.assertEqual(result['costs_by_currency'],rerun['costs_by_currency'])
        self.assertEqual(result['terminal_accounting'],'explicit values applied')
        self.assertEqual(truth,actuals([8]*6))

    def test_variable_delay_no_future_knowledge_and_backorders(self):
        data=fixture(stock=10)
        policy={**POLICY,'mode':'basic','shortage_mode':'backorder'}
        result=simulate(data,actuals([8,15,0,10,8,9]),policy,{'demand_basis':'synthetic_uncensored','horizon':8,'lead_delay_days':[0,7,14]})
        self.assertTrue(result['conservation_passed'])
        self.assertEqual(result['decisions'][0]['feasible_qty'],12)
        self.assertTrue(all(timestamp(t['last_history_end'])<=timestamp(t['at']) for t in result['history_trace']))
        changed=actuals([8,15,0,10,8,999999])
        other=simulate(data,changed,policy,{'demand_basis':'synthetic_uncensored','horizon':8,'lead_delay_days':[0,7,14]})
        self.assertEqual(result['decisions'][:-1],other['decisions'][:-1])

    def test_future_historical_stock_orders_do_not_enter_counterfactual(self):
        data=fixture(stock=10);truth=actuals([8]*6);config={'demand_basis':'synthetic_uncensored','horizon':8}
        before=simulate(data,truth,POLICY,config)
        data['inventory_snapshots'].append({**data['inventory_snapshots'][0],'as_of':'2026-12-14','known_at':'2026-12-14','on_hand':999999})
        data['purchase_order_lines'].append({'po_line_id':'historical_future','sku_id':'001','location_id':'A','order_at':'2026-12-14','known_at':'2026-12-14','ordered_qty':999999,'eta':'2026-12-21'})
        data['receipts'].append({'po_line_id':'historical_future','receipt_id':'future','receipt_at':'2026-12-21','accepted_qty':999999})
        after=simulate(data,truth,POLICY,config)
        self.assertEqual(before['ledger'],after['ledger']);self.assertEqual(before['decisions'],after['decisions'])

if __name__=='__main__':unittest.main()
