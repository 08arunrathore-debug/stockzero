"""Regression test for selecting M5 products and prices before the holdout."""
import importlib.util
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from zipfile import ZipFile

import pandas as pd


def check_fold(tmp_path):
    module_path = Path(__file__).resolve().parents[1] / 'tools' / 'prepare_m5_folds.py'
    spec = importlib.util.spec_from_file_location('prepare_m5_folds', module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    start = pd.Timestamp('2019-03-04')
    dates = pd.date_range(start, periods=96 * 7)
    cutoff = start + pd.Timedelta(weeks=88)
    calendar = pd.DataFrame({'date':dates, 'd':[f'd_{i+1}' for i in range(len(dates))],
                             'wm_yr_wk':[i//7 for i in range(len(dates))]})
    rows = []
    for sku, pre, post in [('A', 2, 0), ('B', 1, 30000)]:
        row = {'item_id':sku, 'store_id':'TX_1'}
        row.update({f'd_{i+1}':pre if d < cutoff else post for i,d in enumerate(dates)})
        rows.append(row)
    prices = pd.DataFrame([{'store_id':'TX_1', 'item_id':sku, 'wm_yr_wk':w,
                            'sell_price':10 if w < 80 else 10000}
                           for sku in ('A','B') for w in range(96)])
    archive = tmp_path / 'm5.zip'
    with ZipFile(archive, 'w') as z:
        z.writestr('calendar.csv', calendar.to_csv(index=False))
        z.writestr('sales_train_evaluation.csv', pd.DataFrame(rows).to_csv(index=False))
        z.writestr('sell_prices.csv', prices.to_csv(index=False))
    output = tmp_path / 'folds'
    last_monday = start + pd.Timedelta(weeks=95)
    with patch('sys.argv', ['prepare_m5_folds', '--archive', str(archive), '--output', str(output),
                            '--stores', 'TX_1', '--ends', str(last_monday.date()), '--skus', '1']):
        module.main()
    manifest = json.loads((output / 'manifest.json').read_text())
    assert manifest['folds'][0]['skus'] == ['A']
    econ = pd.read_excel(output / manifest['folds'][0]['workbook'], sheet_name='SKU_Economics')
    assert econ.loc[0, 'Unit_Cost'] == 4
    assert manifest['folds'][0]['price_weeks_max_date'] < str(cutoff.date())
    sidecar_spec = importlib.util.spec_from_file_location('precalibration', module_path.with_name('prepare_m5_precalibration.py'))
    sidecar_module = importlib.util.module_from_spec(sidecar_spec)
    sidecar_spec.loader.exec_module(sidecar_module)
    with patch('sys.argv', ['prepare_m5_precalibration', '--archive', str(archive), '--samples', str(output)]):
        sidecar_module.main()
    sidecar_dir = output / 'precalibration'
    sidecar_manifest = json.loads((sidecar_dir / 'manifest.json').read_text())['folds'][0]
    sidecar = pd.read_csv(sidecar_dir / sidecar_manifest['sidecar'])
    assert sidecar.loc[0, 'Precalibration_Median_Selling_Price'] == 10
    assert sidecar.loc[0, 'Eligible_Price_Weeks'] == 80
    assert sidecar_manifest['last_price_day'] < sidecar_manifest['calibration_start']


class M5FoldTests(unittest.TestCase):
    def test_fold_excludes_holdout_sales_and_prices(self):
        with tempfile.TemporaryDirectory() as directory:
            check_fold(Path(directory))
