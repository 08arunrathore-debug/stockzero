"""Publish all post-fix aggregate outcomes, with input/source integrity checks."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.storage import read_json,write_json


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()


def summarize():
    base=ROOT/'output/adaptive_fixes_v5';protocol=read_json(base/'protocol.json');run=read_json(base/'run_all.json')
    for name,expected in protocol['implementation']['code_sha256'].items():
        if digest(ROOT/name)!=expected:raise ValueError('SOURCE_CHANGED: '+name)
    if digest(ROOT/'models/tabicl-regressor-v2-20260212.ckpt')!=protocol['checkpoint_sha256']:raise ValueError('CHECKPOINT_CHANGED')
    for name,record in run['stages'].items():
        if digest(base/(name+'.json'))!=record['sha256']:raise ValueError('OUTCOME_CHANGED: '+name)
    result=read_json(base/'release/validation.json');previous=read_json(ROOT/'output/phase2_remaining/final/validation.json')
    for name,expected in result['code_sha256'].items():
        if digest(ROOT/name)!=expected:raise ValueError('RELEASE_SOURCE_CHANGED: '+name)
    fields=('input_sha256','imported_periods','imported_quantity','calibration_summary','excluded','origins')
    prior={r['workbook']:r for r in previous['public_cases']}
    unchanged=len(result['public_cases'])==len(prior)==22 and all(all(r[f]==prior[r['workbook']][f] for f in fields) for r in result['public_cases'])
    if not unchanged:raise ValueError('EMPIRICAL_REGRESSION_CHANGED')
    text=(ROOT/'.tmp/adaptive_final_context_full_tests.log').read_text();match=re.search(r'Ran (\d+) tests in ([0-9.]+)s\s+OK\s*$',text)
    if not match:raise ValueError('FULL_TEST_SUCCESS_REQUIRED')
    policies=read_json(base/'policy.json');public=read_json(base/'public.json');public.pop('cohort',None)
    return {'date':'2026-12-09','protocol_sha256':digest(base/'protocol.json'),'protocol':protocol,'run':run,
        'tests':{'passed':int(match[1]),'seconds':float(match[2]),'skipped':0},
        'regression':{'workbooks':22,'empirical_input_hashes_quantities_calibration_unchanged':unchanged,
            'scope':'Exposed regression data. Statistical reference uncertainty intentionally changed and is compared separately.'},
        'native_export':result['native_export'],'golden_fixture':result['golden_fixture'],
        'fail_before_reproductions':read_json(ROOT/'.tmp/adaptive_fail_before.json'),
        'policy':{'runs':len(policies['detail']),'all_conserved_and_causal':all(r['conservation'] and r['causal'] for r in policies['detail']),
            'summary':policies['summary'],'scope':policies['scope']},
        'objectives_and_eta_assumptions':read_json(base/'objectives.json'),
        'calibration':read_json(base/'calibration.json'),'public':public,'neural':read_json(base/'neural.json'),
        'remaining_failures':['Adaptive has worse public observed-sales MAE and positive bias; remains opt-in',
            'Public H3P90 coverage remains below nominal for all compared methods',
            'Adaptive costs exceed empirical on stable/seasonal/intermittent/persistent synthetic regimes',
            'Only9 final H4 targets per calibration generator; not a service or extreme-tail guarantee',
            'Small TabICL diagnostic has8 point labels per regime and does not establish superiority'],
        'previous_public_cohort':{'record':'initial_public.json','sha256':digest(ROOT/'validation/adaptive_fixes/initial_public.json'),
            'adaptive_source_unchanged':read_json(ROOT/'validation/adaptive_fixes/initial_public.json')['adaptive_source_unchanged']},
        'automatic_default_promotion':False,'customer_savings':'NOT_ESTABLISHED',
        'resource_scope':'Concurrent local validation; process peak not total system memory or isolated performance guarantee'}


if __name__=='__main__':
    result=summarize();write_json(ROOT/'validation/adaptive_fixes/summary.json',result)
    print({'tests':result['tests'],'policy_runs':result['policy']['runs'],'public_stores':result['public']['stores'],
        'native':result['native_export'],'peak_rss_mib':result['run']['peak_rss_mib']})
