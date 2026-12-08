"""Publish bounded aggregate evidence only; never source records or checkpoints."""
from hashlib import sha256
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.storage import read_json,write_json


def summarize():
    result=read_json(ROOT/'output/phase2_finish/final/validation.json')
    prior=read_json(ROOT/'output/phase2_completion/final/validation.json')
    monitor=read_json(ROOT/'output/phase2_finish/monitoring.json')
    tests=(ROOT/'.tmp/phase2_finish_verified_tests.log').read_text()
    match=re.search(r'Ran (\d+) tests in ([0-9.]+)s\s+OK\s*$',tests)
    if not match:raise ValueError('SUCCESSFUL_FINAL_TEST_LOG_REQUIRED')
    fields=('input_sha256','imported_periods','imported_quantity','calibration_summary','excluded','origins')
    before={r['workbook']:r for r in prior['public_cases']}
    unchanged=len(result['public_cases'])==len(before)==22 and all(
        r['workbook'] in before and all(r[f]==before[r['workbook']][f] for f in fields)
        for r in result['public_cases'])
    if not unchanged:raise ValueError('REGRESSION_INPUT_OR_METRIC_CHANGED')
    for name,digest in result['code_sha256'].items():
        if sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('VALIDATED_SOURCE_CHANGED: '+name)
    return {'date':'2026-12-08','baseline_commit':'33c753c8929845f86e7048c126f3527ab1418bab',
        'tests':{'passed':int(match[1]),'seconds':float(match[2]),'skipped':0},
        'public_regression':{'cases':22,'input_hashes_quantities_and_metrics_unchanged':unchanged,
            'scope':'Previously exposed inputs; regression evidence, not fresh model promotion'},
        'native_export':result['native_export'],'golden_fixture':result['golden_fixture'],
        'simulation':result['simulation'],'benchmarks':result['benchmarks'],
        'performance_scope':'Release workload executed concurrently with full tests; not an isolated hardware guarantee',
        'packages':result['packages'],'platform':result['platform'],'python':result['python'],
        'code_sha256':result['code_sha256'],'monitoring_stress':monitor,
        'portable_followup_sha256':{name:sha256((ROOT/name).read_bytes()).hexdigest() for name in
            ('horizon_coherence.py','currencies.py','2_stockzero_engine.py','tools/retest_workbooks.py')},
        'cli_worker_smoke':read_json(ROOT/'.tmp/phase2_finish_smoke.json'),
        'default_model_changed':False,'customer_pilot':'BLOCKED_EXTERNAL_REQUIRES_GENUINE_CUSTOMER_RECORDS_AND_SIGNOFF',
        'desktop_ci':read_json(ROOT/'validation/phase2_finish/ci.json').get('latest_verified',
            'Configured desktop suites; remote execution not yet verified')}


if __name__=='__main__':
    report=summarize();write_json(ROOT/'validation/phase2_finish/summary.json',report)
    print({'tests':report['tests'],'public_regression':report['public_regression'],'native_export':report['native_export']})
