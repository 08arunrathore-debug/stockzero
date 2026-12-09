"""Hand-checked coherent cumulative correction and partition/time integrity."""
from copy import deepcopy
from datetime import timedelta
import unittest
import numpy as np
from stockzero.domain.schemas import timestamp
from stockzero.forecasting.calibration import fit_cumulative_adjustment,adjust_paths


def evaluation(count=24):
    begin=timestamp('2020-01-01');rows=[];grid=[.5,.9,.99]
    for i in range(count):
        origin=begin+timedelta(days=2*i)
        for step in (1,2):
            for a in grid:rows.append({'sku_id':'x','location_id':'a','origin':origin.isoformat(),
                'horizon':step,'alpha':a,'method':'adaptive','frequency':'D','target':10*step,
                'actual_recorded_sales':16*step,'label_known_at':(origin+timedelta(days=step)).isoformat()})
    return {'partition':'calibration','config':{'method':'adaptive'},'detail':rows,'basis':'synthetic complete demand'}


class CumulativeCorrectionTests(unittest.TestCase):
    def test_exact_shift_corrects_all_horizons_without_destroying_joint_paths(self):
        report=evaluation();artifact=fit_cumulative_adjustment(report)
        self.assertEqual(artifact['per_period_shift'],6)
        self.assertEqual(artifact['disjoint_windows'],24)
        self.assertEqual(artifact['finite_sample_rank'],23)
        paths=np.array([[1.,2.],[3.,4.],[5.,6.]])
        result=adjust_paths(paths,[.5,.9,.99],artifact,method='adaptive',frequency='D',origin='2021-01-01',config=report['config'],key='x|a')
        np.testing.assert_array_equal(result,paths+6)
        np.testing.assert_array_equal(np.cumsum(result,axis=1)-np.cumsum(paths,axis=1),np.tile([6,12],(3,1)))
        self.assertFalse(artifact['coverage_guarantee'])

    def test_exposed_final_partition_cannot_fit_correction(self):
        report=evaluation();report['partition']='final_test'
        with self.assertRaisesRegex(ValueError,'CALIBRATION_PARTITION_REQUIRED'):fit_cumulative_adjustment(report)

    def test_overlapping_targets_do_not_manufacture_calibration_count(self):
        report=evaluation(12)
        duplicates=deepcopy(report['detail']);report['detail']+=duplicates
        with self.assertRaisesRegex(ValueError,'DUPLICATE_CALIBRATION_LABEL'):fit_cumulative_adjustment(report)
        with self.assertRaisesRegex(ValueError,'INSUFFICIENT_DISJOINT'):fit_cumulative_adjustment(evaluation(12))
        with self.assertRaisesRegex(ValueError,'INSUFFICIENT_DISJOINT'):fit_cumulative_adjustment(evaluation(),alpha=.99)

    def test_future_labels_or_changed_config_cannot_apply(self):
        report=evaluation();artifact=fit_cumulative_adjustment(report)
        args=dict(method='adaptive',frequency='D',origin='2021-01-01',config=report['config'],key='x|a')
        for updates,reason in (({'origin':'2019-01-01'},'FUTURE_CALIBRATION_LABELS'),
                               ({'config':{'method':'adaptive','lookback':10}},'CALIBRATION_CONFIG_MISMATCH')):
            with self.assertRaisesRegex(ValueError,reason):adjust_paths(np.ones((4,2)),[.5,.9,.99],artifact,**(args|updates))


if __name__=='__main__':unittest.main()
