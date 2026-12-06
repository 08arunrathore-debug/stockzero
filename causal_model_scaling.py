"""Item-scale preprocessing for an otherwise unchanged demand regressor.

The caller must construct ``history_scale_52w`` from observations available
strictly before each forecast origin. This wrapper never estimates scales
from labels, a prediction batch, or future observations. With a known positive
scale s, Q(Y | X) = s * Q(Y / s | X); the transformation does not cap demand
or establish calibration. A cumulative-demand model uses the same weekly
scale for its complete cumulative label.

Item-dependent input/output scaling is motivated by Salinas et al., DeepAR,
section 4.3: https://doi.org/10.1016/j.ijforecast.2019.07.001. Its benefit for
this particular regressor must still be established chronologically.
"""

import numpy as np
import pandas as pd


SCALE_COLUMN = 'history_scale_52w'
LOG_SCALE_COLUMN = 'log_history_scale'
QUANTITY_FEATURES = frozenset([
    *(f'lag_{lag}' for lag in (1, 2, 4, 8, 12, 52)),
    'ma_4w', 'ma_12w', 'std_12w',
    'raw_lag_1', 'raw_ma_4w', 'raw_ma_12w',
])


class CausalScaledRegressor:
    """Divide causal demand features/labels by each row's supplied scale.

    ``features`` lists the engine's original model features. Call fit/predict
    with those columns plus ``input_features``' final scale metadata column.
    The underlying model receives the original features and an explicit
    log-scale feature, never the untransformed scale metadata.
    """

    def __init__(self, base_model, features):
        self.base_model = base_model
        self.features = list(features)
        if (not self.features or len(self.features) != len(set(self.features))
                or SCALE_COLUMN in self.features or LOG_SCALE_COLUMN in self.features):
            raise ValueError('Features must be unique and exclude reserved scale columns')
        self.input_features = [*self.features, SCALE_COLUMN]
        self.base_features = [*self.features, LOG_SCALE_COLUMN]
        self._is_fitted = False

    def _transform(self, frame):
        if not isinstance(frame, pd.DataFrame):
            raise ValueError('Scaled model inputs must be a pandas DataFrame')
        if not frame.columns.is_unique:
            raise ValueError('Scaled model inputs must have unique column names')
        missing = [column for column in self.input_features if column not in frame.columns]
        if missing:
            raise ValueError(f'Scaled model inputs are missing required columns: {missing}')
        scale_column = frame[SCALE_COLUMN]
        if pd.api.types.is_bool_dtype(scale_column.dtype):
            raise ValueError('History scales must be finite positive numbers')
        try:
            scales = scale_column.to_numpy(dtype=float, copy=True)
        except (TypeError, ValueError) as exc:
            raise ValueError('History scales must be finite positive numbers') from exc
        if not np.isfinite(scales).all() or (scales <= 0).any():
            raise ValueError('History scales must be finite positive numbers')
        transformed = frame.loc[:, self.features].copy(deep=True)
        for column in QUANTITY_FEATURES.intersection(self.features):
            try:
                values = transformed[column].to_numpy(dtype=float)
            except (TypeError, ValueError) as exc:
                raise ValueError(f'Demand feature {column} must be finite numeric values') from exc
            with np.errstate(over='ignore', invalid='ignore', divide='ignore'):
                normalized = values / scales
            if not np.isfinite(normalized).all():
                raise ValueError(f'Scaled demand feature {column} must be finite')
            transformed[column] = normalized
        transformed[LOG_SCALE_COLUMN] = np.log1p(scales)
        return transformed, scales

    def fit(self, frame, target, **kwargs):
        self._is_fitted = False
        transformed, scales = self._transform(frame)
        if isinstance(target, (pd.Series, pd.DataFrame)) and not target.index.equals(frame.index):
            raise ValueError('Target index must align exactly with the input row index')
        try:
            values = np.asarray(target, dtype=float)
        except (TypeError, ValueError) as exc:
            raise ValueError('Targets must be a finite one-dimensional numeric sequence') from exc
        if values.ndim != 1 or len(values) != len(frame) or not np.isfinite(values).all():
            raise ValueError('Targets must be finite, one-dimensional, and match the input rows')
        with np.errstate(over='ignore', invalid='ignore', divide='ignore'):
            normalized = values / scales
        if not np.isfinite(normalized).all():
            raise ValueError('Scaled targets exceed the finite numeric range')
        # Retaining a Series index makes accidental positional realignment
        # observable to both the underlying estimator and test doubles.
        normalized = pd.Series(normalized, index=frame.index,
                               name=getattr(target, 'name', None))
        self.base_model.fit(transformed, normalized, **kwargs)
        self._is_fitted = True
        return self

    def predict(self, frame, **kwargs):
        if not self._is_fitted:
            raise ValueError('Scaled regressor must be fitted before prediction')
        transformed, scales = self._transform(frame)
        predictions = np.asarray(self.base_model.predict(transformed, **kwargs), dtype=float)
        if predictions.ndim == 0 or predictions.shape[0] != len(frame):
            raise ValueError('Base model prediction rows do not match the input rows')
        # Preserve rank: an invalid 1-D/3-D quantile result must not become a
        # plausible 2-D result through broadcasting. The engine validates the
        # exact quantile shape, finite values and monotonicity afterward.
        shape = (len(scales),) + (1,) * (predictions.ndim - 1)
        with np.errstate(over='ignore', invalid='ignore'):
            return predictions * scales.reshape(shape)
