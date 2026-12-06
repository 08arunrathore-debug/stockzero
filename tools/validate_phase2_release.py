"""Reproducible local Phase 2 integration, calibration and resource evidence."""
import argparse
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from importlib import metadata
import json
from decimal import Decimal
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import sys
import time

import openpyxl
import pandas as pd

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.domain.schemas import CanonicalDataset,timestamp
from stockzero.evaluation import evaluate_forecasts
from stockzero.forecasting import forecast
from stockzero.ingestion.pipeline import normalize_sources
from stockzero.ingestion.readers import read_tables
from stockzero.legacy import import_legacy
from stockzero.replenishment.policy import plan_replenishment
from stockzero.reporting import review_plan,export_workbook
from stockzero.simulation import simulate
from stockzero.storage import read_json,write_json

FIXTURE=ROOT/'tests/fixtures/phase2'


def peak():return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024


def repeated_history(count,periods=156):
    origin=timestamp('2026-12-07');records=[]
    for sku in range(count):
        for i in range(periods):
            begin=origin-timedelta(weeks=periods-i);end=begin+timedelta(weeks=1)
            records.append({'sku_id':str(sku).zfill(5),'location_id':'A','period_start':begin.isoformat(),'period_end':end.isoformat(),
                            'known_at':end.isoformat(),'frequency':'W','fulfilled_sales':(sku+i)%13,'coverage':True,'availability_state':'UNKNOWN_AVAILABILITY'})
    return CanonicalDataset(tables={'demand_periods':records})


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=ROOT/'output/phase2_20261206/release');p.add_argument('--no-native',action='store_true');p.add_argument('--fixture-only',action='store_true');a=p.parse_args()
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=True);started=time.perf_counter()
    result={'schema_version':'2.0','platform':platform.platform(),'python':sys.version,'packages':{},'benchmarks':[],
            'public_cases':[],'code_sha256':{str(f.relative_to(ROOT)):sha256(f.read_bytes()).hexdigest() for f in (ROOT/'stockzero').rglob('*.py')}}
    for name in ('numpy','pandas','openpyxl','scipy','defusedxml','xlrd','tabicl','torch','streamlit','psutil'):
        result['packages'][name]=metadata.version(name)
    for relative in result['code_sha256']:
        target=out/'code'/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/relative,target)
    def save():write_json(out/'validation.json',result)
    sources=[FIXTURE/f for f in ('sales.csv','inventory.csv','supplier.csv','orders.csv','receipts.csv')]
    data=normalize_sources(sources,read_json(FIXTURE/'profile.json'),read_json(FIXTURE/'rules.json'))
    bundle=forecast(data,8,as_of='2026-12-07');plan=plan_replenishment(data,bundle,read_json(FIXTURE/'policy.json'))
    assert plan.lines[0]['feasible_qty']==12 and Decimal(plan.lines[0]['estimated_total'])==Decimal(6)
    plan.assumptions.append('=1+1');reviewed=review_plan(plan,'release test','Synthetic fixture source and quantity arithmetic checked')
    book=out/'phase2_fixture.xlsx';book.write_bytes(export_workbook(reviewed,bundle,data));write_json(out/'fixture_plan.json',reviewed.to_dict())
    result['golden_fixture']={'quantity':12,'base_unit_price':'0.5','purchase_cases':1,'INR_total':'6.0','source_rows':sum(p['reconciliation']['source_records'] for p in data.provenance)}
    tables=read_tables(FIXTURE/'Formate.xls');result['xls']={'sheets':[t['sheet'] for t in tables],'unicode_date':tables[0]['rows'][1][1].isoformat(),'sha256':sha256((FIXTURE/'Formate.xls').read_bytes()).hexdigest()}
    if not a.no_native:
        executable=shutil.which('libreoffice')
        if not executable:raise RuntimeError('LibreOffice unavailable; native export validation was requested')
        dest=out/'native';dest.mkdir(exist_ok=True);profile=(out/'lo_profile').as_uri()
        (dest/book.name).unlink(missing_ok=True)
        command=[executable,'-env:UserInstallation='+profile,'--headless','--convert-to','xlsx','--outdir',str(dest),str(book)]
        completed=subprocess.run(command,capture_output=True,text=True,timeout=90)
        if completed.returncode or not (dest/book.name).is_file():raise ValueError('NATIVE_EXPORT_FAILED')
        native=openpyxl.load_workbook(dest/book.name,data_only=False)
        sheet=native['Purchase_Recommendations'];headers={c.value:c.column for c in sheet[5]}
        assert sheet.cell(6,headers['feasible_qty']).value==12
        assert sheet.cell(6,headers['estimated_total']).value==6
        original=openpyxl.load_workbook(book,data_only=False);native_boolean_rewrites=0
        for ws in original:
            for row in ws:
                for cell in row:
                    other=native[ws.title][cell.coordinate]
                    if other.data_type=='f':
                        assert isinstance(cell.value,bool) and other.value==('=TRUE()' if cell.value else '=FALSE()')
                        native_boolean_rewrites+=1
                    if isinstance(cell.value,str) and cell.value.lstrip().startswith(('=','+','-','@')):
                        assert other.data_type=='s' and other.value==cell.value
        original.close()
        result['native_export']={'engine':'LibreOffice Calc','sheets':len(native.sheetnames),'quantity_unchanged':True,'value_unchanged':True,'formula_injection_executed':False,'constant_boolean_rewrites':native_boolean_rewrites}
        # A disposable print copy permits visual review without altering the deliverable.
        for ws in native:ws.print_area=f'B2:{openpyxl.utils.get_column_letter(min(13,ws.max_column))}{min(12,ws.max_row)}'
        preview=out/'preview.xlsx';native.save(preview);native.close()
        (out/'preview.pdf').unlink(missing_ok=True)
        subprocess.run([executable,'-env:UserInstallation='+profile,'--headless','--convert-to','pdf','--outdir',str(out),str(preview)],capture_output=True,text=True,timeout=90,check=True)
    save()
    previous=ROOT/'output/improvement_20261206/weekly_scaling'
    jobs=[] if a.fixture_only else sorted(previous.glob('*/job.json'))
    if not a.fixture_only and len(jobs)!=22:raise ValueError('22 saved public/synthetic jobs are required; use --fixture-only explicitly for the synthetic CI suite')
    result['public_data_scope']='explicit fixture-only run' if a.fixture_only else '22 previously exposed cases'
    for job_path in jobs:
        job=read_json(job_path);tick=time.perf_counter();canonical=import_legacy(job['input'],job['currency'],job['date_format'])
        prior=pd.read_csv(Path(job['output_dir'])/'RAW_forecasts.csv',dtype={'sku':str})
        first=timestamp(prior.week.min());origins=sorted(prior.week.unique())
        evaluation=evaluate_forecasts(canonical,origins,4,{'method':'empirical','n_paths':64})
        write_json(out/(job_path.parent.name+'_calibration.json'),evaluation)
        last=timestamp(max(r['period_end'] for r in canonical['demand_periods']))
        forecast(canonical,4,{'method':'empirical','n_paths':64},last)
        result['public_cases'].append({'workbook':job['workbook'],'currency':job['currency'],'input_sha256':sha256(Path(job['input']).read_bytes()).hexdigest(),
            'imported_periods':len(canonical['demand_periods']),'imported_quantity':sum(r['fulfilled_sales'] for r in canonical['demand_periods']),
            'calibration_summary':evaluation['summary'],'origins':len(origins),'excluded':evaluation['excluded'],'seconds':time.perf_counter()-tick,
            'interpretation':'Forecast-only. No dated stock or supplier terms were invented.'})
        save();print('public',job['workbook'],flush=True)
    for count in (1000,10000,100000):
        tick=time.perf_counter();payload='SKU,Date,Qty\n'+''.join(f'{i%100:05},2026-11-30,1\n' for i in range(count))
        profile={'confirmed':True,'tables':[{'source_name':'benchmark.csv','sheet':'CSV','target':'sales_events','columns':{'sku_id':'SKU','event_at':'Date','quantity':'Qty'}}]}
        imported=normalize_sources([('benchmark.csv',payload.encode())],profile,{'complete_extract':True,'frequency':'W','single_location_confirmed':True,'single_location_id':'A','base_uom':'piece'})
        assert sum(r['fulfilled_sales'] for r in imported['demand_periods'])==count
        result['benchmarks'].append({'task':'transaction import','rows':count,'seconds':time.perf_counter()-tick,'process_peak_rss_mib':peak(),'reconciled':True});save()
    for count in (10,40,100,500,1000):
        tick=time.perf_counter();benchmark=repeated_history(count);produced=forecast(benchmark,16,{'n_paths':64},'2026-12-07')
        assert len(produced.series)==count and all(s['status']=='FORECAST' for s in produced.series)
        result['benchmarks'].append({'task':'empirical joint-path forecast','skus':count,'history_periods':156,'horizon':16,'seconds':time.perf_counter()-tick,'process_peak_rss_mib':peak()});save()
        del benchmark,produced
    from tests.test_phase2_planning import fixture,POLICY
    origin=timestamp('2026-12-07')
    actual=[{'sku_id':'001','location_id':'A','period_start':(origin+timedelta(weeks=i)).isoformat(),'period_end':(origin+timedelta(weeks=i+1)).isoformat(),'quantity':8+(i%3),'frequency':'W'} for i in range(20)]
    simulation=simulate(fixture(stock=10),actual,{**POLICY,'mode':'basic','shortage_mode':'backorder'},
        {'demand_basis':'synthetic_uncensored','horizon':8,'lead_delay_days':[0,7,14],'backorder_penalty':'age',
         'costs':{'001|A':{'currency':'INR','holding_per_period':'.1','shortage_penalty':'5'}},
         'terminal_values':{'001|A':{'currency':'INR','backlog_cost':'1','salvage_per_unit':'.1','pipeline_value_per_unit':'.1'}}})
    assert simulation['conservation_passed'];write_json(out/'simulation.json',simulation)
    result['simulation']={'periods':len(simulation['ledger']),'conservation_passed':True,'fill_rate':simulation['fill_rate'],'costs_by_currency':simulation['costs_by_currency'],'terminal_accounting':simulation['terminal_accounting']}
    result['wall_seconds']=time.perf_counter()-started;result['process_peak_rss_mib']=peak();save()
    print(json.dumps({'public_cases':len(result['public_cases']),'benchmarks':result['benchmarks'],'simulation':result['simulation'],'wall_seconds':result['wall_seconds']}),flush=True)


if __name__=='__main__':main()
