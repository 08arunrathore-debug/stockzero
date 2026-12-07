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
    parser.add_argument('--child',choices=['import','forecast']);parser.add_argument('--size',type=int)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.child:return child(args.child,args.size,args.output)
    from stockzero.manifest import runtime_manifest
    report={'hardware':{'platform':platform.platform(),'logical_cpus':psutil.cpu_count(),
        'physical_memory_mib':psutil.virtual_memory().total/1024**2},'manifest':runtime_manifest(),
        'measurement':'20ms sampled isolated process/tree RSS; algorithm excludes input generation, wall includes process startup. Not whole-machine memory.',
        'benchmarks':[]}
    for task,sizes in [('import',[1000,10000,100000,250000]),('forecast',[10,40,100,500,1000,5000])]:
        for size in sizes:
            row=benchmark(task,size);report['benchmarks'].append(row);write_json(args.output,report)
            print(task,size,row['status'],round(row['wall_seconds'],3),round(row['peak_process_tree_rss_mib'],1),flush=True)


if __name__=='__main__':main()
