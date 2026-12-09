"""Independent safety checks for explicit finite planning scenarios."""
import unittest

from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.replenishment.projection import InventoryState,project_inventory,remaining_supply
from stockzero.replenishment.scenarios import pipeline_fingerprint
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


def spec(bundle,cases,**extra):
    return {'schema_version':'1.0','forecast_id':bundle.run_id,'known_at':ORIGIN,
            'confirmed':True,'reason':'Independent adversarial scenario assumption','cases':cases,**extra}


class ScenarioAdversarialTests(unittest.TestCase):
    def test_hard_capacity_includes_explicit_pipeline_cases_omitted_by_sampling(self):
        data=fixture(stock=0,pack=1)
        data['purchase_order_lines'].append({'po_line_id':'p','sku_id':'001','location_id':'A',
            'order_at':'2026-12-01','ordered_qty':20})
        bundle=forecast(data,8,as_of=ORIGIN)
        supply,_=remaining_supply(data,'001','A',ORIGIN)
        assumption=spec(bundle,[{'p':None},{'p':ORIGIN}],pipeline_fingerprint=pipeline_fingerprint(supply))
        policy={**POLICY,'capacity':10,'allow_partial':True,'pipeline_eta_scenarios':assumption,
                'max_joint_scenarios':1,'planning_paths':1,'scenario_seed':42}
        line=plan_replenishment(data,bundle,policy).lines[0]
        self.assertEqual(line['status'],'BLOCKED')
        self.assertIn('EXISTING_HARD_CAPACITY_CONFLICT',line['reason_codes'])

    def test_joint_first_receipt_cannot_extend_past_forecast_unnoticed(self):
        data=fixture(stock=0,pack=1);bundle=forecast(data,8,as_of=ORIGIN)
        assumption=spec(bundle,[{'path_index':0,'lead_days':100,'next_review_lead_days':0}])
        line=plan_replenishment(data,bundle,{**POLICY,'joint_demand_lead_scenarios':assumption}).lines[0]
        self.assertEqual(line['status'],'BLOCKED')
        self.assertIn('FORECAST_HORIZON_INSUFFICIENT',line['reason_codes'])


    def test_fill_rate_quantity_matches_exhaustive_new_demand_ledger(self):
        data=fixture(stock=0,pack=1,lead=7)
        bundle=forecast(data,8,as_of=ORIGIN)
        paths=[[1,2],[3,2],[10,2]]
        bundle.series[0]['paths']=[path+[0]*6 for path in paths]
        for mode,expected in (('lost_sales',2),('backorder',5)):
            policy={**POLICY,'shortage_mode':mode,'service_target':.2,'target_metric':'fill_rate'}
            line=plan_replenishment(data,bundle,policy).lines[0]
            feasible=[]
            for quantity in range(21):
                filled=0;demand=0
                for path in paths:
                    events=[{'kind':'place_order','at':ORIGIN,'qty':quantity,'po_line_id':'draft'},
                            {'kind':'receipt','at':'2026-12-14','qty':quantity,'po_line_id':'draft','initial_pipeline':False}]
                    periods=[{'at':'2026-12-07','end':'2026-12-14','quantity':path[0]},
                             {'at':'2026-12-14','end':'2026-12-21','quantity':path[1]}]
                    ledger=project_inventory(InventoryState(0),events,periods,shortage_mode=mode)['ledger']
                    filled+=sum(row['fulfilled'] for row in ledger)
                    demand+=sum(row['demand'] for row in ledger)
                if filled/demand>=.2:feasible.append(quantity)
            with self.subTest(mode=mode):
                self.assertEqual(min(feasible),expected)
                self.assertEqual(int(line['raw_required_qty']),expected)
                self.assertAlmostEqual(line['maximum_unconstrained_scenario_fill_rate'],.3)
                self.assertTrue(line['scenario_target_met'])


if __name__=='__main__':unittest.main()
