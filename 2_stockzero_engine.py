"""StockZero Phase 1: rolling one-week demand evaluation and purchase orders."""
import argparse
import gc
from statistics import NormalDist
import json
import platform
import time
from pathlib import Path

import duckdb
import numpy as np
import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill

FEATURES = ['sku', 'week_of_year', 'month_of_year', 'sin_week', 'cos_week',
            'lag_1', 'lag_2', 'lag_4', 'lag_8', 'lag_12', 'lag_52',
            'ma_4w', 'ma_12w', 'std_12w', 'Unit_Cost']
ALPHAS = np.array([.5, .6, .7, .75, .8, .85, .9, .95, .97, .98, .99, .995, .999])


def load_messy_excel_sheet(path, sheet_name, required):
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if sheet_name not in wb.sheetnames:
            raise ValueError(f'Missing sheet: {sheet_name}')
        rows = list(wb[sheet_name].iter_rows(values_only=True))
    finally:
        wb.close()
    required_lower = {c.lower() for c in required}
    for i, row in enumerate(rows[:20]):
        names = [str(c).strip() if c is not None else '' for c in row]
        if required_lower <= {n.lower() for n in names}:
            if len([n.lower() for n in names if n]) != len(set(n.lower() for n in names if n)):
                raise ValueError(f'Duplicate headers in {sheet_name}')
            df = pd.DataFrame(rows[i+1:], columns=names).dropna(how='all')
            df = df.loc[:, [n for n in names if n]]
            df = df.rename(columns={n: next((r for r in required if r.lower() == n.lower()), n) for n in df.columns})
            return df
    raise ValueError(f'No header in {sheet_name} contains required columns: {required}')


def load_workbook(path):
    sales = load_messy_excel_sheet(path, 'Sales_Export', ['Week_Date', 'SKU_Code', 'Units_Sold'])
    econ = load_messy_excel_sheet(path, 'SKU_Economics', ['SKU', 'Unit_Cost', 'Unit_Margin_Stockout_Cost', 'Weekly_Holding_Cost', 'Lead_Time_Weeks', 'On_Hand_Stock'])
    sales = sales[['Week_Date', 'SKU_Code', 'Units_Sold']].rename(columns={'Week_Date':'week_date', 'SKU_Code':'sku', 'Units_Sold':'units_sold'})
    # Parse each value independently to handle mixed Excel date cells and text formats.
    sales['week_date'] = sales.week_date.map(lambda x: pd.to_datetime(x, errors='coerce'))
    sales['units_sold'] = pd.to_numeric(sales.units_sold, errors='coerce')
    if sales[['week_date','sku','units_sold']].isna().any().any() or (sales.units_sold < 0).any() or not np.isfinite(sales.units_sold).all():
        raise ValueError('Sales contain missing/invalid dates, SKUs, or nonnegative quantities')
    sales['sku'] = sales.sku.astype(str).str.strip()
    econ['SKU'] = econ.SKU.astype(str).str.strip()
    if (sales.sku == '').any() or (econ.SKU == '').any() or sales.duplicated(['sku','week_date']).any() or econ.SKU.duplicated().any():
        raise ValueError('Blank SKU or duplicate SKU/week or economics record')
    numeric = ['Unit_Cost', 'Unit_Margin_Stockout_Cost', 'Weekly_Holding_Cost', 'Lead_Time_Weeks', 'On_Hand_Stock']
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


def cleaned_history(values):
    """Detect runs using only observations available at this forecast origin."""
    raw = pd.Series(values, dtype=float)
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
        for i in range(len(group) + int(include_next)):
            date = group.week_date.iloc[i] if i < len(group) else group.week_date.iloc[-1] + pd.Timedelta(weeks=1)
            history, _ = cleaned_history(values[:i])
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
        _, flags = cleaned_history(panel.loc[valid_idx,'actual_units'].to_numpy())
        panel.loc[valid_idx,'suspected_stockout'] = flags.to_numpy()
    return panel.sort_values(['week_date','sku']).reset_index(drop=True)


def compute_inventory_cost(actual, stock_level, c_u, c_o):
    return float(np.sum(np.maximum(0, actual-stock_level)*c_u + np.maximum(0, stock_level-actual)*c_o))


def safety_stock_target(history, critical_ratio):
    """Normal approximation using the last four observed weekly sales."""
    history = pd.Series(history, dtype=float).tail(4)
    return float(history.mean() + NormalDist().inv_cdf(float(critical_ratio)) * history.std(ddof=1))


def evaluate(frame, targets):
    actual = frame['evaluation_demand'].to_numpy(float)
    cu = frame.Unit_Margin_Stockout_Cost.to_numpy(float)
    co = frame.Weekly_Holding_Cost.to_numpy(float)
    mask = np.isfinite(actual)
    return {name: compute_inventory_cost(actual[mask], np.asarray(stock)[mask], cu[mask], co[mask]) for name, stock in targets.items()}


def run_stockzero(excel_path='data/messy_sales_export.xlsx', holdout_weeks=8, output_path=None, currency='USD', model_path=None, offline=False, estimators=4, cache=False):
    start = time.perf_counter()
    sales, econ = load_workbook(excel_path)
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
    if (ratio > ALPHAS[-1]).any():
        print('Warning: service levels above 99.9% are capped at 99.9%.')
    ratio = ratio.clip(ALPHAS[0], ALPHAS[-1])
    optimal = np.array([np.interp(r, ALPHAS, q) for r,q in zip(ratio,quantiles)])
    # Plain Excel-style mean plus a cost-aware normal safety-stock buffer.
    by_sku = {sku: g.sort_values('week_date') for sku,g in sales.groupby('sku')}
    cost_aware = []
    for row, cr in zip(test.itertuples(), ratio):
        hist = by_sku[row.sku]; hist = hist[hist.week_date < row.week_date].units_sold.tail(4)
        cost_aware.append(safety_stock_target(hist, cr))
    test['evaluation_demand'] = test.actual_units
    metrics = {'cache': cache, 'holdout_weeks': holdout_weeks, 'currency': currency}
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
        metrics['stockout_detection'] = {'true_positive':tp,'false_positive':fp,'false_negative':fn,'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn) if tp+fn else None, 'note':'Retrospective detection; features only use history available at each origin.'}
        print('Scoring synthetic uncensored ground-truth demand.')
    else:
        print('Scoring observed sales; inventory availability and true demand are unknown.')
    targets = {'Plain 4-week sales average':test.baseline_raw_ma4.to_numpy(), '4-week average plus cost-aware safety stock':np.array(cost_aware), 'TabICL cost-aware':optimal}
    costs = evaluate(test, targets)
    demand = test.evaluation_demand.to_numpy(float)
    metrics['weekly_simulated_costs'] = costs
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
            target = float(q[0]*lead + max(0, np.interp(cr,ALPHAS,q)-q[0])*np.sqrt(lead))
            lead_rows.append((actual,target,float(cr),lead))
    if lead_rows:
        a,t,cr,lead = np.asarray(lead_rows).T
        metrics['cumulative_lead_time'] = {'origins':len(a),'coverage':float(np.mean(a<=t)),'mean_target_service_level':float(np.mean(cr)), 'mean_absolute_error':float(np.mean(np.abs(a-t))), 'note':'Demand coverage only; does not simulate weekly ordering, open orders, backorders or stock evolution.'}
    print(f'Simulated weekly cost ({currency}): ' + '; '.join(f'{k}: {v:,.2f}' for k,v in costs.items()))
    if not ground_truth.exists():
        subset = ~test.suspected_stockout
        if subset.any():
            excluded = evaluate(test[subset], {k:np.asarray(v)[subset] for k,v in targets.items()})
            print(f'Excluding suspected stockouts ({subset.sum()} rows): ' + '; '.join(f'{k}: {v:,.2f}' for k,v in excluded.items()))
    del reg
    gc.collect()
    full = panel[(panel.week_date >= dates[52]) & panel.actual_units.notna() & ~panel.suspected_stockout]
    next_rows = panel[panel.week_date == pd.Timestamp(dates[-1]) + pd.Timedelta(weeks=1)].copy()
    print('Fitting next-week forecast...', flush=True)
    reg = TabICLRegressor(**kwargs)
    reg.fit(full[FEATURES], full.actual_units)
    live = np.maximum(0, np.asarray(reg.predict(next_rows[FEATURES], output_type='quantiles', alphas=ALPHAS.tolist())))
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Purchase_Order'
    ws.append(['SKU','Lead Time (Wks)','Target Service Level','Weekly Median Forecast','Reorder Point','On-Hand Stock','Recommended Order Qty',f'Unit Cost ({currency})',f'Estimated PO Total ({currency})'])
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF'); cell.fill = PatternFill('solid', fgColor='1F4E78'); cell.alignment = Alignment(horizontal='center')
    for i, (row,q) in enumerate(zip(next_rows.itertuples(),live), 2):
        cr = np.clip(row.Unit_Margin_Stockout_Cost/(row.Unit_Margin_Stockout_Cost+row.Weekly_Holding_Cost),ALPHAS[0],ALPHAS[-1])
        median = q[0]; target = np.interp(cr, ALPHAS, q); lead = int(row.Lead_Time_Weeks)
        rop = median*lead + max(0,target-median)*np.sqrt(lead)
        ws.append([row.sku,lead,float(cr),round(float(median),1),round(float(rop),1),float(row.On_Hand_Stock),f'=MAX(0,ROUNDUP(E{i}-F{i},0))',float(row.Unit_Cost),f'=G{i}*H{i}'])
        ws.cell(i,3).number_format = '0.0%'
    for col, width in zip('ABCDEFGHI', [16, 18, 23, 25, 18, 20, 26, 20, 26]):
        ws.column_dimensions[col].width = width
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
    summary = wb.create_sheet('Backtest_Summary'); summary.append(['Metric','Value'])
    summary.append(['Forecast week', str(next_rows.week_date.iloc[0].date())]); summary.append(['Backtest weeks',holdout_weeks]); summary.append(['Currency',currency])
    summary.append(['Scoring basis','Synthetic true demand' if ground_truth.exists() else 'Observed sales'])
    for name,cost in costs.items(): summary.append([name,round(cost,2)])
    summary.append(['Simulated savings versus plain average',round(costs['Plain 4-week sales average']-costs['TabICL cost-aware'],2)])
    summary.append(['Policy limitation','Lead-time buffer assumes independent weeks; on-hand only, excluding open orders/backorders. Weekly backtest does not validate this policy.'])
    output_path = Path(output_path or f'output/{Path(excel_path).stem}_purchase_order.xlsx'); output_path.parent.mkdir(parents=True,exist_ok=True); wb.save(output_path)
    output_path.with_name(output_path.stem + '_metrics.json').write_text(json.dumps(metrics, indent=2))
    print(f'Saved {output_path}; elapsed {time.perf_counter()-start:.1f}s. Python {platform.python_version()}')
    return costs


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('workbook', nargs='?', default='data/messy_sales_export.xlsx')
    p.add_argument('--holdout-weeks',type=int,default=8); p.add_argument('--output'); p.add_argument('--currency',default='USD')
    p.add_argument('--model-path'); p.add_argument('--offline',action='store_true'); p.add_argument('--estimators',type=int,default=4)
    p.add_argument('--cache', choices=['false','repr','true'], default='false')
    a = p.parse_args(); run_stockzero(a.workbook,a.holdout_weeks,a.output,a.currency,a.model_path,a.offline,a.estimators, {'false':False,'repr':'repr','true':True}[a.cache])
