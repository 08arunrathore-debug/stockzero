from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import numpy as np

from stockzero.forecasting import forecast
from tools.prepare_freshretail_completion import prepare, normalized_sales_quanta
from tools.validate_independent_policy import (BEGIN, HISTORY, freeze_protocol, generate_path,
                                                make_dataset, policy_settings, protocol, public_quantity, check_implementation,
                                                run_policies, simulation_settings, wilson_interval)
from datetime import timedelta


class IndependentPolicyValidationTests(unittest.TestCase):
    def test_frozen_protocol_cannot_be_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            spec = protocol('smoke')
            before = freeze_protocol(folder, spec)
            self.assertEqual(freeze_protocol(folder, spec), before)
            changed = deepcopy(spec)
            changed['generator_seed'] += 1
            with self.assertRaisesRegex(ValueError, 'FROZEN_PROTOCOL_CHANGED'):
                freeze_protocol(folder, changed)

    def test_implementation_changes_invalidate_frozen_protocol(self):
        from unittest.mock import patch
        specification=protocol('smoke')
        check_implementation(specification)
        altered=deepcopy(specification['implementation'])
        altered['code_sha256']['stockzero/simulation.py']='changed'
        with patch('tools.validate_independent_policy.implementation_signature',return_value=altered):
            with self.assertRaisesRegex(ValueError,'FROZEN_IMPLEMENTATION_CHANGED'):
                check_implementation(specification)

    def test_final_ground_truth_does_not_enter_forecast(self):
        values = generate_path('stable', 1)
        changed = values.copy()
        changed[HISTORY:] = 999999
        left = make_dataset(values)
        right = make_dataset(changed)
        self.assertEqual(left.to_dict(), right.to_dict())
        origin = BEGIN+timedelta(weeks=HISTORY)
        self.assertEqual(forecast(left, 4, {'method': 'mean4'}, origin).series,
                         forecast(right, 4, {'method': 'mean4'}, origin).series)

    def test_streams_are_reproducible_and_disjoint(self):
        left = generate_path('persistent', 3, stream=1)
        self.assertTrue(np.array_equal(left, generate_path('persistent', 3, stream=1)))
        self.assertFalse(np.array_equal(left, generate_path('persistent', 3, stream=2)))
        self.assertFalse(np.array_equal(left, generate_path('persistent', 4, stream=1)))

    def test_cost_aware_baseline_matches_policy_assumptions(self):
        spec = protocol('smoke')
        self.assertEqual(spec['policy_methods'], ['empirical', 'mean4'])
        self.assertEqual(spec['policy'], policy_settings())
        self.assertEqual(spec['simulation'], simulation_settings())
        costs = spec['simulation']['costs']['item|store']
        self.assertAlmostEqual(float(costs['shortage_penalty']) /
                               (float(costs['shortage_penalty'])+float(costs['holding_per_period'])),
                               spec['policy']['service_target'])
        self.assertGreaterEqual(spec['public']['cohort_start'], 10)
        indices = spec['public']['origins_day_indices']
        self.assertTrue(all(b-a >= spec['public']['horizon'] for a, b in zip(indices, indices[1:])))

    def test_independent_replication_count_does_not_claim_public_iid(self):
        spec = protocol('full')
        self.assertGreaterEqual(spec['tail_replicates']['stable']*.01, 20)
        self.assertLess(spec['tail_replicates']['intermittent']*.01, 20)
        low, high = wilson_interval(90, 100)
        self.assertLess(low, .9)
        self.assertGreater(high, .9)
        self.assertIn('no binomial', spec['public']['inference'])

    def test_public_precision_is_preserved_and_binary_noise_is_bounded(self):
        settings = protocol('full')['public']
        self.assertEqual(public_quantity(.27, settings), 270000)
        self.assertEqual(public_quantity(.5700000000000001, settings), 570000)
        self.assertEqual(public_quantity(.000001, settings), 1)
        self.assertEqual(public_quantity(.06999999999999999, settings), 70000)
        with self.assertRaisesRegex(ValueError, 'SOURCE_PRECISION'):
            public_quantity(.1234567, settings)
        for invalid in (-1, float('nan'), float('inf')):
            with self.assertRaisesRegex(ValueError, 'INVALID_PUBLIC_QUANTITY'):
                public_quantity(invalid, settings)

    def test_public_adapter_preserves_archived_tenths_and_explicit_finer_scale(self):
        self.assertEqual(normalized_sales_quanta(.1), 1)
        with self.assertRaisesRegex(ValueError, 'SOURCE_PRECISION'):
            normalized_sales_quanta(.27)
        self.assertEqual(normalized_sales_quanta(.27, 1_000_000), 270000)
        self.assertEqual(normalized_sales_quanta(.5700000000000001, 1_000_000), 570000)
        with self.assertRaisesRegex(ValueError, 'SOURCE_PRECISION'):
            normalized_sales_quanta(.1234567, 1_000_000)
        with self.assertRaisesRegex(ValueError, 'QUANTITY_SCALE'):
            normalized_sales_quanta(.1, True)
        import pyarrow as pa
        import pyarrow.parquet as pq
        import json
        rows = [{'store_id': 0, 'product_id': 1, 'dt': (BEGIN+timedelta(days=i)).date().isoformat(),
                 'sale_amount': .27, 'stock_hour6_22_cnt': 0} for i in range(90)]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/'public.parquet'
            pq.write_table(pa.Table.from_pylist(rows), source)
            target = Path(folder)/'fine'
            manifest = prepare(source, target, cohort_size=1, quantity_scale=1_000_000)
            saved = json.loads((target/'dataset.json').read_text())
            self.assertEqual(saved['tables']['demand_periods'][0]['fulfilled_sales'], 270000)
            self.assertEqual(saved['tables']['products'][0]['base_uom'], 'one_millionth_globally_normalized_sales')
            self.assertEqual(manifest['quantity_scale'], 1_000_000)
            self.assertEqual(manifest['normalized_quantum'], '.000001')

    def test_small_closed_loop_validation_conserves_and_is_causal(self):
        spec = protocol('smoke')
        spec['policy_weeks'] = 2
        result = run_policies(spec)
        self.assertEqual(len(result['summary']), 12)
        self.assertTrue(all(r['all_conserved_and_causal'] for r in result['summary']))
        self.assertEqual(len(result['paired']), 6)


if __name__ == '__main__':
    unittest.main()
