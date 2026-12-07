"""Serial CPU neural throughput/cache experiments with sampled process-tree RSS.

No5,000SKU support claim: unsupported sizes exercise the public resource guard.
Each workload is a fresh child with a timeout and measured peak memory cap.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import tempfile
import time

import psutil
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def worker(args):
    start=time.perf_counter()
    import numpy as np
    import pandas as pd
    from stockzero.forecasting import forecast
    from stockzero.domain.schemas import CanonicalDataset
    import_start=time.perf_counter()
    from tabicl import TabICLRegressor
    import_time=time.perf_counter()-import_start
    timings={'fit_including_checkpoint_load_seconds':0.,'inference_seconds':0.,'fit_calls':0,'inference_calls':0}
    original_fit,original_predict=TabICLRegressor.fit,TabICLRegressor.predict
    def timed_fit(self,*a,**kw):
        at=time.perf_counter()
        try:return original_fit(self,*a,**kw)
        finally:timings['fit_including_checkpoint_load_seconds']+=time.perf_counter()-at;timings['fit_calls']+=1
    def timed_predict(self,*a,**kw):
        at=time.perf_counter()
        try:return original_predict(self,*a,**kw)
        finally:timings['inference_seconds']+=time.perf_counter()-at;timings['inference_calls']+=1
    TabICLRegressor.fit=timed_fit;TabICLRegressor.predict=timed_predict
    network_attempts=[]
    def blocked_connect(self,address):
        network_attempts.append(str(address));raise RuntimeError('OFFLINE_NETWORK_ATTEMPT')
    socket.socket.connect=blocked_connect
    periods=1 if args.count>40 else 48
    dates=pd.date_range('2022-01-03',periods=periods+1,freq='7D',tz='UTC')
    rows=[]
    for index in range(args.count):
        values=np.random.default_rng(482+index).poisson(15+index%5,periods)
        rows.extend({'sku_id':f'cpu-{index:04d}','location_id':'synthetic','period_start':a.isoformat(),
            'period_end':b.isoformat(),'known_at':b.isoformat(),'frequency':'W','fulfilled_sales':int(v),
            'coverage':True,'availability_state':'OBSERVED_AVAILABLE'} for a,b,v in zip(dates[:-1],dates[1:],values))
    config={'method':args.method,'model_path':str(args.checkpoint.resolve()),'estimators':4,'batch_size':1,
            'cache':{'false':False,'repr':'repr','true':True}[args.cache],'n_jobs':1,'n_paths':64,
            'alphas':[.1,.5,.9,.95,.99]}
    inference_start=time.perf_counter()
    try:
        result=forecast(CanonicalDataset(tables={'demand_periods':rows}),3,config,dates[-1])
        status='PASSED' if all(s['status']=='FORECAST' for s in result.series) else 'INELIGIBLE'
        output={'status':status,'forecast_series':sum(s['status']=='FORECAST' for s in result.series),
                'reasons':[s.get('eligibility_reason') for s in result.series if s['status']!='FORECAST']}
    except ValueError as exc:
        output={'status':'RESOURCE_REJECTED' if 'RESOURCE_LIMIT' in str(exc) else 'FAILED','reason':str(exc)}
    output.update(count=args.count,method=args.method,cache=args.cache,horizon=3,history_periods=periods,
        guard_only=args.count>40,
        historical_rows=len(rows),estimators=4,n_jobs=1,batch_size=1,import_seconds=import_time,
        forecast_seconds=time.perf_counter()-inference_start,wall_seconds=time.perf_counter()-start,
        network_attempts=network_attempts,**timings)
    args.result.write_text(json.dumps(output));print(json.dumps(output),flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--checkpoint',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--worker',action='store_true')
    parser.add_argument('--method',default='tabicl_native');parser.add_argument('--cache',default='false')
    parser.add_argument('--count',type=int,default=1);parser.add_argument('--result',type=Path)
    parser.add_argument('--timeout',type=float,default=240);parser.add_argument('--memory-mib',type=float,default=1400)
    args=parser.parse_args()
    if args.worker:return worker(args)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    cases=[(method,count,'false') for method in ('tabicl_regression','tabicl_native','tabicl_direct') for count in (10,40)]
    cases += [('tabicl_regression',1,cache) for cache in ('false','repr','true')]
    cases += [('tabicl_native',count,'false') for count in (100,500,1000,5000)]
    report={'protocol':{'counts':[10,40],'cache_workload':'1SKU48weeksH3','serial':True,'seed':482,
            'timeout_seconds':args.timeout,'memory_mib':args.memory_mib,'unsupported_count_guard':40,
            'rss_note':'sampled RSS sum across fresh child tree; shared pages may be counted more than once'},
            'hardware':{'platform':platform.platform(),'cpu_count':psutil.cpu_count(),
                         'physical_cores':psutil.cpu_count(logical=False),'machine_memory_mib':psutil.virtual_memory().total/1024**2},
            'checkpoint_sha256':sha256(args.checkpoint.read_bytes()).hexdigest(),'cases':[]}
    for method,count,cache in cases:
        with tempfile.TemporaryDirectory(prefix='stockzero-neural-perf-') as temporary:
            result=Path(temporary)/'result.json';log=Path(temporary)/'log.txt'
            command=[sys.executable,__file__,'--worker','--checkpoint',str(args.checkpoint.resolve()),
                '--output',str(args.output),'--result',str(result),'--method',method,'--count',str(count),'--cache',cache]
            at=time.perf_counter();peak=0;parent_peak=0;child_peak=0;outcome=None
            with log.open('w') as stream:
                process=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,env={**os.environ,'HF_HUB_OFFLINE':'1'})
                while process.poll() is None:
                    try:
                        root=psutil.Process(process.pid);main_rss=root.memory_info().rss
                        children=sum(p.memory_info().rss for p in root.children(recursive=True) if p.is_running())
                        parent_peak=max(parent_peak,main_rss);child_peak=max(child_peak,children);peak=max(peak,main_rss+children)
                    except (psutil.NoSuchProcess,psutil.AccessDenied):pass
                    if peak/1024**2>args.memory_mib:outcome='MEMORY_LIMIT';process.kill()
                    if time.perf_counter()-at>args.timeout:outcome='TIME_LIMIT';process.kill()
                    time.sleep(.05)
                process.wait()
            row=json.loads(result.read_text()) if result.exists() else {'method':method,'count':count,'cache':cache,
                'status':outcome or 'PROCESS_FAILURE','log_tail':log.read_text()[-1200:]}
            row.update(peak_process_tree_rss_mib=peak/1024**2,peak_main_rss_mib=parent_peak/1024**2,
                       peak_children_rss_mib=child_peak/1024**2,monitored_wall_seconds=time.perf_counter()-at,exit_code=process.returncode)
            report['cases'].append(row);args.output.write_text(json.dumps(report,indent=2))
            print(method,count,cache,row['status'],row.get('forecast_seconds'),row['peak_process_tree_rss_mib'],flush=True)


if __name__=='__main__':main()
