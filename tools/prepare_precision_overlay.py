"""Build a separate, auditable economics-only overlay for the 16 test inputs.

Original snapshots are never overwritten. Regional corrections use the
matching precise expanded sample, after checking calendar, every shared sales
value and the common economic assumptions. UCI corrections are copied from
the separately source-rebuilt precision control.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
import openpyxl
import pandas as pd


MONEY_COLUMNS = ('Unit_Cost', 'Unit_Margin_Stockout_Cost', 'Weekly_Holding_Cost')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _frames(path):
    # These correction inputs are the canonical, single-header regional samples.
    return (pd.read_excel(path, sheet_name='Sales_Export', dtype={'SKU_Code': str}),
            pd.read_excel(path, sheet_name='SKU_Economics', dtype={'SKU': str}))


def correct_regional_economics(original, reference, destination):
    """Replace exactly three monetary columns, retaining every other cell value."""
    original, reference, destination = map(Path, (original, reference, destination))
    if destination.resolve() in (original.resolve(), reference.resolve()):
        raise ValueError('Destination must not overwrite an original or reference')
    sales, economics = _frames(original)
    source_sales, source_economics = _frames(reference)
    if economics.SKU.duplicated().any() or source_economics.SKU.duplicated().any():
        raise ValueError('Economics must have unique SKU records')
    keys = set(economics.SKU)
    if not keys <= set(source_economics.SKU):
        raise ValueError('Precise reference must cover every regional SKU')
    source_sales = source_sales[source_sales.SKU_Code.isin(keys)]
    index_columns = ['Week_Date', 'SKU_Code']
    old_sales = sales.sort_values(index_columns).reset_index(drop=True)
    matched_sales = source_sales.sort_values(index_columns).reset_index(drop=True)
    if not old_sales.equals(matched_sales):
        raise ValueError('Reference calendar or sales differs from the regional sample')
    precise = source_economics.set_index('SKU').loc[economics.SKU]
    rates = precise.loc[:, list(MONEY_COLUMNS)].to_numpy(dtype=float)
    if not np.isfinite(rates).all() or (rates <= 0).any():
        raise ValueError('Precise source monetary coefficients must be finite and positive')
    price = precise.Unit_Cost.to_numpy(float) / .4
    if not np.allclose(precise.Unit_Margin_Stockout_Cost, price * .6, atol=1e-12, rtol=1e-12) or not np.allclose(
            precise.Weekly_Holding_Cost, price * .4 * .015, atol=1e-12, rtol=1e-12):
        raise ValueError('Reference does not use the documented economic assumptions')
    if not np.array_equal(economics.Lead_Time_Weeks, precise.Lead_Time_Weeks):
        raise ValueError('Reference lead times differ from the regional sample')
    workbook = openpyxl.load_workbook(original)
    try:
        sheet = workbook['SKU_Economics']
        headers = {cell.value: cell.column for cell in sheet[1]}
        for row in range(2, sheet.max_row + 1):
            sku = str(sheet.cell(row, headers['SKU']).value)
            for column in MONEY_COLUMNS:
                cell = sheet.cell(row, headers[column])
                cell.value = float(precise.loc[sku, column])
                cell.number_format = '"$"#,##0.000000' if column == 'Weekly_Holding_Cost' else '"$"#,##0.00'
        destination.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(destination)
    finally:
        workbook.close()
    corrected_sales, corrected_economics = _frames(destination)
    if not sales.equals(corrected_sales) or not economics.drop(columns=list(MONEY_COLUMNS)).equals(
            corrected_economics.drop(columns=list(MONEY_COLUMNS))):
        raise ValueError('Economic correction altered sales or nonmonetary economics')
    before, after = openpyxl.load_workbook(original, read_only=True), openpyxl.load_workbook(destination, read_only=True)
    try:
        for name in before.sheetnames:
            if name != 'SKU_Economics' and list(before[name].values) != list(after[name].values):
                raise ValueError(f'Economic correction altered {name}')
    finally:
        before.close()
        after.close()
    return {
        'reference': str(reference.resolve()), 'reference_sha256': digest(reference),
        'reference_sales_match': True,
        'monetary_max_absolute_change': {
            name: float(np.abs(economics[name].to_numpy(float) - corrected_economics[name].to_numpy(float)).max())
            for name in MONEY_COLUMNS},
        'nonmonetary_inputs_unchanged': True,
    }


def build_overlay(study_root, destination_root):
    study_root, destination_root = Path(study_root), Path(destination_root)
    original_root = study_root / 'inputs_original'
    overlay_root = destination_root / 'inputs_corrected'
    inventory = json.loads((study_root / 'inventory.json').read_text())
    comparisons = []
    for item in inventory:
        if item['classification'] != 'canonical_input':
            continue
        relative = Path(item['path'])
        original = original_root / relative
        destination = overlay_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        original_hash = digest(original)
        details = {}
        if relative.parent == Path('outputs/stockzero_regional_samples'):
            store = relative.stem.removeprefix('m5_')
            reference = original_root / 'output/m5_expanded' / f'{store}_2016-05-16.xlsx'
            details = correct_regional_economics(original, reference, destination)
            correction = 'regional monetary precision only'
        elif relative.parent == Path('data') and relative.name.startswith('uci_window_'):
            source = study_root / 'inputs_corrected' / relative
            shutil.copy2(source, destination)
            correction = 'source-rebuilt UCI monetary precision control'
            details = {'reference': str(source.resolve()), 'reference_sha256': digest(source)}
        else:
            shutil.copy2(original, destination)
            correction = 'unchanged original snapshot'
        if digest(original) != original_hash:
            raise ValueError('Original snapshot changed during overlay construction')
        # Workbook parsing is unnecessary for unchanged messy synthetic sheets;
        # economics itself always starts with the canonical header.
        old_economics = pd.read_excel(original, sheet_name='SKU_Economics', dtype={'SKU': str})
        new_economics = pd.read_excel(destination, sheet_name='SKU_Economics', dtype={'SKU': str})
        if not old_economics.drop(columns=list(MONEY_COLUMNS)).equals(new_economics.drop(columns=list(MONEY_COLUMNS))):
            raise ValueError('Overlay changed nonmonetary economics')
        if correction != 'unchanged original snapshot':
            old_sales = pd.read_excel(original, sheet_name='Sales_Export', dtype={'SKU_Code': str})
            new_sales = pd.read_excel(destination, sheet_name='Sales_Export', dtype={'SKU_Code': str})
            if not old_sales.equals(new_sales):
                raise ValueError('Overlay changed sales')
        details['monetary_max_absolute_change'] = {
            column: float(np.abs(old_economics[column] - new_economics[column]).max())
            for column in MONEY_COLUMNS}
        if (new_economics.Weekly_Holding_Cost <= 0).any():
            raise ValueError('Corrected overlay has a nonpositive holding coefficient')
        comparisons.append({
            'path': str(relative), 'correction': correction,
            'original_sha256': original_hash, 'corrected_sha256': digest(destination),
            'zero_holding_cost_skus': int((new_economics.Weekly_Holding_Cost == 0).sum()),
            'sales_sku_lead_onhand_unchanged': True, **details,
        })
        truth = original.with_name(original.stem + '_ground_truth.csv')
        if truth.exists():
            shutil.copy2(truth, destination.with_name(destination.stem + '_ground_truth.csv'))
    payload = {
        'source_study': str(study_root.resolve()), 'input_root': str(overlay_root.resolve()),
        'workbooks': len(comparisons),
        'scope': 'Only stored monetary coefficient precision changes; all sales, SKUs, leads and on-hand inputs are preserved.',
        'inventory_caveat': 'On-hand is hypothetical, sometimes rounded, and based on pre-holdout history. No inventory as-of date or real receipts were supplied; inventory has not been reconstructed or corrected.',
        'provenance_caveat': 'Original regional retail price-week eligibility can cross the holdout boundary, but selected median prices and exact coefficients match the strict complete-pre-holdout expanded reference for all 30 products. Cohorts and final pre-holdout prices include earlier selector calibration weeks; selection is conditional on these retrospective cohorts and economics.',
        'comparisons': comparisons,
    }
    destination_root.mkdir(parents=True, exist_ok=True)
    (destination_root / 'input_comparison.json').write_text(json.dumps(payload, indent=2) + '\n')
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-root', type=Path, default=Path('output/retest_20261205'))
    parser.add_argument('--destination', type=Path, default=Path('output/improvement_20261206'))
    args = parser.parse_args(argv)
    result = build_overlay(args.study_root, args.destination)
    print(f"Prepared {result['workbooks']} inputs in {result['input_root']}", flush=True)


if __name__ == '__main__':
    main()
