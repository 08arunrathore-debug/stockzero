import unittest
from inventory_simulation import simulate_inventory

class InventorySimulationTests(unittest.TestCase):
    def test_lead_time_backlog_and_open_orders(self):
        common = {'lead_weeks':2,'on_hand':2,'unit_margin':3,'holding_cost':1,'target':5}
        rows = [dict(common, week=i, demand=d) for i,d in enumerate([4,1,0,0])]
        result = simulate_inventory(rows,'target')
        self.assertEqual([r['ordered'] for r in result],[3,4,1,0])
        self.assertEqual([r['received'] for r in result],[0,0,3,4])
        self.assertEqual([r['backorders'] for r in result],[2,3,0,0])
        self.assertEqual(result[0]['cost'],6)
        self.assertEqual(result[1]['starting_inventory_position'],1)

    def test_initial_open_orders_and_backorders(self):
        row = {'week':0,'lead_weeks':1,'on_hand':1,'backorders':2,'initial_orders':[(0,2),(1,3)],'unit_margin':2,'holding_cost':1,'target':4,'demand':1}
        first = simulate_inventory([row], 'target')[0]
        self.assertEqual(first['received'], 2)
        self.assertEqual(first['starting_inventory_position'], 4)
        self.assertEqual(first['ordered'], 0)
        self.assertEqual(first['fulfilled'], 1)
        self.assertEqual(first['open_orders'], 3)

    def test_review_interval(self):
        rows = [dict(week=i, lead_weeks=1,on_hand=0,unit_margin=1,holding_cost=0,target=3,demand=1) for i in range(4)]
        ledger = simulate_inventory(rows,'target',review_weeks=2)
        self.assertEqual(ledger[1]['ordered'],0)
        self.assertEqual(ledger[3]['ordered'],0)

if __name__ == '__main__': unittest.main()
