import unittest

from coverage_diagnostics import cumulative_coverage


class CoverageDiagnosticsTests(unittest.TestCase):
    def test_censored_sales_cannot_inflate_primary_coverage(self):
        rows = [
            {'actual': 0., 'model_target': 1., 'contains_censored_sales': True},
            {'actual': 10., 'model_target': 5., 'contains_censored_sales': False},
        ]
        result = cumulative_coverage(rows)
        self.assertEqual(result['all_origin_observed_or_truth']['coverage'], .5)
        self.assertEqual(result['uncensored_only']['coverage'], 0.)
        self.assertEqual(result['primary_coverage'], 0.)
        self.assertEqual(result['primary_origins'], 1)
        self.assertEqual(result['excluded_censored_origins'], 1)
        self.assertIn('without reported censoring', result['primary_basis'])

    def test_true_demand_retains_flagged_origins(self):
        rows = [
            {'actual': 10., 'model_target': 10., 'contains_censored_sales': True},
            {'actual': 5., 'model_target': 4., 'contains_censored_sales': False},
        ]
        result = cumulative_coverage(rows, has_uncensored_truth=True)
        self.assertEqual(result['primary_coverage'], .5)
        self.assertEqual(result['primary_origins'], 2)
        self.assertEqual(result['primary_covered'], 1)
        self.assertEqual(result['uncensored_only']['coverage'], 0.)
        self.assertEqual(result['primary_basis'], 'uncensored true demand')

    def test_no_eligible_blocks_has_no_fabricated_percentage(self):
        empty = cumulative_coverage([])
        self.assertIsNone(empty['primary_coverage'])
        self.assertEqual(empty['primary_origins'], 0)
        censored = cumulative_coverage([
            {'actual': 0., 'model_target': 1., 'contains_censored_sales': True}])
        self.assertIsNone(censored['primary_coverage'])
        self.assertEqual(censored['all_origin_observed_or_truth']['coverage'], 1.)

    def test_custom_target_and_equality_are_supported(self):
        result = cumulative_coverage([
            {'actual': 3, 'selected': 3, 'contains_censored_sales': 0}], target_key='selected')
        self.assertEqual(result['primary_coverage'], 1.)

    def test_invalid_values_and_missing_fields_are_rejected(self):
        valid = {'actual': 3., 'model_target': 4., 'contains_censored_sales': False}
        for field in ('actual', 'model_target'):
            for value in (float('nan'), float('inf'), -1, True, '4', None):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    cumulative_coverage([dict(valid, **{field: value})])
        for value in (None, 'false', 2, float('nan')):
            with self.subTest(flag=value), self.assertRaises(ValueError):
                cumulative_coverage([dict(valid, contains_censored_sales=value)])
        for field in valid:
            row = valid.copy()
            del row[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                cumulative_coverage([row])
        with self.assertRaises(ValueError):
            cumulative_coverage([valid], has_uncensored_truth='true')


if __name__ == '__main__':
    unittest.main()
