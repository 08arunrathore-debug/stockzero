"""Regression protection for command handlers combined across phase branches."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from stockzero.cli import main
from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.storage import write_json
from tests.test_phase2_planning import fixture, POLICY, ORIGIN


class IntegratedCLIWorkflowTests(unittest.TestCase):
    def test_phase_commands_coexist_and_preserve_their_meaning(self):
        data = fixture()
        plan = plan_replenishment(data, forecast(data, 8, as_of=ORIGIN), POLICY)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            write_json(folder / 'dataset.json', data.to_dict())
            write_json(folder / 'policy.json', POLICY)
            write_json(folder / 'plan.json', plan.to_dict())
            write_json(folder / 'leads.json', [
                {'order_id': 'a', 'elapsed_days': 2, 'completed': True},
                {'order_id': 'b', 'elapsed_days': 4, 'completed': True},
                {'order_id': 'c', 'elapsed_days': 5, 'completed': False},
            ])
            write_json(folder / 'evaluation.json', {'detail': [{
                'sku_id': '001', 'location_id': 'A', 'origin': ORIGIN,
                'method': 'empirical', 'horizon': 1, 'alpha': .9,
                'actual_recorded_sales': 10, 'target': 8,
            }]})

            def run(command, *args):
                output = folder / (command + '.json')
                self.assertEqual(main([command, *map(str, args), '--output', str(output)]), 0)
                return json.loads(output.read_text())

            history = run('supplier-history', folder / 'dataset.json', '--as-of', ORIGIN)
            self.assertEqual(history['suppliers'], [])
            self.assertFalse(history['planning_distribution_changed'])
            reliability = run('supplier-reliability', folder / 'leads.json',
                              '--deadline-days', '3', '--independent-censoring-confirmed')
            self.assertAlmostEqual(reliability['late_probability'], 2 / 3)
            self.assertAlmostEqual(reliability['restricted_mean_days'], 11 / 3)
            explanation = run('explain-plan', folder / 'plan.json')['recommendations'][0]
            self.assertEqual(explanation['recommended_quantity'], 12)
            self.assertEqual(explanation['supplier_id'], 'S')
            readiness = run('pilot-readiness', folder / 'dataset.json',
                            '--as-of', ORIGIN, '--policy', folder / 'policy.json')
            self.assertEqual(readiness['technical_input_status'], 'VALIDATED_INPUT_SCOPE')
            self.assertFalse(readiness['savings_verified'])
            coverage = run('uncertainty-report', folder / 'evaluation.json')['groups'][0]
            self.assertEqual(coverage['actual_coverage'], 0)
            self.assertIsNone(coverage['confidence_interval'])
            self.assertFalse(coverage['coverage_guarantee'])

    def test_integrated_explain_command_does_not_publish_a_tampered_plan(self):
        data = fixture()
        plan = plan_replenishment(data, forecast(data, 8, as_of=ORIGIN), POLICY)
        plan.lines[0]['feasible_qty'] += 1
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'tampered.json'
            output = Path(directory) / 'explanation.json'
            write_json(source, plan.to_dict())
            errors = StringIO()
            with redirect_stderr(errors):
                result = main(['explain-plan', str(source), '--output', str(output)])
            self.assertEqual(result, 2)
            self.assertIn('ValueError:', errors.getvalue())
            self.assertFalse(output.exists())
