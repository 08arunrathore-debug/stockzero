"""Apply an explicitly chosen demand policy while retaining raw model evidence."""
import json
import math
from pathlib import Path

import numpy as np
import openpyxl

from currencies import resolve_currency
from demand_policy import empirical_cumulative_policy
from policy_selection import SELECTION_CAVEAT
from coverage_diagnostics import cumulative_coverage


def apply_policy(engine, sales, econ, output_path, metrics, decisions=None,
                 policy='prior', stockout_mode='reported'):
    """Use frozen earlier decisions; held-out outcomes only score those decisions.

    The caller must supply decisions from select_horizon_methods for ``prior``.
    Original neural forecasts, scores, and Excel formula operands remain auditable.
    This function never chooses a method by looking at held-out costs.
    """
    if policy not in ('model', 'empirical', 'prior'):
        raise ValueError('Order policy must be model, empirical, or prior')
    decisions = decisions or {}

    def method_for(horizon):
        if policy != 'prior':
            return policy
        decision = decisions.get(int(horizon), decisions.get(str(horizon)))
        if not decision or decision.get('decision_before_holdout') is not True:
            raise ValueError(f'Missing prior decision for horizon {horizon}')
        method = decision.get('selected_method')
        if method not in ('model', 'empirical'):
            raise ValueError(f'Invalid prior method for horizon {horizon}')
        return method

    def checked(value):
        if isinstance(value, bool) or not isinstance(value, (int, float, np.number)) or not math.isfinite(value) or value < 0:
            raise ValueError('Selected demand target is unavailable, negative, or non-finite')
        return float(value)

    output_path = Path(output_path)
    currency = resolve_currency(metrics['currency'], metrics['currency_symbol'])
    economy = econ.set_index('SKU')
    histories = {sku: g.sort_values('week_date') for sku, g in sales.groupby('sku')}
    wb = openpyxl.load_workbook(output_path)
    try:
        ws = wb['Purchase_Order']
        already_applied = ws.cell(1,15).value == 'Raw Model Target'
        for col, name in enumerate(('Raw Model Target', 'Historical Cumulative Target', 'Selected Method'), 15):
            ws.cell(1, col, name)
            ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 28
        for i in range(2, ws.max_row + 1):
            sku = str(ws.cell(i, 1).value)
            horizon = int(ws.cell(i, 12).value)
            method = method_for(horizon)
            raw = checked(ws.cell(i, 15 if already_applied else 5).value)
            past = histories[sku]
            clean, _ = engine.cleaned_history(past.units_sold.to_numpy(float),
                past.stockout.to_numpy() if 'stockout' in past else None,
                infer_stockouts=stockout_mode == 'heuristic')
            empirical = empirical_cumulative_policy(clean.to_numpy(), horizon, float(ws.cell(i, 3).value))['target']
            target = checked(raw if method == 'model' else empirical)
            ws.cell(i, 15, raw)
            ws.cell(i, 16, empirical)
            ws.cell(i, 17, method)
            ws.cell(i, 5, target)
        ws.auto_filter.ref = ws.dimensions
        detail = wb['Backtest_Detail']
        for col, name in enumerate(('Selected Target', 'Selected Shortage Cost', 'Selected Holding Cost', 'Selected Method'), 17):
            detail.cell(1, col, name)
        weekly_method = method_for(1)
        total = shortage_total = holding_total = 0.0
        sku_totals = {}
        for i in range(2, detail.max_row + 1):
            sku = str(detail.cell(i, 1).value)
            actual = checked(detail.cell(i, 4).value)
            target = checked(detail.cell(i, 9 if weekly_method == 'model' else 14).value)
            cu = float(economy.loc[sku, 'Unit_Margin_Stockout_Cost'])
            co = float(economy.loc[sku, 'Weekly_Holding_Cost'])
            shortage = max(0.0, actual - target) * cu
            holding = max(0.0, target - actual) * co
            for col, value in enumerate((target, shortage, holding, weekly_method), 17):
                detail.cell(i, col, value)
            for col in (18, 19):
                detail.cell(i, col).number_format = currency.excel_format
            shortage_total += shortage
            holding_total += holding
            sku_totals[sku] = sku_totals.get(sku, 0.0) + shortage + holding
        total = shortage_total + holding_total
        detail.auto_filter.ref = detail.dimensions
        protection = wb['Protection_Backtest']
        protection.cell(1, 10, 'Selected Target')
        protection.cell(1, 11, 'Selected Method')
        coverage_rows = []
        for i in range(2, protection.max_row + 1):
            method = method_for(protection.cell(i, 3).value)
            target = checked(protection.cell(i, 5 if method == 'model' else 6).value)
            protection.cell(i, 10, target)
            protection.cell(i, 11, method)
            coverage_rows.append({'actual':float(protection.cell(i,4).value), 'selected_target':target,
                'contains_censored_sales':protection.cell(i,9).value})
        protection.auto_filter.ref = protection.dimensions
        has_truth = metrics.get('scoring_basis') == 'synthetic true demand'
        coverage = cumulative_coverage(coverage_rows, has_uncensored_truth=has_truth, target_key='selected_target')
        selected = {'policy': policy, 'weekly_method': weekly_method,
            'weekly_cost': total, 'weekly_shortage_cost': shortage_total,
            'weekly_holding_cost': holding_total, 'rows': detail.max_row - 1,
            'sku_costs': sku_totals, 'horizon_decisions': decisions,
            'protection_origins': coverage['primary_origins'],
            'protection_coverage': coverage['primary_coverage'],
            'coverage_diagnostics':coverage,
            'note': SELECTION_CAVEAT + ' Weekly cost is a one-period target loss; cumulative coverage is not fill rate. Live models refit all history but prior choices stay frozen before holdout.'}
        metrics['selected_policy'] = selected
        metrics['purchase_order_policy']['method'] = ('earlier-window choice of direct cumulative model or historical quantile' if policy == 'prior'
            else 'historical cumulative-demand quantiles' if policy == 'empirical' else 'direct cumulative-demand model quantiles')
        summary = wb['Backtest_Summary']
        policy_labels = {'Order policy','Weekly selected method','Selected policy simulated cost','Policy selection limitation'}
        for i in range(summary.max_row, 1, -1):
            if summary.cell(i,1).value in policy_labels:
                summary.delete_rows(i)
        for name, value in [('Order policy', policy), ('Weekly selected method', weekly_method),
                            ('Selected policy simulated cost', total), ('Policy selection limitation', selected['note'])]:
            summary.append([name, value])
            if name == 'Selected policy simulated cost':
                summary.cell(summary.max_row, 2).number_format = currency.excel_format
        if 'Policy_Selection' in wb.sheetnames:
            del wb['Policy_Selection']
        decision_sheet = wb.create_sheet('Policy_Selection')
        decision_sheet.append(['Horizon', 'Method', 'Prior Model Cost', 'Prior Empirical Cost', 'Matched Rows', 'Origins', 'Calibration Start', 'Calibration End', 'Last Training Label', 'Reason'])
        for horizon, decision in sorted(decisions.items(), key=lambda item: int(item[0])):
            decision_sheet.append([int(horizon), decision['selected_method'], decision['prior_costs']['model'],
                decision['prior_costs']['empirical'], decision['rows'], decision['weeks'],
                decision['calibration_start'], decision['calibration_end'], decision['last_training_label_end'], decision['reason']])
            for col in (3, 4):
                decision_sheet.cell(decision_sheet.max_row, col).number_format = currency.excel_format
        wb.save(output_path)
    finally:
        wb.close()
    output_path.with_name(output_path.stem + '_metrics.json').write_text(json.dumps(metrics, indent=2))
    return metrics
