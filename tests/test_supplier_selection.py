import unittest
from stockzero.replenishment.constraints import SupplierRule
from stockzero.replenishment.supplier_selection import SupplierAlternative,select_suppliers

class SupplierSelectionTests(unittest.TestCase):
    def supplier(self,code,price,cap=10,**kw):
        return SupplierAlternative(SupplierRule(code,unit_price=price,currency='INR',confirmed=True),cap,**kw)
    def test_cheapest_capacity_split(self):
        result=select_suppliers([self.supplier('A',1,4),self.supplier('B',2,10)],
          [{'probability':1,'demand':10,'received_fraction':{'A':1,'B':1}}],maximum_units=10,
          shortage_cost=20,holding_cost=1,confirmed=True)
        allocation=result['chosen']['allocations']
        self.assertEqual([d['feasible_qty'] for d in allocation],[4,6])
        self.assertEqual(result['chosen']['expected_total_cost'],'16')
    def test_disruption_and_emergency_gate(self):
        alternatives=[self.supplier('A',1),self.supplier('B',3,emergency=True)]
        scenarios=[{'probability':1,'demand':5,'received_fraction':{'A':0,'B':1}}]
        blocked=select_suppliers(alternatives,scenarios,maximum_units=5,shortage_cost=20,holding_cost=1,confirmed=True)
        self.assertEqual(blocked['chosen']['allocations'][1]['feasible_qty'],0)
        enabled=select_suppliers(alternatives,scenarios,maximum_units=5,shortage_cost=20,holding_cost=1,confirmed=True,allow_emergency=True)
        self.assertEqual(enabled['chosen']['allocations'][1]['feasible_qty'],5)
    def test_budget_fixed_freight_and_minimum(self):
        result=select_suppliers([self.supplier('A',2,fixed_cost=5,minimum_spend=8)],
          [{'probability':1,'demand':6,'received_fraction':{'A':1}}],maximum_units=6,
          shortage_cost=20,holding_cost=1,budget=13,confirmed=True)
        self.assertEqual(result['chosen']['allocations'][0]['feasible_qty'],4)
    def test_inadequate_probabilities_not_invented(self):
        with self.assertRaises(ValueError):select_suppliers([self.supplier('A',1)],
          [{'probability':'.9','demand':1,'received_fraction':{'A':1}}],maximum_units=2,
          shortage_cost=10,holding_cost=1,confirmed=True)
    def test_calendar_and_delayed_arrival_cannot_fill_earlier_demand(self):
        from stockzero.replenishment.supplier_selection import select_dated_suppliers
        terms=[{'rule':dict(supplier_id='normal',unit_price=1,currency='INR',confirmed=True),
          'capacity':10,'calendar':{'lead':2,'order_weekdays':[0,1,2,3,4],'receive_weekdays':[0,1,2,3,4],'cutoff':'12:00:00'}},
          {'rule':dict(supplier_id='backup',unit_price=3,currency='INR',confirmed=True),'capacity':10,'calendar':{'lead':0}}]
        result=select_dated_suppliers(terms,[{'probability':1,'demand':5,'received_fraction':{'normal':1,'backup':1}}],
          as_of='2026-01-02T13:00:00Z',protection_end='2026-01-03T23:00:00Z',maximum_units=5,
          shortage_cost=20,holding_cost=1,confirmed=True)
        self.assertEqual([x['feasible_qty'] for x in result['chosen']['allocations']],[0,5])
        self.assertFalse(result['scenario_arrivals'][0]['normal']['within_protection'])
        self.assertEqual(result['supplier_calendars']['normal']['order_at'][:10],'2026-01-05')
    def test_completed_history_requires_support_and_ignores_future_receipts(self):
        from stockzero.domain.schemas import CanonicalDataset
        from stockzero.replenishment.supplier_selection import select_historical_suppliers
        from datetime import datetime,timedelta,timezone
        orders=[];receipts=[];start=datetime(2025,1,1,tzinfo=timezone.utc)
        for i in range(20):
            at=start+timedelta(days=i*3)
            orders.append(dict(po_line_id=str(i),sku_id='S',location_id='L',supplier_id='V',order_at=at.isoformat(),ordered_qty=5))
            receipts.append(dict(receipt_id='R'+str(i),po_line_id=str(i),receipt_at=(at+timedelta(days=2)).isoformat(),accepted_qty=5))
        data=CanonicalDataset(tables={'purchase_order_lines':orders,'receipts':receipts})
        args=dict(terms=[{'rule':dict(supplier_id='V',unit_price=1,currency='INR',confirmed=True),'capacity':10,'calendar':{'lead':2}}],
          demand_scenarios=[{'probability':1,'demand':5}],sku_id='S',location_id='L',as_of='2026-01-01',protection_end='2026-01-08',
          maximum_units=5,shortage_cost=20,holding_cost=1,confirmed=True)
        with self.assertRaises(ValueError):select_historical_suppliers(data,**args)
        args.update(completion_selection_confirmed=True,independent_demand_lead_confirmed=True)
        before=select_historical_suppliers(data,**args)
        data.tables['receipts'].append(dict(receipt_id='FUTURE',po_line_id='0',receipt_at='2027-01-01',accepted_qty=100))
        self.assertEqual(before,select_historical_suppliers(data,**args))
        data.tables['receipts']=data.tables['receipts'][1:]
        with self.assertRaises(ValueError):select_historical_suppliers(data,**args)

    def test_partial_scenario_cannot_create_fractional_base_units(self):
        result=select_suppliers([self.supplier('A',1)],
          [{'probability':1,'demand':3,'received_fraction':{'A':'.5'}}],maximum_units=5,
          shortage_cost=20,holding_cost=1,confirmed=True)
        self.assertEqual(result['chosen']['allocations'][0]['feasible_qty'],4)
        self.assertEqual(result['chosen']['expected_shortage_units'],'1')
        self.assertEqual(result['chosen']['expected_total_cost'],'24')
