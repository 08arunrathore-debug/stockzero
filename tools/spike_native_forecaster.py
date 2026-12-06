"""Small offline API/feasibility spike, not a promotion benchmark."""
import argparse
from hashlib import sha256
import importlib.util
from importlib import metadata
import json
import os
from pathlib import Path
import resource
import sys
import time
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    p=argparse.ArgumentParser();p.add_argument('workbook',type=Path);p.add_argument('--checkpoint',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if not a.checkpoint.is_file():raise ValueError('An explicit local checkpoint is required')
    os.environ['HF_HUB_OFFLINE']='1';started=time.perf_counter()
    from tabicl import TabICLForecaster
    spec=importlib.util.spec_from_file_location('native_spike_engine',ROOT/'2_stockzero_engine.py');engine=importlib.util.module_from_spec(spec);spec.loader.exec_module(engine)
    sales,econ=engine.load_workbook(a.workbook);sku=sorted(sales.sku.unique())[0]
    rows=sales[sales.sku==sku].sort_values('week_date');context=rows.iloc[:-8]
    data=pd.DataFrame({'timestamp':context.week_date,'target':context.units_sold,'item_id':sku})
    forecaster=TabICLForecaster(tabicl_config={'device':'cpu','n_estimators':4,'kv_cache':False,'batch_size':1,
        'model_path':str(a.checkpoint.resolve()),'allow_auto_download':False,'n_jobs':1,'random_state':42})
    predictions=forecaster.predict_df(data,prediction_length=8,quantiles=[.1,.5,.95,.99])
    if 'timestamp' not in predictions.columns:predictions=predictions.reset_index()
    if len(predictions)!=8:raise ValueError('Wrong native forecast length')
    times=pd.to_datetime(predictions['timestamp'])
    if times.min()<=context.week_date.max() or list(times)!=list(rows.iloc[-8:].week_date):raise ValueError('Native timestamps do not match future weeks')
    numeric=predictions.select_dtypes(include='number')
    if not np.isfinite(numeric.to_numpy()).all():raise ValueError('Non-finite native forecasts')
    a.output.mkdir(parents=True,exist_ok=True);predictions.to_csv(a.output/'predictions.csv',index=False)
    result={'status':'PASSED_API_SPIKE','workbook':str(a.workbook),'sku':sku,'context_rows':len(context),'future_rows':len(predictions),
        'training_last_week':str(context.week_date.max()),'forecast_first_week':str(times.min()),'columns':list(predictions),
        'minimum_numeric_prediction':float(numeric.min().min()),'negative_prediction_count':int((numeric<0).sum().sum()),
        'packages':{name:metadata.version(name) for name in ('tabicl','torch','statsmodels','matplotlib','numpy','pandas')},
        'checkpoint_sha256':sha256(a.checkpoint.read_bytes()).hexdigest(),'input_sha256':sha256(a.workbook.read_bytes()).hexdigest(),
        'runtime_seconds':time.perf_counter()-started,'peak_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
        'scope':'One deterministic first SKU from a previously exposed M5 workbook, one fixed eight-week forecast. Not a calibrated joint-path model, comparative superiority result or validated PO policy.'}
    (a.output/'metrics.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)


if __name__=='__main__':main()
