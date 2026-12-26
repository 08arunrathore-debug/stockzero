"""Chronological public rental-count forecasting; not latent demand or inventory savings."""
import argparse,csv,hashlib,io,json,sys,time,urllib.request,zipfile
from datetime import date,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from stockzero.forecasting.baselines import block_paths,point_forecast
URL='https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip'

def run(output):
    dest=Path(output);dest.mkdir(parents=True,exist_ok=True)
    protocol={'source':URL,'landing':'https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset',
      'attribution':'Fanaee-T, H. (2013). Bike Sharing. UCI Machine Learning Repository. DOI:10.24432/C5W894',
      'license':'CC BY 4.0 as stated on UCI landing page, checked 2026-12-17',
      'series':['casual','registered'],'horizon':7,'season':7,
      'origins':{'development':[180,240,300],'calibration':[380,440,480],'final':[520,562,604,646,688]},
      'methods':['empirical','mean4','seasonal','robust_ses','causal_blend'],
      'default_promotion':False,'label_basis':'Recorded completed rentals, not unconstrained requests.',
      'limitations':['No stock, prices, expiry or supplier inputs; no inventory or savings claims.',
        'Only five final origins per series; overlapping historical paths are dependent.']}
    blob=json.dumps(protocol,sort_keys=True).encode();(dest/'protocol.json').write_bytes(blob)
    with urllib.request.urlopen(URL,timeout=60) as response:raw=response.read(1024*1024+1)
    if len(raw)>1024*1024:raise ValueError('PUBLIC_SOURCE_SIZE_LIMIT')
    (dest/'source.zip').write_bytes(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        info=archive.getinfo('day.csv')
        if info.file_size>1024*1024:raise ValueError('PUBLIC_CSV_SIZE_LIMIT')
        rows=list(csv.DictReader(io.StringIO(archive.read(info).decode())))
    dates=[date.fromisoformat(r['dteday']) for r in rows]
    if dates!=[dates[0]+timedelta(days=i) for i in range(len(dates))]:raise ValueError('NONCONTIGUOUS_PUBLIC_CALENDAR')
    results=[];started=time.perf_counter()
    for series in protocol['series']:
      y=np.array([int(r[series]) for r in rows],float)
      for partition,origins in protocol['origins'].items():
       for origin in origins:
        for method in protocol['methods']:
          paths,kind,support=block_paths(y[:origin],7,method,lookback=28,season=7)
          prediction=paths.mean(axis=0) if method=='empirical' else point_forecast(y[:origin],7,method,season=7)
          actual=y[origin:origin+7];cumulative=paths.sum(axis=1);total=float(actual.sum())
          quantiles={str(a):float(np.quantile(cumulative,a,method='inverted_cdf')) for a in (.5,.75,.9,.95,.99)}
          results.append({'series':series,'partition':partition,'origin':dates[origin].isoformat(),'method':method,
             'mae':float(np.mean(np.abs(actual-prediction))),'rmse':float(np.sqrt(np.mean((actual-prediction)**2))),
             'bias':float(np.mean(prediction-actual)),'actual_total':total,
             'mase':float(np.mean(np.abs(actual-prediction))/np.mean(np.abs(y[7:origin]-y[:origin-7]))),
             'covered':{k:total<=v for k,v in quantiles.items()},
             'pinball':{k:max(float(k)*(total-v),(float(k)-1)*(total-v)) for k,v in quantiles.items()},
             'path_support':support,'uncertainty_method':kind})
    summary={m:{'final_mean_mae':float(np.mean([r['mae'] for r in results if r['method']==m and r['partition']=='final'])),
      'final_origins':10} for m in protocol['methods']}
    result={'protocol_sha256':hashlib.sha256(blob).hexdigest(),'source_sha256':hashlib.sha256(raw).hexdigest(),
      'calendar_rows':len(rows),'summary':summary,'results':results,'seconds':time.perf_counter()-started,
      'customer_savings_verified':False,'default_changed':False}
    (dest/'results.json').write_text(json.dumps(result,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='results'}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);run(p.parse_args().output)
