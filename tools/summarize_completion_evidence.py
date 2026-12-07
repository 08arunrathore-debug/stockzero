"""Publish small aggregate evidence; raw data/model weights remain ignored."""
import argparse
import csv
import json
from pathlib import Path
import re
import sys
from importlib import metadata
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.storage import write_json


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--input',type=Path,default=ROOT/'output/phase2_completion')
    parser.add_argument('--output',type=Path,default=ROOT/'validation/phase2_completion')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    def read(name):return json.loads((args.input/(name+'.json')).read_text())
    synthetic=read('forecast_comparison_v2/summary');public=read('freshretail_evaluation/summary')
    baseline=read('baseline/validation');final=read('final/validation');security=read('security_osv')
    performance=read('performance');neural=read('neural_performance');flow=read('neural_flow/validation')
    rows=[];detail=[]
    for method,result in synthetic['results'].items():
        rows.append({'dataset':'synthetic_six_patterns','method':method,**(result['point_metrics'] or {}),
            'failure_count':len(result['failures']),'seconds':result['runtime_seconds'],
            'cumulative_p90_h4_coverage':result['cumulative_p90_h4_coverage'],
            'cumulative_p90_h4_pinball':result['cumulative_p90_h4_pinball']})
        detail.extend({'dataset':'synthetic_six_patterns',**r} for r in result['per_series_horizon'])
    for method,result in public['methods'].items():
        paired=result['paired_vs_empirical']
        rows.append({'dataset':'FreshRetailNet_fixed_prefix','method':method,**(result['point_metrics'] or {}),
            'failure_count':len(result['failures']),'seconds':result['seconds'],
            'paired_rows':paired['rows'],'paired_method_mae':paired['method_mae'],
            'paired_empirical_mae':paired['empirical_mae']})
        detail.extend({'dataset':'FreshRetailNet_fixed_prefix',**r} for r in result['per_series_horizon'])
    def csv_write(name,values):
        fields=list(dict.fromkeys(k for row in values for k in row))
        with (args.output/name).open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=fields,lineterminator='\n');writer.writeheader()
            for row in values:writer.writerow({k:json.dumps(v) if isinstance(v,(dict,list)) else v for k,v in row.items()})
    csv_write('forecast_methods.csv',rows);csv_write('forecast_series_horizons.csv',detail)
    paired=[]
    for old,new in zip(baseline['public_cases'],final['public_cases']):
        assert old['workbook']==new['workbook'] and old['input_sha256']==new['input_sha256']
        clean=lambda entries:[{k:v for k,v in r.items() if k!='method'} for r in entries]
        same=clean(old['calibration_summary'])==clean(new['calibration_summary'])
        paired.append({'workbook':old['workbook'],'sha256':old['input_sha256'],'metrics_unchanged':same,
            'old_imported_quantity':old['imported_quantity'],'new_imported_quantity':new['imported_quantity']})
    log=(ROOT/'.tmp/completion_final_tests.log').read_text()
    matches=re.findall(r'Ran (\d+) tests in ([0-9.]+)s\n\n(OK|FAILED[^\n]*)',log)
    assert matches,'Complete test summary missing'
    count,seconds,status=matches[-1]
    summary={'baseline_commit':'7e1283706364dc1c72a3ac3f2255042a8cca273a',
        'suite':{'tests':int(count),'seconds':float(seconds),'result':status,
                 'environment':'fresh Linux requirements-lock installation'},
        'baseline_suite':{'tests':196,'seconds':58.693,'result':'OK'},
        'release':{k:final[k] for k in ('golden_fixture','native_export','simulation','packages','platform','wall_seconds','process_peak_rss_mib')},
        'public_regressions':paired,'fresh_public_protocol':public['protocol'],
        'synthetic_protocol':synthetic['protocol'],'synthetic_adjustment_guards':synthetic['adjustment_guards'],
        'promotion':synthetic['promotion'],'forecast_methods':rows,
        'performance':performance,'neural_performance':neural,'neural_flow':flow,
        'security':security,
        'code_sha256':final['code_sha256'],
        'limitations':['No real customer savings or operational acceptance.',
            'Public FreshRetail quantities are normalized values, not physical purchase units.',
            'Neural eligibility varies; compare paired rows only. Direct cumulative backend is diagnostic only.',
            '5000-series forecasting rejected; larger neural cohorts rejected above40 by default.',
            'Import benchmark excludes large JSON transport/storage limits.',
            'Code hashes describe the measured states; subsequent integration edits require regression testing.']}
    from tools.audit_dependencies import locked_packages
    licenses=[]
    for name,locked in locked_packages([ROOT/'requirements-lock.txt',ROOT/'requirements-forecast-lock.txt']).items():
        try:
            info=metadata.metadata(name)
            license_text=info.get('License-Expression') or info.get('License') or '; '.join(c for c in info.get_all('Classifier',[]) if c.startswith('License'))
            licenses.append({'package':name,'locked_version':locked,'installed_version':metadata.version(name),
                'declared_license_excerpt':str(license_text or 'NOT_DECLARED').splitlines()[0][:500]})
        except metadata.PackageNotFoundError:licenses.append({'package':name,'locked_version':locked,'status':'NOT_INSTALLED'})
    summary['dependency_license_inventory']=licenses
    # User-specific absolute model paths are unnecessary in committed summaries.
    for protocol in (summary['fresh_public_protocol'],summary['synthetic_protocol']):
        if 'model_path' in protocol.get('config',{}):protocol['config']['model_path']='models/tabicl-regressor-v2-20260212.ckpt'
    write_json(args.output/'summary.json',summary)
    print(json.dumps({'tests':int(count),'forecast_methods':len(rows),'series_horizon_rows':len(detail),
        'public_cases':len(paired),'public_metrics_unchanged':all(r['metrics_unchanged'] for r in paired)},indent=2))


if __name__=='__main__':main()
