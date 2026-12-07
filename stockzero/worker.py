"""Isolated job entrypoint. No raw customer rows are written to logs."""
import base64
import sys
import threading
import time
import os
import psutil
import shutil
from pathlib import Path
from stockzero.domain.schemas import CanonicalDataset
from stockzero.forecasting import ForecastBundle,forecast
from stockzero.ingestion.pipeline import normalize_sources
from stockzero.replenishment.policy import plan_replenishment
from stockzero.simulation import simulate
from stockzero.storage import read_json,write_json
from stockzero.offline import local_processing


def run(request):
    with local_processing():
        return _run_local(request)


def _run_local(request):
    action=request['action'];p=request['payload']
    if action=='import':return normalize_sources([(name,base64.b64decode(blob,validate=True)) for name,blob in p['sources']],p['profile'],p['rules']).to_dict()
    data=CanonicalDataset.from_dict(p['dataset'])
    if action=='forecast':return forecast(data,p['horizon'],p['config'],p['as_of']).to_dict()
    if action=='plan':return plan_replenishment(data,ForecastBundle(**p['forecasts']),p['policy']).to_dict()
    if action=='simulate':return simulate(data,p['actuals'],p['policy'],p['config'])
    raise ValueError('Unsupported worker action')


if __name__=='__main__':
    request=read_json(sys.argv[1],150*1024**2)
    def watchdog():
        started=time.monotonic();limits=request.get('limits',{})
        while True:
            if request.get('parent_pid') and os.getppid()!=request['parent_pid']:
                shutil.rmtree(Path(sys.argv[1]).parent,ignore_errors=True);os._exit(4)
            error=None
            if time.monotonic()-started>limits.get('timeout',120):error='TIME_LIMIT'
            if psutil.Process().memory_info().rss>limits.get('max_rss_mib',1400)*1024**2:error='MEMORY_LIMIT'
            if error:
                write_json(sys.argv[2],{'error':error});os._exit(3)
            time.sleep(.1)
    threading.Thread(target=watchdog,daemon=True).start()
    try:result={'value':run(request)}
    except Exception as exc:result={'error':type(exc).__name__+': '+str(exc)[:1000]}
    try:
        import resource
        maximum=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        result['metrics']={'peak_rss_mib':maximum/(1024**2 if sys.platform=='darwin' else 1024)}
    except ImportError:result['metrics']={'peak_rss_mib':None}
    try:write_json(sys.argv[2],result)
    except ValueError as exc:
        write_json(sys.argv[2],{'error':str(exc)[:1000]})
