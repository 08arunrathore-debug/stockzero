"""Read-only synthetic before/after comparison. Run from each checkout root.
Set PYTHONPATH to that checkout and use the same locked dependencies.
Outputs deterministic forecast, purchase recommendation, projection, workbook
and simulation values; volatile run IDs/review timestamps are intentionally excluded.
Compare the two emitted JSON objects structurally, retaining any differences."""
from io import BytesIO
from pathlib import Path
import json
import openpyxl
from tests.test_phase2_planning import fixture,POLICY,ORIGIN
from tests.test_phase2_core import history
from tests.test_phase2_reporting_simulation import actuals
from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.simulation import simulate
from stockzero.reporting import review_plan,export_workbook
from stockzero.ingestion.pipeline import normalize_sources
from stockzero.storage import read_json

results={}
def check(name,data,policy=POLICY,fc=None):
    bundle=forecast(data,8,fc,ORIGIN)
    plan=plan_replenishment(data,bundle,policy)
    keys=['sku_id','location_id','status','method','point','paths','horizon_quantiles','cumulative_quantiles']
    f=[{k:s.get(k) for k in keys} for s in bundle.series]
    fields=['sku_id','location_id','status','raw_required_qty','feasible_qty','split_lines','estimated_total','purchase_qty','currency','scenario_cycle_service','scenario_fill_rate','scenario_target_met','prearrival_shortage_units_mean','uncovered_qty','reason_codes','receipt_at']
    lines=[{k:x.get(k) for k in fields} for x in plan.lines]
    results[name]={'forecast':f,'orders':lines,'projections':plan.projections}
    if plan.lines and not any(l['status']=='BLOCKED' for l in plan.lines):
        reviewed=review_plan(plan,'synthetic','comparison',accept_partial=True)
        book=openpyxl.load_workbook(BytesIO(export_workbook(reviewed,bundle,data)),data_only=False)
        results[name]['purchase_sheet']=[[c.value for c in row] for row in book['Purchase_Recommendations'].iter_rows(min_row=5)]
        book.close()
for stock in (0,10,100):
    for lead in (0,7,10):
        check(f'fixed_{stock}_{lead}',fixture(stock=stock,lead=lead,pack=12))
for method in ('last','mean4','ses','empirical','adaptive','auto','holt','damped','ensemble','sba','tsb'):
    data=fixture(stock=2,lead=7,pack=3); data.tables['demand_periods']=history([4,8,12,0,10,3,6,12]*6)
    check('model_'+method,data,fc={'method':method})
data=fixture(stock=0,lead=0,pack=1);check('ordinary_budget',data,{**POLICY,'budgets':{'INR':2},'allocation_utility':'units','allow_partial':True})
data=fixture();data['purchase_order_lines'].append({'po_line_id':'old','sku_id':'001','location_id':'A','order_at':'2026-11-01','ordered_qty':20,'eta':'2026-12-21'});data['receipts'].append({'receipt_id':'r','po_line_id':'old','receipt_at':'2026-11-30','accepted_qty':8});check('partial_dated_receipt',data)
check('fill_rate',fixture(stock=0,lead=7,pack=1),{**POLICY,'target_metric':'fill_rate','service_target':.7})
check('backorder',fixture(stock=0,lead=2,pack=1),{**POLICY,'shortage_mode':'backorder'})
d=fixture(stock=0,lead=0,pack=1);d.tables['demand_periods']=[];check('manual',d,fc={'manual':{'001|A':5}})
d=fixture(stock=0,lead=0,pack=1);d['supplier_items'][0].update(pack_size=4,order_multiple=4,moq=12);check('moq',d)
d=fixture(stock=0,lead=0,pack=1);d['demand_periods'][-2]['availability_state']='OBSERVED_STOCKOUT';check('stockout',d)
d=fixture(stock=0,lead=0,pack=1);check('exact_cost',d,{**POLICY,'allocation_objective':'expected_cost','budgets':{'INR':100},'expected_costs':{'001|A':{'currency':'INR','holding_per_period':'1','shortage_penalty':'5','include_purchase_cost':True,'cost_basis_confirmed':True}}})
f=Path('tests/fixtures/phase2'); d=normalize_sources([f/n for n in ('sales.csv','inventory.csv','supplier.csv','orders.csv','receipts.csv')],read_json(f/'profile.json'),read_json(f/'rules.json'));check('imported_golden_fixture',d,read_json(f/'policy.json'))
for name,policy,demands in [('steady',POLICY,[8]*6),('variable_delay',{**POLICY,'mode':'basic','shortage_mode':'backorder'},[8,15,0,10,8,9])]:
    d=fixture(stock=10)
    cfg={'demand_basis':'synthetic_uncensored','horizon':8,'lead_delay_days':[0,7,14],
         'costs':{'001|A':{'currency':'INR','holding_per_period':'.1','shortage_penalty':'5'}}}
    out=simulate(d,actuals(demands),policy,cfg)
    results['simulation_'+name]={'ledger':out['ledger'],'costs':out['costs_by_currency'],'decisions':[x['feasible_qty'] for x in out['decisions']],'conservation':out['conservation_passed']}
print(json.dumps(results,sort_keys=True))
