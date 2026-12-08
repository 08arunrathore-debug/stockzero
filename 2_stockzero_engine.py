"""StockZero Phase 1: rolling one-week demand evaluation and purchase orders."""
import argparse
import gc
from statistics import NormalDist
import json
from numbers import Integral
import platform
import time
import sys
from pathlib import Path
from types import SimpleNamespace

import duckdb
import numpy as np
import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from currencies import resolve_currency
from date_parsing import DATE_FORMATS, parse_week_date
from demand_policy import direct_sum_targets, empirical_cumulative_policy
from coverage_diagnostics import cumulative_coverage

FEATURES = ['sku', 'week_of_year', 'month_of_year', 'sin_week', 'cos_week',
            'lag_1', 'lag_2', 'lag_4', 'lag_8', 'lag_12', 'lag_52',
            'ma_4w', 'ma_12w', 'std_12w', 'Unit_Cost']
ALPHAS = np.array([.001, .005, .01, .02, .03, .05, .1, .15, .2, .25, .3, .4, .5, .6, .7, .75, .8, .85, .9, .95, .97, .98, .99, .995, .999])
MEDIAN_INDEX = int(np.flatnonzero(ALPHAS == .5)[0])
FEATURES += [f'lag_{k}_missing' for k in (1, 2, 4, 8, 12, 52)] + [
    'raw_lag_1', 'raw_ma_4w', 'raw_ma_12w', 'zero_count_4w',
    'censored_count_4w', 'censored_count_12w', 'ma_4w_missing', 'history_weeks']


def load_messy_excel_sheet(path, sheet_name, required):
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if sheet_name not in wb.sheetnames:
            raise ValueError(f"Missing sheet: {sheet_name}. Available sheets: {', '.join(wb.sheetnames) or '(none)'}")
        rows = list(wb[sheet_name].iter_rows(values_only=True))
    finally:
        wb.close()
    required_lower = {c.lower() for c in required}
    for i, row in enumerate(rows[:20]):
        names = [str(c).strip() if c is not None else '' for c in row]
        if required_lower <= {n.lower() for n in names}:
            if len([n.lower() for n in names if n]) != len(set(n.lower() for n in names if n)):
                raise ValueError(f'Duplicate headers in {sheet_name}')
            # Read-only worksheets can yield short rows when trailing cells are
            # empty. Pad them explicitly rather than relying on pandas' soon-to-
            # be-removed implicit padding. Preserve any wider unnamed columns.
            width = max([len(names), *(len(r) for r in rows[i+1:])])
            names.extend([''] * (width - len(names)))
            data = [tuple(r) + (None,) * (width - len(r)) for r in rows[i+1:]]
            df = pd.DataFrame(data, columns=names).dropna(how='all')
            df = df.loc[:, [n for n in names if n]]
            df = df.rename(columns={n: next((r for r in required if r.lower() == n.lower()), n) for n in df.columns})
            return df
    raise ValueError(f'No header in {sheet_name} contains required columns: {required}')


def load_workbook(path, date_format='auto'):
    sales = load_messy_excel_sheet(path, 'Sales_Export', ['Week_Date', 'SKU_Code', 'Units_Sold'])
    econ = load_messy_excel_sheet(path, 'SKU_Economics', ['SKU', 'Unit_Cost', 'Unit_Margin_Stockout_Cost', 'Weekly_Holding_Cost', 'Lead_Time_Weeks', 'On_Hand_Stock'])
    optional_inventory = ('Open_Orders', 'Backorders')
    econ = econ.rename(columns={name: canonical for name in econ.columns for canonical in optional_inventory if name.lower() == canonical.lower()})
    supplied = [name for name in optional_inventory if name in econ.columns]
    if supplied and len(supplied) != len(optional_inventory):
        raise ValueError('Provide both Open_Orders and Backorders in SKU_Economics, or omit both')
    sales = sales.rename(columns={name: 'Stockout' for name in sales.columns if name.lower() == 'stockout'})
    sales_fields = ['Week_Date', 'SKU_Code', 'Units_Sold'] + (['Stockout'] if 'Stockout' in sales else [])
    sales = sales[sales_fields].rename(columns={'Week_Date':'week_date', 'SKU_Code':'sku', 'Units_Sold':'units_sold', 'Stockout':'stockout'})
    if 'stockout' in sales:
        sales['stockout'] = sales.stockout.map(parse_stockout_flag)
    # Parse each value independently to handle mixed Excel date cells and text formats.
    try:
        sales['week_date'] = sales.week_date.map(lambda value: parse_week_date(value, date_format))
    except ValueError as exc:
        raise ValueError(f'Invalid Week_Date: {exc}') from exc
    sales['units_sold'] = pd.to_numeric(sales.units_sold, errors='coerce')
    if sales[['week_date','sku','units_sold']].isna().any().any() or (sales.units_sold < 0).any() or not np.isfinite(sales.units_sold).all():
        raise ValueError('Sales contain missing/invalid dates, SKUs, or nonnegative quantities')
    if econ['SKU'].isna().any():
        raise ValueError('SKU_Economics contains a missing SKU')
    sales['sku'] = sales.sku.astype(str).str.strip()
    econ['SKU'] = econ.SKU.astype(str).str.strip()
    if (sales.sku == '').any() or (econ.SKU == '').any() or sales.duplicated(['sku','week_date']).any() or econ.SKU.duplicated().any():
        raise ValueError('Blank SKU or duplicate SKU/week or economics record')
    numeric = ['Unit_Cost', 'Unit_Margin_Stockout_Cost', 'Weekly_Holding_Cost', 'Lead_Time_Weeks', 'On_Hand_Stock'] + supplied
    for col in numeric:
        econ[col] = pd.to_numeric(econ[col], errors='coerce')
    with np.errstate(over='ignore', invalid='ignore'):
        cost_sum = econ.Unit_Margin_Stockout_Cost.to_numpy(float) + econ.Weekly_Holding_Cost.to_numpy(float)
    if not np.isfinite(econ[numeric].to_numpy()).all() or (econ[numeric] < 0).any().any() or (econ.Lead_Time_Weeks < 1).any() or (econ.Lead_Time_Weeks % 1 != 0).any() or not np.isfinite(cost_sum).all() or (cost_sum <= 0).any():
        raise ValueError('Invalid economics: costs and stock must be finite and nonnegative, lead times positive integers, and cost sum positive')
    if set(sales.sku) != set(econ.SKU):
        raise ValueError('Sales and economics SKU sets must match')
    dates = pd.DatetimeIndex(sorted(sales.week_date.unique()))
    if len(dates) == 0 or not dates.equals(pd.date_range(dates[0], dates[-1], freq='7D')) or len(sales) != len(dates) * len(econ):
        raise ValueError('Sales must contain a complete, aligned weekly calendar for every SKU')
    return sales, econ


def parse_stockout_flag(value):
    """Accept explicit booleans, 0/1, or true/false text; reject unknown status."""
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)) and np.isfinite(value) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ('true', 'false'):
        return value.strip().lower() == 'true'
    raise ValueError('Stockout must be explicitly true or false (or 1 or 0) for every sales row; blanks and unknown values are not allowed')


def cleaned_history(values, stockout_flags=None, infer_stockouts=False):
    """Mask known censored sales, or use a limited zero-run heuristic if unavailable."""
    raw = pd.Series(values, dtype=float).reset_index(drop=True)
    if stockout_flags is not None:
        if len(stockout_flags) != len(raw):
            raise ValueError('Stockout flags must match sales rows')
        candidate = pd.Series([parse_stockout_flag(v) for v in stockout_flags], dtype=bool)
    elif infer_stockouts:
        prior_avg = raw.shift(1).rolling(8, min_periods=1).mean()
        candidate = raw.eq(0) & (raw.shift(1).eq(0) | raw.shift(-1).eq(0)) & prior_avg.ge(10)
    else:
        candidate = pd.Series(False, index=raw.index)
    return raw.mask(candidate), candidate


def history_features(values, stockout_flags=None, infer_stockouts=False):
    """Causal SKU-local imputation with explicit missingness and raw-sales features."""
    raw = pd.Series(values, dtype=float).reset_index(drop=True)
    clean, flags = cleaned_history(values, stockout_flags, infer_stockouts)
    known = clean.dropna().tail(12)
    fallback = float(known.mean()) if len(known) else 0.0
    scale_history = clean.tail(52).dropna()
    # Positive, SKU-local scale is known before the forecast origin. It is
    # metadata for the optional normalized model, not an extra raw-model input.
    scale = 1.0 + (float(scale_history.mean()) if len(scale_history) else 0.0)
    row = {'history_scale_52w':scale, 'history_weeks':len(raw), 'raw_lag_1':float(raw.iloc[-1]) if len(raw) else 0.0,
           'raw_ma_4w':float(raw.tail(4).mean()) if len(raw) else 0.0,
           'raw_ma_12w':float(raw.tail(12).mean()) if len(raw) else 0.0,
           'zero_count_4w':int(raw.tail(4).eq(0).sum()),
           'censored_count_4w':int(flags.tail(4).sum()), 'censored_count_12w':int(flags.tail(12).sum())}
    for lag in (1,2,4,8,12,52):
        value = clean.iloc[-lag] if len(clean) >= lag else np.nan
        row[f'lag_{lag}_missing'] = int(pd.isna(value))
        row[f'lag_{lag}'] = fallback if pd.isna(value) else float(value)
    for window in (4,12):
        value = clean.tail(window).mean()
        row[f'ma_{window}w'] = fallback if pd.isna(value) else float(value)
        if window == 4: row['ma_4w_missing'] = int(pd.isna(value))
    std = clean.tail(12).std()
    row['std_12w'] = 0.0 if pd.isna(std) else float(std)
    return row


def build_global_panel(sales, econ, include_next=False, stockout_mode='reported'):
    # DuckDB provides an ordered global cross-SKU panel; each row's features are
    # calculated strictly from history available before that row's week.
    with duckdb.connect() as con:
        con.register('sales', sales)
        ordered = con.execute('SELECT * FROM sales ORDER BY sku, week_date').df()
    records = []
    econ_map = econ.set_index('SKU')
    for sku, group in ordered.groupby('sku', sort=True):
        group = group.reset_index(drop=True)
        values = group.units_sold.to_numpy(dtype=float)
        known_flags = group.stockout.to_numpy() if 'stockout' in group else None
        for i in range(len(group) + int(include_next)):
            date = group.week_date.iloc[i] if i < len(group) else group.week_date.iloc[-1] + pd.Timedelta(weeks=1)
            row = {'sku':sku, 'week_date':date, 'actual_units': values[i] if i < len(group) else np.nan,
                   'week_of_year':date.isocalendar().week, 'month_of_year':date.month,
                   'sin_week':np.sin(2*np.pi*date.isocalendar().week/52), 'cos_week':np.cos(2*np.pi*date.isocalendar().week/52),
                   'baseline_raw_ma4': pd.Series(values[max(0,i-4):i]).mean() if i else np.nan}
            row.update(history_features(values[:i], known_flags[:i] if known_flags is not None else None,
                                        infer_stockouts=stockout_mode == 'heuristic'))
            # Extra workbook columns are metadata, never replacements for
            # computed dates, targets, SKU IDs or causal history features.
            economic_fields = ['Unit_Cost','Unit_Margin_Stockout_Cost','Weekly_Holding_Cost',
                               'Lead_Time_Weeks','On_Hand_Stock','Open_Orders','Backorders']
            row.update({name:econ_map.at[sku,name] for name in economic_fields if name in econ_map.columns})
            records.append(row)
    panel = pd.DataFrame(records)
    # A training target can be flagged using data available by the training cutoff.
    panel['suspected_stockout'] = False
    for sku, idx in panel.groupby('sku').groups.items():
        valid_idx = [j for j in idx if pd.notna(panel.at[j,'actual_units'])]
        sku_sales = ordered[ordered.sku == sku]
        known_flags = sku_sales.stockout.to_numpy() if 'stockout' in sku_sales else None
        _, flags = cleaned_history(panel.loc[valid_idx,'actual_units'].to_numpy(), known_flags,
                                   infer_stockouts=stockout_mode == 'heuristic')
        panel.loc[valid_idx,'suspected_stockout'] = flags.to_numpy()
    return panel.sort_values(['week_date','sku']).reset_index(drop=True)


def compute_inventory_cost(actual, stock_level, c_u, c_o):
    arrays = np.broadcast_arrays(*[np.asarray(value, dtype=float) for value in (actual,stock_level,c_u,c_o)])
    if any(not np.isfinite(value).all() or (value < 0).any() for value in arrays):
        raise ValueError('Demand, targets and cost rates must be finite and nonnegative')
    demand, stock, shortage, holding = arrays
    with np.errstate(over='ignore', invalid='ignore'):
        result = float(np.sum(np.maximum(0,demand-stock)*shortage + np.maximum(0,stock-demand)*holding))
    if not np.isfinite(result):
        raise ValueError('Inventory cost exceeds the finite numeric range')
    return result


def safety_stock_target(history, critical_ratio):
    """Normal approximation using the last four observed weekly sales."""
    history = pd.Series(history, dtype=float).tail(4)
    if critical_ratio == 0:
        return 0.0
    return max(0.0, float(history.mean() + NormalDist().inv_cdf(float(np.clip(critical_ratio,ALPHAS[0],ALPHAS[-1]))) * history.std(ddof=1)))


def selected_quantile(quantiles, critical_ratio):
    """Respect zero shortage penalty; cap unsupported tails transparently elsewhere."""
    if critical_ratio == 0:
        return 0.0
    return float(np.interp(critical_ratio,ALPHAS,quantiles))


def protection_target(median, quantile, horizon):
    """Legacy diagnostic approximation; live orders use direct horizon models."""
    return max(0.0, float(median*horizon + (quantile-median)*np.sqrt(horizon)))


def cumulative_training_frame(panel, horizon, first_training_week):
    """Make complete H-week labels from a panel already truncated at fit time."""
    result = panel[panel.actual_units.notna()].copy()
    result['cumulative_demand'] = np.nan
    for _, group in result.groupby('sku', sort=False):
        group = group.sort_values('week_date')
        result.loc[group.index, 'cumulative_demand'] = direct_sum_targets(
            group.actual_units.to_numpy(float), horizon,
            censored=group.suspected_stockout.to_numpy(bool))
    return result[(result.week_date >= first_training_week) & result.cumulative_demand.notna()]


def predict_quantiles(model, frame):
    columns = getattr(model, 'input_features', FEATURES)
    values = np.asarray(model.predict(frame[columns], output_type='quantiles', alphas=ALPHAS.tolist()), dtype=float)
    if values.shape != (len(frame), len(ALPHAS)) or not np.isfinite(values).all():
        raise ValueError('Model returned invalid or non-finite quantile predictions')
    if (np.diff(values, axis=1) < -1e-6).any():
        raise ValueError('Model returned crossing quantiles; refusing an invalid stock target')
    return np.maximum(0, values)


def fit_demand_model(model, frame, target):
    """Use model-specific inputs while preserving the legacy raw feature list."""
    return model.fit(frame[getattr(model, 'input_features', FEATURES)], target)


def make_demand_model(model_scaling='none', **model_kwargs):
    """Create every weekly, cumulative and prior-validation model consistently."""
    if model_scaling not in ('none', 'origin'):
        raise ValueError('Model scaling must be none or origin')
    from tabicl import TabICLRegressor
    model = TabICLRegressor(**model_kwargs)
    if model_scaling == 'origin':
        from causal_model_scaling import CausalScaledRegressor
        return CausalScaledRegressor(model, FEATURES)
    return model


def evaluate(frame, targets):
    actual = frame['evaluation_demand'].to_numpy(float)
    cu = frame.Unit_Margin_Stockout_Cost.to_numpy(float)
    co = frame.Weekly_Holding_Cost.to_numpy(float)
    mask = np.isfinite(actual)
    return {name: compute_inventory_cost(actual[mask], np.asarray(stock)[mask], cu[mask], co[mask]) for name, stock in targets.items()}


def run_stockzero(excel_path='data/messy_sales_export.xlsx', holdout_weeks=8, output_path=None, currency='USD', model_path=None, offline=False, estimators=4, cache=False, currency_symbol=None, review_period_weeks=1, date_format='auto', stockout_mode='reported', order_policy='model', model_scaling='none'):
    if isinstance(review_period_weeks, bool) or not isinstance(review_period_weeks, Integral) or review_period_weeks not in (0, 1):
        raise ValueError('Review period must be 0 or 1 week')
    if stockout_mode not in ('reported', 'heuristic'):
        raise ValueError('Stockout mode must be reported or heuristic')
    if order_policy not in ('model', 'empirical', 'prior'):
        raise ValueError('Order policy must be model, empirical, or prior')
    if model_scaling not in ('none', 'origin'):
        raise ValueError('Model scaling must be none or origin')
    currency_info = resolve_currency(currency, currency_symbol)
    currency = currency_info.code
    start = time.perf_counter()
    sales, econ = load_workbook(excel_path, date_format=date_format)
    has_stockout_flags = 'stockout' in sales
    stockout_source = 'provided weekly stockout flags' if has_stockout_flags else ('limited zero-run heuristic; partial-week stockouts and other patterns may be missed' if stockout_mode == 'heuristic' else 'no availability flags; observed zeros retained as sales, unmet demand unknown')
    print(f'Stockout handling: {stockout_source}. Observed sales may still understate demand.', flush=True)
    has_inventory_position = 'Open_Orders' in econ.columns
    if not has_inventory_position:
        print('Warning: Open_Orders and Backorders are missing; purchase orders assume both are zero.', flush=True)
    dates = sorted(sales.week_date.unique())
    if holdout_weeks < 1 or len(dates) < holdout_weeks + 53:
        raise ValueError('Need at least 53 training weeks plus the requested holdout')
    cutoff = pd.Timestamp(dates[-holdout_weeks])
    # Build train targets only from data available at the cutoff; no holdout LEAD leakage.
    train_panel = build_global_panel(sales[sales.week_date < cutoff], econ, stockout_mode=stockout_mode)
    panel = build_global_panel(sales, econ, include_next=True, stockout_mode=stockout_mode)
    train = train_panel[(train_panel.week_date >= dates[52]) & ~train_panel.suspected_stockout].copy()
    test = panel[(panel.week_date >= cutoff) & panel.actual_units.notna()].copy()
    if train.empty:
        raise ValueError('No uncensored training rows after warm-up')
    print(f'Rolling one-week backtest: {len(train)} training rows, {len(test)} holdout rows; fit at cutoff, observed history updated weekly.', flush=True)
    kwargs = dict(device='cpu', n_estimators=estimators, kv_cache=cache, batch_size=1)
    if model_path:
        kwargs['model_path'] = model_path
    if offline:
        kwargs['allow_auto_download'] = False
    model_factory = lambda: make_demand_model(model_scaling, **kwargs)
    # Keep method selection optional until independent validation supports it.
    # Pass an explicit API so importlib callers need not register this module.
    policy_api = SimpleNamespace(**{name: globals()[name] for name in (
        'FEATURES', 'build_global_panel', 'cumulative_training_frame',
        'cleaned_history', 'compute_inventory_cost', 'predict_quantiles', 'selected_quantile',
        'fit_demand_model')})
    decisions = {}
    if order_policy == 'prior':
        from policy_selection import select_horizon_methods
        print('Comparing demand methods on the eight weeks before holdout...', flush=True)
        decisions = select_horizon_methods(policy_api, sales, econ, cutoff, dates[52],
            review_period_weeks, model_factory, stockout_mode=stockout_mode)
    reg = model_factory()
    fit_demand_model(reg, train, train.actual_units)
    quantiles = predict_quantiles(reg, test)
    ratio = test.Unit_Margin_Stockout_Cost / (test.Unit_Margin_Stockout_Cost + test.Weekly_Holding_Cost)
    if ((ratio > 0) & ((ratio < ALPHAS[0]) | (ratio > ALPHAS[-1]))).any():
        print('Warning: unsupported nonzero quantiles use the model 0.1%–99.9% endpoints; this is not a service guarantee.')
    optimal = np.array([selected_quantile(q,r) for r,q in zip(ratio,quantiles)])
    # Plain Excel-style mean plus a cost-aware normal safety-stock buffer.
    by_sku = {sku: g.sort_values('week_date') for sku,g in sales.groupby('sku')}
    cost_aware = []
    for row, cr in zip(test.itertuples(), ratio):
        hist = by_sku[row.sku]; hist = hist[hist.week_date < row.week_date].units_sold.tail(4)
        cost_aware.append(safety_stock_target(hist, cr))
    test['evaluation_demand'] = test.actual_units
    metrics = {'cache': cache, 'holdout_weeks': holdout_weeks, 'currency': currency, 'currency_symbol': currency_info.symbol, 'currency_decimal_places': currency_info.decimal_places, 'stockout_handling': stockout_source,
        'stockout_mode':stockout_mode, 'feature_policy':'causal SKU-local fill with raw history and missingness indicators',
        'model_scaling':model_scaling,
        'model_scaling_rule':('At each origin, scale = 1 + mean of that SKU\'s available, uncensored sales within the preceding 52 calendar weeks; no available observations => 1. Divide quantity features and labels by scale; add log1p(scale); restore all predicted quantiles by scale. Cumulative labels use the same origin scale.'
                              if model_scaling == 'origin' else 'No origin scaling: original unit-valued features and labels; underlying regressor preprocessing unchanged.'),
        'inference_batch_size':1,
        'quantile_support':{'minimum':float(ALPHAS[0]),'maximum':float(ALPHAS[-1]),
            'unsupported_nonzero_rows':int(((ratio > 0) & ((ratio < ALPHAS[0]) | (ratio > ALPHAS[-1]))).sum()),
            'note':'Zero shortage penalty selects zero. Other unsupported tails use the nearest model endpoint; zero holding cost does not establish a finite optimum or guaranteed service.'},
        'purchase_order_policy': {'method':'direct cumulative-demand quantiles', 'status':'draft_unverified_inventory_timing', 'review_period_weeks': review_period_weeks, 'inventory_position_source': 'provided' if has_inventory_position else 'open orders and backorders assumed zero', 'note': 'Draft quantity: inventory as-of time and open-order due dates are not supplied by this workbook schema. Direct horizon forecast; requested quantile is not guaranteed service or an optimal multi-period policy. Open orders are assumed to arrive in time; inventory must be current.'}}
    ground_truth = Path(excel_path).with_name(Path(excel_path).stem + '_ground_truth.csv')
    metrics['scoring_basis'] = 'synthetic true demand' if ground_truth.exists() else 'observed sales'
    if ground_truth.exists():
        truth = pd.read_csv(ground_truth, parse_dates=['week_date'], dtype={'sku':str})
        if not {'sku','week_date','true_demand','injected_stockout'} <= set(truth.columns):
            raise ValueError('Ground truth needs sku, week_date, true_demand and injected_stockout')
        truth['true_demand'] = pd.to_numeric(truth.true_demand,errors='coerce')
        if truth[['sku','week_date']].isna().any().any() or not np.isfinite(truth.true_demand).all() or (truth.true_demand < 0).any():
            raise ValueError('Ground truth contains invalid keys or nonnegative demand')
        truth['sku'] = truth.sku.str.strip()
        truth['injected_stockout'] = truth.injected_stockout.map(parse_stockout_flag)
        if truth.duplicated(['sku','week_date']).any() or set(zip(truth.sku,truth.week_date)) != set(zip(sales.sku,sales.week_date)):
            raise ValueError('Ground truth must match the complete sales SKU/week calendar exactly')
        test = test.merge(truth[['sku','week_date','true_demand']], on=['sku','week_date'], how='left', validate='one_to_one')
        if test.true_demand.isna().any():
            raise ValueError('Ground truth does not cover the backtest')
        test['evaluation_demand'] = test.true_demand
        scored_flags = panel[panel.actual_units.notna()].merge(truth[['sku','week_date','injected_stockout']], on=['sku','week_date'], validate='one_to_one')
        flagged = scored_flags.suspected_stockout.to_numpy(bool); injected = scored_flags.injected_stockout.to_numpy(bool)
        tp = int((flagged & injected).sum()); fp = int((flagged & ~injected).sum()); fn = int((~flagged & injected).sum())
        metrics['stockout_detection'] = {'true_positive':tp,'false_positive':fp,'false_negative':fn,'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn) if tp+fn else None, 'note':'Comparison of supplied stockout flags with synthetic ground truth.' if has_stockout_flags else ('Retrospective heuristic diagnostic; features use only history before each origin.' if stockout_mode == 'heuristic' else 'No availability flags: stockouts are not inferred; zero sales remain observed sales.')}
        print('Scoring synthetic uncensored ground-truth demand.')
    else:
        print('Scoring observed sales; inventory availability and true demand are unknown.')
    targets = {'Plain 4-week sales average':test.baseline_raw_ma4.to_numpy(), '4-week average plus cost-aware safety stock':np.array(cost_aware), 'TabICL cost-aware':optimal}
    costs = evaluate(test, targets)
    demand = test.evaluation_demand.to_numpy(float)
    metrics['date_format'] = date_format
    metrics['weekly_simulated_costs'] = costs
    cu = test.Unit_Margin_Stockout_Cost.to_numpy(float)
    co = test.Weekly_Holding_Cost.to_numpy(float)
    metrics['weekly_cost_breakdown'] = {
        name: {'shortage_cost':float(np.sum(np.maximum(0, demand-np.asarray(stock))*cu)),
               'holding_cost':float(np.sum(np.maximum(0, np.asarray(stock)-demand)*co))}
        for name,stock in targets.items()
    }
    metrics['calibration'] = {str(a): {'observed_coverage':float(np.mean(demand <= quantiles[:,i])),
        'strict_coverage':float(np.mean(demand < quantiles[:,i])),
        'mean_pinball_loss':float(np.maximum(a*(demand-quantiles[:,i]),(a-1)*(demand-quantiles[:,i])).mean()),
        'count':len(demand)} for i,a in enumerate(ALPHAS)}
    error = quantiles[:,MEDIAN_INDEX] - demand
    metrics['point_accuracy'] = {'mae':float(np.abs(error).mean()), 'mean_error':float(error.mean()),
                                'wape':float(np.abs(error).sum()/demand.sum()) if demand.sum() else None}
    # Additional comparator uses the same censoring information and complete past
    # observations, rather than a four-observation Normal tail estimate.
    empirical_targets = []
    empirical_metadata = []
    for row, cr in zip(test.itertuples(), ratio):
        past = by_sku[row.sku]; past = past[past.week_date < row.week_date]
        clean, _ = cleaned_history(past.units_sold.to_numpy(float),
            past.stockout.to_numpy() if has_stockout_flags else None, stockout_mode == 'heuristic')
        estimate = empirical_cumulative_policy(clean.to_numpy(), 1, float(cr))
        empirical_targets.append(estimate['target']); empirical_metadata.append(estimate)
    available = np.array([x is not None for x in empirical_targets])
    metrics['matched_empirical_baseline'] = {'lookback_weeks':52, 'rows':int(available.sum()),
        'cost':compute_inventory_cost(demand[available], np.asarray(empirical_targets,dtype=float)[available],cu[available],co[available]) if available.any() else None,
        'model_cost_same_rows':compute_inventory_cost(demand[available],optimal[available],cu[available],co[available]) if available.any() else None,
        'note':'Historical observed-demand ECDF with the same censoring inputs; extreme tails and distribution shifts remain uncertain.'}
    console_symbol=currency_info.console_symbol(getattr(sys.stdout,'encoding',None))
    print(f'Simulated weekly cost ({currency}): ' + '; '.join(f'{k}: {console_symbol}{v:,.{currency_info.decimal_places}f}' for k,v in costs.items()))
    if not ground_truth.exists():
        subset = ~test.suspected_stockout
        excluded = evaluate(test[subset], {k:np.asarray(v)[subset] for k,v in targets.items()}) if subset.any() else None
        metrics['observed_sales_excluding_stockouts'] = {'rows':int(subset.sum()), 'excluded_rows':int((~subset).sum()),
                                                       'costs':excluded, 'note':'Observed sales after excluding flagged weeks, not uncensored demand.'}
        if excluded is not None:
            flag_label = 'provided stockout flags' if has_stockout_flags else 'suspected stockouts'
            print(f'Excluding {flag_label} ({subset.sum()} rows): ' + '; '.join(f'{k}: {console_symbol}{v:,.{currency_info.decimal_places}f}' for k,v in excluded.items()))
        else:
            print('No observed-sales holdout rows remain after excluding stockout weeks.')
    del reg
    gc.collect()
    full = panel[(panel.week_date >= dates[52]) & panel.actual_units.notna() & ~panel.suspected_stockout]
    next_rows = panel[panel.week_date == pd.Timestamp(dates[-1]) + pd.Timedelta(weeks=1)].copy()
    print('Fitting next-week forecast...', flush=True)
    reg = model_factory()
    fit_demand_model(reg, full, full.actual_units)
    live = predict_quantiles(reg, next_rows)
    del reg
    gc.collect()
    test_horizons, live_horizons = {1:quantiles}, {1:live}
    model_support = {}
    for horizon in sorted(set((econ.Lead_Time_Weeks + review_period_weeks).astype(int))):
        if horizon == 1:
            model_support[str(horizon)] = {'training_rows':len(train), 'live_training_rows':len(full)}
            continue
        horizon_train = cumulative_training_frame(train_panel, horizon, dates[52])
        horizon_full = cumulative_training_frame(panel, horizon, dates[52])
        model_support[str(horizon)] = {'training_rows':len(horizon_train), 'live_training_rows':len(horizon_full),
            'training_rows_by_sku':{str(k):int(v) for k,v in horizon_train.groupby('sku').size().items()},
            'live_training_rows_by_sku':{str(k):int(v) for k,v in horizon_full.groupby('sku').size().items()}}
        if not horizon_train.empty:
            print(f'Fitting direct {horizon}-week backtest ({len(horizon_train)} complete labels)...', flush=True)
            reg = model_factory()
            fit_demand_model(reg, horizon_train, horizon_train.cumulative_demand)
            test_horizons[horizon] = predict_quantiles(reg, test)
            del reg
            gc.collect()
        else:
            print(f'Warning: no complete pre-cutoff {horizon}-week labels; this protection-period backtest is unavailable.',flush=True)
        needed_skus = set(econ.loc[econ.Lead_Time_Weeks + review_period_weeks == horizon,'SKU'])
        missing_skus = needed_skus - set(horizon_full.sku)
        if missing_skus:
            raise ValueError(f'No complete uncensored {horizon}-week training blocks for SKUs: {sorted(missing_skus)}')
        print(f'Fitting direct {horizon}-week purchase-order forecast...', flush=True)
        reg = model_factory()
        fit_demand_model(reg, horizon_full, horizon_full.cumulative_demand)
        live_horizons[horizon] = predict_quantiles(reg, next_rows)
        del reg
        gc.collect()
    metrics['horizon_model_support'] = model_support
    consistency = {}
    for name, forecasts in (('backtest', test_horizons), ('live', live_horizons)):
        pairs = list(zip(sorted(forecasts), sorted(forecasts)[1:]))
        violations = sum(int((forecasts[b] + 1e-6 < forecasts[a]).sum()) for a,b in pairs)
        consistency[name] = {'violating_quantile_pairs':violations,
            'checked_quantile_pairs':sum(forecasts[a].size for a,b in pairs),
            'note':'Separate direct models can cross across horizons. Violations require review; no silent reconciliation or service guarantee.'}
    metrics['cumulative_horizon_consistency'] = consistency
    if any(v['violating_quantile_pairs'] for v in consistency.values()):
        print('Warning: cumulative quantiles cross across horizons; review the horizon consistency diagnostic.', flush=True)
    lookup = test.set_index(['sku','week_date'])['evaluation_demand']
    flag_lookup = test.set_index(['sku','week_date'])['suspected_stockout']
    protection_rows = []
    for i,(row,cr) in enumerate(zip(test.itertuples(), ratio)):
        horizon = int(row.Lead_Time_Weeks) + review_period_weeks
        keys = [(row.sku,row.week_date+pd.Timedelta(weeks=k)) for k in range(horizon)]
        if horizon not in test_horizons or not all(k in lookup.index for k in keys):
            continue
        actual = sum(float(lookup.loc[k]) for k in keys)
        target = selected_quantile(test_horizons[horizon][i],cr)
        past = by_sku[row.sku]; past = past[past.week_date < row.week_date]
        clean,_ = cleaned_history(past.units_sold.to_numpy(float),past.stockout.to_numpy() if has_stockout_flags else None,stockout_mode == 'heuristic')
        estimate = empirical_cumulative_policy(clean.to_numpy(),horizon,float(cr))
        protection_rows.append({'sku':row.sku,'week':str(row.week_date.date()),'horizon':horizon,
            'actual':actual,'model_target':target,'empirical_target':estimate['target'],
            'critical_ratio':float(cr),'historical_windows':estimate['complete_windows'],
            'contains_censored_sales':bool(any(flag_lookup.loc[k] for k in keys))})
    if protection_rows:
        a = np.array([x['actual'] for x in protection_rows]); t = np.array([x['model_target'] for x in protection_rows])
        coverage = cumulative_coverage(protection_rows, has_uncensored_truth=ground_truth.exists())
        eligible = np.array([ground_truth.exists() or not x['contains_censored_sales'] for x in protection_rows])
        metrics['cumulative_protection_period'] = {'origins':coverage['primary_origins'],'coverage':coverage['primary_coverage'],
            'mean_absolute_error':float(np.abs(a[eligible]-t[eligible]).mean()) if eligible.any() else None,
            'all_origin_mean_absolute_error':float(np.abs(a-t).mean()),'review_period_weeks':review_period_weeks,
            'coverage_diagnostics':coverage,
            'method':'direct cumulative-demand model', 'note':'Primary coverage excludes reported censored sales unless uncensored truth exists. Overlapping origins are not fill rate or a replenishment profit calculation.'}
    metrics['protection_period_detail'] = protection_rows
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Purchase_Order'
    ws.append(['SKU','Lead Time (Wks)','Requested Quantile','Weekly Median Forecast','Protection-Period Target','On-Hand Stock','Draft Order Qty',f'Unit Cost ({currency} {currency_info.symbol})',f'Estimated PO Total ({currency} {currency_info.symbol})','Open Orders','Backorders','Protection Weeks','Historical Block Count','Tail Evidence'])
    forecast_detail = wb.create_sheet('Forecast_Quantiles')
    forecast_detail.append(['SKU','Forecast Week','Horizon Weeks']+[f'Q{a:g}' for a in ALPHAS])
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF'); cell.fill = PatternFill('solid', fgColor='1F4E78'); cell.alignment = Alignment(horizontal='center')
    inconsistent_live_target_skus = []
    for i, (row,q) in enumerate(zip(next_rows.itertuples(),live), 2):
        cr = row.Unit_Margin_Stockout_Cost/(row.Unit_Margin_Stockout_Cost+row.Weekly_Holding_Cost)
        median = q[MEDIAN_INDEX]; lead = int(row.Lead_Time_Weeks)
        horizon = lead + review_period_weeks
        rop = selected_quantile(live_horizons[horizon][i-2],cr)
        open_orders = float(row.Open_Orders) if has_inventory_position else 0.0
        backorders = float(row.Backorders) if has_inventory_position else 0.0
        past = by_sku[row.sku]
        clean,_ = cleaned_history(past.units_sold.to_numpy(float),past.stockout.to_numpy() if has_stockout_flags else None,stockout_mode == 'heuristic')
        history_support = empirical_cumulative_policy(clean.to_numpy(),horizon,float(cr))
        tail_evidence = ('Limited extreme-tail evidence' if history_support['nominal_tail_observations'] < 1
                         else 'Historical estimate; no service guarantee')
        if any(rop + 1e-6 < selected_quantile(values[i-2],cr)
               for shorter, values in live_horizons.items() if shorter < horizon):
            inconsistent_live_target_skus.append(str(row.sku))
            tail_evidence += '; Horizon inconsistency: review before ordering'
        order_formula = f'=MAX(0,ROUNDUP(E{i}-F{i}-J{i}+K{i},0))'
        ws.append([row.sku,lead,float(cr),float(median),float(rop),float(row.On_Hand_Stock),order_formula,float(row.Unit_Cost),f'=G{i}*H{i}',open_orders,backorders,horizon,history_support['nonoverlapping_windows'],
                   tail_evidence])
        forecast_detail.append([row.sku,row.week_date.date(),horizon,*[float(x) for x in live_horizons[horizon][i-2]]])
        forecast_detail.cell(forecast_detail.max_row,2).number_format='yyyy-mm-dd'
        ws.cell(i,3).number_format = '0.0%'
        ws.cell(i,4).number_format = '0.0'
        ws.cell(i,5).number_format = '0.0'
        ws.cell(i,8).number_format = currency_info.excel_format
        ws.cell(i,9).number_format = currency_info.excel_format
    consistency['live']['inconsistent_requested_target_count'] = len(inconsistent_live_target_skus)
    consistency['live']['inconsistent_requested_target_skus'] = inconsistent_live_target_skus
    consistency['live']['requested_target_note'] = 'Checks the raw neural target at each SKU\'s required horizon against every available shorter-horizon neural target at the same requested probability; targets are unchanged.'
    for col, width in zip('ABCDEFGHIJK', [16, 18, 23, 25, 20, 20, 26, 20, 26, 18, 18]):
        ws.column_dimensions[col].width = width
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
    for col in ('L','M'): ws.column_dimensions[col].width = 22
    ws.column_dimensions['N'].width = 38
    forecast_detail.freeze_panes='D2'; forecast_detail.auto_filter.ref=forecast_detail.dimensions
    protection = wb.create_sheet('Protection_Backtest')
    protection.append(['SKU','Forecast Week','Protection Weeks','Scoring Cumulative Demand','Direct Model Target',
                       'Empirical Cumulative Target','Requested Quantile','Historical Rolling Blocks','Contains Censored Sales'])
    for row in protection_rows:
        protection.append([row[k] for k in ('sku','week','horizon','actual','model_target','empirical_target','critical_ratio','historical_windows','contains_censored_sales')])
        protection.cell(protection.max_row,7).number_format='0.0%'
    protection.freeze_panes='D2'; protection.auto_filter.ref=protection.dimensions
    summary = wb.create_sheet('Backtest_Summary'); summary.append(['Metric','Value'])
    summary.append(['Forecast week', str(next_rows.week_date.iloc[0].date())]); summary.append(['Backtest weeks',holdout_weeks]); summary.append(['Currency',currency]); summary.append(['Currency symbol',currency_info.symbol])
    summary.append(['Scoring basis','Synthetic true demand' if ground_truth.exists() else 'Observed sales'])
    for name,cost in costs.items():
        summary.append([name,cost])
        summary.cell(summary.max_row, 2).number_format = currency_info.excel_format
    summary.append(['Cost-aware baseline minus TabICL',costs['4-week average plus cost-aware safety stock']-costs['TabICL cost-aware']])
    summary.cell(summary.max_row, 2).number_format = currency_info.excel_format
    summary.append(['Review period (weeks)',review_period_weeks])
    summary.append(['Inventory position inputs','Provided' if has_inventory_position else 'Open orders and backorders assumed zero (not supplied)'])
    summary.append(['Policy limitation','Direct protection-period demand quantiles; coverage is not guaranteed. Assumes current stock and all open orders arrive in time. Weekly cost is not operational profit.'])
    summary.cell(summary.max_row, 2).alignment = Alignment(wrap_text=True)
    summary.append(['Stockout handling', stockout_source])
    summary.append(['Horizon forecast method','Direct models of cumulative demand; no square-root scaling'])
    summary.append(['Matched empirical baseline cost',metrics['matched_empirical_baseline']['cost']])
    summary.cell(summary.max_row,2).number_format = currency_info.excel_format
    summary.append(['Model scaling',model_scaling])
    summary.append(['Model scaling rule',metrics['model_scaling_rule']])
    summary.cell(summary.max_row,2).alignment = Alignment(wrap_text=True)
    summary.append(['Order draft status','Draft quantity: inventory as-of time and dated open-order receipts are unverified. Review before placing an order.'])
    summary.column_dimensions['A'].width = 45
    summary.column_dimensions['B'].width = 35
    summary.cell(summary.max_row, 2).alignment = Alignment(wrap_text=True)
    detail = wb.create_sheet('Backtest_Detail')
    detail.append(['SKU', 'Week', 'Recorded Sales', 'Scoring Demand', 'Provided Stockout' if has_stockout_flags else ('Heuristic Stockout' if stockout_mode == 'heuristic' else 'No Censoring Flags Applied'),
                   'Requested Quantile', 'Model Median', 'Cost-aware Baseline Target', 'Model Target',
                   'Baseline Shortage Cost', 'Baseline Holding Cost', 'Model Shortage Cost', 'Model Holding Cost',
                   'Matched Empirical Target','Empirical Shortage Cost','Empirical Holding Cost'])
    baseline = targets['4-week average plus cost-aware safety stock']
    sku_costs = {}
    for i, row in enumerate(test.itertuples()):
        actual = float(demand[i]); base = float(baseline[i]); model_target = float(optimal[i])
        base_cost = max(0, actual-base)*cu[i] + max(0, base-actual)*co[i]
        model_cost = max(0, actual-model_target)*cu[i] + max(0, model_target-actual)*co[i]
        entry = sku_costs.setdefault(row.sku, {'rows':0, 'baseline':0.0, 'model':0.0})
        entry['rows'] += 1; entry['baseline'] += base_cost; entry['model'] += model_cost
        detail.append([row.sku, row.week_date.date(), float(row.actual_units), actual, bool(row.suspected_stockout),
                       float(ratio.iloc[i]), float(quantiles[i, MEDIAN_INDEX]), base, model_target,
                       max(0, actual-base)*cu[i], max(0, base-actual)*co[i],
                       max(0, actual-model_target)*cu[i], max(0, model_target-actual)*co[i],
                       empirical_targets[i],max(0,actual-empirical_targets[i])*cu[i] if available[i] else None,
                       max(0,empirical_targets[i]-actual)*co[i] if available[i] else None])
        detail.cell(detail.max_row, 2).number_format = 'yyyy-mm-dd'
        detail.cell(detail.max_row, 6).number_format = '0.0%'
        for col in range(10, 14): detail.cell(detail.max_row, col).number_format = currency_info.excel_format
        for col in (15,16): detail.cell(detail.max_row,col).number_format=currency_info.excel_format
    detail.freeze_panes = 'C2'
    detail.auto_filter.ref = detail.dimensions
    for col in 'ABCDEFGHIJKLM': detail.column_dimensions[col].width = 22
    sku_summary = wb.create_sheet('SKU_Backtest')
    sku_summary.append(['SKU', 'SKU-weeks', 'Baseline simulated cost', 'Model simulated cost', 'Baseline minus model'])
    for sku, values in sorted(sku_costs.items()):
        sku_summary.append([sku, values['rows'], values['baseline'], values['model'], values['baseline']-values['model']])
        for col in (3,4,5): sku_summary.cell(sku_summary.max_row,col).number_format = currency_info.excel_format
    sku_summary.freeze_panes = 'A2'; sku_summary.auto_filter.ref = sku_summary.dimensions
    for col in 'ABCDE': sku_summary.column_dimensions[col].width = 25
    metrics['sku_level_comparison'] = {'sku_count':len(sku_costs),
        'model_higher_cost_count':int(sum(v['model'] > v['baseline']+1e-9 for v in sku_costs.values())),
        'model_lower_cost_count':int(sum(v['model'] < v['baseline']-1e-9 for v in sku_costs.values())),
        'note':'Exploratory comparisons over the same short holdout, not a per-SKU policy selection.'}
    output_path = Path(output_path or f'output/{Path(excel_path).stem}_purchase_order.xlsx'); output_path.parent.mkdir(parents=True,exist_ok=True); wb.save(output_path)
    wb.close()
    from policy_application import apply_policy
    metrics = apply_policy(policy_api, sales, econ, output_path, metrics, decisions,
                           policy=order_policy, stockout_mode=stockout_mode)
    print(f"Selected policy: {order_policy}; weekly method {metrics['selected_policy']['weekly_method']}; simulated cost {metrics['selected_policy']['weekly_cost']:.6f} {currency}")
    print(f'Saved {output_path}; elapsed {time.perf_counter()-start:.1f}s. Python {platform.python_version()}')
    return costs


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('workbook', nargs='?', default='data/messy_sales_export.xlsx')
    p.add_argument('--holdout-weeks',type=int,default=8); p.add_argument('--output'); p.add_argument('--currency',default='USD')
    p.add_argument('--date-format', choices=DATE_FORMATS, default='auto', help='How to interpret non-ISO text dates; auto rejects ambiguous dates'); p.add_argument('--currency-symbol', help='Symbol for a custom three-letter currency code'); p.add_argument('--model-path'); p.add_argument('--offline',action='store_true'); p.add_argument('--estimators',type=int,default=4)
    p.add_argument('--cache', choices=['false','repr','true'], default='false')
    p.add_argument('--review-period-weeks', type=int, choices=[0, 1], default=1, help='Weekly order-up-to review period (default: 1); 0 requires a separately justified timing convention')
    p.add_argument('--stockout-mode',choices=['reported','heuristic'],default='reported',help='Preserve unverified zeros by default; heuristic is an explicitly assumed legacy diagnostic')
    p.add_argument('--order-policy',choices=['model','empirical','prior'],default='model',help='Direct model (default), historical cumulative quantiles, or experimental prior-only method comparison')
    p.add_argument('--model-scaling',choices=['none','origin'],default='none',help='Original unit features/labels (default) or experimental causal item-scale coordinates')
    a = p.parse_args(); run_stockzero(a.workbook,a.holdout_weeks,a.output,a.currency,a.model_path,a.offline,a.estimators, {'false':False,'repr':'repr','true':True}[a.cache], a.currency_symbol, a.review_period_weeks, a.date_format,a.stockout_mode,a.order_policy,a.model_scaling)
