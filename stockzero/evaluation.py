"""Chronological diagnostics, separate from policy simulation and customer savings."""
from collections import defaultdict
import numpy as np
from stockzero.domain.schemas import quanta, timestamp
from stockzero.forecasting import forecast
from stockzero.ingestion.validation import demand_as_of


def point_metrics(actual, predicted, scales=None):
    actual, predicted = np.asarray(actual, float), np.asarray(predicted, float)
    if actual.shape != predicted.shape or not actual.size or not np.isfinite(actual).all() or not np.isfinite(predicted).all():
        raise ValueError('POINT_METRICS_REQUIRE_FINITE_PAIRED_VALUES')
    errors = predicted-actual
    denominator = float(np.abs(actual).sum())
    result = {'rows': len(actual), 'mae': float(np.abs(errors).mean()),
              'rmse':float(np.sqrt(np.mean(errors**2))), 'bias': float(errors.mean()), 'wape': float(np.abs(errors).sum()/denominator) if denominator else None,
              'wape_denominator': denominator, 'undefined': []}
    if not denominator:result['undefined'].append('WAPE_ZERO_ACTUAL_TOTAL')
    if scales is None:
        result['mase'] = None;result['mase_rows'] = 0
        result['undefined'].append('MASE_SCALE_NOT_SUPPLIED')
    else:
        scales = np.asarray(scales, float)
        if scales.shape != actual.shape:raise ValueError('MASE_SCALE_SHAPE_MISMATCH')
        valid = np.isfinite(scales) & (scales > 0)
        result['mase_rows'] = int(valid.sum())
        result['mase'] = float(np.mean(np.abs(errors[valid])/scales[valid])) if valid.any() else None
        if not valid.all():result['undefined'].append('MASE_ZERO_OR_INSUFFICIENT_TRAINING_VARIATION')
    return result


def _training_scale(rows, sku, location, lag):
    if lag < 1:raise ValueError('MASE_LAG_MUST_BE_POSITIVE')
    selected = sorted([r for r in rows if (r['sku_id'], r['location_id']) == (sku, location)],
                      key=lambda r:timestamp(r['period_start']))
    values = np.asarray([float(r['fulfilled_sales']) if r.get('coverage') is True and
                         r.get('availability_state') not in ('OBSERVED_STOCKOUT', 'SUSPECTED_STOCKOUT') else np.nan
                         for r in selected])
    if len(values) <= lag:return None
    differences = []
    from pandas import DateOffset, Timestamp
    for i in range(lag, len(selected)):
        later, earlier = selected[i], selected[i-lag]
        offset = DateOffset(months=lag) if later['frequency'] == 'MS' else DateOffset(days=lag*(7 if later['frequency'] == 'W' else 1))
        zone = later.get('business_timezone', 'UTC')
        aligned = Timestamp(timestamp(earlier['period_start'])).tz_convert(zone)+offset
        if aligned == Timestamp(timestamp(later['period_start'])) and np.isfinite(values[[i, i-lag]]).all():
            differences.append(abs(values[i]-values[i-lag]))
    return float(np.mean(differences)) if differences else None


def evaluate_forecasts(dataset, origins, horizon=4, config=None, *, partition='development', dataset_label='unspecified'):
    if not origins or len(origins) > 104:raise ValueError('EVALUATION_ORIGIN_LIMIT')
    if partition not in ('development','calibration','validation','final_test'):
        raise ValueError('UNKNOWN_EVALUATION_PARTITION')
    config = config or {};horizon = quanta(horizon, 'horizon', positive=True)
    detail, marginal, points, failures = [], [], [], []
    excluded = defaultdict(int)
    if not dataset['demand_periods']:raise ValueError('NO_EVALUATION_LABELS')
    final = max(timestamp(r.get('known_at') or r['period_end']) for r in dataset['demand_periods'])
    # Labels are obtained separately and only compared after an origin's bundle.
    actual = {(r['sku_id'],r['location_id'],timestamp(r['period_start'])):r
              for r in demand_as_of(dataset, final)}
    for origin in sorted({timestamp(v) for v in origins}):
        bundle = forecast(dataset, horizon, config, origin)
        training = demand_as_of(dataset, origin)
        for series in bundle.series:
            if series['status'] != 'FORECAST':
                excluded['no_forecast'] += 1
                failures.append({**{k:series.get(k) for k in ('sku_id','location_id','method','reason_codes','eligibility_reason')},
                                 'origin':origin.isoformat()});continue
            scale = _training_scale(training, series['sku_id'], series['location_id'], int(config.get('mase_lag', 1)))
            total = 0;valid = True
            for i, start in enumerate(series['period_starts']):
                row = actual.get((series['sku_id'],series['location_id'],timestamp(start)))
                label_ok = bool(row and row.get('coverage') is True and
                                row.get('availability_state') not in ('OBSERVED_STOCKOUT','SUSPECTED_STOCKOUT'))
                if not row or row.get('coverage') is not True:
                    excluded['incomplete_cumulative_label'] += 1;valid = False
                elif not label_ok:
                    excluded['censored_cumulative_label'] += 1;valid = False
                base = {'sku_id':series['sku_id'],'location_id':series['location_id'],'origin':origin.isoformat(),
                        'horizon':i+1,'method':series['method'],'frequency':series['frequency'],
                        'dataset':dataset_label,'partition':partition,
                        'last_training_period_end':series['training_last_period_end']}
                if label_ok:
                    observed = quanta(row['fulfilled_sales'])
                    point = float(series['point'][i]);error = point-observed
                    point_row = {**base,'actual':observed,'point':point,'error':error,'absolute_error':abs(error),
                                 'mase_scale':scale,'label_known_at':row.get('known_at') or row['period_end']}
                    quantiles = series.get('horizon_quantiles', [])
                    if len(quantiles) == horizon:
                        point_row['interval_width'] = float(quantiles[i][-1]-quantiles[i][0])
                        point_row['interval_covered'] = bool(quantiles[i][0] <= observed <= quantiles[i][-1])
                        for j, alpha in enumerate(series['alphas']):
                            target = float(quantiles[i][j]);residual = observed-target
                            marginal.append({**base,'alpha':alpha,'actual_recorded_sales':observed,'target':target,
                                'covered':observed<=target,'strictly_covered':observed<target,
                                'pinball_loss':max(alpha*residual,(alpha-1)*residual),
                                'label_known_at':row.get('known_at') or row['period_end']})
                    else:point_row['interval_width'] = None;point_row['interval_covered'] = None
                    points.append(point_row)
                if not valid:continue
                total += quanta(row['fulfilled_sales'])
                cumulative_point = float(sum(series['point'][:i+1]))
                for j, alpha in enumerate(series['alphas']):
                    target = float(series['cumulative_quantiles'][i][j]);error = total-target
                    detail.append({**base,'alpha':alpha,'actual_recorded_sales':total,'target':target,
                        'covered':total<=target,'strictly_covered':total<target,
                        'pinball_loss':max(alpha*error,(alpha-1)*error),
                        'cumulative_point':cumulative_point,'cumulative_absolute_error':abs(cumulative_point-total),
                        'cumulative_bias':cumulative_point-total,
                        'label_known_at':row.get('known_at') or row['period_end']})
    def quantile_summary(rows):
        groups = defaultdict(list)
        for row in rows:groups[(row['horizon'],row['alpha'],row['method'])].append(row)
        return [{'horizon':h,'alpha':a,'method':method,'rows':len(group),
                 'coverage':float(np.mean([r['covered'] for r in group])),
                 'strict_coverage':float(np.mean([r['strictly_covered'] for r in group])),
                 'mean_pinball_loss':float(np.mean([r['pinball_loss'] for r in group]))}
                for (h,a,method),group in sorted(groups.items())]
    point_groups = defaultdict(list)
    for row in points:point_groups[(row['method'],row['sku_id'],row['location_id'],row['horizon'])].append(row)
    point_summary = []
    for (method,sku,location,h),group in sorted(point_groups.items()):
        metrics = point_metrics([r['actual'] for r in group],[r['point'] for r in group],
                                [np.nan if r['mase_scale'] is None else r['mase_scale'] for r in group])
        widths = [r['interval_width'] for r in group if r['interval_width'] is not None]
        metrics.update(method=method,sku_id=sku,location_id=location,horizon=h,
                       mean_interval_width=float(np.mean(widths)) if widths else None,
                       interval_coverage=float(np.mean([r['interval_covered'] for r in group if r['interval_covered'] is not None])) if widths else None)
        point_summary.append(metrics)
    return {'summary':quantile_summary(detail),'detail':detail,
            'marginal_summary':quantile_summary(marginal),'marginal_detail':marginal,
            'point_summary':point_summary,'point_detail':points,'failures':failures,
            'excluded':dict(excluded),'partition':partition,'dataset':dataset_label,'config':config,
            'origins':sorted({timestamp(v).isoformat() for v in origins}),
            'basis':'covered recorded sales excluding observed/suspected stockouts',
            'note':'Overlapping origins are dependent. Direct cumulative models have no marginal intervals. '
                   'Metrics do not establish inventory fill, service, profit, latent demand recovery or commercial savings.'}
