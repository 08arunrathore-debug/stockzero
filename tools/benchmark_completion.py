"""Isolated CPU import/statistical benchmarks with enforced time/RSS bounds."""
import argparse
from datetime import timedelta
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

import psutil

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from stockzero.storage import read_json,write_json


def child(task,size,destination):
    from stockzero.domain.schemas import CanonicalDataset,timestamp
    from stockzero.forecasting import forecast
    from stockzero.ingestion.pipeline import normalize_sources
    origin=timestamp('2026-12-07')
    try:
        if task=='import':
            content=('SKU,Date,Quantity\n'+''.join(f'{i%100:05},2026-11-30,1\n' for i in range(size))).encode()
            profile={'confirmed':True,'tables':[{'source_name':'synthetic.csv','sheet':'CSV','target':'sales_events',
                'columns':{'sku_id':'SKU','event_at':'Date','quantity':'Quantity'}}]}
            rules={'frequency':'W','complete_extract':True,'base_uom':'piece','single_location_id':'A','single_location_confirmed':True}
            tick=time.perf_counter();data=normalize_sources([('synthetic.csv',content)],profile,rules)
            seconds=time.perf_counter()-tick
            assert sum(r['fulfilled_sales'] for r in data['demand_periods'])==size
            result={'status':'PASSED','algorithm_seconds':seconds,'transactions':size,'reconciled':True,
                'scope':'Core ingestion and reconciliation, not JSON storage or GUI transport capacity'}
        elif task=='guard':
            # Compact real API request exercises key-count rejection; it does
            # not pretend to forecast tens of thousands of full histories.
            snapshots=[{'sku_id':str(i),'location_id':'A','as_of':origin.isoformat(),'stock_basis':'physical','on_hand':0} for i in range(size)]
            forecast(CanonicalDataset(tables={'inventory_snapshots':snapshots}),8,{},origin)
            raise AssertionError('Oversized request was not rejected')
        elif task=='optimize':
            from stockzero.replenishment.optimizer import optimize_candidates,verify_allocation
            items=[{'key':str(i),'rule':{'supplier_id':'S','confirmed':True,'pack_size':4,'unit_price':'.5','currency':'INR'},'candidates':[{'quantity':q,'score':q} for q in (0,4,8)]} for i in range(size)]
            budgets={'INR':str(size*2)};tick=time.perf_counter()
            allocation=optimize_candidates(items,budgets,utility_unit='avoided base units',time_limit=5)
            seconds=time.perf_counter()-tick
            errors,*_=verify_allocation(items,allocation.selected,budgets,{})
            assert not errors and allocation.status in ('OPTIMAL_WITHIN_CANDIDATES','VERIFIED_TIME_LIMIT_INCUMBENT')
            result={'status':'PASSED','algorithm_seconds':seconds,'items':size,'candidates':size*3,'allocation_status':allocation.status,'exact_verification':True,'scope':'Finite candidate optimizer, not global dynamic optimum'}
        elif task=='export':
            from stockzero.replenishment.policy import plan_replenishment
            from stockzero.reporting import review_plan,export_workbook
            rows=[];stocks=[];terms=[]
            for sku in range(size):
                for i in range(52):
                    at=origin-timedelta(weeks=52-i)
                    rows.append({'sku_id':str(sku),'location_id':'A','period_start':at.isoformat(),'period_end':(at+timedelta(weeks=1)).isoformat(),'frequency':'W','fulfilled_sales':8,'coverage':True,'availability_state':'OBSERVED_AVAILABLE'})
                stocks.append({'sku_id':str(sku),'location_id':'A','as_of':origin.isoformat(),'stock_basis':'physical','on_hand':8})
                terms.append({'sku_id':str(sku),'location_id':'A','supplier_id':'S','lead':7,'lead_unit':'calendar_days','pack_size':4,'order_multiple':4,'moq':4,'unit_price':'.5','currency':'INR','confirmed':True})
            data=CanonicalDataset(tables={'products':[{'sku_id':str(i),'base_uom':'unit'} for i in range(size)],'demand_periods':rows,'inventory_snapshots':stocks,'supplier_items':terms});durations={}
            tick=time.perf_counter();bundle=forecast(data,8,{'method':'empirical','n_paths':8},origin);durations['forecast']=time.perf_counter()-tick
            tick=time.perf_counter();plan=plan_replenishment(data,bundle,{'mode':'advanced','service_target':.9,'confirmed_absence':['purchase_order_lines','customer_commitments'],'planning_paths':4},origin);durations['plan']=time.perf_counter()-tick
            assert len(plan.lines)==size and all(r['feasible_qty']==8 for r in plan.lines)
            tick=time.perf_counter();blob=export_workbook(review_plan(plan,'Synthetic benchmark','Checked fixed fixture'),bundle,data);durations['review_and_export']=time.perf_counter()-tick
            result={'status':'PASSED','algorithm_seconds':sum(durations.values()),'stage_seconds':durations,'series':size,'workbook_bytes':len(blob),'scope':'Generated reviewed draft; native interoperability tested separately'}
        else:
            rows=[]
            for sku in range(size):
                for i in range(52):
                    at=origin-timedelta(weeks=52-i)
                    rows.append({'sku_id':str(sku).zfill(5),'location_id':'A','period_start':at.isoformat(),
                        'period_end':(at+timedelta(weeks=1)).isoformat(),'known_at':(at+timedelta(weeks=1)).isoformat(),
                        'frequency':'W','fulfilled_sales':(sku+i)%17,'coverage':True,'availability_state':'OBSERVED_AVAILABLE'})
            data=CanonicalDataset(tables={'demand_periods':rows})
            tick=time.perf_counter();bundle=forecast(data,8,{'method':'empirical','n_paths':32},origin)
            seconds=time.perf_counter()-tick
            assert len(bundle.series)==size and all(s['status']=='FORECAST' for s in bundle.series)
            result={'status':'PASSED','algorithm_seconds':seconds,'skus':size,'history_periods':52,
                'historical_rows':52*size,'horizon':8,'n_paths':32,'batch_size':1}
    except ValueError as exc:
        result={'status':'REJECTED','reason':str(exc),'task':task,'requested_size':size}
    write_json(destination,result)


def benchmark(task,size,timeout=120,memory_limit=1400):
    with tempfile.TemporaryDirectory(prefix='stockzero-benchmark-') as folder:
        target=Path(folder)/'result.json'
        process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--child',task,'--size',str(size),'--output',str(target)],
            cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        started=time.perf_counter();peak=0;own_peak=0;reason=None
        while process.poll() is None:
            try:
                parent=psutil.Process(process.pid)
                own=parent.memory_info().rss/1024**2
                total=own+sum(p.memory_info().rss/1024**2 for p in parent.children(recursive=True))
                peak=max(peak,total);own_peak=max(own_peak,own)
                if total>memory_limit:reason='MEMORY_LIMIT'
            except psutil.Error:pass
            if time.perf_counter()-started>timeout:reason='TIME_LIMIT'
            if reason:
                try:
                    parent=psutil.Process(process.pid)
                    for p in parent.children(recursive=True):p.kill()
                    parent.kill()
                except psutil.Error:pass
                process.wait(timeout=5);break
            time.sleep(.02)
        result=read_json(target) if target.exists() and not reason else {'status':'RESOURCE_LIMIT' if reason else 'FAILED','reason':reason or 'CHILD_FAILED'}
        result.update({'task':task,'requested_size':size,'wall_seconds':time.perf_counter()-started,
            'peak_process_rss_mib':own_peak,'peak_process_tree_rss_mib':peak,
            'limits':{'seconds':timeout,'rss_mib':memory_limit}})
        return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--child',choices=['import','forecast','guard','optimize','export']);parser.add_argument('--size',type=int)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--extended',action='store_true')
    args=parser.parse_args()
    if args.child:return child(args.child,args.size,args.output)
    from stockzero.manifest import runtime_manifest
    report={'hardware':{'platform':platform.platform(),'logical_cpus':psutil.cpu_count(),
        'physical_memory_mib':psutil.virtual_memory().total/1024**2},'manifest':runtime_manifest(),
        'measurement':'20ms sampled isolated process/tree RSS; algorithm excludes input generation, wall includes process startup. Not whole-machine memory.',
        'benchmarks':[]}
    cases=[('import',[100000,1000000]),('forecast',[100,1000]),('guard',[10000,50000]),('optimize',[100,1000]),('export',[100,1000])] if args.extended else [('import',[1000,10000,100000,250000]),('forecast',[10,40,100,500,1000,5000])]
    for task,sizes in cases:
        for size in sizes:
            row=benchmark(task,size);report['benchmarks'].append(row);write_json(args.output,report)
            print(task,size,row['status'],round(row['wall_seconds'],3),round(row['peak_process_tree_rss_mib'],1),flush=True)


if __name__=='__main__':main()
