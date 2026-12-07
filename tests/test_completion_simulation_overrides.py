"""Execution must use the same effective product policy as the live planner."""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import unittest

from stockzero.domain.schemas import timestamp
from stockzero.simulation import simulate
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


class SimulationOverrideTests(unittest.TestCase):
    def test_supplier_fee_charged_once_on_two_actual_lines_and_not_double_counted(self):
        data=fixture(stock=0,lead=0,pack=1)
        data['supplier_items'][0]['fixed_order_fee']='3'
        for name in ('products','demand_periods','inventory_snapshots','supplier_items'):
            data[name].extend({**deepcopy(r),'sku_id':'002'} for r in list(data[name]))
        start=timestamp(ORIGIN)
        actuals=[{'sku_id':sku,'location_id':'A','period_start':start.isoformat(),
            'period_end':(start+timedelta(weeks=1)).isoformat(),'frequency':'W','quantity':8} for sku in ('001','002')]
        cost={'currency':'INR','holding_per_period':'0','shortage_penalty':'1'}
        config={'demand_basis':'synthetic_uncensored','horizon':4,'include_purchase_cost':True,
            'costs':{'001|A':dict(cost),'002|A':dict(cost)}}
        result=simulate(data,actuals,{**POLICY,'allocation_utility':'pieces covered'},config)
        self.assertEqual(Decimal(result['costs_by_currency']['INR']['ordering']),11) # two INR4 lines + one INR3 supplier fee
        self.assertEqual(result['unvalued_series'],[])
        config['costs']['001|A']['fixed_order_fee']='3'
        with self.assertRaisesRegex(ValueError,'FEE_DOUBLE_COUNT_RISK'):
            simulate(data,actuals,{**POLICY,'allocation_utility':'pieces covered'},config)

    def test_per_series_backorder_mode_and_charge_survive_closed_loop(self):
        data=fixture(stock=0,lead=100,pack=1)
        for name in ('products','demand_periods','inventory_snapshots','supplier_items'):
            data[name].extend({**deepcopy(r),'sku_id':'002'} for r in list(data[name]))
        start=timestamp(ORIGIN)
        actuals=[{'sku_id':sku,'location_id':'A','period_start':(start+timedelta(weeks=i)).isoformat(),
            'period_end':(start+timedelta(weeks=i+1)).isoformat(),'frequency':'W','quantity':5}
            for i in range(2) for sku in ('001','002')]
        policy={**POLICY,'shortage_mode':'lost_sales','series_overrides':{'001|A':{'shortage_mode':'backorder'}}}
        costs={sku+'|A':{'currency':'INR','holding_per_period':'0','shortage_penalty':'2'} for sku in ('001','002')}
        result=simulate(data,actuals,policy,{'demand_basis':'synthetic_uncensored','horizon':4,'costs':costs})
        back=[r for r in result['ledger'] if r['sku_id']=='001']
        lost=[r for r in result['ledger'] if r['sku_id']=='002']
        self.assertEqual([r['backlog'] for r in back],[5,10])
        self.assertEqual(sum(r['lost_sales'] for r in back),0)
        self.assertEqual(sum(r['lost_sales'] for r in lost),10)
        self.assertEqual([r['backlog'] for r in lost],[0,0])
        self.assertEqual(result['costs_by_currency']['INR']['shortage'],'40')
        self.assertTrue(result['conservation_passed'])


if __name__=='__main__':unittest.main()
