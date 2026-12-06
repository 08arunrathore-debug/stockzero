"""Bounded raw-source import checks; cohorts chosen before their holdouts."""
import csv
from datetime import timedelta
from hashlib import sha256
from io import StringIO,TextIOWrapper
import json
from pathlib import Path
import sys
import time
import zipfile
import openpyxl

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.forecasting import forecast
from stockzero.ingestion.pipeline import normalize_sources
from stockzero.domain.schemas import timestamp
from stockzero.storage import write_json


def main():
    out=ROOT/'output/phase2_20261206/raw_public';out.mkdir(parents=True,exist_ok=True);results=[]
    source=ROOT/'data/online_retail_II.xlsx'
    if not source.is_file():raise ValueError('Download the documented UCI workbook first')
    started=time.perf_counter();book=openpyxl.load_workbook(source,read_only=True,data_only=True)
    try:
        rows=book.worksheets[0].iter_rows(values_only=True);names=next(rows);positions={str(n):i for i,n in enumerate(names)}
        prefix=[]
        for i,row in enumerate(rows):
            if i>=100000:break
            prefix.append(row)
    finally:book.close()
    # Fixed SKU cohort from the first 10,000 source rows, not the later scoring period.
    skus=sorted({str(row[positions['StockCode']]) for row in prefix[:10000] if row[positions['StockCode']] is not None})[:40]
    buffer=StringIO();writer=csv.writer(buffer);writer.writerow(['SKU','Date','Qty','Invoice'])
    dates=[];selected=0
    for row in prefix:
        if str(row[positions['StockCode']]) not in skus:continue
        when=row[positions['InvoiceDate']]
        if when is not None:dates.append(timestamp(when))
        writer.writerow([row[positions['StockCode']],when.isoformat() if hasattr(when,'isoformat') else when,row[positions['Quantity']],row[positions['Invoice']]])
        selected+=1
    profile={'confirmed':True,'tables':[{'source_name':'uci_transactions.csv','sheet':'CSV','target':'sales_events',
        'columns':{'sku_id':'SKU','event_at':'Date','quantity':'Qty','invoice_reference':'Invoice'}}]}
    data=normalize_sources([('uci_transactions.csv',buffer.getvalue().encode())],profile,
        {'frequency':'W','complete_extract':True,'single_location_confirmed':True,'single_location_id':'UNKNOWN_INVENTORY_LOCATION',
         'base_uom':'UNCONFIRMED','negative_quantity':'RETURN'})
    first=min(dates);last=max(dates);origin=(last-timedelta(days=last.weekday())).replace(hour=0,minute=0,second=0,microsecond=0)
    # The first extract week is incomplete; never call it a fully observed week.
    for row in data['demand_periods']:
        if timestamp(row['period_start'])<first:row['coverage']=False
    bundle=forecast(data,4,{'n_paths':64},origin)
    errors=[i for i in data.warnings if i['severity']=='ERROR']
    if errors:raise ValueError('UCI source import contains unresolved errors: '+str([i['code'] for i in errors[:5]]))
    results.append({'source':'UCI Online Retail II raw transaction subset','source_sha256':sha256(source.read_bytes()).hexdigest(),
        'source_rows_examined':len(prefix),'selected_source_rows':selected,'sku_cohort':'first 40 sorted IDs appearing in first 10,000 source rows',
        'sales_events':len(data['sales_events']),'periods':len(data['demand_periods']),'forecast_series':len(bundle.series),
        'successful_forecasts':sum(s['status']=='FORECAST' for s in bundle.series),'reconciliation':[p['reconciliation'] for p in data.provenance],
        'seconds':time.perf_counter()-started,'limitations':'Partial chronological extract, unknown inventory location/units, missing days not zero-filled; negatives retained as returns under explicit scenario semantics. No country is treated as a warehouse, no costs/stock fabricated.'})
    archive=ROOT/'data/regional_evaluation/m5.zip'
    if not archive.is_file():raise ValueError('Download the documented M5 archive first')
    started=time.perf_counter()
    with zipfile.ZipFile(archive) as z:
        calendar={r['d']:r['date'] for r in csv.DictReader(TextIOWrapper(z.open('calendar.csv'),encoding='utf-8'))}
        stream=csv.DictReader(TextIOWrapper(z.open('sales_train_validation.csv'),encoding='utf-8'))
        selected_rows=[]
        for i,row in enumerate(stream):
            if i>=10:break
            selected_rows.append(row)
    periods=[f'd_{i}' for i in range(1,366)];buffer=StringIO();writer=csv.DictWriter(buffer,fieldnames=['item_id','store_id',*periods]);writer.writeheader()
    for row in selected_rows:writer.writerow({k:row[k] for k in writer.fieldnames})
    profile={'confirmed':True,'tables':[{'source_name':'m5_daily_wide.csv','sheet':'CSV','target':'demand_periods','layout':'wide',
        'columns':{'sku_id':'item_id','location_id':'store_id'},'period_columns':{key:calendar[key] for key in periods}}]}
    data=normalize_sources([('m5_daily_wide.csv',buffer.getvalue().encode())],profile,{'frequency':'D','complete_extract':True,'base_uom':'UNCONFIRMED'})
    assert sum(r['fulfilled_sales'] for r in data['demand_periods'])==sum(int(r[d]) for r in selected_rows for d in periods)
    assert not [i for i in data.warnings if i['severity']=='ERROR']
    origin=timestamp(calendar['d_365'])+timedelta(days=1);bundle=forecast(data,14,{'n_paths':64},origin)
    results.append({'source':'M5 raw native daily-wide subset','archive_sha256':sha256(archive.read_bytes()).hexdigest(),
        'sku_cohort':'first ten archive rows, first 365 days; no future-demand ranking','periods':len(data['demand_periods']),
        'frequency':'D','successful_forecasts':sum(s['status']=='FORECAST' for s in bundle.series),
        'source_quantity_equals_canonical':True,'reconciliation':[p['reconciliation'] for p in data.provenance],'seconds':time.perf_counter()-started,
        'limitations':'Small parser/forecast feasibility cohort. No claim about latent demand, calibrated service, physical inventory or financial savings.'})
    write_json(out/'validation.json',results)
    for result in results:print(json.dumps({k:v for k,v in result.items() if k!='reconciliation'}),flush=True)


if __name__=='__main__':main()
