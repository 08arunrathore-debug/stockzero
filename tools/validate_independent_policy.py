"""Frozen independent scenario checks; no model selection or commercial savings.

The protocol is written exclusively before any outcome generation or parquet
read. Reuse with different settings/source code is rejected. Public data is
optional and never supplies invented inventory or money facts.
"""
import argparse
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import platform
import sys
import time
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from stockzero.domain.schemas import CanonicalDataset, quanta, serialize, timestamp
from stockzero.evaluation import evaluate_forecasts, point_metrics
from stockzero.forecasting import forecast
from stockzero.simulation import simulate
from stockzero.manifest import runtime_manifest

REGIMES = ('stable', 'seasonal', 'intermittent', 'level_shift', 'persistent', 'dependent_lead')
METHODS = ('empirical', 'mean4')
PUBLIC_METHODS = ('empirical', 'mean4', 'last', 'ses', 'sba', 'tsb', 'seasonal')
SOURCE_SHA256 = '6706832db892bbae4969c19d87e07975d2543d2ba7d7d4756360654785de5a3d'
SOURCE_URL = 'https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K/resolve/c374e85/data/train.parquet'
SEED = 815907312
HISTORY = 156
BEGIN = datetime(2020, 1, 6, tzinfo=timezone.utc)


def implementation_signature():
    value=runtime_manifest()
    return {'code_sha256':value['code_sha256'],'packages':value['packages']}


def check_implementation(specification):
    if implementation_signature()!=specification['implementation']:
        raise ValueError('FROZEN_IMPLEMENTATION_CHANGED: freeze a new protocol before evaluating')


def protocol(profile='full'):
    if profile not in ('full', 'smoke'):
        raise ValueError('UNKNOWN_PROTOCOL_PROFILE')
    return {
        'schema_version': '1.0', 'profile': profile, 'generator_seed': SEED,
        'script_sha256': sha256(Path(__file__).read_bytes()).hexdigest(),
        'implementation':implementation_signature(),
        'frozen_before_outcomes': True, 'selection': 'none; report both methods and all fixed regimes; never promote',
        'history_weeks': HISTORY, 'tail_horizon': 4, 'regimes': list(REGIMES),
        'tail_replicates': {r: ((2048 if r == 'stable' else 256) if profile == 'full' else 4) for r in REGIMES},
        'tail_methods': list(METHODS), 'alphas': [.5, .9, .95, .99],
        'tail_units': 'One disjoint H4 target per separately seeded complete history/future replicate.',
        'tail_inference': 'Wilson95 intervals only across independent synthetic replicate innovations within a fixed regime; no IID claim within a time series or across public stores.',
        'tail_expected_exceedance_minimum': 20,
        'policy_replicates_per_regime': 8 if profile == 'full' else 1,
        'policy_weeks': 16 if profile == 'full' else 4,
        'policy_methods': list(METHODS),
        'policy': policy_settings(), 'simulation': simulation_settings(),
        'baseline': 'Cost-aware mean4: four-week mean plus historical consecutive residual-block safety stock, same 0.9 cost-ratio service target and the same production dated planner, packs/MOQ/capacity/order caps and execution ledger. No plain-mean stock target.',
        'cost_ratio_caution': '9/(9+1)=0.9 is the same disclosed single-period heuristic for both policies, not a claim of optimal multiperiod service.',
        'feedback': 'Each policy sees only its own past fulfilled sales/stockout flags; complete synthetic uncensored demand scores both.',
        'independence': 'Tail stream=1 and policy stream=2 use disjoint SeedSequence keys; no calibration fitting, hyperparameter search or final-outcome tuning.',
        'dependent_lead_scope': 'Initial inherited24-unit pipeline: actual receipt is two weeks away if first two true future weeks exceed35 units, otherwise one week; ETA supplied to both methods remains one week. Later draft orders use fixed one-week lead. This is a limited misspecification stress, not a full estimated supply-chain model.',
        'public': {'source_url': SOURCE_URL, 'source_sha256': SOURCE_SHA256, 'license': 'CC-BY-4.0',
                   'cohort_selection': 'Distinct store/product pairs at zero-based file-order positions100:200; excludes the previously evaluated first10. No outcome/availability filtering.',
                   'cohort_start': 100, 'cohort_count': 100 if profile == 'full' else 3,
                   'methods': list(PUBLIC_METHODS), 'history_days': 75,
                   'origins_day_indices': [75, 78, 81, 84, 87], 'horizon': 3,
                   'training': 'Expanding origin; only labels known by that origin. No final labels fit calibration or choose models.',
                   'labels': 'Fixed1e-6 globally normalized sales quanta, only binary-float artifacts within1e-12 original normalized units removed. Genuine finer source precision is rejected. Any positive stockout-hour label excludes the whole day; no latent demand or physical-unit claim.',
                   'normalized_quantum': '.000001', 'float_artifact_tolerance_original_units': '.000000000001',
                   'inference': 'Disjoint target dates, but common store/product/calendar shocks remain dependent; no binomial confidence interval or independent-tail certification on public labels.',
                   'inventory_or_savings': 'Not evaluated; no inventory, costs or lead times invented.'}}


def freeze_protocol(folder, specification):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'protocol.json'
    content = json.dumps(specification, sort_keys=True, indent=2, allow_nan=False)
    try:
        with path.open('x') as stream:
            stream.write(content)
    except FileExistsError:
        if json.loads(path.read_text()) != specification:
            raise ValueError('FROZEN_PROTOCOL_CHANGED: choose a new output directory before evaluating')
    return sha256(path.read_bytes()).hexdigest()


def policy_settings():
    return {'mode': 'advanced', 'target_metric': 'cycle_service', 'service_target': .9,
            'review_periods': 1, 'commitment_strategy': 'includes', 'capacity': 96,
            'confirmed_absence': ['customer_commitments'], 'max_snapshot_age_days': 0}


def simulation_settings():
    return {'demand_basis': 'synthetic_uncensored', 'horizon': 8, 'seed': 41031,
            'forecast': {'n_paths': 32, 'lookback': 52, 'seed': 271828, 'season_period': 13},
            'costs': {'item|store': {'currency': 'USD', 'holding_per_period': '1', 'shortage_penalty': '9'}},
            'include_purchase_cost': True,
            'terminal_values': {'item|store': {'currency': 'USD', 'backlog_cost': '0', 'salvage_per_unit': '.1', 'pipeline_value_per_unit': '.1'}},
            'fail_on_blocked': True}


def generate_path(regime, replicate, future=4, *, stream=1):
    if regime not in REGIMES or replicate < 0 or future < 1:
        raise ValueError('INVALID_GENERATOR_ARGUMENT')
    rng = np.random.default_rng(np.random.SeedSequence([SEED, REGIMES.index(regime), stream, replicate]))
    size = HISTORY + future
    t = np.arange(size)
    if regime == 'stable':
        values = rng.poisson(12, size)
    elif regime == 'seasonal':
        values = rng.poisson(12 + 8*np.sin(2*np.pi*t/13), size)
    elif regime == 'intermittent':
        values = (rng.random(size) < .18)*rng.poisson(18, size)
    elif regime == 'level_shift':
        values = rng.poisson(np.where(t < HISTORY, 12, 24), size)
    else:
        state = 0
        values = np.empty(size, dtype=int)
        for i in range(size):
            if rng.random() < .1:
                state = 1-state
            values[i] = rng.poisson(4 if state == 0 else 25)
    return values.astype(int)


def make_dataset(values, sku='item', operational=False, dependent=False):
    rows = []
    for i, quantity in enumerate(values[:HISTORY]):
        at = BEGIN + timedelta(weeks=i)
        end = at + timedelta(weeks=1)
        rows.append({'sku_id': sku, 'location_id': 'store', 'period_start': at.isoformat(),
                     'period_end': end.isoformat(), 'known_at': end.isoformat(), 'frequency': 'W',
                     'fulfilled_sales': int(quantity), 'coverage': True, 'availability_state': 'OBSERVED_AVAILABLE'})
    origin = BEGIN + timedelta(weeks=HISTORY)
    tables = {'demand_periods': rows}
    if operational:
        tables.update(products=[{'sku_id': sku, 'base_uom': 'unit'}],
                      inventory_snapshots=[{'sku_id': sku, 'location_id': 'store', 'as_of': origin.isoformat(),
                                            'known_at': origin.isoformat(), 'stock_basis': 'physical', 'on_hand': 24}],
                      supplier_items=[{'sku_id': sku, 'location_id': 'store', 'supplier_id': 'supplier',
                                       'confirmed': True, 'lead': 7, 'lead_unit': 'calendar_days',
                                       'pack_size': 4, 'order_multiple': 4, 'moq': 8, 'total_cap': 72,
                                       'unit_price': '.1', 'currency': 'USD'}])
        if dependent:
            order = origin - timedelta(weeks=1)
            actual_lead = 2 if sum(values[HISTORY:HISTORY+2]) > 35 else 1
            receipt = origin + timedelta(weeks=actual_lead)
            tables['purchase_order_lines'] = [{'po_line_id': 'inherited', 'sku_id': sku, 'location_id': 'store',
                                              'supplier_id': 'supplier', 'order_at': order.isoformat(),
                                              'known_at': order.isoformat(), 'ordered_qty': 24,
                                              'eta': (origin+timedelta(weeks=1)).isoformat(), 'status': 'OPEN'}]
            tables['receipts'] = [{'receipt_id': 'inherited-receipt', 'po_line_id': 'inherited',
                                  'receipt_at': receipt.isoformat(), 'known_at': receipt.isoformat(), 'accepted_qty': 24}]
    return CanonicalDataset(tables=tables)


def wilson_interval(successes, count):
    if not 0 <= successes <= count or count < 1:
        raise ValueError('INVALID_BINOMIAL_COUNTS')
    z = 1.959963984540054
    p = successes/count
    denominator = 1 + z*z/count
    center = (p + z*z/(2*count))/denominator
    width = z*np.sqrt(p*(1-p)/count + z*z/(4*count*count))/denominator
    return [max(0., float(center-width)), min(1., float(center+width))]


def run_tails(specification):
    origin = BEGIN + timedelta(weeks=HISTORY)
    results = []
    for regime in REGIMES:
        accum = {(method, alpha): [] for method in METHODS for alpha in specification['alphas']}
        point_errors = defaultdict(list)
        count = specification['tail_replicates'][regime]
        for replicate in range(count):
            values = generate_path(regime, replicate, 4, stream=1)
            data = make_dataset(values)
            actual = int(values[HISTORY:].sum())
            for method in METHODS:
                bundle = forecast(data, 4, {'method': method, 'lookback': HISTORY, 'n_paths': 256,
                                           'alphas': specification['alphas'], 'seed': 271828,
                                           'season_period': 13}, origin)
                entry = bundle.series[0]
                if entry['status'] != 'FORECAST':
                    raise ValueError('FROZEN_SYNTHETIC_FORECAST_INELIGIBLE')
                point_errors[method].extend((np.asarray(entry['point'])-values[HISTORY:]).tolist())
                for j, alpha in enumerate(specification['alphas']):
                    target = entry['cumulative_quantiles'][3][j]
                    residual = actual-target
                    accum[(method, alpha)].append((actual <= target, actual < target,
                                                  max(alpha*residual, (alpha-1)*residual)))
        for (method, alpha), observations in accum.items():
            covered = sum(r[0] for r in observations)
            expected = count*(1-alpha)
            interval = wilson_interval(covered, count)
            results.append({'regime': regime, 'method': method, 'alpha': alpha, 'horizon': 4,
                            'independent_replicates': count, 'coverage': covered/count,
                            'strict_coverage': sum(r[1] for r in observations)/count,
                            'coverage_wilson95': interval, 'nominal_inside_wilson95': interval[0] <= alpha <= interval[1],
                            'actual_exceedances': count-covered, 'nominal_expected_exceedances': expected,
                            'nominal_tail_count_at_least20': expected >= specification['tail_expected_exceedance_minimum'],
                            'mean_pinball': float(np.mean([r[2] for r in observations])),
                            'point_mae': float(np.mean(np.abs(point_errors[method]))),
                            'scope': 'Independent synthetic replicate ensemble; not a time-series or real-customer guarantee.'})
        print('TAIL', regime, count, flush=True)
    return results


def run_policies(specification):
    detail = []
    origin = BEGIN + timedelta(weeks=HISTORY)
    for regime in REGIMES:
        for replicate in range(specification['policy_replicates_per_regime']):
            values = generate_path(regime, replicate, specification['policy_weeks'], stream=2)
            data = make_dataset(values, operational=True, dependent=regime == 'dependent_lead')
            actuals = [{'sku_id': 'item', 'location_id': 'store', 'period_start': (origin+timedelta(weeks=i)).isoformat(),
                        'period_end': (origin+timedelta(weeks=i+1)).isoformat(), 'frequency': 'W', 'quantity': int(v)}
                       for i, v in enumerate(values[HISTORY:])]
            settings = deepcopy(specification['policy'])
            if regime != 'dependent_lead':
                settings['confirmed_absence'].append('purchase_order_lines')
            for method in METHODS:
                config = deepcopy(specification['simulation'])
                config['forecast']['method'] = method
                result = simulate(data, actuals, settings, config)
                if result['unvalued_series'] or not result['conservation_passed']:
                    raise ValueError('POLICY_VALIDATION_LEDGER_OR_COST_FAILURE')
                costs = result['costs_by_currency']['USD']
                detail.append({'regime': regime, 'replicate': replicate, 'method': method,
                               'demand': result['demand'], 'fulfilled': result['immediate_fulfillment'],
                               'fill_rate': result['fill_rate'],
                               'cycle_service': sum(r['immediately_unmet'] == 0 for r in result['ledger'])/len(result['ledger']),
                               'costs': costs, 'orders': sum(r['feasible_qty'] > 0 for r in result['decisions']),
                               'ending': result['ending'], 'conservation_passed': result['conservation_passed'],
                               'history_causal': all(timestamp(t['last_history_end']) <= timestamp(t['at']) for t in result['history_trace'])})
        print('POLICY', regime, specification['policy_replicates_per_regime'], flush=True)
    summary = []
    for regime in REGIMES:
        for method in METHODS:
            selected = [r for r in detail if r['regime'] == regime and r['method'] == method]
            total_demand = sum(r['demand'] for r in selected)
            summary.append({'regime': regime, 'method': method, 'replicates': len(selected),
                            'demand': total_demand, 'fill_rate': sum(r['fulfilled'] for r in selected)/total_demand if total_demand else None,
                            'mean_cycle_service': float(np.mean([r['cycle_service'] for r in selected])),
                            'mean_assumed_cost': float(np.mean([float(r['costs']['total']) for r in selected])),
                            'all_conserved_and_causal': all(r['conservation_passed'] and r['history_causal'] for r in selected)})
    paired = []
    for regime in REGIMES:
        comparisons = []
        for replicate in range(specification['policy_replicates_per_regime']):
            rows = {r['method']: r for r in detail if r['regime'] == regime and r['replicate'] == replicate}
            comparisons.append(float(rows['empirical']['costs']['total'])-float(rows['mean4']['costs']['total']))
        paired.append({'regime': regime, 'paired_replicates': len(comparisons),
                       'empirical_minus_mean4_mean_cost': float(np.mean(comparisons)),
                       'empirical_cost_wins': sum(v < 0 for v in comparisons),
                       'mean4_cost_wins': sum(v > 0 for v in comparisons), 'ties': sum(v == 0 for v in comparisons),
                       'no_significance_claim': 'Small scenario cohort, no model selection or cost/service dominance claim.'})
    return {'summary': summary, 'paired': paired, 'detail': detail}


def load_public(source, settings):
    # Source hash must match before any parquet values are read.
    digest = sha256()
    with Path(source).open('rb') as stream:
        while chunk := stream.read(1024**2):
            digest.update(chunk)
    if digest.hexdigest() != settings['source_sha256']:
        raise ValueError('PUBLIC_SOURCE_HASH_MISMATCH')
    import pyarrow.parquet as pq
    pairs, seen, selected = [], set(), defaultdict(list)
    stop = settings['cohort_start']+settings['cohort_count']
    cohort = set()
    for batch in pq.ParquetFile(source).iter_batches(batch_size=10000, columns=['store_id', 'product_id', 'dt', 'sale_amount', 'stock_hour6_22_cnt']):
        for row in batch.to_pylist():
            pair = (row['store_id'], row['product_id'])
            if pair not in seen:
                seen.add(pair)
                pairs.append(pair)
                if settings['cohort_start'] <= len(pairs)-1 < stop:
                    cohort.add(pair)
            if pair in cohort:
                selected[pair].append(row)
        if len(pairs) >= stop and all(len(selected[p]) >= 90 for p in cohort):
            break
        if len(pairs) > 1000:
            raise ValueError('PUBLIC_BOUNDED_SCAN_LIMIT')
    chosen = pairs[settings['cohort_start']:stop]
    if len(chosen) != settings['cohort_count']:
        raise ValueError('PUBLIC_COHORT_INCOMPLETE')
    records, masked, origins = [], 0, set()
    for store, sku in chosen:
        rows = sorted(selected[(store, sku)], key=lambda r: r['dt'])
        if len(rows) != 90 or len({r['dt'] for r in rows}) != 90:
            raise ValueError('PUBLIC_NINETY_DISTINCT_DAYS_REQUIRED')
        dates = [datetime.fromisoformat(r['dt']).replace(tzinfo=ZoneInfo('Asia/Shanghai')) for r in rows]
        if any(b-a != timedelta(days=1) for a, b in zip(dates, dates[1:])):
            raise ValueError('PUBLIC_CALENDAR_GAP')
        origins.update(dates[i].isoformat() for i in settings['origins_day_indices'])
        for row, at in zip(rows, dates):
            out = quanta(row['stock_hour6_22_cnt'])
            if out > 24:
                raise ValueError('INVALID_PUBLIC_AVAILABILITY')
            masked += int(out > 0)
            records.append({'sku_id': str(sku), 'location_id': str(store), 'period_start': at.isoformat(),
                            'period_end': (at+timedelta(days=1)).isoformat(), 'known_at': (at+timedelta(days=1)).isoformat(),
                            'frequency': 'D', 'business_timezone': 'Asia/Shanghai',
                            'fulfilled_sales': public_quantity(row['sale_amount'], settings), 'coverage': True,
                            'availability_state': 'OBSERVED_STOCKOUT' if out else 'OBSERVED_AVAILABLE'})
    data = CanonicalDataset(tables={'demand_periods': records})
    return data, {'cohort': [list(p) for p in chosen], 'rows': len(records), 'stockout_masked_days': masked,
                  'source_sha256': digest.hexdigest(), 'final_origins': sorted(origins),
                  'normalized_quantum': settings['normalized_quantum'],
                  'float_artifact_tolerance_original_units': settings['float_artifact_tolerance_original_units'],
                  'dataset_sha256': sha256(json.dumps(data.to_dict(), sort_keys=True).encode()).hexdigest()}


def public_quantity(value, settings):
    """Keep genuine source precision; allow only the declared float-storage noise."""
    amount = Decimal(str(value))
    quantum = Decimal(settings['normalized_quantum'])
    tolerance = Decimal(settings['float_artifact_tolerance_original_units'])
    if not amount.is_finite() or amount < 0 or quantum <= 0 or tolerance < 0:
        raise ValueError('INVALID_PUBLIC_QUANTITY')
    scaled = amount/quantum
    integer = scaled.to_integral_value()
    if abs(amount-integer*quantum) > tolerance:
        raise ValueError('PUBLIC_QUANTUM_CANNOT_REPRESENT_SOURCE_PRECISION')
    return quanta(integer, 'normalized sales quanta')


def run_public(source, specification):
    settings = specification['public']
    dataset, manifest = load_public(source, settings)
    methods, paired_reference = {}, {}
    for method in PUBLIC_METHODS:
        evaluation = evaluate_forecasts(dataset, manifest['final_origins'], 3,
                                        {'method': method, 'n_paths': 128, 'lookback': 52, 'seed': 271828, 'season_period': 7},
                                        partition='final_test', dataset_label='FreshRetailNet_fixed_positions100_200')
        rows = evaluation['point_detail']
        key = lambda r: tuple(r[k] for k in ('sku_id', 'location_id', 'origin', 'horizon'))
        if method == 'empirical':
            paired_reference = {key(r): r for r in rows}
        paired = [(r, paired_reference[key(r)]) for r in rows if key(r) in paired_reference]
        methods[method] = {'point_metrics': point_metrics([r['actual'] for r in rows], [r['point'] for r in rows]) if rows else None,
                           'paired_vs_empirical': {'rows': len(paired),
                                                   'method_mae': float(np.mean([r['absolute_error'] for r, _ in paired])) if paired else None,
                                                   'empirical_mae': float(np.mean([r['absolute_error'] for _, r in paired])) if paired else None},
                           'cumulative': evaluation['summary'], 'excluded': evaluation['excluded'],
                           'failures_by_reason': dict(__import__('collections').Counter(r.get('eligibility_reason', ','.join(r.get('reason_codes', []))) for r in evaluation['failures'])),
                           'point_rows': len(rows), 'all_training_precedes_labels': all(timestamp(r['last_training_period_end']) <= timestamp(r['origin']) < timestamp(r['label_known_at']) for r in rows)}
        print('PUBLIC', method, len(rows), flush=True)
    return {'manifest': manifest, 'methods': methods,
            'limit': 'A new deterministic cohort from an already known source; common temporal/store shocks and censorship prevent independent-tail or latent-demand certification. No inventory-policy savings measured.'}


def write_result(path, value):
    Path(path).write_text(json.dumps(serialize(value), indent=2, sort_keys=True, allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=['full', 'smoke'], default='full')
    parser.add_argument('--output', type=Path, default=ROOT/'output/phase2_independent_policy_v3')
    parser.add_argument('--source', type=Path, default=ROOT/'data/freshretail_completion/train.parquet')
    parser.add_argument('--stage', choices=['all', 'tails', 'policy', 'public'], default='all')
    parser.add_argument('--freeze-only', action='store_true')
    args = parser.parse_args()
    spec = protocol(args.profile)
    digest = freeze_protocol(args.output, spec)
    if args.freeze_only:
        print('FROZEN', digest, flush=True)
        return
    start = time.perf_counter()
    report = {'protocol_sha256': digest, 'profile': args.profile,
              'platform': platform.platform(), 'python': platform.python_version(),
              'source_sha256': spec['script_sha256'], 'promotion': 'NOT_PROMOTED; all outcomes are reported without retuning.'}
    for stage, operation in [('tails', lambda: run_tails(spec)), ('policy', lambda: run_policies(spec)),
                             ('public', lambda: run_public(args.source, spec))]:
        if args.stage not in ('all', stage):
            continue
        check_implementation(spec)
        elapsed = time.perf_counter()
        result = operation()
        check_implementation(spec)
        write_result(args.output/(stage+'.json'), result)
        report[stage] = {'elapsed_seconds': time.perf_counter()-elapsed,
                         'sha256': sha256((args.output/(stage+'.json')).read_bytes()).hexdigest()}
    report['runtime_seconds'] = time.perf_counter()-start
    write_result(args.output/('run_'+args.stage+'.json'), report)
    print('REPORT', args.output, report['runtime_seconds'], flush=True)


if __name__ == '__main__':
    main()
