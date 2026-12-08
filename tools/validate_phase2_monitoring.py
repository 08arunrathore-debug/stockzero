"""Reproducible frozen synthetic monitoring stress protocol, no tuning/model.

The values are test fixtures with declared simulated origins, not customer
results or evidence of neural superiority. No forecast or policy is promoted.
"""
import argparse
from datetime import timedelta
from pathlib import Path
import random
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.domain.schemas import CanonicalDataset,timestamp
from stockzero.monitoring import freeze_forecast,monitor_forecasts
from stockzero.storage import write_json


def validate(n=2400):
    started=time.perf_counter();rng=random.Random(20261208);begin=timestamp('2015-01-01')
    archives=[];rows=[];dependent=50
    for i in range(n):
        start=begin+timedelta(days=i);end=start+timedelta(days=1)
        dependent=max(0,min(99,round(.95*dependent+.05*rng.randrange(100))))
        values={'iid':rng.randrange(100),'serial':dependent,'shift':rng.randrange(100)+(200 if i>=n-200 else 0)}
        series=[]
        for sku,value in values.items():
            series.append({'sku_id':sku,'location_id':'synthetic','origin':start.isoformat(),'frequency':'D','status':'FORECAST',
                'method':'frozen_uniform_reference','training_last_period_end':start.isoformat(),
                'period_starts':[start.isoformat()],'period_ends':[end.isoformat()],'point':[49.5],'alphas':[.05,.5,.95,.99],
                'horizon_quantiles':[[4,49,94,98]],'cumulative_quantiles':[[4,49,94,98]]})
            rows.append({'sku_id':sku,'location_id':'synthetic','period_start':start.isoformat(),'period_end':end.isoformat(),
                'known_at':end.isoformat(),'frequency':'D','fulfilled_sales':value,'coverage':True,'availability_state':'OBSERVED_AVAILABLE'})
        archives.append(freeze_forecast({'schema_version':'2.0','origin':start.isoformat(),'horizon':1,'series':series,'config':{}},recorded_at=start.isoformat()))
    report=monitor_forecasts(archives,CanonicalDataset(tables={'demand_periods':rows}),end.isoformat(),{'max_archives':3000,'shift_window_rows':200})
    groups={g['sku_id']:g for g in report['groups'] if g['target_basis']=='marginal'}
    assertions={'iid_p99_descriptive_support':groups['iid']['quantiles'][-1]['evidence_status']=='ADEQUATE_DESCRIPTIVE_SUPPORT',
        'serial_dependence_flagged':'SERIAL_DEPENDENCE_REVIEW' in groups['serial']['review_triggers'],
        'shift_flagged':'DEMAND_DISTRIBUTION_SHIFT_REVIEW' in groups['shift']['review_triggers'],
        'no_automatic_promotion':report['automatic_model_promotion'] is False,
        'all_archives_accepted':report['accepted_archives']==n and not report['invalid_archives']}
    if not all(assertions.values()):raise AssertionError(assertions)
    return {'protocol_version':'2026-12-08-frozen-uniform-v1','seed':20261208,'periods':n,
        'declared_origin_basis':'SYNTHETIC_RETROSPECTIVE_NOT_LIVE_TIMESTAMP_ATTESTATION',
        'assertions':assertions,'groups':list(groups.values()),'seconds':time.perf_counter()-started,
        'scope':'Monitoring stress acceptance only; no calibrated arbitrary-shift, policy-service or customer-benefit guarantee'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    result=validate();write_json(args.output,result);print({k:v for k,v in result.items() if k!='groups'})
