"""StockZero Phase 1: rolling one-week demand evaluation and purchase orders."""
import argparse
import gc
from statistics import NormalDist
import json
from numbers import Integral
import platform
import time
from pathlib import Path

import duckdb
import numpy as np
import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from currencies import resolve_currency
from date_parsing import DATE_FORMATS, parse_week_date

FEATURES = ['sku', 'week_of_year', 'month_of_year', 'sin_week', 'cos_week',
            'lag_1', 'lag_2', 'lag_4', 'lag_8', 'lag_12', 'lag_52',
            'ma_4w', 'ma_12w', 'std_12w', 'Unit_Cost']
ALPHAS = np.array([.001, .005, .01, .02, .03, .05, .1, .15, .2, .25, .3, .4, .5, .6, .7, .75, .8, .85, .9, .95, .97, .98, .99, .995, .999])
MEDIAN_INDEX = int(np.flatnonzero(ALPHAS == .5)[0])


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
    if not np.isfinite(econ[numeric].to_numpy()).all() or (econ[numeric] < 0).any().any() or (econ.Lead_Time_Weeks < 1).any() or (econ.Lead_Time_Weeks % 1 != 0).any() or ((econ.Unit_Margin_Stockout_Cost + econ.Weekly_Holding_Cost) <= 0).any():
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


def cleaned_history(values, stockout_flags=None):
    """Mask known censored sales, or use a limited zero-run heuristic if unavailable."""
    raw = pd.Series(values, dtype=float)
    if stockout_flags is not None:
        if len(stockout_flags) != len(raw):
            raise ValueError('Stockout flags must match sales rows')
        candidate = pd.Series([parse_stockout_flag(v) for v in stockout_flags], dtype=bool)
    else:
        prior_avg = raw.shift(1).rolling(8, min_periods=1).mean()
        candidate = raw.eq(0) & (raw.shift(1).eq(0) | raw.shift(-1).eq(0)) & prior_avg.ge(10)
    return raw.mask(candidate), candidate


def build_global_panel(sales, econ, include_next=False):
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
            history, _ = cleaned_history(values[:i], known_flags[:i] if known_flags is not None else None)
            row = {'sku':sku, 'week_date':date, 'actual_units': values[i] if i < len(group) else np.nan,
                   'week_of_year':date.isocalendar().week, 'month_of_year':date.month,
                   'sin_week':np.sin(2*np.pi*date.isocalendar().week/52), 'cos_week':np.cos(2*np.pi*date.isocalendar().week/52),
                   'baseline_raw_ma4': pd.Series(values[max(0,i-4):i]).mean() if i else np.nan}
            for lag in (1,2,4,8,12,52):
                row[f'lag_{lag}'] = history.iloc[-lag] if i >= lag else np.nan
            for window in (4,12):
                row[f'ma_{window}w'] = history.tail(window).mean()
            row['std_12w'] = history.tail(12).std()
            row.update(econ_map.loc[sku].to_dict())
            records.append(row)
    panel = pd.DataFrame(records)
    # A training target can be flagged using data available by the training cutoff.
    panel['suspected_stockout'] = False
    for sku, idx in panel.groupby('sku').groups.items():
        valid_idx = [j for j in idx if pd.notna(panel.at[j,'actual_units'])]
        sku_sales = ordered[ordered.sku == sku]
        known_flags = sku_sales.stockout.to_numpy() if 'stockout' in sku_sales else None
        _, flags = cleaned_history(panel.loc[valid_idx,'actual_units'].to_numpy(), known_flags)
        panel.loc[valid_idx,'suspected_stockout'] = flags.to_numpy()
    return panel.sort_values(['week_date','sku']).reset_index(drop=True)


def compute_inventory_cost(actual, stock_level, c_u, c_o):
    return float(np.sum(np.maximum(0, actual-stock_level)*c_u + np.maximum(0, stock_level-actual)*c_o))


def safety_stock_target(history, critical_ratio):
    """Normal approximation using the last four observed weekly sales."""
    history = pd.Series(history, dtype=float).tail(4)
    return max(0.0, float(history.mean() + NormalDist().inv_cdf(float(critical_ratio)) * history.std(ddof=1)))


def protection_target(median, quantile, horizon):
    """Approximate cumulative target; exact for a one-week horizon."""
    return max(0.0, float(median*horizon + (quantile-median)*np.sqrt(horizon)))


def evaluate(frame, targets):
    actual = frame['evaluation_demand'].to_numpy(float)
    cu = frame.Unit_Margin_Stockout_Cost.to_numpy(float)
    co = frame.Weekly_Holding_Cost.to_numpy(float)
    mask = np.isfinite(actual)
    return {name: compute_inventory_cost(actual[mask], np.asarray(stock)[mask], cu[mask], co[mask]) for name, stock in targets.items()}


def run_stockzero(excel_path='data/messy_sales_export.xlsx', holdout_weeks=8, output_path=None, currency='USD', model_path=None, offline=False, estimators=4, cache=False, currency_symbol=None, review_period_weeks=0, date_format='auto'):
    if isinstance(review_period_weeks, bool) or not isinstance(review_period_weeks, Integral) or review_period_weeks not in (0, 1):
        raise ValueError('Review period must be 0 or 1 week')
    currency_info = resolve_currency(currency, currency_symbol)
    currency = currency_info.code
    start = time.perf_counter()
    sales, econ = load_workbook(excel_path, date_format=date_format)
    has_stockout_flags = 'stockout' in sales
    stockout_source = 'provided weekly stockout flags' if has_stockout_flags else 'limited zero-run heuristic; partial-week stockouts and other patterns may be missed'
    print(f'Stockout handling: {stockout_source}. Observed sales may still understate demand.', flush=True)
    has_inventory_position = 'Open_Orders' in econ.columns
    if not has_inventory_position:
        print('Warning: Open_Orders and Backorders are missing; purchase orders assume both are zero.', flush=True)
    dates = sorted(sales.week_date.unique())
    if holdout_weeks < 1 or len(dates) < holdout_weeks + 53:
        raise ValueError('Need at least 53 training weeks plus the requested holdout')
    cutoff = pd.Timestamp(dates[-holdout_weeks])
    # Build train targets only from data available at the cutoff; no holdout LEAD leakage.
    train_panel = build_global_panel(sales[sales.week_date < cutoff], econ)
    panel = build_global_panel(sales, econ, include_next=True)
    train = train_panel[(train_panel.week_date >= dates[52]) & ~train_panel.suspected_stockout].copy()
    test = panel[(panel.week_date >= cutoff) & panel.actual_units.notna()].copy()
    if train.empty:
        raise ValueError('No uncensored training rows after warm-up')
    print(f'Rolling one-week backtest: {len(train)} training rows, {len(test)} holdout rows; fit at cutoff, observed history updated weekly.', flush=True)
    from tabicl import TabICLRegressor
    kwargs = dict(device='cpu', n_estimators=estimators, kv_cache=cache)
    if model_path:
        kwargs['model_path'] = model_path
    if offline:
        kwargs['allow_auto_download'] = False
    reg = TabICLRegressor(**kwargs)
    reg.fit(train[FEATURES], train.actual_units)
    quantiles = np.maximum(0, np.asarray(reg.predict(test[FEATURES], output_type='quantiles', alphas=ALPHAS.tolist())))
    ratio = test.Unit_Margin_Stockout_Cost / (test.Unit_Margin_Stockout_Cost + test.Weekly_Holding_Cost)
    if (ratio < ALPHAS[0]).any() or (ratio > ALPHAS[-1]).any():
        print('Warning: service levels outside 0.1%–99.9% are capped to that range.')
    ratio = ratio.clip(ALPHAS[0], ALPHAS[-1])
    optimal = np.array([np.interp(r, ALPHAS, q) for r,q in zip(ratio,quantiles)])
    # Plain Excel-style mean plus a cost-aware normal safety-stock buffer.
    by_sku = {sku: g.sort_values('week_date') for sku,g in sales.groupby('sku')}
    cost_aware = []
    for row, cr in zip(test.itertuples(), ratio):
        hist = by_sku[row.sku]; hist = hist[hist.week_date < row.week_date].units_sold.tail(4)
        cost_aware.append(safety_stock_target(hist, cr))
    test['evaluation_demand'] = test.actual_units
    metrics = {'cache': cache, 'holdout_weeks': holdout_weeks, 'currency': currency, 'currency_symbol': currency_info.symbol, 'currency_decimal_places': currency_info.decimal_places, 'stockout_handling': stockout_source, 'purchase_order_policy': {'review_period_weeks': review_period_weeks, 'inventory_position_source': 'provided' if has_inventory_position else 'open orders and backorders assumed zero', 'note': 'Approximate protection-period target, not validated against actual operations; assumes all open orders arrive in time and independent weekly demand.'}}
    ground_truth = Path(excel_path).with_name(Path(excel_path).stem + '_ground_truth.csv')
    if ground_truth.exists():
        truth = pd.read_csv(ground_truth, parse_dates=['week_date'])
        test = test.merge(truth[['sku','week_date','true_demand']], on=['sku','week_date'], how='left', validate='one_to_one')
        if test.true_demand.isna().any():
            raise ValueError('Ground truth does not cover the backtest')
        test['evaluation_demand'] = test.true_demand
        scored_flags = panel[panel.actual_units.notna()].merge(truth[['sku','week_date','injected_stockout']], on=['sku','week_date'], validate='one_to_one')
        flagged = scored_flags.suspected_stockout.to_numpy(bool); injected = scored_flags.injected_stockout.to_numpy(bool)
        tp = int((flagged & injected).sum()); fp = int((flagged & ~injected).sum()); fn = int((~flagged & injected).sum())
        metrics['stockout_detection'] = {'true_positive':tp,'false_positive':fp,'false_negative':fn,'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn) if tp+fn else None, 'note':'Comparison of supplied stockout flags with synthetic ground truth.' if has_stockout_flags else 'Retrospective heuristic detection; features only use history available at each origin.'}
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
    metrics['calibration'] = {str(a): {'observed_coverage':float(np.mean(demand <= quantiles[:,i])), 'count':len(demand)} for i,a in enumerate(ALPHAS)}
    # Check the lead-time approximation against cumulative demand actually observed
    # after each origin, only where the entire horizon lies within the holdout.
    lookup = test.set_index(['sku','week_date'])['evaluation_demand']
    lead_rows = []
    for row,q,cr in zip(test.itertuples(), quantiles, ratio):
        lead = int(row.Lead_Time_Weeks)
        keys = [(row.sku, row.week_date + pd.Timedelta(weeks=k)) for k in range(lead)]
        if all(key in lookup.index for key in keys):
            actual = sum(float(lookup.loc[key]) for key in keys)
            target = protection_target(q[MEDIAN_INDEX], np.interp(cr,ALPHAS,q), lead)
            lead_rows.append((actual,target,float(cr),lead))
    if lead_rows:
        a,t,cr,lead = np.asarray(lead_rows).T
        metrics['cumulative_lead_time'] = {'origins':len(a),'coverage':float(np.mean(a<=t)),'mean_target_service_level':float(np.mean(cr)), 'mean_absolute_error':float(np.mean(np.abs(a-t))), 'note':'Demand coverage only; does not simulate weekly ordering, open orders, backorders or stock evolution.'}
    print(f'Simulated weekly cost ({currency}): ' + '; '.join(f'{k}: {currency_info.symbol}{v:,.{currency_info.decimal_places}f}' for k,v in costs.items()))
    if not ground_truth.exists():
        subset = ~test.suspected_stockout
        excluded = evaluate(test[subset], {k:np.asarray(v)[subset] for k,v in targets.items()}) if subset.any() else None
        metrics['observed_sales_excluding_stockouts'] = {'rows':int(subset.sum()), 'excluded_rows':int((~subset).sum()),
                                                       'costs':excluded, 'note':'Observed sales after excluding flagged weeks, not uncensored demand.'}
        if excluded is not None:
            flag_label = 'provided stockout flags' if has_stockout_flags else 'suspected stockouts'
            print(f'Excluding {flag_label} ({subset.sum()} rows): ' + '; '.join(f'{k}: {currency_info.symbol}{v:,.{currency_info.decimal_places}f}' for k,v in excluded.items()))
        else:
            print('No observed-sales holdout rows remain after excluding stockout weeks.')
    del reg
    gc.collect()
    full = panel[(panel.week_date >= dates[52]) & panel.actual_units.notna() & ~panel.suspected_stockout]
    next_rows = panel[panel.week_date == pd.Timestamp(dates[-1]) + pd.Timedelta(weeks=1)].copy()
    print('Fitting next-week forecast...', flush=True)
    reg = TabICLRegressor(**kwargs)
    reg.fit(full[FEATURES], full.actual_units)
    live = np.maximum(0, np.asarray(reg.predict(next_rows[FEATURES], output_type='quantiles', alphas=ALPHAS.tolist())))
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Purchase_Order'
    ws.append(['SKU','Lead Time (Wks)','Target Service Level','Weekly Median Forecast','Target Stock Level','On-Hand Stock','Recommended Order Qty',f'Unit Cost ({currency} {currency_info.symbol})',f'Estimated PO Total ({currency} {currency_info.symbol})','Open Orders','Backorders'])
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF'); cell.fill = PatternFill('solid', fgColor='1F4E78'); cell.alignment = Alignment(horizontal='center')
    for i, (row,q) in enumerate(zip(next_rows.itertuples(),live), 2):
        cr = np.clip(row.Unit_Margin_Stockout_Cost/(row.Unit_Margin_Stockout_Cost+row.Weekly_Holding_Cost),ALPHAS[0],ALPHAS[-1])
        median = q[MEDIAN_INDEX]; target = np.interp(cr, ALPHAS, q); lead = int(row.Lead_Time_Weeks)
        horizon = lead + review_period_weeks
        rop = protection_target(median, target, horizon)
        open_orders = float(row.Open_Orders) if has_inventory_position else 0.0
        backorders = float(row.Backorders) if has_inventory_position else 0.0
        order_formula = f'=MAX(0,ROUNDUP(E{i}-F{i}-J{i}+K{i},0))'
        ws.append([row.sku,lead,float(cr),float(median),float(rop),float(row.On_Hand_Stock),order_formula,float(row.Unit_Cost),f'=G{i}*H{i}',open_orders,backorders])
        ws.cell(i,3).number_format = '0.0%'
        ws.cell(i,4).number_format = '0.0'
        ws.cell(i,5).number_format = '0.0'
        ws.cell(i,8).number_format = currency_info.excel_format
        ws.cell(i,9).number_format = currency_info.excel_format
    for col, width in zip('ABCDEFGHIJK', [16, 18, 23, 25, 20, 20, 26, 20, 26, 18, 18]):
        ws.column_dimensions[col].width = width
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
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
    summary.append(['Policy limitation','Assumes independent weekly demand and all open orders arrive in time. Weekly backtest does not validate this policy against real operations.'])
    summary.cell(summary.max_row, 2).alignment = Alignment(wrap_text=True)
    summary.append(['Stockout handling', stockout_source])
    summary.column_dimensions['A'].width = 45
    summary.column_dimensions['B'].width = 35
    summary.cell(summary.max_row, 2).alignment = Alignment(wrap_text=True)
    detail = wb.create_sheet('Backtest_Detail')
    detail.append(['SKU', 'Week', 'Recorded Sales', 'Scoring Demand', 'Provided Stockout' if has_stockout_flags else 'Suspected Stockout (retrospective)',
                   'Applied Service Level', 'Model Median', 'Cost-aware Baseline Target', 'Model Target',
                   'Baseline Shortage Cost', 'Baseline Holding Cost', 'Model Shortage Cost', 'Model Holding Cost'])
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
                       max(0, actual-model_target)*cu[i], max(0, model_target-actual)*co[i]])
        detail.cell(detail.max_row, 2).number_format = 'yyyy-mm-dd'
        detail.cell(detail.max_row, 6).number_format = '0.0%'
        for col in range(10, 14): detail.cell(detail.max_row, col).number_format = currency_info.excel_format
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
    output_path.with_name(output_path.stem + '_metrics.json').write_text(json.dumps(metrics, indent=2))
    print(f'Saved {output_path}; elapsed {time.perf_counter()-start:.1f}s. Python {platform.python_version()}')
    return costs


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('workbook', nargs='?', default='data/messy_sales_export.xlsx')
    p.add_argument('--holdout-weeks',type=int,default=8); p.add_argument('--output'); p.add_argument('--currency',default='USD')
    p.add_argument('--date-format', choices=DATE_FORMATS, default='auto', help='How to interpret non-ISO text dates; auto rejects ambiguous dates'); p.add_argument('--currency-symbol', help='Symbol for a custom three-letter currency code'); p.add_argument('--model-path'); p.add_argument('--offline',action='store_true'); p.add_argument('--estimators',type=int,default=4)
    p.add_argument('--cache', choices=['false','repr','true'], default='false')
    p.add_argument('--review-period-weeks', type=int, choices=[0, 1], default=0, help='Add one week of demand protection for a weekly review policy (default: 0)')
    a = p.parse_args(); run_stockzero(a.workbook,a.holdout_weeks,a.output,a.currency,a.model_path,a.offline,a.estimators, {'false':False,'repr':'repr','true':True}[a.cache], a.currency_symbol, a.review_period_weeks, a.date_format)
