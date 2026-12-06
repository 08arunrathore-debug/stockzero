"""Summarize frozen StockZero reruns without importing the forecasting model.

Each row is one exact input-workbook scenario. Original economics and corrected
UCI economics are deliberately kept separate. Group summaries never sum costs
across currencies, overlapping windows, or the 10/20-SKU M5 cohorts.
"""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import median

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
MODEL_COST = 'TabICL cost-aware'
NORMAL_COST = '4-week average plus cost-aware safety stock'


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_manifest(study, phase):
    path = Path(study)/phase/'runs.json'
    if not path.exists():
        return {'phase':phase, 'runs':[]}
    data = json.loads(path.read_text())
    identifiers = [run.get('workbook') for run in data.get('runs', [])]
    if None in identifiers or len(identifiers) != len(set(identifiers)):
        raise ValueError(f'Duplicate or missing exact workbook identifier in {path}')
    return data


def run_status(run):
    """Known success needs explicit validation or the old formula evidence."""
    if run is None:
        return 'not_available'
    if run.get('return_code') is not None and run['return_code'] != 0:
        return 'failed'
    if run.get('validation_success') is False:
        return 'validation_failed'
    if run.get('return_code') != 0:
        return 'unknown'
    if run.get('validation_success') is True:
        return 'passed'
    formula = run.get('formula_validation')
    costs = run.get('weekly_simulated_costs', {})
    reconciliation = formula.get('backtest_reconciliation') or {} if isinstance(formula, dict) else {}
    if (isinstance(formula, dict) and formula.get('errors') == []
            and formula.get('formula_count', 0) > 0 and formula.get('sku_count', 0) > 0
            and reconciliation.get('rows', 0) > 0
            and all(finite_number(costs.get(key)) for key in (MODEL_COST, NORMAL_COST))):
        return 'passed_legacy_formula_validation'
    return 'unknown'


def passed(run):
    return run_status(run).startswith('passed')


def dataset_group(workbook):
    path = Path(workbook)
    if path == Path('data/messy_sales_export.xlsx'):
        return 'synthetic'
    if path.parent == Path('data') and path.stem.startswith('uci_window_'):
        return 'UCI'
    if path.parent == Path('output/m5_expanded'):
        return 'M5 expanded (20 SKUs)'
    if path.parent == Path('outputs/stockzero_regional_samples'):
        return 'M5 regional (10 SKUs)'
    return 'other'


def artifact_path(value):
    path = Path(value)
    return path if path.is_absolute() else ROOT/path


def read_metrics(run):
    if not passed(run) or not run.get('output'):
        return {}, None
    output = artifact_path(run['output'])
    path = output.with_name(output.stem+'_metrics.json')
    if not path.exists():
        return {}, 'metrics artifact unavailable'
    try:
        return json.loads(path.read_text()), None
    except (OSError, ValueError) as exc:
        return {}, f'metrics artifact unreadable: {exc}'


def detail_statistics(run):
    if not passed(run) or not run.get('output'):
        return {}, None
    path = artifact_path(run['output'])
    if not path.exists():
        return {}, 'detail workbook unavailable'
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            if 'Backtest_Detail' not in workbook.sheetnames:
                return {}, 'Backtest_Detail unavailable'
            rows = workbook['Backtest_Detail'].iter_rows(values_only=True)
            header = next(rows)
            needed = ('SKU', 'Week', 'Scoring Demand', 'Model Median')
            if not all(name in header for name in needed):
                return {}, 'Backtest_Detail has missing columns'
            positions = {name:header.index(name) for name in needed}
            errors, dates, skus, identities = [], [], set(), []
            for row in rows:
                if not row or row[positions['SKU']] is None:
                    continue
                actual, forecast = row[positions['Scoring Demand']], row[positions['Model Median']]
                if not finite_number(actual) or not finite_number(forecast):
                    return {}, 'Backtest_Detail contains an invalid demand or median'
                errors.append(abs(forecast-actual))
                date = row[positions['Week']]
                dates.append(date.isoformat()[:10] if hasattr(date, 'isoformat') else str(date))
                sku = str(row[positions['SKU']])
                skus.add(sku)
                identities.append((sku, dates[-1], float(actual)))
            return {'median_mae':sum(errors)/len(errors) if errors else None,
                    'rows':len(errors), 'sku_count':len(skus),
                    'holdout_start':min(dates) if dates else None,
                    'holdout_end':max(dates) if dates else None,
                    'scored_rows_sha256':hashlib.sha256(json.dumps(sorted(identities)).encode()).hexdigest()}, None
        finally:
            workbook.close()
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        return {}, f'detail workbook unreadable: {exc}'


def scoring_basis(run, manifest, workbook):
    if run and run.get('scoring_basis'):
        return run['scoring_basis']
    if run and run.get('saved_comparison', {}).get('scoring_basis'):
        return run['saved_comparison']['scoring_basis']
    return 'synthetic true demand' if dataset_group(workbook) == 'synthetic' else 'observed sales'


def same_economics_comparison(control, revised, control_manifest, revised_manifest, workbook):
    if not passed(control) or not passed(revised):
        return False, 'requires both validated runs'
    if not control.get('input_sha256') or control['input_sha256'] != revised.get('input_sha256'):
        return False, 'input hashes differ or unavailable'
    if control.get('currency') != revised.get('currency'):
        return False, 'currency differs'
    checkpoint_old = control.get('checkpoint_sha256', control_manifest.get('checkpoint_sha256'))
    checkpoint_new = revised.get('checkpoint_sha256', revised_manifest.get('checkpoint_sha256'))
    if not checkpoint_old or checkpoint_old != checkpoint_new:
        return False, 'checkpoint differs or unavailable'
    if scoring_basis(control, control_manifest, workbook) != scoring_basis(revised, revised_manifest, workbook):
        return False, 'scoring basis differs'
    old_config = control.get('run_config', control_manifest)
    new_config = revised.get('run_config', revised_manifest)
    for key in ('estimators', 'cache', 'threads', 'packages'):
        old = old_config.get(key, control_manifest.get(key))
        new = new_config.get(key, revised_manifest.get(key))
        if old is None or new is None or old != new:
            return False, f'{key} differs or unavailable'
    old_holdout = old_config.get('holdout_weeks', 8)
    new_holdout = new_config.get('holdout_weeks', 8)
    if old_holdout != new_holdout:
        return False, 'holdout duration differs'
    return True, 'same input hash, checkpoint, currency, scoring basis, packages and inference configuration'


def cost(run, key=MODEL_COST):
    value = run.get('weekly_simulated_costs', {}).get(key) if passed(run) else None
    return float(value) if finite_number(value) else None


def summarize(study):
    study = Path(study)
    manifests = {name:load_manifest(study, name) for name in ('baseline', 'precision_only', 'revised_all', 'selected_policy')}
    indexes = {name:{run['workbook']:run for run in manifest.get('runs', [])}
               for name, manifest in manifests.items()}
    inventory_path = study/'inventory.json'
    inventory = json.loads(inventory_path.read_text()) if inventory_path.exists() else []
    workbooks = {item['path'] for item in inventory if item.get('classification') == 'canonical_input'}
    for index in indexes.values():
        workbooks.update(index)
    result = []
    for workbook in sorted(workbooks):
        original = indexes['baseline'].get(workbook)
        control_phase = 'precision_only' if dataset_group(workbook) == 'UCI' else 'baseline'
        control = indexes[control_phase].get(workbook)
        revised = indexes['revised_all'].get(workbook)
        selected_run = indexes['selected_policy'].get(workbook)
        comparable, reason = same_economics_comparison(
            control, revised, manifests[control_phase], manifests['revised_all'], workbook)
        old_cost, new_cost = cost(control), cost(revised)
        original_detail, issue_original = detail_statistics(original)
        control_detail, issue_control = (detail_statistics(control) if control_phase != 'baseline'
                                         else (original_detail, issue_original))
        new_detail, issue_new = detail_statistics(revised)
        metrics, issue_metrics = read_metrics(revised)
        selected_metrics, issue_selected = read_metrics(selected_run)
        selection = selected_metrics.get('selected_policy', {})
        # Check scored row count and dates, in addition to source identity.
        if comparable and control_detail and new_detail:
            for key in ('rows', 'sku_count', 'holdout_start', 'holdout_end', 'scored_rows_sha256'):
                if control_detail.get(key) != new_detail.get(key):
                    comparable, reason = False, f'scored {key} differs'
        if comparable and (not control_detail or not new_detail):
            comparable, reason = False, 'scored row identity unavailable'
        empirical = metrics.get('matched_empirical_baseline', {})
        cumulative = metrics.get('cumulative_protection_period', {})
        currency = next((run['currency'] for run in (revised, control, original)
                         if run and run.get('currency')), 'unknown')
        difference = new_cost-old_cost if comparable and old_cost is not None and new_cost is not None else None
        percentage = difference/old_cost*100 if difference is not None and old_cost != 0 else None
        row = {
            'workbook':workbook, 'dataset':dataset_group(workbook), 'currency':currency,
            'scoring_basis':scoring_basis(revised or control or original, {}, workbook),
            'original_status':run_status(original), 'same_economics_old_phase':control_phase,
            'same_economics_old_status':run_status(control), 'revised_status':run_status(revised),
            'original_model_cost':cost(original), 'old_model_cost_same_economics':old_cost,
            'revised_model_cost':new_cost, 'revised_minus_old_same_economics_cost':difference,
            'selected_policy_status':run_status(selected_run),
            'selected_policy_cost':selection.get('weekly_cost') if passed(selected_run) else None,
            'selected_policy_weekly_method':selection.get('weekly_method') if passed(selected_run) else None,
            'selected_horizon_methods_json':json.dumps({str(h):d['selected_method'] for h,d in selection.get('horizon_decisions',{}).items()},sort_keys=True),
            'revised_minus_old_same_economics_pct':percentage,
            'old_cost_aware_baseline_same_economics':cost(control, NORMAL_COST),
            'revised_cost_aware_baseline':cost(revised, NORMAL_COST),
            'revised_matched_empirical_cost':empirical.get('cost') if passed(revised) else None,
            'revised_model_cost_empirical_same_rows':empirical.get('model_cost_same_rows') if passed(revised) else None,
            'empirical_rows':empirical.get('rows') if passed(revised) else None,
            'original_median_mae':original_detail.get('median_mae'),
            'old_median_mae_same_economics':control_detail.get('median_mae'),
            'revised_median_mae':new_detail.get('median_mae'),
            'weekly_scored_rows':new_detail.get('rows'), 'sku_count':new_detail.get('sku_count'),
            'holdout_start':new_detail.get('holdout_start'), 'holdout_end':new_detail.get('holdout_end'),
            'old_scored_rows_sha256':control_detail.get('scored_rows_sha256'),
            'revised_scored_rows_sha256':new_detail.get('scored_rows_sha256'),
            'revised_horizon_coverage':cumulative.get('coverage') if passed(revised) else None,
            'revised_horizon_origins':cumulative.get('origins') if passed(revised) else None,
            'review_period_weeks':metrics.get('purchase_order_policy', {}).get('review_period_weeks'),
            'horizon_support_json':json.dumps(metrics.get('horizon_model_support', {}), sort_keys=True) if passed(revised) else None,
            'original_wall_seconds':original.get('wall_seconds') if original else None,
            'original_peak_rss_mib':original.get('peak_rss_mib') if original else None,
            'same_economics_old_wall_seconds':control.get('wall_seconds') if control else None,
            'same_economics_old_peak_rss_mib':control.get('peak_rss_mib') if control else None,
            'revised_wall_seconds':revised.get('wall_seconds') if revised else None,
            'revised_peak_rss_mib':revised.get('peak_rss_mib') if revised else None,
            'input_changed_from_original':revised.get('input_changed_from_original') if revised else None,
            'same_economics_comparable':comparable, 'comparison_note':reason,
            'artifact_issues':'; '.join(dict.fromkeys(issue for issue in
                (issue_original, issue_control, issue_new, issue_metrics, issue_selected) if issue)),
            'revised_validation_errors':'; '.join(revised.get('validation_errors', [])) if revised else '',
        }
        result.append(row)
    return result


def group_summaries(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row['dataset'], row['currency'])].append(row)
    output = []
    for (dataset, currency), members in sorted(grouped.items()):
        matched = [row for row in members if row.get('same_economics_comparable')
                   and finite_number(row.get('revised_minus_old_same_economics_cost'))]
        changes = [row['revised_minus_old_same_economics_pct'] for row in matched
                   if finite_number(row.get('revised_minus_old_same_economics_pct'))]
        output.append({'dataset':dataset, 'currency':currency, 'scenarios':len(members),
                       'revised_passed':sum(row['revised_status'].startswith('passed') for row in members),
                       'matched_scenarios':len(matched),
                       'lower_cost':sum(row['revised_minus_old_same_economics_cost'] < -1e-6 for row in matched),
                       'higher_cost':sum(row['revised_minus_old_same_economics_cost'] > 1e-6 for row in matched),
                       'median_cost_change_pct':median(changes) if changes else None})
    return output


def show(value, decimals=2):
    if value is None:
        return 'N/A'
    if finite_number(value):
        return f'{value:,.{decimals}f}'
    return str(value).replace('|', '\\|')


def markdown_report(rows):
    lines = [
        '# Frozen workbook rerun comparison', '',
        'Each row joins one exact workbook path. Negative changes mean lower simulated weekly cost. '
        'Costs are not measured savings, and the scenarios are not 16 independent datasets. '
        'Currency and SKU cohorts are kept separate; overlapping UCI/M5 scenarios are not added into a grand total.', '',
        '“Original” uses frozen old code and original workbook inputs. “Old, same economics” uses '
        'the precision-only old-code rerun for UCI and the original baseline for other workbooks. '
        'UCI sales, SKU selection, lead times and on-hand quantities are unchanged; retaining sub-cent '
        'cost precision changes the economics and critical ratios. Comparing revised results directly '
        'with uncorrected UCI costs would combine an accounting correction with forecasting changes.', '',
        '| Dataset | Currency | Scenarios | Revised passed | Matched comparisons | Lower / higher weekly cost | Median cost change |',
        '|---|---|---:|---:|---:|---:|---:|',
    ]
    for group in group_summaries(rows):
        lines.append(f"| {group['dataset']} | {group['currency']} | {group['scenarios']} | "
                     f"{group['revised_passed']} | {group['matched_scenarios']} | "
                     f"{group['lower_cost']} / {group['higher_cost']} | {show(group['median_cost_change_pct'])}% |")
    for dataset, currency in sorted({(row['dataset'], row['currency']) for row in rows}):
        lines += ['', f'## {dataset} — {currency}', '',
                  '| Exact workbook | Original model cost | Old, same economics | Revised model cost | Change | Normal baseline, same economics | Matched empirical | Median MAE old → new | Revised status |',
                  '|---|---:|---:|---:|---:|---:|---:|---:|---|']
        for row in rows:
            if (row['dataset'], row['currency']) != (dataset, currency):
                continue
            lines.append(f"| {row['workbook']} | {show(row['original_model_cost'])} | "
                         f"{show(row['old_model_cost_same_economics'])} | {show(row['revised_model_cost'])} | "
                         f"{show(row['revised_minus_old_same_economics_pct'])}% | "
                         f"{show(row['old_cost_aware_baseline_same_economics'])} | {show(row['revised_matched_empirical_cost'])} | "
                         f"{show(row['old_median_mae_same_economics'])} → {show(row['revised_median_mae'])} | "
                         f"{row['revised_status']} |")
    if any(row.get('selected_policy_status','').startswith('passed') for row in rows):
        lines += ['', '## Optional earlier-window method selection', '',
                  'One method per horizon is chosen on eight weeks preceding the final holdout, using observed sales only. '
                  'Choices stay fixed through holdout and live refitting. This experimental rule may lose after distribution shifts; '
                  'it is not enabled by default and is not selected using these test costs.', '',
                  '| Workbook | Weekly method | Selected simulated cost | Raw neural cost | Historical quantile cost | Status |',
                  '|---|---|---:|---:|---:|---|']
        for row in rows:
            lines.append(f"| {row['workbook']} | {show(row.get('selected_policy_weekly_method'))} | "
                         f"{show(row.get('selected_policy_cost'))} | {show(row['revised_model_cost'])} | "
                         f"{show(row['revised_matched_empirical_cost'])} | {row.get('selected_policy_status')} |")
    lines += ['', '## Direct protection-period diagnostics', '',
              'Weekly pseudo-cost scores an independently forecast weekly target under linear under/overstock loss. '
              'It does not score the exported purchase order. Revised orders use direct cumulative demand for '
              'lead time plus the one-week review interval. Coverage below is over overlapping, complete cumulative '
              'holdout origins; it is not fill rate, realized inventory savings, or guaranteed service. '
              'Model support counts are overlapping training labels rather than independent tail observations.', '',
              '| Workbook | Coverage | Complete origins | Review weeks | Runtime seconds | Peak RSS MiB |',
              '|---|---:|---:|---:|---:|---:|']
    for row in rows:
        coverage = row['revised_horizon_coverage']
        lines.append(f"| {row['workbook']} | {show(coverage*100 if finite_number(coverage) else None)}% | "
                     f"{show(row['revised_horizon_origins'], 0)} | {show(row['review_period_weeks'], 0)} | "
                     f"{show(row['revised_wall_seconds'])} | {show(row['revised_peak_rss_mib'])} |")
    lines += ['', '## Interpretation and provenance', '',
              '- Matching requires validated runs, identical input/checkpoint hashes, currency, scoring basis, '
              'packages, estimator/cache/thread configuration, and scored dates/row counts. Old baseline runs '
              'without `validation_success` are accepted only when return code zero and explicit successful '
              'formula/reconciliation evidence are present.',
              '- Failure, missing or unknown validation is unavailable evidence, not zero cost or a pass. '
              'Blank CSV cells and N/A in this report preserve that distinction.',
              '- Revised code changes how zeros/censored features are handled, adds SKU-local missing-value '
              'features and direct protection-period forecasts, and defaults to a one-week review interval. '
              'An improvement in weekly cost cannot be attributed to the direct-horizon purchase-order change.',
              '- Median MAE is calculated independently from `Backtest_Detail` against each run’s scoring demand. '
              'Synthetic scores use saved uncensored demand; UCI/M5 scores use recorded sales, which may be censored.',
              '- The matched empirical comparator uses the same censoring inputs and available history. Its '
              'comparison must use `revised_model_cost_empirical_same_rows` when empirical rows are missing; '
              'its full-history tail estimates are also uncertain.',
              '- Saved historical metric comparisons predate complete provenance and remain descriptive only. '
              'This report uses fresh frozen baseline/control reruns, not those old metric files.',
              '- Original workbooks and baseline artifacts are preserved. Detailed hashes, package versions, '
              'formula validation, and runtime limits are in the phase `runs.json` files; exact metrics and '
              'horizon support are also included in `comparison.csv`.',
    ]
    issues = [row for row in rows if row['artifact_issues'] or row['revised_validation_errors']
              or not row['same_economics_comparable']]
    if issues:
        lines += ['', '## Incomplete or unmatched scenarios', '']
        for row in issues:
            note = '; '.join(value for value in (row['comparison_note'], row['artifact_issues'],
                                                  row['revised_validation_errors']) if value)
            lines.append(f"- {row['workbook']}: {note}.")
    return '\n'.join(lines)+'\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-root', type=Path, default=ROOT/'output/retest_20261205')
    args = parser.parse_args(argv)
    rows = summarize(args.study_root)
    args.study_root.mkdir(parents=True, exist_ok=True)
    csv_path = args.study_root/'comparison.csv'
    if rows:
        with csv_path.open('w', newline='') as output:
            writer = csv.DictWriter(output, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    report_path = args.study_root/'COMPARISON.md'
    report_path.write_text(markdown_report(rows))
    print(json.dumps({'rows':len(rows), 'groups':group_summaries(rows),
                      'csv':str(csv_path), 'report':str(report_path)}, indent=2))
    return rows


if __name__ == '__main__':
    main()
