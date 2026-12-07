"""Real local-checkpoint worker → shared planner → reviewed workbook acceptance.

Synthetic operating facts are explicitly constructed, never applied to public data.
This verifies integration, not forecast accuracy or customer approval.
"""
import argparse
from datetime import timedelta
from io import BytesIO
import json
from pathlib import Path
import sys
import time

import openpyxl
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.domain.schemas import CanonicalDataset,timestamp
from stockzero.forecasting import ForecastBundle
from stockzero.jobs import LocalJob
from stockzero.reporting import export_workbook,review_plan
from stockzero.replenishment.policy import plan_replenishment
from stockzero.storage import write_json


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--checkpoint',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=ROOT/'output/phase2_completion/neural_flow')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    origin=timestamp('2026-12-07');history=[]
    for i in range(64):
        at=origin-timedelta(weeks=64-i);end=at+timedelta(weeks=1)
        history.append({'sku_id':'000Ab','location_id':'A','period_start':at.isoformat(),'period_end':end.isoformat(),
            'known_at':end.isoformat(),'frequency':'W','fulfilled_sales':[3,8,1,9,4,6][i%6],
            'coverage':True,'availability_state':'OBSERVED_AVAILABLE'})
    data=CanonicalDataset(tables={'products':[{'sku_id':'000Ab','base_uom':'piece'}],
        'demand_periods':history,'inventory_snapshots':[{'sku_id':'000Ab','location_id':'A',
            'as_of':origin.isoformat(),'known_at':origin.isoformat(),'stock_basis':'physical','on_hand':0}],
        'supplier_items':[{'sku_id':'000Ab','location_id':'A','supplier_id':'S','confirmed':True,
            'lead':7,'lead_unit':'calendar_days','pack_size':6,'order_multiple':6,'moq':0,
            'purchase_to_base':6,'purchase_uom':'case','unit_price':'2',
            'purchase_unit_price':'12','currency':'INR'}]})
    policy={'service_target':.9,'review_periods':1,'confirmed_absence':['purchase_order_lines','customer_commitments']}
    results={}
    for method in ('tabicl_regression','tabicl_native','tabicl_direct'):
        config={'method':method,'model_path':str(args.checkpoint.resolve()),'estimators':4,'cache':False,
            'n_jobs':1,'batch_size':1,'n_paths':64,'seed':31415}
        job=LocalJob('forecast',{'dataset':data.to_dict(),'horizon':8,'config':config,'as_of':origin.isoformat()})
        while job.poll() is None:time.sleep(.05)
        value,metrics=job.result();bundle=ForecastBundle(**value)
        assert bundle.series[0]['status']=='FORECAST',bundle.series[0]
        assert timestamp(bundle.series[0]['period_starts'][0])==origin
        plan=plan_replenishment(data,bundle,policy);line=plan.lines[0]
        if method=='tabicl_direct':
            assert line['feasible_qty']==0 and 'DIRECT_CUMULATIVE_REQUIRES_JOINT_PATHS' in line['reason_codes'],line
            results[method]={'status':'diagnostic_only_correctly_blocked','worker':metrics,'reason':line['reason_codes']}
        else:
            assert line['status']!='BLOCKED' and line['feasible_qty']%6==0,line
            reviewed=review_plan(plan,'synthetic acceptance','Verified synthetic facts and constrained materialization')
            blob=export_workbook(reviewed,bundle,data);(args.output/f'{method}.xlsx').write_bytes(blob)
            book=openpyxl.load_workbook(BytesIO(blob),data_only=False);ws=book['Purchase_Recommendations']
            headers={cell.value:cell.column for cell in ws[5]}
            assert ws.cell(6,headers['feasible_qty']).value==line['feasible_qty']
            assert ws.cell(6,headers['estimated_total']).value==float(line['estimated_total'])
            assert not any(c.data_type=='f' for s in book for row in s for c in row)
            book.close()
            results[method]={'status':'worker_plan_review_export_passed','worker':metrics,
                'feasible_qty':line['feasible_qty'],'estimated_total':line['estimated_total'],'currency':line['currency'],
                'checkpoint':bundle.manifest['model_checkpoint']}
        write_json(args.output/f'{method}_forecast.json',bundle.to_dict())
        write_json(args.output/f'{method}_plan.json',plan.to_dict())
    write_json(args.output/'validation.json',{'basis':'synthetic operating facts; integration only','methods':results})
    print(json.dumps(results,indent=2))


if __name__=='__main__':main()
