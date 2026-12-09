"""Bounded, licensed FreshRetailNet import for forecast-only validation.

The fixed first-ten cohort/protocol is frozen before forecast evaluation. Sales
are globally normalized, not physical units or known uncensored demand.
"""
import argparse
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import pyarrow.parquet as pq

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from stockzero.domain.schemas import CanonicalDataset,quanta
from stockzero.storage import read_json,write_json


def normalized_sales_quanta(value, quantity_scale=10):
    """Use an explicit normalized-unit scale; never silently round to tenths.

    Scale10 preserves the archived first-ten protocol exactly. The opt-in
    millionth scale permits at most1e-12 original normalized units of binary
    float storage noise; genuine finer precision still fails explicitly.
    """
    if not isinstance(quantity_scale,int) or isinstance(quantity_scale,bool) or quantity_scale not in (10,1_000_000):
        raise ValueError('PUBLIC_QUANTITY_SCALE_MUST_BE_10_OR_1000000')
    amount=Decimal(str(value))
    if not amount.is_finite() or amount<0:raise ValueError('INVALID_PUBLIC_SALES_QUANTITY')
    scaled=amount*quantity_scale
    integer=scaled.to_integral_value()
    tolerance=Decimal('.000000000001') if quantity_scale==1_000_000 else Decimal(0)
    if abs(amount-integer/quantity_scale)>tolerance:
        raise ValueError('PUBLIC_QUANTITY_SCALE_CANNOT_REPRESENT_SOURCE_PRECISION: use an explicitly finer supported scale')
    return quanta(integer,'normalized sales quanta')


def prepare(path,output,cohort_size=10,quantity_scale=10):
    if not 1<=cohort_size<=40:raise ValueError('PUBLIC_COHORT_LIMIT')
    normalized_sales_quanta(0,quantity_scale)
    # Read a bounded prefix, not the 4.5 million-row table into RAM. This source
    # contains complete contiguous 90-day series in the pinned revision.
    first=next(pq.ParquetFile(path).iter_batches(batch_size=10000,
        columns=['store_id','product_id','dt','sale_amount','stock_hour6_22_cnt'])).to_pylist()
    pairs=list(dict.fromkeys((r['store_id'],r['product_id']) for r in first))[:cohort_size]
    selected=[r for r in first if (r['store_id'],r['product_id']) in pairs]
    grouped={pair:[] for pair in pairs}
    for row in selected:grouped[(row['store_id'],row['product_id'])].append(row)
    records=[];origins=set();censored=0
    for (store,sku),rows in grouped.items():
        rows.sort(key=lambda r:r['dt'])
        if len(rows)!=90 or len({r['dt'] for r in rows})!=90:raise ValueError('INCOMPLETE_PUBLIC_SERIES')
        dates=[datetime.fromisoformat(r['dt']).replace(tzinfo=ZoneInfo('Asia/Shanghai')) for r in rows]
        if any(b-a!=timedelta(days=1) for a,b in zip(dates,dates[1:])):raise ValueError('PUBLIC_CALENDAR_GAP')
        for day in (60,63,66,69,72,75,81,87):origins.add((day,dates[day].isoformat()))
        for row,at in zip(rows,dates):
            qty=normalized_sales_quanta(row['sale_amount'],quantity_scale)
            out=quanta(row['stock_hour6_22_cnt'],'out-of-stock hour annotation')
            if out>24:raise ValueError('INVALID_PUBLIC_STOCKOUT_HOURS')
            censored+=int(out>0)
            records.append({'sku_id':str(sku),'location_id':str(store),'period_start':at.isoformat(),
                'period_end':(at+timedelta(days=1)).isoformat(),'known_at':(at+timedelta(days=1)).isoformat(),
                'frequency':'D','business_timezone':'Asia/Shanghai','fulfilled_sales':qty,'coverage':True,
                'availability_state':'OBSERVED_STOCKOUT' if out else 'OBSERVED_AVAILABLE'})
    digest=sha256()
    with Path(path).open('rb') as stream:
        while chunk:=stream.read(1024**2):digest.update(chunk)
    conversion=('Exactly multiply the published normalized sales by 10. One quantum=0.1 normalized sales; no physical conversion is known.'
        if quantity_scale==10 else 'Multiply published normalized sales by1000000. One quantum=0.000001 normalized sales; remove only float-storage artifacts within0.000000000001 original normalized units, reject genuine finer precision; no physical conversion is known.')
    data=CanonicalDataset(tables={'demand_periods':records,
        'products':[{'sku_id':str(sku),'base_uom':'one_tenth_globally_normalized_sales' if quantity_scale==10 else 'one_millionth_globally_normalized_sales'} for sku in dict.fromkeys(p[1] for p in pairs)],
        'locations':[{'location_id':str(loc),'business_timezone':'Asia/Shanghai'} for loc in dict.fromkeys(p[0] for p in pairs)]},
        provenance=[{'source_name':Path(path).name,'sha256':digest.hexdigest(),'license':'CC-BY-4.0',
            'url':'https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K/tree/c374e85',
            'cohort':'first ten product/store pairs in file order; no outcome filtering','selected_rows':len(records),
            'quantity_conversion':conversion}],
        assumptions=['Forecast-only: no inventory, economics, supplier terms or uncensored true demand provided.',
            'Any positive stockout-hour annotation masks that whole daily training/evaluation label conservatively.',
            'First60days development, next15calibration, last15final. No final-data model selection or default promotion.'])
    target=Path(output);target.mkdir(parents=True,exist_ok=True)
    write_json(target/'dataset.json',data.to_dict())
    plan={'cohort':[list(p) for p in pairs],'rows':len(records),'censored_days':censored,'source_sha256':digest.hexdigest(),
        'calibration_origins':[at for day,at in sorted(origins) if 60<=day<75],
        'final_origins':[at for day,at in sorted(origins) if day>=75],
        'horizon':3,'labels':'covered observed normalized sales, exclude any stockout-annotated day; not latent demand'}
    if quantity_scale!=10:
        plan.update(quantity_scale=quantity_scale,normalized_quantum='.000001',
                    float_artifact_tolerance_original_units='.000000000001')
    write_json(target/'prepared_manifest.json',plan)
    return plan


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--quantity-scale',type=int,choices=[10,1_000_000],default=10,
        help='Default10 preserves archived first-ten evaluation; select1000000 explicitly for finer normalized quantities.')
    args=parser.parse_args();result=prepare(args.source,args.output,quantity_scale=args.quantity_scale)
    print('Prepared',result['rows'],'daily observations;',result['censored_days'],'censored labels; source',result['source_sha256'])
