"""Coverage summaries that distinguish censored sales from known demand.

A supplied stockout flag means recorded sales are a lower bound on demand.
Counting those observations as successful forecasts can inflate measured
coverage. Synthetic uncensored truth, when supplied by the caller, permits
scoring those same origins without treating recorded sales as demand.
"""
from numbers import Real

import numpy as np


def _nonnegative(value, name):
    if (isinstance(value, (bool, np.bool_)) or not isinstance(value, Real)
            or not np.isfinite(value) or value < 0):
        raise ValueError(f'{name} must be a finite nonnegative number')
    return float(value)


def _flag(value):
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, Real) and np.isfinite(value) and value in (0, 1):
        return bool(value)
    raise ValueError('contains_censored_sales must be an explicit boolean or 0/1')


def cumulative_coverage(rows, has_uncensored_truth=False, target_key='model_target'):
    """Score inclusive coverage on all origins and uncensored origins.

    Rows contain ``actual``, the selected target key, and an explicit
    ``contains_censored_sales`` flag. The caller must establish that ``actual``
    is uncensored truth before setting ``has_uncensored_truth=True``. Otherwise
    the primary estimate excludes every cumulative block containing censored
    sales. This estimate is coverage among observed uncensored blocks, not
    coverage of all latent demand or a replenishment fill rate.
    """
    if not isinstance(has_uncensored_truth, (bool, np.bool_)):
        raise ValueError('has_uncensored_truth must be an explicit boolean')
    if not isinstance(target_key, str) or not target_key:
        raise ValueError('target_key must be a nonempty string')
    total = covered = uncensored = uncensored_covered = 0
    for row in rows:
        try:
            actual = _nonnegative(row['actual'], 'actual')
            target = _nonnegative(row[target_key], target_key)
            censored = _flag(row['contains_censored_sales'])
        except (KeyError, TypeError) as exc:
            raise ValueError('Coverage rows require actual, target, and contains_censored_sales') from exc
        total += 1
        success = actual <= target
        covered += success
        if not censored:
            uncensored += 1
            uncensored_covered += success

    all_basis = 'uncensored true demand' if has_uncensored_truth else 'observed sales; censored sales may understate demand'
    all_origins = {'origins': total, 'covered': covered,
                   'coverage': covered / total if total else None, 'basis': all_basis}
    uncensored_origins = {'origins': uncensored, 'covered': uncensored_covered,
                          'coverage': uncensored_covered / uncensored if uncensored else None,
                          'basis': 'uncensored true demand on unflagged blocks' if has_uncensored_truth else 'observed sales on blocks without reported censoring'}
    primary = all_origins if has_uncensored_truth else uncensored_origins
    return {
        'all_origin_observed_or_truth': all_origins,
        'uncensored_only': uncensored_origins,
        'excluded_censored_origins': total - uncensored,
        'primary_coverage': primary['coverage'],
        'primary_origins': primary['origins'],
        'primary_covered': primary['covered'],
        'primary_basis': primary['basis'],
        'has_uncensored_truth': bool(has_uncensored_truth),
        'note': 'Inclusive cumulative-demand coverage; overlapping origins are not independent. Coverage is not fill rate. Unflagged sales can still contain unrecorded lost demand.',
    }
