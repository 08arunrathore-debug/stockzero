"""Weighted isotonic reconciliation of nonnegative cumulative quantiles.

For the same product and forecast origin, cumulative demand cannot decrease
when its horizon grows. Separately fitted direct models can violate this
constraint. The projection here restores that physical ordering and preserves
ordering across probability levels; it does not establish calibration or
improve future forecast loss by itself.
"""
from collections.abc import Mapping
from numbers import Integral, Real
from decimal import Decimal,localcontext

import numpy as np


def _horizons(forecasts):
    if not isinstance(forecasts, Mapping) or not forecasts:
        raise ValueError('forecasts must be a nonempty mapping of positive integer horizons')
    for horizon in forecasts:
        if (isinstance(horizon, (bool, np.bool_))
                or not isinstance(horizon, Integral) or horizon < 1):
            raise ValueError('Forecast horizons must be positive integers')
    return sorted(forecasts)


def _weights(weights, horizons):
    if weights is None:
        return np.ones(len(horizons), dtype=np.longdouble)
    if not isinstance(weights, Mapping) or set(weights) != set(horizons):
        raise ValueError('weights must map every forecast horizon, with no extra horizons')
    result = []
    for horizon in horizons:
        value = weights[horizon]
        if isinstance(value, (bool, np.bool_)) or not isinstance(value, Real):
            raise ValueError('Horizon weights must be finite positive numbers')
        try:
            value = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('Horizon weights must be finite positive numbers') from exc
        if not np.isfinite(value) or value <= 0:
            raise ValueError('Horizon weights must be finite positive numbers')
        result.append(value)
    # Retain original finite weights; portable Decimal pooling below avoids
    # relying on platform-specific longdouble product/exponent range.
    return np.asarray(result, dtype=np.longdouble)


def _pava(values, weights):
    """Project one increasing-horizon sequence onto the increasing cone."""
    # Windows longdouble has float64 range. Decimal avoids overflow in both
    # pooled mass and weighted products without underflowing extreme ratios.
    levels = []
    masses = []
    lengths = []
    for value, weight in zip(values, weights):
        levels.append(Decimal.from_float(float(value)))
        masses.append(Decimal.from_float(float(weight)))
        lengths.append(1)
        while len(levels) > 1 and levels[-2] > levels[-1]:
            with localcontext() as context:
                context.prec=80
                mass = masses[-2] + masses[-1]
                level = (levels[-2] * masses[-2] + levels[-1] * masses[-1]) / mass
            length = lengths[-2] + lengths[-1]
            levels[-2:] = [level]
            masses[-2:] = [mass]
            lengths[-2:] = [length]
    return np.repeat(np.asarray(levels, dtype=float), lengths)


def reconcile_cumulative_quantiles(forecasts, weights=None):
    """Return a nonmutating weighted least-squares horizon projection.

    ``forecasts`` maps positive integer horizons to equally shaped 2D arrays
    of product/origin rows by increasing probability levels. Arrays must be
    finite, nonnegative and nondecreasing across probability columns.
    Optional ``weights`` maps exactly the same horizons to positive finite
    scalars; each horizon weight is shared by every row and probability.

    Pool-adjacent-violators solves the weighted least-squares problem along
    each horizon sequence independently. Using the same weights at every
    probability makes the isotonic operator order-preserving, retaining the
    probability ordering of the inputs. Both resulting orderings are checked
    before returning. Weights describe the chosen projection geometry; they
    are not automatically estimates of predictive certainty.
    """
    horizons = _horizons(forecasts)
    mass = _weights(weights, horizons)
    arrays = []
    shape = None
    for horizon in horizons:
        try:
            values = np.asarray(forecasts[horizon], dtype=float)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('Forecasts must be numeric 2D arrays') from exc
        if values.ndim != 2 or 0 in values.shape:
            raise ValueError('Forecast arrays must be nonempty and two-dimensional')
        if shape is None:
            shape = values.shape
        if values.shape != shape:
            raise ValueError('Every horizon must have the same forecast array shape')
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError('Forecast quantiles must be finite and nonnegative')
        if (np.diff(values, axis=1) < 0).any():
            raise ValueError('Forecast quantiles must be nondecreasing across probabilities')
        arrays.append(values.copy())
    raw = np.stack(arrays)
    raw_violations = int((np.diff(raw, axis=0) < 0).sum())
    projected = raw.copy()
    for row in range(shape[0]):
        for probability in range(shape[1]):
            projected[:, row, probability] = _pava(raw[:, row, probability], mass)
    if (not np.isfinite(projected).all() or (projected < 0).any()
            or (np.diff(projected, axis=0) < 0).any()
            or (np.diff(projected, axis=2) < 0).any()):
        raise ValueError('Reconciliation failed to produce finite ordered cumulative quantiles')
    adjustment = np.abs(projected - raw)
    return ({int(horizon): projected[index].copy() for index, horizon in enumerate(horizons)}, {
        'raw_violations': raw_violations,
        'checked_adjacent_horizon_cells': int(max(0, len(horizons) - 1) * np.prod(shape)),
        'changed_cell_count': int(np.count_nonzero(adjustment)),
        'max_absolute_adjustment': float(adjustment.max()),
        'method': 'weighted least-squares isotonic projection across cumulative horizons (PAVA)',
        'weights': {int(horizon): float(mass[index]) for index, horizon in enumerate(horizons)},
        'note': 'Restores cumulative-horizon coherence only. Reconciled quantiles need fresh chronological calibration and evaluation; lower future cost or requested service coverage is not guaranteed.',
    })
