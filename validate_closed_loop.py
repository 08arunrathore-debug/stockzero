"""Synthetic lost-sales diagnostic with each policy's own observed sales.

Direct models predict complete cumulative protection-period demand. The
cost-optimal single-period quantile is a heuristic in a multi-period lost-sales
system, not a claim of an optimal replenishment policy.
"""
import argparse
import gc
import hashlib
from importlib import metadata
import importlib.util
import json
import math
from pathlib import Path
import platform
import time

import numpy as np
import pandas as pd
from tabicl import TabICLRegressor
from causal_model_scaling import CausalScaledRegressor
from inventory_simulation import simulate_inventory

spec = importlib.util.spec_from_file_location('engine', Path(__file__).with_name('2_stockzero_engine.py'))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


def feature_row(sku, date, history, econ, stockout_flags=None):
    """Use the engine's causal, SKU-local feature calculation unchanged."""
    week = date.isocalendar().week
    row = {'sku':sku, 'week_of_year':week, 'month_of_year':date.month,
           'sin_week':np.sin(2*np.pi*week/52), 'cos_week':np.cos(2*np.pi*week/52),
           'Unit_Cost':econ['Unit_Cost']}
    row.update(engine.history_features(history, stockout_flags=stockout_flags))
    return row


def audit_lost_sales_ledger(ledger, initial_on_hand):
    """Assert each period's material, pipeline, demand and cost balances.

    This diagnostic begins with no outstanding orders or backlog. It does
    not settle terminal stock economically; it verifies that all units and
    reported cost components are accounted for within that stated model.
    """
    balances = {'physical_stock': 0., 'order_pipeline': 0.,
                'demand': 0., 'cost_components': 0.}
    prior_stock = float(initial_on_hand)
    prior_pipeline = 0.
    if not math.isfinite(prior_stock) or prior_stock < 0:
        raise ValueError('Initial on-hand stock must be finite and nonnegative')
    for index, row in enumerate(ledger):
        checks = {
            'physical_stock': (prior_stock + row['received'],
                               row['fulfilled'] + row['filled_backorders'] + row['on_hand']),
            'order_pipeline': (prior_pipeline + row['ordered'],
                               row['received'] + row['open_orders']),
            'demand': (row['demand'], row['fulfilled'] + row['lost_sales']),
            'cost_components': (row['cost'], row['holding_cost'] + row['shortage_cost']),
        }
        if row['backorders'] != 0 or row['new_backorders'] != 0 or row['filled_backorders'] != 0:
            raise ValueError(f'Lost-sales ledger creates backlog at period {index}')
        for name, (left, right) in checks.items():
            if (not math.isfinite(left) or not math.isfinite(right)
                    or not math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-8)):
                raise ValueError(f'Inventory conservation failed for {name} at period {index}: {left} != {right}')
            balances[name] = max(balances[name], abs(left - right))
        prior_stock = row['on_hand']
        prior_pipeline = row['open_orders']
    total_received = math.fsum(row['received'] for row in ledger)
    total_fulfilled = math.fsum(row['fulfilled'] for row in ledger)
    total_ordered = math.fsum(row['ordered'] for row in ledger)
    return {
        'passed': True, 'periods': len(ledger), 'errors': [],
        'starting_on_hand': float(initial_on_hand), 'initial_pipeline': 0.,
        'total_receipts': total_received, 'total_fulfilled': total_fulfilled,
        'total_ordered': total_ordered,
        'ending_on_hand': prior_stock, 'outstanding_orders': prior_pipeline,
        'max_absolute_balance_error': balances,
        'note': 'Per-period physical-stock, pipeline, lost-demand and cost-component balances; no terminal valuation is implied.',
    }


def run_closed_loop(sales, econ, truth, holdout_dates, first_training_week, model_path,
                    estimators=4, cache='repr', model_scaling='none'):
    """Run independent policies, holding at most one fitted model in memory.

    Models see only sales and availability preceding the holdout when fitting.
    During the simulation, each SKU sees its own fulfilled *current* demand;
    known simulated stockouts are passed separately rather than filled with
    future/backordered sales. Unmet demand is lost, not carried as a backlog.
    Optional origin scaling uses the same causal history metadata and wrapper
    as the engine; it is disabled by default until validation supports it.
    """
    if model_scaling not in ('none', 'origin'):
        raise ValueError('Model scaling must be none or origin')
    started = time.perf_counter()
    cutoff = holdout_dates[0]
    before = sales[sales.week_date < cutoff]
    train_panel = engine.build_global_panel(before, econ)
    econ = econ.set_index('SKU')
    policies = ('lead_only', 'lead_plus_review', 'baseline_review')
    ledgers = {policy:[] for policy in policies}
    conservation = {policy:[] for policy in policies}
    training = []
    for policy in policies:
        horizons = {sku:int(row.Lead_Time_Weeks) + int(policy != 'lead_only')
                    for sku, row in econ.iterrows()}
        for horizon in sorted(set(horizons.values())):
            skus = [sku for sku in econ.index if horizons[sku] == horizon]
            histories = {}
            flags = {}
            rows = {sku:[] for sku in skus}
            for sku in skus:
                prior = before[before.sku == sku].sort_values('week_date')
                histories[sku] = prior.units_sold.astype(float).tolist()
                flags[sku] = (prior.stockout.astype(bool).tolist() if 'stockout' in prior
                              else [False] * len(prior))
            reg = None
            try:
                if policy != 'baseline_review':
                    train = engine.cumulative_training_frame(train_panel, horizon, first_training_week)
                    if train.empty:
                        raise ValueError(f'No complete pre-cutoff training labels for horizon {horizon}')
                    reg = TabICLRegressor(device='cpu', n_estimators=estimators, kv_cache=cache,
                                         model_path=model_path, allow_auto_download=False,batch_size=1)
                    if model_scaling == 'origin':
                        reg = CausalScaledRegressor(reg, engine.FEATURES)
                    engine.fit_demand_model(reg, train, train.cumulative_demand)
                    training.append({'policy':policy, 'horizon_weeks':horizon,
                                     'training_rows':len(train),
                                     'model_scaling':model_scaling,
                                     'latest_label_end':str((train.week_date.max() + pd.Timedelta(weeks=horizon-1)).date())})
                for date in holdout_dates:
                    if reg is not None:
                        features = pd.DataFrame([feature_row(sku, date, histories[sku], econ.loc[sku], flags[sku])
                                                 for sku in skus])
                        quantiles = engine.predict_quantiles(reg, features)
                    for index, sku in enumerate(skus):
                        e = econ.loc[sku]
                        ratio = float(e.Unit_Margin_Stockout_Cost /
                                      (e.Unit_Margin_Stockout_Cost + e.Weekly_Holding_Cost))
                        if reg is None:
                            estimate = engine.empirical_cumulative_policy(
                                histories[sku], horizon, ratio, censored=flags[sku])
                            target = estimate['target']
                            if target is None:
                                raise ValueError(f'No complete empirical history for {sku}, horizon {horizon}')
                        else:
                            target = engine.selected_quantile(quantiles[index],ratio)
                        rows[sku].append({'week':str(date.date()), 'lead_weeks':int(e.Lead_Time_Weeks),
                                          'on_hand':float(e.On_Hand_Stock),
                                          'demand':float(truth.loc[(sku, date), 'true_demand']),
                                          'unit_margin':float(e.Unit_Margin_Stockout_Cost),
                                          'holding_cost':float(e.Weekly_Holding_Cost), 'target':float(target)})
                        latest = simulate_inventory(rows[sku], 'target', shortage_mode='lost_sales')[-1]
                        histories[sku].append(latest['fulfilled'])
                        flags[sku].append(latest['demand'] > latest['fulfilled'])
                for sku in skus:
                    ledger = simulate_inventory(rows[sku], 'target', shortage_mode='lost_sales')
                    if len(ledger) != len(holdout_dates):
                        raise ValueError(f'Incomplete simulated ledger for {sku}')
                    audit = audit_lost_sales_ledger(ledger, float(econ.loc[sku, 'On_Hand_Stock']))
                    conservation[policy].append({'sku': str(sku), **audit})
                    ledgers[policy].append(ledger)
            finally:
                if reg is not None:
                    del reg
                gc.collect()
            print(f'Completed {policy}, protection horizon {horizon}', flush=True)
    results = {}
    for policy, policy_ledgers in ledgers.items():
        demand = sum(row['demand'] for ledger in policy_ledgers for row in ledger)
        fulfilled = sum(row['fulfilled'] for ledger in policy_ledgers for row in ledger)
        results[policy] = {
            'cost':sum(row['cost'] for ledger in policy_ledgers for row in ledger),
            'shortage_cost':sum(row['shortage_cost'] for ledger in policy_ledgers for row in ledger),
            'holding_cost':sum(row['holding_cost'] for ledger in policy_ledgers for row in ledger),
            'immediate_fill_rate':fulfilled/demand if demand else None,
            'demand_units': demand,
            'fulfilled_units': fulfilled,
            'lost_sales':sum(row['lost_sales'] for ledger in policy_ledgers for row in ledger),
            'starting_on_hand':sum(audit['starting_on_hand'] for audit in conservation[policy]),
            'total_receipts':sum(row['received'] for ledger in policy_ledgers for row in ledger),
            'total_ordered':sum(row['ordered'] for ledger in policy_ledgers for row in ledger),
            'ending_on_hand':sum(ledger[-1]['on_hand'] for ledger in policy_ledgers),
            'outstanding_orders':sum(ledger[-1]['open_orders'] for ledger in policy_ledgers),
            'inventory_conservation': {'passed':True, 'errors':[],
                'sku_ledgers':len(conservation[policy]),
                'periods':sum(audit['periods'] for audit in conservation[policy]),
                'max_absolute_balance_error': {
                    name:max((audit['max_absolute_balance_error'][name] for audit in conservation[policy]),default=0.)
                    for name in ('physical_stock','order_pipeline','demand','cost_components')},
                'per_sku':conservation[policy]},
        }
    versions = {}
    for package in ('torch', 'tabicl', 'numpy', 'pandas', 'openpyxl', 'duckdb', 'scikit-learn', 'psutil'):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    checkpoint = Path(model_path)
    checkpoint_hash = None
    if checkpoint.is_file():
        hasher = hashlib.sha256()
        with checkpoint.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                hasher.update(block)
        checkpoint_hash = hasher.hexdigest()
    return {'results':results, 'direct_horizon_training':training, 'cache':cache,
            'model_scaling':model_scaling,
            'model_scaling_rule':('Origin-local scale from the preceding 52 calendar weeks of available uncensored sales; scale=1+mean, or 1 with no observations. Quantity features and cumulative labels are divided by that origin scale and predictions restored to units. Simulation origins use each policy\'s own fulfilled current sales and known censoring flags.'
                                  if model_scaling == 'origin' else 'Original unit-valued features and labels; no origin scaling.'),
            'runtime_seconds':time.perf_counter() - started,
            'packages':versions, 'python':platform.python_version(),
            'model_checkpoint':{'path':str(checkpoint.resolve()), 'sha256':checkpoint_hash,
                                'available':checkpoint.is_file()},
            'model_configuration':{'device':'cpu','estimators':estimators,
                                   'cache':cache,'batch_size':1,'offline':True},
            'assumptions':'Synthetic true demand; lost sales, no backlog; weekly ordering before current demand, '
                          'orders arrive at start of t+lead weeks; review protection lead+1; initial on-hand '
                          'from economics and zero initial pipeline; own fulfilled current sales and known '
                          'simulated stockout flags feed each policy; models fit before holdout and remain frozen; '
                          'single-period critical ratio is a policy heuristic, not proven multi-period optimal; '
                          'shortage proxy charged once per lost unit, ending-stock holding per week, no terminal liquidation.'}


def main(offset=0, output_path=None, cache='repr', model_scaling='none'):
    sales, econ = engine.load_workbook('data/messy_sales_export.xlsx', date_format='mdy')
    truth = pd.read_csv('data/messy_sales_export_ground_truth.csv', parse_dates=['week_date']).set_index(['sku','week_date'])
    dates = pd.DatetimeIndex(sorted(sales.week_date.unique()))
    end = len(dates)-offset
    if offset < 0 or end < 61:
        raise ValueError('Insufficient history for requested window')
    holdout_dates = dates[end-8:end]
    result = run_closed_loop(sales, econ, truth, holdout_dates, dates[52],
                             'models/tabicl-regressor-v2-20260212.ckpt', cache=cache,
                             model_scaling=model_scaling)
    result.update({'window_start':str(holdout_dates[0].date()), 'window_end':str(holdout_dates[-1].date())})
    output = Path(output_path or f'output/closed_loop_validation_{offset:02d}.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--output', help='Separate result path to preserve earlier experiments')
    parser.add_argument('--cache',choices=['false','repr','true'],default='repr')
    parser.add_argument('--model-scaling',choices=['none','origin'],default='none',
                        help='Optional causal per-origin scaling; default preserves the raw model')
    args = parser.parse_args()
    main(args.offset, args.output, {'false':False,'repr':'repr','true':True}[args.cache], args.model_scaling)
