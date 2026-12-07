"""Cancelable local subprocess jobs with measured RSS/time bounds."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import time
import psutil
from .storage import read_json,write_json


class LocalJob:
    def __init__(self,action,payload,*,timeout=120,max_rss_mib=1400):
        if action not in ('import','forecast','plan','simulate'):raise ValueError('Unknown job action')
        if not 0<timeout<=600 or not 64<=max_rss_mib<=4000:raise ValueError('Invalid job resource limits')
        self.folder=Path(tempfile.mkdtemp(prefix='stockzero-job-'));os.chmod(self.folder,0o700)
        self.response=self.folder/'response.json';self.started=time.monotonic();self.timeout=timeout;self.max_rss=max_rss_mib
        self.peak_rss_mib=0;self.stopped_reason=None;self.closed=False
        request=self.folder/'request.json'
        try:
            write_json(request,{'action':action,'payload':payload,'parent_pid':os.getpid(),'limits':{'timeout':timeout,'max_rss_mib':max_rss_mib}},maximum=150*1024**2)
        except Exception:
            shutil.rmtree(self.folder,ignore_errors=True);self.closed=True
            raise
        env={**os.environ,'OMP_NUM_THREADS':'1','MKL_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','HF_HUB_OFFLINE':'1'}
        self.process=subprocess.Popen([sys.executable,'-m','stockzero.worker',str(request),str(self.response)],
            cwd=Path(__file__).resolve().parents[1],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)

    def poll(self):
        code=self.process.poll()
        if code is not None:return code
        try:
            parent=psutil.Process(self.process.pid);rss=sum(p.memory_info().rss for p in [parent,*parent.children(recursive=True)])/(1024**2)
            self.peak_rss_mib=max(self.peak_rss_mib,rss)
            if rss>self.max_rss:self.cancel('MEMORY_LIMIT')
        except psutil.Error:pass
        if time.monotonic()-self.started>self.timeout:self.cancel('TIME_LIMIT')
        return self.process.poll()

    def cancel(self,reason='USER_CANCELLED'):
        self.stopped_reason=reason
        try:
            parent=psutil.Process(self.process.pid)
            for child in parent.children(recursive=True):child.kill()
            parent.kill()
        except psutil.Error:pass
        self.process.wait(timeout=5)

    def result(self):
        if self.poll() is None:raise ValueError('Job is still running')
        try:
            if self.stopped_reason:raise ValueError(self.stopped_reason)
            if not self.response.is_file():raise ValueError('WORKER_FAILED_WITHOUT_RESULT')
            result=read_json(self.response)
            if 'error' in result:raise ValueError(result['error'])
            return result['value'],{'wall_seconds':time.monotonic()-self.started,'peak_rss_mib':max(self.peak_rss_mib,result.get('metrics',{}).get('peak_rss_mib') or 0)}
        finally:self.cleanup()

    def cleanup(self):
        if not self.closed:
            if self.process.poll() is None:self.cancel()
            shutil.rmtree(self.folder,ignore_errors=True);self.closed=True

    def __del__(self):
        try:self.cleanup()
        except Exception:pass
