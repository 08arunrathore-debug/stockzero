"""Hand-calculated service targets and origin-bound operational assumptions."""
from copy import deepcopy
import unittest

from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.replenishment.projection import remaining_supply
from stockzero.replenishment.scenarios import pipeline_fingerprint,validate_scenario_spec
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


def bundle_for(data,paths):
    bundle=forecast(data,8,as_of=ORIGIN)
    bundle.series[0]['paths']=[p+[0]*(8-len(p)) for p in paths]
    return bundle


def spec(bundle,cases,**extra):
    return {'schema_version':'1.0','forecast_id':bundle.run_id,'known_at':ORIGIN,
            'confirmed':True,'reason':'Confirmed stress scenario for test','cases':cases,**extra}


class AdvancedScenarioPolicyTests(unittest.TestCase):
    def test_fill_rate_is_pooled_units_not_cycle_quantile_or_mean_of_rates(self):
        data=fixture(stock=0,lead=0,pack=1);bundle=bundle_for(data,[[10],[100]])
        fill=plan_replenishment(data,bundle,{**POLICY,'target_metric':'fill_rate','service_target':.5}).lines[0]
        cycle=plan_replenishment(data,bundle,{**POLICY,'service_target':.5}).lines[0]
        # q45 fills10+45 of110; q44 fills54 of110. CSL50% needs onlyq10.
        self.assertEqual((fill['feasible_qty'],cycle['feasible_qty']),(45,10))
        self.assertEqual(fill['scenario_fill_rate'],.5)
        self.assertTrue(fill['scenario_target_met'])

    def test_prearrival_loss_is_in_fill_denominator_and_unattainable_is_explicit(self):
        data=fixture(stock=0,lead=7,pack=1);bundle=bundle_for(data,[[10,10]])
        line=plan_replenishment(data,bundle,{**POLICY,'target_metric':'fill_rate'}).lines[0]
        self.assertEqual(line['feasible_qty'],10)
        self.assertEqual(line['scenario_fill_rate'],.5)
        self.assertEqual(line['maximum_unconstrained_scenario_fill_rate'],.5)
        self.assertFalse(line['fill_rate_target_attainable'])
        self.assertFalse(line['service_constraint_enforced'])
        self.assertIn('FILL_RATE_TARGET_UNATTAINABLE_BEFORE_RECEIPT',line['reason_codes'])

    def test_zero_demand_and_old_backlog_do_not_create_fake_fill_rate(self):
        data=fixture(stock=0,lead=0,pack=1)
        data['inventory_snapshots'][0]['initial_backlog']=5
        bundle=bundle_for(data,[[0]])
        line=plan_replenishment(data,bundle,{**POLICY,'target_metric':'fill_rate','shortage_mode':'backorder'}).lines[0]
        self.assertEqual(line['feasible_qty'],0)
        self.assertIsNone(line['scenario_fill_rate'])
        self.assertIsNone(line['scenario_target_met'])
        self.assertIn('ZERO_DEMAND_FILL_RATE_UNDEFINED',line['reason_codes'])

    def test_capacity_partial_order_does_not_claim_service_target_met(self):
        data=fixture(stock=0,lead=0,pack=1);bundle=bundle_for(data,[[100]])
        line=plan_replenishment(data,bundle,{**POLICY,'target_metric':'fill_rate','capacity':20,'allow_partial':True}).lines[0]
        self.assertEqual(line['feasible_qty'],20)
        self.assertEqual(line['scenario_fill_rate'],.2)
        self.assertFalse(line['scenario_target_met'])

    def test_fill_target_requires_explicit_level_and_cannot_mix_cost_objective(self):
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN)
        for updates,code in (({'service_target':None},'EXPLICIT_FILL_RATE_TARGET_REQUIRED'),
                             ({'allocation_objective':'expected_cost'},'FILL_RATE_COST_OBJECTIVE_CONFLICT')):
            line=plan_replenishment(data,bundle,{**POLICY,'target_metric':'fill_rate',**updates}).lines[0]
            self.assertIn(code,line['reason_codes'])

    def test_joint_cases_preserve_declared_pairing_and_mark_crossover(self):
        data=fixture(stock=0,lead=0,pack=1);bundle=bundle_for(data,[[10,20,30],[100,200,300]])
        assumption=spec(bundle,[{'path_index':0,'lead_days':0,'next_review_lead_days':0},
                               {'path_index':1,'lead_days':14,'next_review_lead_days':0}])
        line=plan_replenishment(data,bundle,{**POLICY,'joint_demand_lead_scenarios':assumption}).lines[0]
        self.assertEqual(line['scenario_paths'],2)
        self.assertEqual(line['receipt_scenario_dates'],['2026-12-07T00:00:00+00:00','2026-12-21T00:00:00+00:00'])
        self.assertIn('ORDER_CROSSOVER_SCENARIO_REQUIRES_REVIEW',line['reason_codes'])
        self.assertEqual(line['protection_periods'],2)

    def test_joint_spec_rejects_future_information_changed_forecast_and_invalid_index(self):
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN)
        base=spec(bundle,[{'path_index':0,'lead_days':7,'next_review_lead_days':7}])
        for mutate,code in ((lambda s:s.update(known_at='2026-12-08'),'FUTURE_SCENARIO_ASSUMPTION'),
                            (lambda s:s.update(forecast_id='another'),'SCENARIO_FORECAST_MISMATCH'),
                            (lambda s:s['cases'][0].update(path_index=10000),'SCENARIO_PATH_INDEX_OUT_OF_RANGE')):
            assumption=deepcopy(base);mutate(assumption)
            line=plan_replenishment(data,bundle,{**POLICY,'joint_demand_lead_scenarios':assumption}).lines[0]
            self.assertIn(code,line['reason_codes'])

    def test_joint_integer_contract_rejects_strings_floats_and_bools(self):
        data=fixture();bundle=forecast(data,8,as_of=ORIGIN)
        for field in ('path_index','lead_days','next_review_lead_days'):
            for value in ('1',1.0,True):
                assumption=spec(bundle,[{'path_index':0,'lead_days':7,'next_review_lead_days':7}])
                assumption['cases'][0][field]=value
                with self.assertRaisesRegex(ValueError,'SCENARIO_INTEGER_REQUIRED'):validate_scenario_spec(assumption,True)

    def test_undated_pipeline_requires_all_cases_covering_unknown_dates(self):
        data=fixture(stock=0,lead=0,pack=1)
        data['purchase_order_lines'].append({'po_line_id':'p','sku_id':'001','location_id':'A',
            'order_at':'2026-12-01','ordered_qty':10})
        bundle=bundle_for(data,[[10]])
        self.assertEqual(plan_replenishment(data,bundle,POLICY).lines[0]['status'],'BLOCKED')
        supply,_=remaining_supply(data,'001','A',ORIGIN)
        assumption=spec(bundle,[{'p':ORIGIN},{'p':None}],pipeline_fingerprint=pipeline_fingerprint(supply))
        result=plan_replenishment(data,bundle,{**POLICY,'pipeline_eta_scenarios':assumption})
        line=result.lines[0]
        self.assertNotEqual(line['status'],'BLOCKED')
        self.assertIn('SCENARIO_PLAN',result.quality['capabilities']['001|A']['flags'])
        self.assertIn('UNCERTAIN_RECEIPT_DATE',line['reason_codes'])
        assumption['cases'][1]={}
        self.assertIn('UNRESOLVED_PIPELINE_SCENARIO_PO',plan_replenishment(data,bundle,{**POLICY,'pipeline_eta_scenarios':assumption}).lines[0]['reason_codes'])

    def test_pipeline_spec_is_bound_to_current_order_state_and_known_ids(self):
        data=fixture(stock=0,lead=0,pack=1)
        data['purchase_order_lines'].append({'po_line_id':'p','sku_id':'001','location_id':'A',
            'order_at':'2026-12-01','ordered_qty':10,'eta':'2026-12-14'})
        bundle=forecast(data,8,as_of=ORIGIN);supply,_=remaining_supply(data,'001','A',ORIGIN)
        base=spec(bundle,[{'p':ORIGIN}],pipeline_fingerprint=pipeline_fingerprint(supply))
        for mutate,code in ((lambda s:s.update(pipeline_fingerprint='0'*64),'PIPELINE_SCENARIO_STATE_MISMATCH'),
                            (lambda s:s['cases'][0].update(other=ORIGIN),'UNKNOWN_PIPELINE_SCENARIO_PO'),
                            (lambda s:s['cases'][0].update(p='2026-12-01'),'PIPELINE_SCENARIO_BEFORE_ORIGIN')):
            assumption=deepcopy(base);mutate(assumption)
            line=plan_replenishment(data,bundle,{**POLICY,'pipeline_eta_scenarios':assumption}).lines[0]
            self.assertIn(code,line['reason_codes'])


if __name__=='__main__':unittest.main()
