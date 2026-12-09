"""Reusable ETA-delay assumptions remain known-at/state bound, never oracle ETA."""
from copy import deepcopy
import unittest
from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


class PipelineDelayAssumptionsTests(unittest.TestCase):
    def setUp(self):
        self.data=fixture(stock=0,pack=1)
        self.data['purchase_order_lines'].append({'sku_id':'001','location_id':'A','po_line_id':'p',
            'order_at':'2026-12-01','ordered_qty':20,'eta':'2026-12-14'})
        self.bundle=forecast(self.data,8,as_of=ORIGIN)
        self.policy={**POLICY,'pipeline_delay_scenarios_days':[0,7],
            'pipeline_delays_confirmed':True,'pipeline_delay_reason':'Confirmed possible one-week delay',
            'pipeline_delay_known_at':ORIGIN}

    def test_delays_create_bound_cases_without_mutating_facts(self):
        result=plan_replenishment(self.data,self.bundle,self.policy)
        line=result.lines[0]
        self.assertNotEqual(line['status'],'BLOCKED')
        artifact=line['scenario_assumptions']['pipeline']
        self.assertEqual(artifact['forecast_id'],self.bundle.run_id)
        self.assertEqual(artifact['cases'],[{'p':'2026-12-14T00:00:00+00:00'},{'p':'2026-12-21T00:00:00+00:00'}])
        self.assertEqual(self.data['purchase_order_lines'][0]['eta'],'2026-12-14')
        self.assertIn('USER_SUPPLIED_PIPELINE_SCENARIOS',line['reason_codes'])

    def test_unconfirmed_or_future_known_delays_block(self):
        for updates,code in (({'pipeline_delays_confirmed':False},'PIPELINE_DELAYS_CONFIRMATION_REQUIRED'),
                             ({'pipeline_delay_known_at':'2026-12-08'},'PIPELINE_DELAY_KNOWLEDGE_AT_OR_BEFORE_ORIGIN_REQUIRED'),
                             ({'pipeline_delay_scenarios_days':[True]},'PIPELINE_DELAY_SCENARIO_LIMIT')):
            line=plan_replenishment(self.data,self.bundle,self.policy|updates).lines[0]
            self.assertIn(code,line['reason_codes'])

    def test_overdue_anchor_requires_reconciliation_not_an_invented_date(self):
        self.data['purchase_order_lines'][0]['eta']='2026-12-01'
        # Basic mode permits review of approximate supply, but scenario generation
        # must still reject an overdue anchor rather than silently reset its ETA.
        line=plan_replenishment(self.data,self.bundle,self.policy|{'mode':'basic'}).lines[0]
        self.assertIn('DATED_PIPELINE_ANCHOR_REQUIRED',line['reason_codes'])


if __name__=='__main__':unittest.main()
