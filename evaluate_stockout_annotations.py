"""Explore StockZero's weekly heuristic on a small public, annotated dataset.

Retrieves fixed, evenly spaced 90-row blocks from the FreshRetailNet-50K train
split. Data are normalized and observed stockouts are hourly, so this is a
scale/domain stress test, not validation of wholesale demand or reorder costs.
"""
import argparse
import importlib.util
import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

spec = importlib.util.spec_from_file_location('stockzero_engine', Path(__file__).with_name('2_stockzero_engine.py'))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

DATASET = 'Dingdong-Inc/FreshRetailNet-50K'
BASE = 'https://datasets-server.huggingface.co/rows?'


def fetch_block(offset):
    query = urllib.parse.urlencode({'dataset':DATASET, 'config':'default', 'split':'train', 'offset':offset, 'length':90})
    request = urllib.request.Request(BASE + query, headers={'User-Agent':'StockZero/1.0'})
    with urllib.request.urlopen(request, timeout=45) as response:
        payload = json.load(response)
    return [item['row'] for item in payload['rows']]


def dataset_revision():
    request = urllib.request.Request('https://huggingface.co/api/datasets/' + DATASET, headers={'User-Agent':'StockZero/1.0'})
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)['sha']


def evaluate(rows):
    frame = pd.DataFrame(rows)
    needed = {'store_id','product_id','dt','sale_amount','stock_hour6_22_cnt'}
    if not needed.issubset(frame): raise ValueError('Dataset response missing required fields')
    frame['date'] = pd.to_datetime(frame.dt,errors='raise')
    frame['week'] = frame.date.dt.to_period('W-SUN').dt.start_time
    frame['annotated'] = frame.stock_hour6_22_cnt.gt(0)
    week = frame.groupby(['store_id','product_id','week'],as_index=False).agg(sales=('sale_amount','sum'), annotated=('annotated','any'),days=('date','nunique'))
    # Only complete Monday–Sunday weeks; aggregate within each distinct store-SKU.
    week = week[week.days.eq(7)].sort_values(['store_id','product_id','week']).copy()
    flags = pd.Series(False,index=week.index)
    for _,group in week.groupby(['store_id','product_id']):
        # This diagnostic intentionally measures the legacy heuristic. The
        # production default now preserves zeros unless availability is known.
        _, suspected = engine.cleaned_history(group.sales.to_numpy(), infer_stockouts=True)
        flags.loc[group.index] = suspected.to_numpy()
    actual = week.annotated.to_numpy(dtype=bool); predicted = flags.to_numpy(dtype=bool)
    eligible = week.sales.eq(0).to_numpy() & actual
    result = {'dataset':DATASET,'sample_method':'50 fixed 90-row blocks evenly spaced through the train split, not random; only complete Monday–Sunday weeks',
              'store_product_series':int(week.groupby(['store_id','product_id']).ngroups),'weekly_rows':len(week),
              'weeks_with_any_annotated_out_of_stock_hours':int(actual.sum()),'predicted_suspected_weeks':int(predicted.sum()),
              'flagged_weeks_with_annotated_hours':int((actual & predicted).sum()),'annotated_weeks_with_zero_recorded_sales':int(eligible.sum()),
              'zero_sales_annotated_weeks_flagged':int((eligible & predicted).sum()),
              'caveat':'Sales are globally normalized, not original units. Partial-hour stockouts do not imply full-week zero sales. Weekly detector assumes two zero-sales weeks and 8-week mean at least 10; retrospective flags can use the following week. This sample cannot establish demand accuracy, true unmet demand, or replenishment performance.'}
    return result


if __name__ == '__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--output',default='output/fresh_retail_stockout_diagnostic.json'); args=parser.parse_args()
    offsets = [i * 90000 for i in range(50)]
    before = dataset_revision()
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [row for block in pool.map(fetch_block,offsets) for row in block]
    after = dataset_revision()
    if before != after: raise RuntimeError('Dataset changed during retrieval; retry the sample')
    result=evaluate(rows); result.update({'dataset_revision':after, 'retrieved_utc':datetime.now(timezone.utc).isoformat(), 'row_offsets':offsets})
    Path(args.output).parent.mkdir(parents=True,exist_ok=True); Path(args.output).write_text(json.dumps(result,indent=2)); print(json.dumps(result,indent=2))
