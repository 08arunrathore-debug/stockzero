import unittest

import numpy as np
import pandas as pd

from causal_model_scaling import CausalScaledRegressor, LOG_SCALE_COLUMN, QUANTITY_FEATURES, SCALE_COLUMN


class RecordingModel:
    def __init__(self, prediction=None):
        self.prediction = prediction
        self.fit_frame = self.fit_target = self.predict_frame = None

    def fit(self, frame, target, **kwargs):
        self.fit_frame = frame.copy(deep=True)
        self.fit_target = target.copy(deep=True)
        self.fit_kwargs = kwargs
        return self

    def predict(self, frame, **kwargs):
        self.predict_frame = frame.copy(deep=True)
        self.predict_kwargs = kwargs
        if self.prediction is not None:
            return self.prediction
        return np.repeat(frame[['lag_1']].to_numpy(), 3, axis=1)


class CausalScaledRegressorTests(unittest.TestCase):
    def setUp(self):
        self.features = ['sku', 'lag_1', 'ma_4w', 'std_12w', 'raw_lag_1',
                         'raw_ma_4w', 'raw_ma_12w', 'Unit_Cost',
                         'lag_1_missing', 'censored_count_4w', 'week_of_year']
        self.frame = pd.DataFrame({
            'sku': ['small', 'large'], 'lag_1': [20., 200.], 'ma_4w': [10., 100.],
            'std_12w': [5., 50.], 'raw_lag_1': [0., 200.],
            'raw_ma_4w': [8., 80.], 'raw_ma_12w': [9., 90.],
            'Unit_Cost': [3., 4.], 'lag_1_missing': [1, 0],
            'censored_count_4w': [2, 0], 'week_of_year': [12, 12],
            SCALE_COLUMN: [10., 100.],
        }, index=[7, 3])
        self.target = pd.Series([30., 300.], index=self.frame.index, name='demand')

    def test_positive_row_scaling_restores_quantiles_without_cap(self):
        base = RecordingModel(np.array([[1., 2., 20.], [1., 2., 20.]]))
        model = CausalScaledRegressor(base, self.features)
        self.assertIs(model.fit(self.frame, self.target), model)
        np.testing.assert_allclose(base.fit_target, [3., 3.])
        np.testing.assert_allclose(base.fit_frame.lag_1, [2., 2.])
        np.testing.assert_allclose(base.fit_frame.ma_4w, [1., 1.])
        np.testing.assert_allclose(base.fit_frame.std_12w, [.5, .5])
        np.testing.assert_allclose(model.predict(self.frame), [[10., 20., 200.], [100., 200., 2000.]])
        self.assertEqual(model.input_features, [*self.features, SCALE_COLUMN])
        self.assertNotIn(SCALE_COLUMN, base.fit_frame)
        np.testing.assert_allclose(base.fit_frame[LOG_SCALE_COLUMN], np.log1p([10., 100.]))

    def test_flags_calendar_costs_and_sku_are_unchanged(self):
        base = RecordingModel()
        model = CausalScaledRegressor(base, self.features).fit(self.frame, self.target)
        for column in ('sku', 'Unit_Cost', 'lag_1_missing', 'censored_count_4w', 'week_of_year'):
            pd.testing.assert_series_equal(base.fit_frame[column], self.frame[column])
        np.testing.assert_allclose(base.fit_frame.raw_lag_1, [0., 2.])
        np.testing.assert_allclose(base.fit_frame.raw_ma_4w, [.8, .8])
        np.testing.assert_allclose(base.fit_frame.raw_ma_12w, [.9, .9])
        self.assertIsNotNone(model)

    def test_all_lag_and_rolling_quantity_features_use_the_same_row_scale(self):
        features = ['sku', *sorted(QUANTITY_FEATURES)]
        frame = pd.DataFrame({column: [5., 50.] for column in QUANTITY_FEATURES})
        frame['sku'] = ['A', 'B']
        frame[SCALE_COLUMN] = [5., 50.]
        base = RecordingModel()
        CausalScaledRegressor(base, features).fit(frame, [10., 100.])
        np.testing.assert_allclose(base.fit_frame[sorted(QUANTITY_FEATURES)], 1.)
        np.testing.assert_allclose(base.fit_target, 2.)

    def test_known_origin_scale_is_not_inferred_from_batch_or_future(self):
        base = RecordingModel()
        model = CausalScaledRegressor(base, self.features).fit(self.frame, self.target)
        first = self.frame.iloc[[0]].assign(future_demand=10.)
        expected = model.predict(first)
        seen = base.predict_frame.copy(deep=True)
        # Neither unrelated future metadata nor the other SKU's later scale
        # can alter the transform of this origin's already supplied scale.
        changed = self.frame.assign(future_demand=[1e12, 1e15])
        changed.loc[3, SCALE_COLUMN] = 1e9
        actual = model.predict(changed)
        np.testing.assert_allclose(actual[[0]], expected)
        pd.testing.assert_frame_equal(base.predict_frame.iloc[[0]], seen)

    def test_zero_or_all_censored_history_supplied_scale_one_stays_finite(self):
        frame = self.frame.copy()
        quantities = ['lag_1', 'ma_4w', 'std_12w', 'raw_lag_1', 'raw_ma_4w', 'raw_ma_12w']
        frame[quantities] = 0.
        frame[SCALE_COLUMN] = 1.
        base = RecordingModel()
        model = CausalScaledRegressor(base, self.features).fit(frame, self.target * 0)
        np.testing.assert_allclose(model.predict(frame), np.zeros((2, 3)))
        np.testing.assert_allclose(base.fit_frame[LOG_SCALE_COLUMN], np.log(2.))

    def test_inputs_targets_and_feature_list_are_not_mutated(self):
        frame = self.frame.copy(deep=True)
        target = self.target.copy(deep=True)
        original_features = self.features.copy()
        base = RecordingModel()
        model = CausalScaledRegressor(base, self.features)
        self.features.append('extra_caller_feature')
        model.fit(frame, target)
        model.predict(frame)
        pd.testing.assert_frame_equal(frame, self.frame)
        pd.testing.assert_series_equal(target, self.target)
        self.assertEqual(model.features, original_features)

    def test_prediction_and_fit_keywords_are_forwarded(self):
        base = RecordingModel()
        model = CausalScaledRegressor(base, self.features)
        model.fit(self.frame, self.target, fit_option='kept')
        model.predict(self.frame, output_type='quantiles', alphas=[.1, .5, .99])
        self.assertEqual(base.fit_kwargs, {'fit_option': 'kept'})
        self.assertEqual(base.predict_kwargs, {'output_type': 'quantiles', 'alphas': [.1, .5, .99]})

    def test_unfitted_invalid_scales_and_missing_columns_are_rejected(self):
        model = CausalScaledRegressor(RecordingModel(), self.features)
        with self.assertRaisesRegex(ValueError, 'fitted'):
            model.predict(self.frame)
        for value in (0, -1, np.nan, np.inf, -np.inf, 'bad'):
            frame = self.frame.copy()
            frame[SCALE_COLUMN] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'scales'):
                model.fit(frame, self.target)
        with self.assertRaisesRegex(ValueError, 'scales'):
            model.fit(self.frame.assign(**{SCALE_COLUMN: True}), self.target)
        with self.assertRaisesRegex(ValueError, 'missing required'):
            model.fit(self.frame.drop(columns=SCALE_COLUMN), self.target)

    def test_targets_must_be_finite_and_indices_aligned(self):
        for target in (self.target.iloc[::-1], pd.Series([1., 2.]),
                       [1.], [[1.], [2.]], [1., np.inf], [np.nan, 1.]):
            with self.subTest(target=repr(target)), self.assertRaises(ValueError):
                CausalScaledRegressor(RecordingModel(), self.features).fit(self.frame, target)
        base = RecordingModel()
        CausalScaledRegressor(base, self.features).fit(self.frame, [30., 300.])
        self.assertTrue(base.fit_target.index.equals(self.frame.index))

    def test_invalid_feature_values_and_numeric_overflow_are_rejected(self):
        for value in (np.nan, np.inf, 'bad'):
            frame = self.frame.copy()
            frame['lag_1'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                CausalScaledRegressor(RecordingModel(), self.features).fit(frame, self.target)
        frame = self.frame.copy()
        frame[SCALE_COLUMN] = 1e-300
        frame['lag_1'] = 1e300
        with self.assertRaisesRegex(ValueError, 'Scaled demand feature'):
            CausalScaledRegressor(RecordingModel(), self.features).fit(frame, self.target)

    def test_output_rank_is_preserved_and_wrong_rows_rejected(self):
        for shape in ((2,), (2, 3), (2, 2, 3)):
            values = np.ones(shape)
            model = CausalScaledRegressor(RecordingModel(values), self.features).fit(self.frame, self.target)
            result = model.predict(self.frame)
            self.assertEqual(result.shape, shape)
            self.assertEqual(result.flat[0], 10.)
            self.assertEqual(result[-1].flat[0] if result.ndim > 1 else result[-1], 100.)
        for values in (np.ones((1, 3)), np.ones((3, 3)), np.array(2.)):
            model = CausalScaledRegressor(RecordingModel(values), self.features).fit(self.frame, self.target)
            with self.assertRaisesRegex(ValueError, 'prediction rows'):
                model.predict(self.frame)

    def test_base_prediction_errors_and_nonfinite_values_are_not_hidden(self):
        class ErrorModel(RecordingModel):
            def predict(self, frame, **kwargs):
                raise RuntimeError('base model failed')
        model = CausalScaledRegressor(ErrorModel(), self.features).fit(self.frame, self.target)
        with self.assertRaisesRegex(RuntimeError, 'base model failed'):
            model.predict(self.frame)
        model = CausalScaledRegressor(RecordingModel(np.array([[1., np.nan], [2., np.inf]])), self.features).fit(self.frame, self.target)
        predictions = model.predict(self.frame)
        self.assertTrue(np.isnan(predictions[0, 1]))
        self.assertTrue(np.isinf(predictions[1, 1]))


if __name__ == '__main__':
    unittest.main()
