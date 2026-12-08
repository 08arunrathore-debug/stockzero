"""Independent forecasting contracts; neural fakes test boundaries, not accuracy."""
from datetime import timedelta
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from stockzero.domain.schemas import CanonicalDataset, timestamp
from stockzero.forecasting import forecast
from stockzero.forecasting.neural import training_frame, historical_copula_paths, model_settings
from stockzero.forecasting.calibration import fit_quantile_adjustment, adjust_paths
from stockzero.evaluation import evaluate_forecasts, point_metrics


def history(values, frequency='W', start='2020-01-06'):
    dates = pd.date_range(start, periods=len(values)+1, freq={'W':'7D','D':'D','MS':'MS'}[frequency], tz='UTC')
    return [{'sku_id':'000Ab','location_id':'north|1','period_start':a.isoformat(),'period_end':b.isoformat(),
             'known_at':b.isoformat(),'fulfilled_sales':int(v),'frequency':frequency,'coverage':True,
             'availability_state':'UNKNOWN_AVAILABILITY'} for a,b,v in zip(dates[:-1],dates[1:],values)]


class FakeRegressor:
    fits = []
    options = []
    def __init__(self, **kwargs):self.options.append(kwargs)
    def fit(self, frame, target):self.fits.append((frame.copy(),target.copy()));return self
    def predict(self, frame, output_type=None, alphas=None):
        if isinstance(output_type,list):return {'mean':np.repeat(.5,len(frame)), 'quantiles':np.tile(np.asarray(alphas),(len(frame),1))}
        if output_type=='quantiles':return np.tile(np.asarray(alphas), (len(frame),1))
        return np.repeat(.5,len(frame))


class FakeForecaster:
    contexts = []
    def __init__(self, **kwargs):self.options=kwargs
    def predict_df(self, context_df, future_df=None, quantiles=None):
        self.contexts.append(context_df.copy())
        output=future_df.copy();output['target']=5.
        for alpha in quantiles:output[str(alpha)]=10*alpha
        return output.set_index('timestamp')


class CompletionForecastTests(unittest.TestCase):
    def test_explicit_ineligibility_no_silent_model_substitution(self):
        rows=history([1]*24);origin=rows[-1]['period_end']
        series=forecast(rows,3,{'method':'seasonal'},origin).series[0]
        self.assertEqual(series['status'],'NO_FORECAST')
        self.assertIn('Two complete seasonal cycles',series['eligibility_reason'])
        series=forecast(rows,3,{'method':'seasonal','fallback_method':'mean4'},origin).series[0]
        self.assertEqual(series['method'],'mean4');self.assertIn('EXPLICIT_FALLBACK',series['fallback_reason'][0])

    def test_named_mean4_point_is_actual_four_period_average(self):
        rows=history([1,30,0,10,8,2,20,4]*8)
        series=forecast(rows,3,{'method':'mean4'},rows[-1]['period_end']).series[0]
        self.assertEqual(series['point'],[8.5]*3)
        self.assertIn('scenario_mean',series)

    def test_neural_checkpoint_required_and_no_unknown_method(self):
        rows=history([1]*30)
        self.assertIn('LOCAL_CHECKPOINT_REQUIRED',forecast(rows,3,{'method':'tabicl_native'},rows[-1]['period_end']).series[0]['eligibility_reason'])
        with self.assertRaisesRegex(ValueError,'UNKNOWN_FORECAST_METHOD'):
            forecast(rows,3,{'method':'bogus'},rows[-1]['period_end'])
        with self.assertRaisesRegex(ValueError,'CPU_MODEL_RESOURCE_LIMIT'):
            with tempfile.NamedTemporaryFile() as checkpoint:model_settings({'model_path':checkpoint.name,'n_jobs':-1})

    def test_direct_training_labels_by_independent_slices(self):
        values=np.arange(1,33,dtype=float);dates=pd.date_range('2020-01-01',periods=32,tz='UTC')
        frame,labels,bounds=training_frame(values,dates,4,'D',True)
        for index,(origin,end) in enumerate(bounds):
            scale=1+np.mean(values[max(0,origin-52):origin])
            self.assertAlmostEqual(labels[index],sum(values[origin:end+1])/scale)
            self.assertLess(end,len(values));self.assertEqual(frame.iloc[index]['horizon'],end-origin+1)
        a,_,_=training_frame(values,dates,4,'D',True)
        altered=values.copy();altered[-1]=10**8
        b,_,_=training_frame(altered,dates,4,'D',True)
        pd.testing.assert_frame_equal(a,b) # Last value is a label, never in an origin's features.

    def test_missing_and_censored_labels_never_become_zero(self):
        values=np.arange(1,40,dtype=float);values[20]=np.nan
        _,_,bounds=training_frame(values,pd.date_range('2020',periods=39),4,'D',True)
        self.assertTrue(all(not (a<=20<=b) for a,b in bounds))

    def test_rank_paths_preserve_observed_opposite_dependence(self):
        # Successive observations alternate high/low: adjacent ranks must oppose.
        values=np.tile([0.,10.],80);grid=np.linspace(.01,.99,99)
        quantiles=np.tile(grid*10,(2,1))
        paths,support=historical_copula_paths(values,quantiles,grid,128,42)
        self.assertGreater(support,100)
        self.assertLess(np.corrcoef(paths.T)[0,1],-.65)
        self.assertTrue(np.isfinite(paths).all());self.assertTrue((paths>=0).all())
        np.testing.assert_array_equal(paths,historical_copula_paths(values,quantiles,grid,128,42)[0])

    def test_neural_regression_native_direct_common_contract_and_future_invariance(self):
        rows=history([3,8,1,9,4,6]*10);origin=rows[-1]['period_end']
        with tempfile.NamedTemporaryFile(delete_on_close=False) as checkpoint:
            config={'method':'tabicl_regression','model_path':checkpoint.name,'alphas':[.1,.5,.9],'n_paths':64}
            with patch.dict('sys.modules',{'tabicl':SimpleNamespace(TabICLRegressor=FakeRegressor,TabICLForecaster=FakeForecaster)}):
                for method in ('tabicl_regression','tabicl_native','tabicl_direct'):
                    config['method']=method
                    result=forecast(rows,4,config,origin)
                    series=result.series[0]
                    self.assertEqual(series['status'],'FORECAST',series)
                    self.assertEqual(series['sku_id'],'000Ab');self.assertEqual(series['location_id'],'north|1')
                    self.assertEqual(series['period_starts'][0],origin)
                    self.assertTrue((np.diff(series['cumulative_quantiles'],axis=0)>=0).all())
                    self.assertEqual(series['planning_eligible'],method!='tabicl_direct')
                    if method=='tabicl_direct':self.assertEqual(series['paths'],[])
                    else:self.assertGreater(len(series['paths']),0)
                    changed=rows+history([99999],start=origin)
                    self.assertEqual(result.to_dict(),forecast(changed,4,config,origin).to_dict())
                    self.assertTrue(series['model_metadata']['offline'])
                self.assertTrue(all(o['device']=='cpu' and o['allow_auto_download'] is False for o in FakeRegressor.options))

    def test_native_missing_history_masked_and_monthly_dates_kept(self):
        rows=history([3,7]*24,'MS','2020-01-01');rows[15]['availability_state']='OBSERVED_STOCKOUT'
        with tempfile.NamedTemporaryFile(delete_on_close=False) as checkpoint,patch.dict('sys.modules',{'tabicl':SimpleNamespace(TabICLForecaster=FakeForecaster)}):
            result=forecast(rows,3,{'method':'tabicl_native','model_path':checkpoint.name},rows[-1]['period_end'])
            self.assertEqual(result.series[0]['status'],'FORECAST')
            self.assertTrue(np.isnan(FakeForecaster.contexts[-1].target.iloc[15]))
            self.assertTrue(all(timestamp(v).day==1 for v in result.series[0]['period_starts']))

    def test_exact_point_metric_reference_and_undefined_denominators(self):
        metrics=point_metrics([0,10],[2,6],[2,4])
        self.assertEqual(metrics['mae'],3);self.assertEqual(metrics['bias'],-1)
        self.assertEqual(metrics['wape'],.6);self.assertEqual(metrics['mase'],1)
        zero=point_metrics([0,0],[0,1],[0,0])
        self.assertIsNone(zero['wape']);self.assertIsNone(zero['mase'])
        self.assertIn('WAPE_ZERO_ACTUAL_TOTAL',zero['undefined'])

    def test_censored_horizon_excludes_cumulative_but_not_later_marginals(self):
        rows=history([1,2]*20);origin=rows[32]['period_start'];rows[33]['availability_state']='OBSERVED_STOCKOUT'
        result=evaluate_forecasts(CanonicalDataset(tables={'demand_periods':rows}),[origin],4,{'method':'last','alphas':[.1,.5,.9]})
        self.assertEqual({r['horizon'] for r in result['detail']},{1})
        self.assertEqual({r['horizon'] for r in result['point_detail']},{1,3,4})
        self.assertIn('censored_cumulative_label',result['excluded'])

    def test_calibration_requires_named_partition_and_past_frozen_labels(self):
        rows=history([1,3,2,4]*40);data=CanonicalDataset(tables={'demand_periods':rows})
        config={'method':'mean4','alphas':[.1,.5,.9],'n_paths':64}
        origins=[r['period_start'] for r in rows[60:92:2]]
        report=evaluate_forecasts(data,origins,2,config,partition='calibration')
        artifact=fit_quantile_adjustment(report,min_rows=8)
        final_origin=rows[100]['period_start']
        series=forecast(data,2,{**config,'calibration':artifact},final_origin).series[0]
        self.assertIn('HISTORICAL_ADJUSTMENT',series['calibration_status'])
        self.assertTrue((np.diff(series['cumulative_quantiles'],axis=0)>=0).all())
        with self.assertRaisesRegex(ValueError,'FUTURE_CALIBRATION'):
            forecast(data,2,{**config,'calibration':artifact},origins[0])
        with self.assertRaisesRegex(ValueError,'CONFIG_MISMATCH'):
            forecast(data,2,{**config,'lookback':24,'calibration':artifact},final_origin)
        wrong={**artifact,'offsets':[[99]*3]*2}
        with self.assertRaisesRegex(ValueError,'ARTIFACT_HASH_MISMATCH'):
            forecast(data,2,{**config,'calibration':wrong},final_origin)
        changed=CanonicalDataset(tables={'demand_periods':[{**r,'sku_id':'OTHER'} for r in rows]})
        with self.assertRaisesRegex(ValueError,'SERIES_MISMATCH'):
            forecast(changed,2,{**config,'calibration':artifact},final_origin)
        report['partition']='final_test'
        with self.assertRaisesRegex(ValueError,'CALIBRATION_PARTITION_REQUIRED'):fit_quantile_adjustment(report,min_rows=8)


if __name__=='__main__':unittest.main()
