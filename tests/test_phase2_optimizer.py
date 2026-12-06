from types import SimpleNamespace
import unittest
import numpy as np
from stockzero.replenishment.optimizer import optimize_candidates,verify_allocation

def items():
    return [dict(key='cups',rule={'supplier_id':'S','confirmed':True,'pack_size':100,'unit_price':'4','currency':'INR'},
                 candidates=[{'quantity':0,'score':0},{'quantity':100,'score':100},{'quantity':200,'score':200}]),
            dict(key='lids',rule={'supplier_id':'S','confirmed':True,'pack_size':100,'unit_price':'6','currency':'INR'},
                 candidates=[{'quantity':0,'score':0},{'quantity':100,'score':140},{'quantity':200,'score':200}])]

class OptimizerTests(unittest.TestCase):
    def test_budget_minimum_and_exact_cost(self):
        result=optimize_candidates(items(),{'INR':'1500'},{'S|INR':{'min_value':1000}},utility_unit='uncovered units avoided')
        self.assertEqual(result.status,'OPTIMAL_WITHIN_CANDIDATES')
        self.assertEqual(result.selected,[{'key':'cups','quantity':200},{'key':'lids','quantity':100}])
        self.assertEqual(result.currency_totals,{'INR':'1400'})
        result=optimize_candidates(items(),{'INR':'900'},{'S|INR':{'min_value':1000}},utility_unit='units')
        self.assertTrue(all(s['quantity']==0 for s in result.selected))

    def test_fees_mixed_currencies_and_rejected_solver(self):
        data=items();data[1]['rule']['currency']='USD'
        result=optimize_candidates(data,{'INR':900,'USD':650},{'S|INR':{'fixed_fee':150}},utility_unit='explicit score')
        self.assertEqual(result.currency_totals,{'INR':'550','USD':'600'})
        def fake(*args,**kwargs):return SimpleNamespace(status=0,message='fake',x=np.ones(8))
        result=optimize_candidates(items(),{'INR':1},utility_unit='units',solver=fake)
        self.assertEqual(result.status,'REJECTED_INVALID_INCUMBENT')
        errors,*_=verify_allocation(items(),[{'key':'cups','quantity':200},{'key':'lids','quantity':100}],{'INR':1399},{})
        self.assertIn('CURRENCY_BUDGET',errors)

    def test_timeout_requires_verified_incumbent(self):
        def timeout(*args,**kwargs):return SimpleNamespace(status=1,message='timeout',x=np.array([1,0,0,1,0,0,0]))
        result=optimize_candidates(items(),utility_unit='units',solver=timeout)
        self.assertEqual(result.status,'VERIFIED_TIME_LIMIT_INCUMBENT')
        def empty(*args,**kwargs):return SimpleNamespace(status=1,message='timeout',x=None)
        self.assertEqual(optimize_candidates(items(),utility_unit='units',solver=empty).status,'NO_VERIFIED_SOLUTION')
        with self.assertRaisesRegex(ValueError,'UTILITY'):optimize_candidates(items())

    def test_currency_case_cannot_bypass_budget(self):
        result=optimize_candidates(items(),{'inr':100},utility_unit='units')
        self.assertTrue(all(s['quantity']==0 for s in result.selected))
        errors,*_=verify_allocation(items(),[{'key':'cups','quantity':200},{'key':'lids','quantity':100}],{'inr':1399},{})
        self.assertIn('CURRENCY_BUDGET',errors)
        with self.assertRaisesRegex(ValueError,'DUPLICATE_CURRENCY'):optimize_candidates(items(),{'INR':1,'inr':2},utility_unit='units')

if __name__=='__main__':unittest.main()
