"""Direct cumulative-demand labels and a transparent empirical comparator.

All inputs must be consecutive weeks in calendar order. Callers must slice
history strictly before the forecast origin before calling the empirical
policy. Never remove a censored week first: that would join nonconsecutive
weeks into a fictitious demand path.

The historical comparator uses complete consecutive H-week sums. It preserves
dependence *within* each historical path, rather than assuming normal demand,
median equals mean, or square-root-of-time scaling. Overlapping paths are not
independent, and a historical ECDF is not guaranteed to predict a changing
demand distribution. Observed sales cannot reveal unrecorded lost demand.

See Bruzda, "Multistep quantile forecasts for supply chain and logistics
operations" (2018), https://doi.org/10.1007/s10100-018-0591-2, equations 1-5.
The critical ratio minimizes single-period linear under/overstock loss; it is
not a proof of optimality for a multi-period inventory simulation.
"""

from numbers import Integral, Real

import numpy as np


def _positive_integer(value, name):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, Integral) or value < 1:
        raise ValueError(f'{name} must be a positive integer')
    return int(value)


def _ratio(value):
    if (isinstance(value, (bool, np.bool_)) or not isinstance(value, Real)
            or not np.isfinite(value) or not 0 <= value <= 1):
        raise ValueError('critical_ratio must be one finite number between 0 and 1')
    return float(value)


def _history(values, censored):
    try:
        history = np.asarray(values, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError('Demand history must be a one-dimensional numeric sequence') from exc
    if history.ndim != 1:
        raise ValueError('Demand history must be a one-dimensional numeric sequence')
    if np.isinf(history).any() or (history[np.isfinite(history)] < 0).any():
        raise ValueError('Demand history must be nonnegative and finite, or NaN for missing/censored weeks')
    history = history.copy()
    if censored is not None:
        flags = np.asarray(censored)
        if flags.ndim != 1 or flags.shape != history.shape:
            raise ValueError('Censoring flags must match the one-dimensional demand history')
        if flags.dtype.kind not in 'bifu' or not np.isfinite(flags).all() or not np.isin(flags, [0, 1]).all():
            raise ValueError('Censoring flags must be explicit booleans or 0/1 values')
        history[flags.astype(bool)] = np.nan
    return history


def direct_sum_targets(values, horizon, *, censored=None):
    """Return the sum at origin i of weeks i through i+H-1, aligned to i.

    The last H-1 labels are NaN, as are labels containing any missing or
    censored week. Build these labels from the fit-cutoff slice, not the full
    data followed by an origin-only filter: a label must be fully observed
    by the model fit time. Features at i must use only weeks strictly before i.
    """
    horizon = _positive_integer(horizon, 'horizon')
    history = _history(values, censored)
    result = np.full(len(history), np.nan, dtype=float)
    if len(history) < horizon:
        return result
    windows = np.lib.stride_tricks.sliding_window_view(history, horizon)
    complete = np.isfinite(windows).all(axis=1)
    with np.errstate(over='ignore', invalid='ignore'):
        sums = windows.sum(axis=1)
    if not np.isfinite(sums[complete]).all():
        raise ValueError('Cumulative demand exceeds the finite numeric range')
    result[:len(windows)] = np.where(complete, sums, np.nan)
    return result


def _lookback(values, horizon, censored, lookback_weeks):
    horizon = _positive_integer(horizon, 'horizon')
    history = _history(values, censored)
    if lookback_weeks is not None:
        lookback_weeks = _positive_integer(lookback_weeks, 'lookback_weeks')
        history = history[-lookback_weeks:]
    labels = direct_sum_targets(history, horizon)
    return history, labels


def historical_cumulative_samples(values, horizon, *, censored=None, lookback_weeks=52):
    """Return all complete rolling H-week sums within the past lookback.

    No imputation or compression of missing/censored weeks is performed.
    These overlapping observations must not be treated as independent draws.
    """
    _, labels = _lookback(values, horizon, censored, lookback_weeks)
    return labels[np.isfinite(labels)]


def empirical_cumulative_policy(values, horizon, critical_ratio, *, censored=None, lookback_weeks=52):
    """Estimate a direct cumulative quantile, accompanied by support diagnostics.

    The inverse empirical CDF is a minimizer of the empirical linear
    newsvendor loss. Linear interpolation between order statistics generally
    is not. With a zero shortage cost (ratio 0), choose target 0; with zero
    excess cost (ratio 1), choose the largest observed complete-block sum.

    If no complete block exists, target is None: there is no fabricated
    normal or scaled-weekly fallback. A single block still defines an ECDF,
    but the metadata explicitly warns that its uncertainty is unsupported.
    No finite-history method here claims reliable extreme-tail coverage.
    """
    ratio = _ratio(critical_ratio)
    horizon = _positive_integer(horizon, 'horizon')
    history, labels = _lookback(values, horizon, censored, lookback_weeks)
    starts = np.flatnonzero(np.isfinite(labels))
    samples = labels[starts]
    # Equal-length intervals: choosing the earliest next complete interval
    # yields the maximum number of nonoverlapping complete observed paths.
    disjoint = 0
    next_start = 0
    for start in starts:
        if start >= next_start:
            disjoint += 1
            next_start = int(start) + horizon
    warnings = [
        'Historical sales may understate demand; excluding censored blocks does not reconstruct lost demand.',
        'Historical cumulative demand may not represent the future when demand changes.',
    ]
    if len(samples) > disjoint:
        warnings.append('Rolling windows overlap; their count is not an independent sample size.')
    nominal_tail = float(disjoint * min(ratio, 1 - ratio))
    if not len(samples):
        target = None
        status = 'insufficient_history'
        warnings.append('No complete uncensored historical protection-period block; no automatic target is available.')
    else:
        ordered = np.sort(samples)
        index = max(0, int(np.ceil(ratio * len(ordered))) - 1)
        target = 0.0 if ratio == 0 else float(ordered[index])
        status = 'empirical_estimate'
        if disjoint < 10:
            warnings.append('Fewer than 10 nonoverlapping historical blocks; the estimate has limited support.')
        if nominal_tail < 1:
            warnings.append('The requested tail has fewer than one nominal observation among nonoverlapping blocks; extreme-quantile coverage is not established.')
    return {
        'target': target,
        'status': status,
        'critical_ratio': ratio,
        'horizon_weeks': horizon,
        'history_weeks': len(history),
        'complete_windows': int(len(samples)),
        'nonoverlapping_windows': disjoint,
        'censored_or_missing_weeks': int(np.isnan(history).sum()),
        'nominal_tail_observations': nominal_tail,
        'warnings': warnings,
    }
