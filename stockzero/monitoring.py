"""Point-in-time monitoring of frozen forecasts against matured recorded sales.

This is a review trigger, not automatic model selection, a conformal procedure,
or evidence of service/latent-demand recovery. Hashes detect changed contents;
they cannot prove an independently attested historical creation time.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
import json
import math

import numpy as np
from scipy.stats import wasserstein_distance

from stockzero.domain.schemas import CanonicalDataset, quanta, serialize, timestamp
from stockzero.domain.contracts import validate_record
from stockzero.forecasting.calibration import config_fingerprint
from stockzero.ingestion.validation import demand_as_of


DEFAULTS = {
    'max_archives': 1000, 'max_target_cells': 1_000_000,
    'min_independent_rows': 100, 'min_expected_tail': 10.,
    'coverage_tolerance': .03, 'relative_bias_tolerance': .10,
    'shift_window_rows': 100, 'shift_scale_threshold': 1.,
    'max_model_age_days': 90.,
}
_METADATA = ('source_profile_hash', 'supplier_terms_hash', 'product_mix_hash',
             'model_checkpoint_hash', 'training_dataset_id')


def _digest(value):
    return sha256(json.dumps(serialize(value), sort_keys=True, separators=(',', ':'),
                             allow_nan=False).encode()).hexdigest()


def _settings(config):
    config = config or {}
    if not isinstance(config, dict) or set(config)-set(DEFAULTS):
        raise ValueError('UNKNOWN_MONITORING_SETTING')
    result = {**DEFAULTS, **config}
    for key in ('max_archives', 'max_target_cells', 'min_independent_rows', 'shift_window_rows'):
        result[key] = quanta(result[key], key, positive=True)
    if result['max_archives'] > 10000 or result['max_target_cells'] > 2_000_000:
        raise ValueError('MONITORING_RESOURCE_LIMIT')
    if result['min_independent_rows'] < 8 or result['shift_window_rows'] < 8:
        raise ValueError('MONITORING_SAMPLE_LIMIT')
    for key in ('min_expected_tail', 'coverage_tolerance', 'relative_bias_tolerance',
                'shift_scale_threshold', 'max_model_age_days'):
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('INVALID_MONITORING_THRESHOLD: '+key)
    if result['coverage_tolerance'] >= 1:
        raise ValueError('INVALID_MONITORING_THRESHOLD: coverage_tolerance')
    return result


def _metadata(value, cutoff):
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value)-set((*_METADATA, 'known_at')):
        raise ValueError('UNKNOWN_MONITORING_METADATA')
    if value and not value.get('known_at'):
        raise ValueError('MONITORING_METADATA_KNOWN_AT_REQUIRED')
    if value.get('known_at') and timestamp(value['known_at']) > cutoff:
        raise ValueError('FUTURE_MONITORING_METADATA')
    result = deepcopy(value)
    if 'known_at' in result:
        result['known_at'] = timestamp(result['known_at']).isoformat()
    for key in _METADATA:
        if key not in result:
            continue
        text = result[key]
        if not isinstance(text, str) or not text or len(text) > 200 or any(ord(c) < 32 for c in text):
            raise ValueError('INVALID_MONITORING_METADATA: '+key)
    return result


def _validate_bundle(bundle, recorded_at):
    if not isinstance(bundle, dict) or bundle.get('schema_version') != '2.0':
        raise ValueError('INVALID_MONITORING_FORECAST_SCHEMA')
    origin = timestamp(bundle['origin'])
    if recorded_at > origin:
        raise ValueError('FORECAST_ARCHIVED_AFTER_ORIGIN')
    horizon = quanta(bundle['horizon'], 'horizon', positive=True)
    if horizon > 104 or not isinstance(bundle.get('series'), list) or len(bundle['series']) > 1000:
        raise ValueError('MONITORING_FORECAST_RESOURCE_LIMIT')
    config = bundle.get('config')
    if not isinstance(config, dict):
        raise ValueError('MONITORING_FORECAST_CONFIG_REQUIRED')
    seen = set()
    for series in bundle['series']:
        key = (series['sku_id'], series['location_id'])
        if key in seen:
            raise ValueError('DUPLICATE_MONITORING_FORECAST_SERIES')
        seen.add(key)
        if timestamp(series['origin']) != origin:
            raise ValueError('FORECAST_ORIGIN_MISMATCH')
        if series.get('status') == 'NO_FORECAST':
            continue
        if series.get('status') != 'FORECAST':
            raise ValueError('INVALID_MONITORING_FORECAST_STATUS')
        if series.get('frequency') not in ('D','W','MS') or not isinstance(series.get('method'),str) or not series['method']:
            raise ValueError('INVALID_MONITORING_FORECAST_IDENTITY')
        end = series.get('training_last_period_end')
        if end is None or timestamp(end) > min(origin,recorded_at):
            raise ValueError('FUTURE_OR_UNDECLARED_TRAINING_CUTOFF')
        starts, ends = series['period_starts'], series['period_ends']
        if len(starts) != horizon or len(ends) != horizon:
            raise ValueError('MONITORING_HORIZON_MISMATCH')
        previous = origin
        for start, end in zip(starts, ends):
            if timestamp(start) != previous or timestamp(end) <= timestamp(start):
                raise ValueError('MONITORING_PERIOD_CHRONOLOGY')
            previous = timestamp(end)
        point = np.asarray(series['point'], float)
        alphas = np.asarray(series['alphas'], float)
        if (point.shape != (horizon,) or not np.isfinite(point).all() or (point < 0).any()
                or alphas.ndim != 1 or not len(alphas) or not np.isfinite(alphas).all()
                or (alphas <= 0).any() or (alphas >= 1).any() or (np.diff(alphas) <= 0).any()):
            raise ValueError('INVALID_MONITORING_FORECAST_VALUES')
        for field in ('horizon_quantiles', 'cumulative_quantiles'):
            values = np.asarray(series.get(field, []), float)
            if field == 'horizon_quantiles' and not values.size:
                continue  # Direct cumulative models need no fabricated marginals.
            if (values.shape != (horizon, len(alphas)) or not np.isfinite(values).all()
                    or (values < 0).any() or (np.diff(values, axis=1) < 0).any()):
                raise ValueError('INVALID_MONITORING_QUANTILES')
            if field == 'cumulative_quantiles' and (np.diff(values, axis=0) < 0).any():
                raise ValueError('INVALID_MONITORING_CUMULATIVE_ORDER')
        artifacts = [config.get('calibration')]
        artifacts += list(config.get('calibration_by_series', {}).values())
        for artifact in filter(None, artifacts):
            if not isinstance(artifact, dict):
                raise ValueError('INVALID_MONITORING_CALIBRATION_ARTIFACT')
            contents = {k:v for k,v in artifact.items() if k != 'artifact_id'}
            expected = sha256(json.dumps(contents, sort_keys=True).encode()).hexdigest()
            if artifact.get('artifact_id') != expected:
                raise ValueError('MONITORING_CALIBRATION_HASH_MISMATCH')
            if timestamp(artifact['known_by']) > min(origin,recorded_at):
                raise ValueError('FUTURE_MONITORING_CALIBRATION_LABELS')
            if artifact.get('config_fingerprint') != config_fingerprint(config):
                raise ValueError('MONITORING_CALIBRATION_CONFIG_MISMATCH')
    return origin, horizon


def freeze_forecast(bundle_or_dict, *, recorded_at, metadata=None):
    """Freeze a forecast at/before its origin; caller must supply truthful time.

    The API deliberately cannot archive an already-observed forecast as live
    evidence. Retrospective experiments may use their simulated origin but must
    identify that synthetic/retrospective provenance in the surrounding report.
    """
    bundle = serialize(bundle_or_dict)
    recorded = timestamp(recorded_at)
    origin, _ = _validate_bundle(bundle, recorded)
    result = {'schema_version':'1.0', 'forecast':deepcopy(bundle),
              'recorded_at':recorded.isoformat(),
              'config_fingerprint':config_fingerprint(bundle['config']),
              'metadata':_metadata(metadata, min(recorded, origin)),
              'timestamp_attestation':'CALLER_DECLARED_NOT_INDEPENDENTLY_ATTESTED'}
    result['archive_id'] = _digest(result)
    return result


def _checked_archive(archive):
    if not isinstance(archive, dict) or archive.get('schema_version') != '1.0':
        raise ValueError('INVALID_FORECAST_ARCHIVE_SCHEMA')
    contents = {k:v for k,v in archive.items() if k != 'archive_id'}
    if archive.get('archive_id') != _digest(contents):
        raise ValueError('FORECAST_ARCHIVE_HASH_MISMATCH')
    recorded = timestamp(archive['recorded_at'])
    origin, horizon = _validate_bundle(archive['forecast'], recorded)
    if archive.get('config_fingerprint') != config_fingerprint(archive['forecast']['config']):
        raise ValueError('FORECAST_ARCHIVE_CONFIG_MISMATCH')
    _metadata(archive.get('metadata'), recorded)
    return origin, horizon


def _effective_rows(values):
    """Descriptive positive-autocorrelation ESS; never an independence proof."""
    y = np.asarray(values, float)
    n = len(y)
    if n < 3:
        return float(n)
    y = y-y.mean()
    variance = float(y@y)
    if variance <= 1e-15:
        return float(n)
    rho = [float(y[:-lag]@y[lag:]/variance) for lag in range(1, min(50, n//4)+1)]
    total = 0.
    for i in range(0, len(rho)-1, 2):
        pair = rho[i]+rho[i+1]
        if pair <= 0:
            break
        total += pair
    return max(1., min(float(n), n/(1+2*total)))


def _thin(rows):
    """Never count overlapping realized target windows as independent rows."""
    selected = []
    end = None
    for row in sorted(rows, key=lambda r:(r['target_end'], r['target_start'], r['archive_id'])):
        if end is None or row['target_start'] >= end:
            selected.append(row)
            end = row['target_end']
    return selected


def _group_summary(key, rows, settings):
    method, sku, location, horizon, configuration, basis = key
    selected = _thin(rows)
    actual = np.asarray([r['actual'] for r in selected], float)
    point = np.asarray([r['point'] for r in selected], float)
    error = point-actual
    n = len(selected)
    ess = min(_effective_rows(actual), _effective_rows(error))
    denominator = float(actual.sum())
    relative = float(error.sum()/denominator) if denominator else None
    sufficient = ess >= settings['min_independent_rows']
    flags = []
    if not sufficient:
        flags.append('INSUFFICIENT_EFFECTIVE_SAMPLES')
    elif relative is not None and abs(relative) > settings['relative_bias_tolerance']:
        flags.append('BIAS_REVIEW')
    if ess < .75*n:
        flags.append('SERIAL_DEPENDENCE_REVIEW')
    quantiles = []
    alphas = sorted(set(a for r in selected for a in r['quantiles']))
    for alpha in alphas:
        paired = [r for r in selected if alpha in r['quantiles']]
        values = np.asarray([r['actual'] for r in paired], float)
        targets = np.asarray([r['quantiles'][alpha] for r in paired], float)
        covered = values <= targets
        strict = values < targets
        local_ess = min(ess, _effective_rows(covered), _effective_rows(strict), len(paired))
        tail = local_ess*min(alpha, 1-alpha)
        enough = local_ess >= settings['min_independent_rows'] and tail >= settings['min_expected_tail']
        coverage, strict_coverage = float(covered.mean()), float(strict.mean())
        status = 'ADEQUATE_DESCRIPTIVE_SUPPORT' if enough else 'INSUFFICIENT_TAIL_EVIDENCE'
        alerts = []
        if enough and coverage < alpha-settings['coverage_tolerance']:
            alerts.append('QUANTILE_UNDERCOVERAGE_REVIEW')
        if enough and strict_coverage > alpha+settings['coverage_tolerance']:
            alerts.append('QUANTILE_OVERCOVERAGE_REVIEW')
        flags.extend(alerts)
        residual = values-targets
        quantiles.append({'alpha':alpha, 'rows':len(paired), 'coverage':coverage,
                          'strict_coverage':strict_coverage,
                          'mean_pinball_loss':float(np.maximum(alpha*residual,(alpha-1)*residual).mean()),
                          'effective_rows_estimate':float(local_ess), 'expected_tail_events_estimate':float(tail),
                          'evidence_status':status, 'review_triggers':alerts})
    intervals = [r for r in selected if len(r['quantiles']) >= 2]
    interval_summary = None
    if intervals:
        bounds = [(r['quantiles'][min(r['quantiles'])], r['quantiles'][max(r['quantiles'])], r['actual']) for r in intervals]
        interval_summary = {'rows':len(bounds), 'lower_alpha':min(alphas), 'upper_alpha':max(alphas),
                            'coverage':float(np.mean([lo <= value <= hi for lo,hi,value in bounds])),
                            'mean_width':float(np.mean([hi-lo for lo,hi,_ in bounds]))}
    shift = {'status':'INSUFFICIENT_DISJOINT_WINDOWS'}
    width = settings['shift_window_rows']
    if n >= 2*width:
        before, after = actual[:width], actual[-width:]
        scale = max(1., float(before.std(ddof=1)))
        distance = float(wasserstein_distance(before, after)/scale)
        shift = {'status':'DESCRIPTIVE_ONLY', 'reference_rows':width, 'recent_rows':width,
                 'reference_mean':float(before.mean()), 'recent_mean':float(after.mean()),
                 'scaled_wasserstein_distance':distance,
                 'normalized_residual_mean_change':float(abs(error[-width:].mean()-error[:width].mean())/scale)}
        if distance > settings['shift_scale_threshold']:
            flags.append('DEMAND_DISTRIBUTION_SHIFT_REVIEW')
        if shift['normalized_residual_mean_change'] > settings['shift_scale_threshold']:
            flags.append('RESIDUAL_SHIFT_REVIEW')
    return {'method':method, 'sku_id':sku, 'location_id':location, 'horizon':horizon, 'target_basis':basis,'config_fingerprint':configuration,
            'rows':len(rows), 'nonoverlapping_rows':n, 'overlap_rows_excluded':len(rows)-n,
            'effective_rows_estimate':float(ess), 'mae':float(np.abs(error).mean()), 'bias':float(error.mean()),
            'relative_bias':relative, 'wape':float(np.abs(error).sum()/denominator) if denominator else None,
            'undefined':['WAPE_AND_RELATIVE_BIAS_ZERO_ACTUAL_TOTAL'] if not denominator else [],
            'quantiles':quantiles, 'interval':interval_summary, 'shift':shift,
            'review_triggers':sorted(set(flags)),
            'coverage_guarantee':False}


def monitor_forecasts(archives, dataset, as_of, config=None, *, reference_metadata=None, current_metadata=None):
    """Score only matured, covered, uncensored canonical recorded-sales labels.

    Invalid archives and duplicate/conflicting/invalid labels are reported and
    excluded; no input is converted to a zero. Reports contain aggregate metrics
    and IDs, never raw forecast/actual values or source rows.
    """
    settings = _settings(config)
    cutoff = timestamp(as_of)
    if not isinstance(archives, list) or len(archives) > settings['max_archives']:
        raise ValueError('MONITORING_ARCHIVE_LIMIT')
    if not isinstance(dataset, CanonicalDataset):
        raise ValueError('MONITORING_CANONICAL_DATASET_REQUIRED')
    if sum(len(dataset[t]) for t in ('demand_periods','sales_events','availability')) > settings['max_target_cells']:
        raise ValueError('MONITORING_ACTUALS_RESOURCE_LIMIT')
    reference = _metadata(reference_metadata, cutoff)
    current = _metadata(current_metadata, cutoff)
    metadata_changes = [{'field':k, 'before':reference.get(k), 'after':current.get(k),
                         'review_trigger':k.upper()+'_CHANGED'} for k in _METADATA
                        if k in reference and k in current and reference[k] != current[k]]
    metadata_missing = [k for k in _METADATA if k not in reference or k not in current]
    excluded = Counter()
    invalid_labels = Counter()
    valid_tables = {}
    # Filter malformed records before timestamp/aggregation helpers see them.
    for table in ('demand_periods', 'sales_events', 'availability'):
        valid_tables[table] = []
        for row in dataset[table]:
            issues = validate_record(table, row)
            if issues:
                invalid_labels[table] += 1
            else:
                valid_tables[table].append(row)
    valid_tables['products'] = dataset['products']
    actual_rows = demand_as_of(CanonicalDataset(tables=valid_tables), cutoff)
    actuals = defaultdict(list)
    for row in actual_rows:
        actuals[(row['sku_id'],row['location_id'],timestamp(row['period_start']))].append(row)
    groups = defaultdict(list)
    invalid_archives, seen, accepted, cells, review = [], set(), 0, 0, []
    stale = []
    for archive in archives:
        identity = archive.get('archive_id') if isinstance(archive, dict) else None
        try:
            origin, horizon = _checked_archive(archive)
            if origin > cutoff:
                raise ValueError('FORECAST_NOT_YET_ISSUED')
            if identity in seen:
                excluded['duplicate_archive'] += 1
                continue
            bundle = archive['forecast']
            cells += len(bundle['series'])*horizon*max(1,max((len(s.get('alphas',[])) for s in bundle['series']),default=1))
            if cells > settings['max_target_cells']:
                raise ValueError('MONITORING_TARGET_RESOURCE_LIMIT')
            seen.add(identity)
            accepted += 1
            for series in bundle['series']:
                if series['status'] != 'FORECAST':
                    excluded['no_forecast'] += 1
                    continue
                if (cutoff-timestamp(series['training_last_period_end'])).total_seconds()/86400 > settings['max_model_age_days']:
                    stale.append({'method':series['method'], 'sku_id':series['sku_id'], 'location_id':series['location_id'],
                                  'training_cutoff':series['training_last_period_end']})
                total, cumulative_ok = 0, True
                for step,(start,end) in enumerate(zip(series['period_starts'],series['period_ends'])):
                    if timestamp(end) > cutoff:
                        excluded['not_matured'] += 1
                        cumulative_ok = False
                        continue
                    candidates = actuals.get((series['sku_id'],series['location_id'],timestamp(start)), [])
                    if not candidates:
                        excluded['missing_or_not_yet_known_label'] += 1
                        cumulative_ok = False
                        continue
                    if len(candidates) != 1:
                        excluded['duplicate_or_conflicting_label'] += 1
                        cumulative_ok = False
                        continue
                    row = candidates[0]
                    reason = None
                    if timestamp(row['period_end']) != timestamp(end) or row['frequency'] != series['frequency']:
                        reason = 'label_period_or_frequency_mismatch'
                    elif row.get('coverage') is not True:
                        reason = 'incomplete_label'
                    elif row.get('availability_state') in ('OBSERVED_STOCKOUT','SUSPECTED_STOCKOUT'):
                        reason = 'censored_label'
                    if reason:
                        excluded[reason] += 1
                        cumulative_ok = False
                        continue
                    if row.get('availability_state') != 'OBSERVED_AVAILABLE':
                        excluded['scored_recorded_sales_with_unknown_availability'] += 1
                    actual = quanta(row['fulfilled_sales'])
                    marginal = series.get('horizon_quantiles', [])
                    quantiles = dict(zip(series['alphas'],marginal[step])) if marginal else {}
                    common = {'archive_id':identity,'target_end':timestamp(end), 'actual':actual,
                              'point':float(series['point'][step]), 'quantiles':quantiles}
                    key = (series['method'],series['sku_id'],series['location_id'],step+1,archive['config_fingerprint'])
                    groups[(*key,'marginal')].append({**common,'target_start':timestamp(start)})
                    if cumulative_ok:
                        total += actual
                        groups[(*key,'cumulative')].append({**common,'actual':total,'point':float(sum(series['point'][:step+1])),
                            'target_start':origin,'quantiles':dict(zip(series['alphas'],series['cumulative_quantiles'][step]))})
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            invalid_archives.append({'archive_id':identity,'reason':str(exc)[:200]})
    summaries = [_group_summary(key, rows, settings) for key,rows in sorted(groups.items())]
    for group in summaries:
        review.extend(group['review_triggers'])
    review.extend(r['review_trigger'] for r in metadata_changes)
    if invalid_archives or invalid_labels:
        review.append('INVALID_INPUT_REVIEW')
    if not summaries:
        review.append('NO_SCORABLE_MATURED_EVIDENCE')
    # Review age for the latest archived model per series, not every old archive.
    latest = {}
    for item in stale:
        key = (item['method'],item['sku_id'],item['location_id'])
        latest[key] = max(timestamp(item['training_cutoff']),latest.get(key,timestamp('1900-01-01')))
    fresh_keys = {(s['method'],s['sku_id'],s['location_id']) for a in archives if isinstance(a,dict)
                  and a.get('archive_id') in seen for s in a.get('forecast',{}).get('series',[])
                  if s.get('status') == 'FORECAST' and timestamp(s['training_last_period_end']) >= cutoff-__import__('datetime').timedelta(days=settings['max_model_age_days'])}
    stale_latest = [{'method':k[0],'sku_id':k[1],'location_id':k[2],'training_cutoff':v.isoformat()}
                    for k,v in sorted(latest.items()) if k not in fresh_keys]
    if stale_latest:
        review.append('MODEL_TRAINING_AGE_REVIEW')
    result = {'schema_version':'1.0','as_of':cutoff.isoformat(),'config':settings,
              'dataset_id':dataset.run_id,'accepted_archives':accepted,
              'invalid_archives':invalid_archives,'invalid_label_rows':dict(invalid_labels),
              'excluded':dict(excluded),'groups':summaries,'metadata_changes':metadata_changes,
              'metadata_not_established':metadata_missing,'stale_models':stale_latest,
              'review_triggers':sorted(set(review)), 'automatic_model_promotion':False,
              'basis':'covered recorded sales excluding observed/suspected stockouts',
              'evidence_scope':'DESCRIPTIVE_MONITORING_NOT_CALIBRATION_OR_SERVICE_GUARANTEE',
              'notes':['Nonoverlapping target windows are retained before descriptive autocorrelation ESS estimation.',
                       'ESS is heuristic, capped at observed rows; it cannot establish independence or arbitrary-shift coverage.',
                       'For discrete targets, nominal alpha may lie between strict and non-strict coverage.',
                       'Unknown availability supports recorded-sales monitoring only, not uncensored demand recovery.',
                       'Content hashes bind configuration and metadata, not independently attested wall-clock provenance.']}
    result['report_id'] = _digest(result)
    return serialize(result)
