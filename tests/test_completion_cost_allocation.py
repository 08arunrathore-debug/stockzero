"""Independent enumeration and structured larger expected-cost allocations."""
from decimal import Decimal
import itertools
import random
import unittest

from stockzero.replenishment.optimizer import optimize_expected_cost,verify_allocation
from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


class CompletionCostAllocationTests(unittest.TestCase):
    def test_random_cost_tables_match_exhaustive_budget_fee_enumeration(self):
        rng=random.Random(91524)
        for _ in range(20):
            fee=rng.randrange(4);budget=rng.randrange(1,15);minimum=rng.randrange(1,7);maximum=rng.randrange(2,13)
            costs=[[rng.randrange(1,30) for _ in range(3)] for _ in range(3)]
            items=[{'key':str(i),'rule':{'supplier_id':'S','confirmed':True,'currency':'INR','unit_price':'1'},
                'candidates':[{'quantity':q,'expected_cost':str(costs[i][j])} for j,q in enumerate((0,2,4))]}
                for i in range(3)]
            values=[]
            for indices in itertools.product(range(3),repeat=3):
                quantity=sum((0,2,4)[i] for i in indices)
                if quantity and (quantity<minimum or quantity>maximum or quantity+fee>budget):continue
                values.append(sum(costs[i][j] for i,j in enumerate(indices))+(fee if quantity else 0))
            result=optimize_expected_cost(items,{'INR':str(budget)},{'S|INR':{'fixed_fee':str(fee),'min_value':str(minimum),'max_value':str(maximum)}})
            self.assertEqual(Decimal(result.diagnostics['expected_cost_by_currency']['INR']),min(values))

    def test_36_lines_three_currencies_have_separate_verified_minima(self):
        items=[];groups={}
        for currency in ('INR','GBP','USD'):
            for i in range(12):
                supplier='A' if i<6 else 'B'
                items.append({'key':currency+str(i),
                    'rule':{'supplier_id':supplier,'confirmed':True,'currency':currency,'unit_price':'1','pack_size':12},
                    'candidates':[{'quantity':0,'expected_cost':'10'},{'quantity':12,'expected_cost':'4'},
                                  {'quantity':24,'expected_cost':'9'}]})
                groups[supplier+'|'+currency]={'fixed_fee':'3','min_value':'36'}
        result=optimize_expected_cost(items,{c:'150' for c in ('INR','GBP','USD')},groups)
        self.assertEqual(len(result.selected),36)
        self.assertTrue(all(r['quantity']==12 for r in result.selected))
        self.assertEqual(result.diagnostics['expected_cost_by_currency'],{c:'54' for c in ('INR','GBP','USD')})
        self.assertIsNone(result.objective)

    def test_maximum_supplier_value_is_enforced_from_source_and_on_export(self):
        data=fixture(demand=8,stock=0,lead=0,pack=1)
        data['supplier_items'][0]['max_order_value']='2'
        policy={**POLICY,'allocation_objective':'expected_cost',
            'expected_costs':{'001|A':{'currency':'INR','holding_per_period':'1','shortage_penalty':'10',
                'include_purchase_cost':True,'cost_basis_confirmed':True}}}
        plan=plan_replenishment(data,forecast(data,8,as_of=ORIGIN),policy)
        self.assertLessEqual(Decimal(plan.lines[0]['estimated_total']),2)
        self.assertEqual(plan.policy['supplier_policies']['S|INR']['max_value'],'2')
        self.assertNotEqual(plan.lines[0]['status'],'BLOCKED')
        errors,*_=verify_allocation([{'key':'x','rule':data['supplier_items'][0],
            'candidates':[{'quantity':0,'score':0},{'quantity':8,'score':1}]}],
            [{'key':'x','quantity':8}],{},plan.policy['supplier_policies'])
        self.assertIn('SUPPLIER_MAXIMUM_VALUE',errors)
        with self.assertRaisesRegex(ValueError,'UNSUPPORTED_SUPPLIER_POLICY'):
            optimize_expected_cost([{'key':'x','rule':data['supplier_items'][0],
                'candidates':[{'quantity':0,'expected_cost':'0'}]}],supplier_policies={'S|INR':{'unknown_cap':10}})
        result=plan_replenishment(data,forecast(data,8,as_of=ORIGIN),{**POLICY,'target_metric':'fill_rate'})
        self.assertEqual(result.lines[0]['target_metric'],'fill_rate')
        self.assertNotIn('FILL_RATE_TARGET_UNSUPPORTED',result.lines[0]['reason_codes'])


if __name__=='__main__':unittest.main()
