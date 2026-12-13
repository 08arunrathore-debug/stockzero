from copy import deepcopy
from decimal import Decimal
from stockzero.replenishment.policy import plan_replenishment
from io import BytesIO
import json
from zipfile import ZipFile
import unittest
from stockzero.templates import synthetic_example_archive
from stockzero.ingestion.pipeline import normalize_sources
from stockzero.forecasting import forecast
from stockzero.pilot import pilot_readiness
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


class PilotReadinessTests(unittest.TestCase):
    def test_real_demo_workbook_maps_without_fake_customer_acceptance(self):
        with ZipFile(BytesIO(synthetic_example_archive())) as archive:
            settings=json.loads(archive.read('mapping_profile.json'));name='stockzero_synthetic_inventory.xlsx'
            self.assertFalse(settings['profile']['confirmed']);settings['profile']['confirmed']=True
            data=normalize_sources([(name,archive.read(name))],settings['profile'],settings['rules'])
        self.assertEqual(len(data['demand_periods']),24)
        result=forecast(data,4,{'method':'adaptive'},ORIGIN)
        self.assertEqual(result.series[0]['method'],'adaptive')
        self.assertEqual(result.series[0]['usable_observations'],24)
        self.assertTrue(result.series[0]['planning_eligible'])
        plan=plan_replenishment(data,result,POLICY,ORIGIN)
        self.assertEqual(plan.lines[0]['feasible_qty'],12)
        self.assertEqual(Decimal(plan.lines[0]['estimated_total']),Decimal(6))

    def test_valid_inputs_do_not_claim_pilot_or_savings_acceptance(self):
        report=pilot_readiness(fixture(),ORIGIN,POLICY)
        self.assertEqual(report['technical_input_status'],'VALIDATED_INPUT_SCOPE')
        self.assertFalse(report['savings_verified']);self.assertFalse(report['calibration_accepted'])
        self.assertIn('PENDING',report['operational_acceptance'])
        data=fixture();data.tables['inventory_snapshots']=[]
        self.assertEqual(pilot_readiness(data,ORIGIN,POLICY)['technical_input_status'],'CORRECT_INPUTS_BEFORE_SHADOW_PLANNING')
