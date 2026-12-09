"""Reconcile final local checks and publish bounded aggregates without source rows."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from stockzero.storage import read_json,write_json


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()


def normalized_public(raw):
    quantum=float(raw['manifest']['normalized_quantum'])
    dimensioned={'bias','mae','empirical_mae','method_mae','wape_denominator','mean_pinball_loss'}
    def convert(value):
        if isinstance(value,list):return [convert(v) for v in value]
        if isinstance(value,dict):return {k:(v*quantum if k in dimensioned and v is not None else convert(v)) for k,v in value.items()}
        return value
    manifest=raw['manifest']
    return {'units':'Original globally normalized sales units; not physical demand',
        'conversion_from_raw_integer_quanta':quantum,'rows':manifest['rows'],
        'series':len(manifest['cohort']),'stores':len({p[0] for p in manifest['cohort']}),
        'stockout_masked_days':manifest['stockout_masked_days'],'source_sha256':manifest['source_sha256'],
        'dataset_sha256':manifest['dataset_sha256'],'final_origins':manifest['final_origins'],
        'methods':convert(raw['methods']),'limit':raw['limit']}


def summarize_independent():
    base=ROOT/'output/phase2_independent_policy_v3'
    protocol=read_json(base/'protocol.json');run=read_json(base/'run_all.json')
    for name,expected in protocol['implementation']['code_sha256'].items():
        if digest(ROOT/name)!=expected:raise ValueError('FROZEN_IMPLEMENTATION_CHANGED: '+name)
    outcomes={stage:read_json(base/(stage+'.json')) for stage in ('tails','policy','public')}
    for stage in outcomes:
        if digest(base/(stage+'.json'))!=run[stage]['sha256']:raise ValueError('OUTCOME_DIGEST_MISMATCH')
    repeat={stage:outcomes[stage]==read_json(ROOT/'output/phase2_independent_policy_v2'/(stage+'.json')) for stage in outcomes}
    if not all(repeat.values()):raise ValueError('REPRODUCTION_OUTCOME_CHANGED')
    resources=(ROOT/'.tmp/phase2_remaining_independent_resources.log').read_text()
    memory=re.search(r'Maximum resident set size \(kbytes\): (\d+)',resources)
    return {'date':'2026-12-09','protocol_sha256':digest(base/'protocol.json'),
        'implementation':protocol['implementation'],'script_sha256':protocol['script_sha256'],
        'prior_protocol_sha256':{p.parent.name:digest(p) for p in sorted((ROOT/'output').glob('phase2_independent_policy*/protocol.json')) if p.parent!=base},
        'protocol_lineage':'v1 stopped on unsupported tenths precision; v2 representation-only correction frozen before new public outcomes; v3 adds automatic implementation binding and exactly reproduces v2 statistical outcomes. No final-outcome tuning.',
        'reproduction_matches_v2':repeat,'run':run,
        'peak_rss_mib':int(memory[1])/1024 if memory else None,
        'performance_scope':'Concurrent local validation load, not an isolated hardware guarantee',
        'tails':outcomes['tails'],
        'policy':{k:v for k,v in outcomes['policy'].items() if k!='detail'},
        'policy_runs':len(outcomes['policy']['detail']),
        'all_policy_ledgers_conserved_and_causal':all(r['conservation_passed'] and r['history_causal'] for r in outcomes['policy']['detail']),
        'public':normalized_public(outcomes['public']),
        'promotion':'NOT_PROMOTED; synthetic shift/persistence and public undercoverage failures retained; no measured customer savings'}


def summarize_release():
    current=read_json(ROOT/'output/phase2_remaining/final/validation.json')
    prior=read_json(ROOT/'output/phase2_finish/final/validation.json')
    for name,expected in current['code_sha256'].items():
        if digest(ROOT/name)!=expected:raise ValueError('RELEASE_SOURCE_CHANGED: '+name)
    text=(ROOT/'.tmp/phase2_remaining_final_tests.log').read_text()
    match=re.search(r'Ran (\d+) tests in ([0-9.]+)s\s+OK\s*$',text)
    if not match:raise ValueError('SUCCESSFUL_FINAL_TEST_LOG_REQUIRED')
    fields=('input_sha256','imported_periods','imported_quantity','calibration_summary','excluded','origins')
    before={r['workbook']:r for r in prior['public_cases']}
    unchanged=len(current['public_cases'])==len(before)==22 and all(all(r[k]==before[r['workbook']][k] for k in fields) for r in current['public_cases'])
    if not unchanged:raise ValueError('REGRESSION_RESULT_CHANGED')
    browser=read_json(ROOT/'output/phase2_remaining/ui_verified.json')
    if not browser['passed']:raise ValueError('BROWSER_AUDIT_FAILED')
    return {'date':'2026-12-09','baseline_commit':'d63e49b',
        'tests':{'passed':int(match[1]),'seconds':float(match[2]),'skipped':0},
        'public_regression':{'cases':22,'hashes_quantities_calibration_unchanged':unchanged,'scope':'Previously exposed regression inputs, not a fresh model-promotion test'},
        'golden_fixture':current['golden_fixture'],'native_export':current['native_export'],
        'simulation':current['simulation'],'benchmarks':current['benchmarks'],
        'code_sha256':current['code_sha256'],'packages':current['packages'],
        'release_wall_seconds':current['wall_seconds'],'release_peak_rss_mib':current['process_peak_rss_mib'],
        'browser':browser,'browser_audit_script_sha256':digest(ROOT/'tools/audit_ui_accessibility.py'),
        'desktop_ci':read_json(ROOT/'validation/phase2_remaining/ci.json'),
        'remaining_external':['Genuine customer records, monetary reconciliation, shadow cycles and manager sign-off',
            'Windows Excel, macOS native spreadsheet/UI, Windows ACL assurance and full assistive-technology certification',
            'Calibrated uncertainty/policy-performance acceptance on representative prospective customer regimes'],
        'no_model_promotion':True}


if __name__=='__main__':
    output=ROOT/'validation/phase2_remaining'
    independent=summarize_independent();release=summarize_release()
    write_json(output/'independent.json',independent);write_json(output/'summary.json',release)
    print({'tests':release['tests'],'regression':release['public_regression'],'browser_passed':release['browser']['passed'],
           'independent_reproduced':independent['reproduction_matches_v2']})
