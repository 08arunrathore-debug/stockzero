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

    def test_lead_plus_review_protection_covers_constant_demand(self):
        # Start with demand * (lead + review) units. A review at week two
        # orders four units; those arrive before week-four demand is served.
        rows = [dict(week=i, lead_weeks=2, on_hand=8, unit_margin=3,
                     holding_cost=1, target=8, demand=2) for i in range(8)]
        ledger = simulate_inventory(rows, 'target', review_weeks=2)
        self.assertEqual([r['ordered'] for r in ledger], [0, 0, 4, 0, 4, 0, 4, 0])
        self.assertEqual([r['received'] for r in ledger], [0, 0, 0, 0, 4, 0, 4, 0])
        self.assertEqual(sum(r['unmet_demand'] for r in ledger), 0)

    def test_lost_sales_do_not_become_later_backlog_or_orders(self):
        rows = [dict(week=i, lead_weeks=1, on_hand=0, unit_margin=3,
                     holding_cost=1, target=2, demand=d)
                for i, d in enumerate([5, 0, 0])]
        lost = simulate_inventory(rows, 'target', shortage_mode='lost_sales')
        backorder = simulate_inventory(rows, 'target')
        self.assertEqual([r['backorders'] for r in lost], [0, 0, 0])
        self.assertEqual([r['new_backorders'] for r in lost], [0, 0, 0])
        self.assertEqual([r['lost_sales'] for r in lost], [5, 0, 0])
        self.assertEqual([r['filled_backorders'] for r in lost], [0, 0, 0])
        self.assertEqual([r['ordered'] for r in lost], [2, 0, 0])
        self.assertEqual(backorder[1]['ordered'], 5)
        self.assertEqual(lost[0]['shortage_cost'], 15)
        self.assertEqual(backorder[0]['shortage_cost'], 15)
        self.assertEqual(backorder[1]['shortage_cost'], 0)

    def test_rejects_initial_backlog_for_lost_sales(self):
        row = dict(week=0, lead_weeks=1, on_hand=0, backorders=1,
                   unit_margin=1, holding_cost=1, target=2, demand=1)
        with self.assertRaisesRegex(ValueError, 'Initial backorders'):
            simulate_inventory([row], 'target', shortage_mode='lost_sales')

    def test_rejects_nonfinite_negative_and_nonnumeric_inputs(self):
        common = dict(week=0, lead_weeks=1, on_hand=1, backorders=0,
                      unit_margin=1, holding_cost=1, target=2, demand=1)
        for name in ('on_hand', 'backorders', 'unit_margin', 'holding_cost', 'target', 'demand'):
            for invalid in (float('nan'), float('inf'), -float('inf'), -1, True, '2'):
                with self.subTest(name=name, invalid=invalid):
                    with self.assertRaisesRegex(ValueError, name):
                        simulate_inventory([dict(common, **{name: invalid})], 'target')
        for qty in (float('nan'), float('inf'), -1, True, '2'):
            with self.subTest(initial_qty=qty):
                with self.assertRaisesRegex(ValueError, 'initial order quantity'):
                    simulate_inventory([dict(common, initial_orders=[(0, qty)])], 'target')

    def test_requires_integer_lead_review_and_initial_arrival(self):
        common = dict(week=0, lead_weeks=1, on_hand=0, unit_margin=1,
                      holding_cost=1, target=2, demand=1)
        for invalid in (0, -1, 1.5, 1.0, True, float('nan'), float('inf'), '1'):
            with self.subTest(lead=invalid):
                with self.assertRaisesRegex(ValueError, 'lead_weeks'):
                    simulate_inventory([dict(common, lead_weeks=invalid)], 'target')
            with self.subTest(review=invalid):
                with self.assertRaisesRegex(ValueError, 'review_weeks'):
                    simulate_inventory([common], 'target', review_weeks=invalid)
        for invalid in (-1, 1.5, 1.0, True, float('nan'), float('inf'), '1'):
            with self.subTest(arrival=invalid):
                with self.assertRaisesRegex(ValueError, 'initial order arrival index'):
                    simulate_inventory([dict(common, initial_orders=[(invalid, 1)])], 'target')

    def test_invalid_shortage_mode_is_rejected_even_for_empty_input(self):
        with self.assertRaisesRegex(ValueError, 'shortage_mode'):
            simulate_inventory([], 'target', shortage_mode='ignore')

    def test_finite_inputs_cannot_export_infinite_costs(self):
        row = dict(week=0, lead_weeks=1, on_hand=0, unit_margin=1e308,
                   holding_cost=0, target=0, demand=2)
        with self.assertRaisesRegex(ValueError, 'shortage cost'):
            simulate_inventory([row], 'target')

if __name__ == '__main__': unittest.main()
