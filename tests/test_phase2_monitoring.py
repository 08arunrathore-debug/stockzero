from copy import deepcopy
from datetime import timedelta
import random
import unittest

from stockzero.domain.schemas import CanonicalDataset,timestamp
from stockzero.forecasting import forecast
from stockzero.monitoring import freeze_forecast,monitor_forecasts
from stockzero.cli import main
from stockzero.storage import write_json,read_json
from pathlib import Path
import tempfile
from tests.test_phase2_planning import fixture,ORIGIN


def monitoring_fixture(values, predictions=None):
    origin=timestamp('2020-01-01');archives=[];rows=[]
    for i,value in enumerate(values):
        start=origin+timedelta(days=i);end=start+timedelta(days=1)
        point=49.5 if predictions is None else predictions[i]
        series={'sku_id':'001','location_id':'A','origin':start.isoformat(),'frequency':'D','status':'FORECAST','method':'frozen_reference',
            'training_last_period_end':start.isoformat(),'period_starts':[start.isoformat()],'period_ends':[end.isoformat()],
            'point':[point],'alphas':[.05,.5,.95,.99],'horizon_quantiles':[[4,49,94,98]],'cumulative_quantiles':[[4,49,94,98]]}
        bundle={'schema_version':'2.0','origin':start.isoformat(),'horizon':1,'config':{},'series':[series]}
        archives.append(freeze_forecast(bundle,recorded_at=start.isoformat()))
        rows.append({'sku_id':'001','location_id':'A','period_start':start.isoformat(),'period_end':end.isoformat(),
            'known_at':end.isoformat(),'fulfilled_sales':value,'frequency':'D','coverage':True,'availability_state':'OBSERVED_AVAILABLE'})
    return archives,CanonicalDataset(tables={'demand_periods':rows}),end.isoformat()


class MonitoringTests(unittest.TestCase):
    def test_real_bundle_archives_and_future_cutoffs_rejected(self):
        bundle=forecast(fixture(),3,as_of=ORIGIN)
        archive=freeze_forecast(bundle,recorded_at=ORIGIN)
        self.assertEqual(archive['forecast'],bundle.to_dict())
        with self.assertRaisesRegex(ValueError,'AFTER_ORIGIN'):freeze_forecast(bundle,recorded_at='2026-12-08')
        with self.assertRaisesRegex(ValueError,'TRAINING_CUTOFF'):freeze_forecast(bundle,recorded_at='2026-12-06')
        changed=deepcopy(bundle.to_dict());changed['series'][0]['training_last_period_end']='2027-01-01'
        with self.assertRaisesRegex(ValueError,'TRAINING_CUTOFF'):freeze_forecast(changed,recorded_at=ORIGIN)

    def test_hash_tamper_and_duplicate_archives_cannot_score(self):
        archives,data,cutoff=monitoring_fixture([20,30])
        broken=deepcopy(archives[0]);broken['forecast']['series'][0]['point']=[0]
        report=monitor_forecasts([broken,*archives,archives[0]],data,cutoff)
        self.assertEqual(report['accepted_archives'],2)
        self.assertEqual(len(report['invalid_archives']),1)
        self.assertEqual(report['excluded']['duplicate_archive'],1)
        self.assertEqual(report['groups'][0]['nonoverlapping_rows'],2)
        self.assertFalse(report['automatic_model_promotion'])

    def test_maturity_missing_coverage_and_censored_labels(self):
        archives,data,cutoff=monitoring_fixture([1,2,3,4,5])
        data['demand_periods'][0]['coverage']=False
        data['demand_periods'][1]['availability_state']='OBSERVED_STOCKOUT'
        data['demand_periods'][2]['known_at']='2030-01-01'
        report=monitor_forecasts(archives,data,data['demand_periods'][3]['period_end'])
        self.assertEqual(report['excluded']['incomplete_label'],1)
        self.assertEqual(report['excluded']['censored_label'],1)
        self.assertEqual(report['excluded']['missing_or_not_yet_known_label'],1)
        self.assertEqual(report['excluded']['not_matured'],1)
        self.assertEqual(report['groups'][0]['nonoverlapping_rows'],1)

    def test_large_iid_tail_support_and_shift_review(self):
        rng=random.Random(78203);values=[rng.randrange(100) for _ in range(1400)]
        archives,data,cutoff=monitoring_fixture(values)
        report=monitor_forecasts(archives,data,cutoff,{'max_archives':2000})
        group=next(r for r in report['groups'] if r['target_basis']=='marginal')
        self.assertEqual(group['quantiles'][-1]['evidence_status'],'ADEQUATE_DESCRIPTIVE_SUPPORT')
        self.assertFalse(group['coverage_guarantee'])
        for row in data['demand_periods'][-150:]:row['fulfilled_sales']+=200
        shifted=monitor_forecasts(archives,data,cutoff,{'max_archives':2000})
        self.assertIn('DEMAND_DISTRIBUTION_SHIFT_REVIEW',shifted['review_triggers'])
        self.assertIn('RESIDUAL_SHIFT_REVIEW',shifted['review_triggers'])

    def test_dependence_reduces_support_and_small_tail_is_not_certified(self):
        values=[20 if (i//50)%2 else 80 for i in range(400)]
        archives,data,cutoff=monitoring_fixture(values)
        report=monitor_forecasts(archives,data,cutoff)
        group=report['groups'][0]
        self.assertLess(group['effective_rows_estimate'],100)
        self.assertIn('SERIAL_DEPENDENCE_REVIEW',group['review_triggers'])
        self.assertEqual(group['quantiles'][-1]['evidence_status'],'INSUFFICIENT_TAIL_EVIDENCE')

    def test_metadata_change_and_unknown_metadata_are_explicit(self):
        archives,data,cutoff=monitoring_fixture([1,2])
        reference={'known_at':'2019-12-31','supplier_terms_hash':'a'}
        current={'known_at':cutoff,'supplier_terms_hash':'b'}
        report=monitor_forecasts(archives,data,cutoff,reference_metadata=reference,current_metadata=current)
        self.assertIn('SUPPLIER_TERMS_HASH_CHANGED',report['review_triggers'])
        self.assertIn('model_checkpoint_hash',report['metadata_not_established'])
        with self.assertRaisesRegex(ValueError,'FUTURE_MONITORING_METADATA'):
            monitor_forecasts(archives,data,cutoff,current_metadata={**current,'known_at':'2030-01-01'})

    def test_cli_archive_and_monitor_share_exact_core(self):
        archives,data,cutoff=monitoring_fixture([20,30])
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);write_json(root/'forecast.json',archives[0]['forecast'])
            self.assertEqual(main(['archive-forecast',str(root/'forecast.json'),'--recorded-at',archives[0]['recorded_at'],'--output',str(root/'archive.json')]),0)
            write_json(root/'archives.json',[read_json(root/'archive.json')]);write_json(root/'actuals.json',data.to_dict())
            self.assertEqual(main(['monitor',str(root/'actuals.json'),'--archives',str(root/'archives.json'),'--as-of',cutoff,'--output',str(root/'report.json')]),0)
            self.assertEqual(read_json(root/'report.json')['accepted_archives'],1)

    def test_configurations_are_not_pooled_and_invalid_identity_is_rejected(self):
        archives,data,cutoff=monitoring_fixture([20,30])
        changed=deepcopy(archives[1]['forecast']);changed['config']={'method':'last'}
        archives[1]=freeze_forecast(changed,recorded_at=changed['origin'])
        report=monitor_forecasts(archives,data,cutoff)
        self.assertEqual(len({g['config_fingerprint'] for g in report['groups']}),2)
        del changed['series'][0]['frequency']
        with self.assertRaisesRegex(ValueError,'IDENTITY'):freeze_forecast(changed,recorded_at=changed['origin'])


if __name__=='__main__':unittest.main()
