"""Independent finite-cost, dated-lead and operational-ledger acceptance cases."""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import itertools
import random
import unittest

from stockzero.domain.schemas import timestamp
from stockzero.forecasting import forecast
from stockzero.replenishment.constraints import SupplierRule,OrderContext,constrain_order,quantity_cost,verify_decision
from stockzero.replenishment.lead_time import empirical_leads,LeadTimePolicy,feasible_dates
from stockzero.replenishment.optimizer import optimize_expected_cost,generate_cost_candidates
from stockzero.replenishment.policy import plan_replenishment
from stockzero.replenishment.projection import InventoryState,project_inventory
from stockzero.simulation import replay_history,simulate
from tests.test_phase2_planning import fixture,POLICY,ORIGIN


def actuals(values,sku='001',loc='A'):
    start=timestamp(ORIGIN)
    return [{'sku_id':sku,'location_id':loc,'period_start':(start+timedelta(weeks=i)).isoformat(),
        'period_end':(start+timedelta(weeks=i+1)).isoformat(),'quantity':value,'frequency':'W'} for i,value in enumerate(values)]


def lead_history(data,values):
    origin=timestamp(ORIGIN)
    for index,days in enumerate(values):
        start=origin-timedelta(days=100+index*14)
        data['purchase_order_lines'].append({'po_line_id':str(index),'sku_id':'001','location_id':'A','supplier_id':'S',
            'order_at':start.isoformat(),'ordered_qty':10,'eta':(start+timedelta(days=7)).isoformat()})
        data['receipts'].extend([{'receipt_id':f'{index}:a','po_line_id':str(index),'receipt_at':(start+timedelta(days=1)).isoformat(),'accepted_qty':4},
            {'receipt_id':f'{index}:b','po_line_id':str(index),'receipt_at':(start+timedelta(days=days)).isoformat(),'accepted_qty':6}])


class CompletionPolicyTests(unittest.TestCase):
    def test_all_units_price_tiers_exact_conversion_and_discount_budget(self):
        rule=SupplierRule('S',confirmed=True,pack_size=12,purchase_to_base=12,unit_price='1',purchase_unit_price='12',
            currency='INR',price_tiers=({'min_qty':24,'purchase_unit_price':'6'},))
        self.assertEqual(quantity_cost(rule,12),Decimal(12))
        self.assertEqual(quantity_cost(rule,24),Decimal(12))
        decision=constrain_order(24,rule,OrderContext(budget=Decimal(12)))
        self.assertEqual((decision.feasible_qty,decision.estimated_total),(24,Decimal(12)))
        self.assertEqual(verify_decision(decision,rule,OrderContext(budget=Decimal(12))),[])
        partial=constrain_order(36,rule,OrderContext(True,budget=Decimal(12)))
        self.assertEqual((partial.feasible_qty,partial.estimated_total),(24,Decimal(12)))
        with self.assertRaisesRegex(ValueError,'increase'):SupplierRule('S',confirmed=True,unit_price=1,currency='INR',price_tiers=({'min_qty':10,'unit_price':2},))
        with self.assertRaisesRegex(ValueError,'order_total'):SupplierRule('S',price_tier_scope='per_line')

    def test_separate_supplier_and_receiving_holidays(self):
        calendar=LeadTimePolicy(1,order_weekdays=(0,1,2,3,4),receive_weekdays=(0,1,2,3,4),
            order_holidays=('2026-12-07',),receive_holidays=('2026-12-09',))
        order,receipt=feasible_dates(ORIGIN,calendar)
        self.assertEqual(order.date().isoformat(),'2026-12-08')
        self.assertEqual(receipt.date().isoformat(),'2026-12-10')
        with self.assertRaisesRegex(ValueError,'weekdays'):LeadTimePolicy(1,order_weekdays=(1.0,))

    def test_leads_full_completion_only_and_future_known_invariance(self):
        data=fixture();lead_history(data,[3,10,7])
        result=empirical_leads(data['purchase_order_lines'],data['receipts'],ORIGIN,minimum=3)
        self.assertEqual(sorted(result['values_days']),[3,7,10])
        self.assertEqual(result['completed_on_time_fraction'],2/3)
        changed=deepcopy(data)
        changed['receipts'].append({'receipt_id':'future','po_line_id':'0','receipt_at':'2027-01-01','accepted_qty':100})
        changed['purchase_order_lines'].append({**data['purchase_order_lines'][0],'known_at':'2027-01-01','ordered_qty':999})
        self.assertEqual(result,empirical_leads(changed['purchase_order_lines'],changed['receipts'],ORIGIN,3))
        data['purchase_order_lines'].append({'po_line_id':'open','order_at':'2026-12-01','ordered_qty':10})
        data['receipts'].append({'receipt_id':'partial','po_line_id':'open','receipt_at':'2026-12-02','accepted_qty':4})
        result=empirical_leads(data['purchase_order_lines'],data['receipts'],ORIGIN,3)
        self.assertEqual(result['censored_orders'],1)

    def test_empirical_planning_distinguishes_uncertainty_and_explicit_fallback(self):
        data=fixture(stock=0,pack=1);lead_history(data,[3,10,7])
        policy={**POLICY,'lead_time_mode':'empirical','minimum_lead_observations':3}
        bundle=forecast(data,8,as_of=ORIGIN)
        line=plan_replenishment(data,bundle,policy).lines[0]
        self.assertNotEqual(line['status'],'BLOCKED',line)
        self.assertEqual(len(line['receipt_scenario_dates']),3)
        self.assertEqual(line['lead_time_evidence']['completed_observations'],3)
        self.assertEqual(line['protection_periods'],3)
        self.assertGreater(line['prearrival_shortage_units_mean'],0)
        insufficient=plan_replenishment(data,bundle,{**policy,'minimum_lead_observations':20}).lines[0]
        self.assertIn('EMPIRICAL_LEAD_HISTORY_INSUFFICIENT',insufficient['reason_codes'])
        fallback=plan_replenishment(data,bundle,{**policy,'minimum_lead_observations':20,'insufficient_lead_action':'confirmed_fixed'}).lines[0]
        self.assertEqual(fallback['lead_time_evidence']['status'],'explicit_confirmed_fixed_fallback')

    def test_expected_cost_optimizer_matches_exhaustive_with_supplier_fee(self):
        items=[{'key':'a','rule':{'supplier_id':'S','confirmed':True,'unit_price':'1','currency':'INR'},'candidates':
                [{'quantity':0,'expected_cost':'12'},{'quantity':5,'expected_cost':'4'},{'quantity':10,'expected_cost':'9'}]},
               {'key':'b','rule':{'supplier_id':'S','confirmed':True,'unit_price':'1','currency':'INR'},'candidates':
                [{'quantity':0,'expected_cost':'8'},{'quantity':5,'expected_cost':'3'},{'quantity':10,'expected_cost':'7'}]}]
        feasible=[]
        for left,right in itertools.product(items[0]['candidates'],items[1]['candidates']):
            quantity=left['quantity']+right['quantity']
            if quantity>10 or (quantity and quantity<7):continue
            value=Decimal(left['expected_cost'])+Decimal(right['expected_cost'])+(Decimal(2) if quantity else 0)
            feasible.append((value,left['quantity'],right['quantity']))
        expected=min(feasible)
        result=optimize_expected_cost(items,{'INR':'12'},{'S|INR':{'fixed_fee':'2','min_value':'7'}})
        self.assertEqual(Decimal(result.diagnostics['expected_cost_by_currency']['INR']),expected[0])
        self.assertEqual([r['quantity'] for r in result.selected],list(expected[1:]))
        noorder=optimize_expected_cost(items,{}, {'S|INR':{'fixed_fee':'100'}})
        self.assertTrue(all(r['quantity']==0 for r in noorder.selected))

    def test_expected_cost_currencies_never_added_and_plan_shared_reprojection(self):
        items=[{'key':code,'rule':{'supplier_id':'S','confirmed':True,'unit_price':1,'currency':code},
            'candidates':[{'quantity':0,'expected_cost':10},{'quantity':1,'expected_cost':2}]} for code in ('INR','USD')]
        result=optimize_expected_cost(items)
        self.assertEqual(result.diagnostics['expected_cost_by_currency'],{'INR':'2','USD':'2'})
        self.assertIsNone(result.objective)
        data=fixture(stock=0,lead=0,pack=1)
        config={**POLICY,'allocation_objective':'expected_cost','budgets':{'INR':'100'},
            'expected_costs':{'001|A':{'currency':'INR','holding_per_period':'1','shortage_penalty':'5',
                'include_purchase_cost':True,'cost_basis_confirmed':True}}}
        plan=plan_replenishment(data,forecast(data,8,as_of=ORIGIN),config)
        self.assertEqual(plan.lines[0]['feasible_qty'],8,plan.lines)
        self.assertEqual(plan.projections[0]['on_hand'],0)
        self.assertEqual(plan.policy['allocation_result']['diagnostics']['objective_mode'],'expected_cost')

    def test_expected_cost_needs_no_service_target_and_prices_group_fee(self):
        data=fixture(stock=0,lead=0,pack=1)
        data['supplier_items'][0]['fixed_order_fee']='100'
        policy={k:v for k,v in POLICY.items() if k!='service_target'}
        policy['expected_costs']={'001|A':{'currency':'INR','holding_per_period':'1','shortage_penalty':'5',
            'include_purchase_cost':True,'cost_basis_confirmed':True}}
        policy['series_overrides']={'001|A':{'allocation_objective':'expected_cost'}}
        result=plan_replenishment(data,forecast(data,8,as_of=ORIGIN),policy)
        self.assertEqual(result.lines[0]['feasible_qty'],0,result.lines)
        self.assertNotEqual(result.lines[0]['status'],'BLOCKED',result.lines)
        self.assertIsNone(result.lines[0]['requested_service_target'])
        self.assertEqual(Decimal(result.policy['allocation_result']['diagnostics']['expected_cost_by_currency']['INR']),Decimal(40))

    def test_reservation_and_backlog_release_conservation(self):
        periods=[{'at':ORIGIN,'end':'2026-12-14','quantity':8,'firm_qty':4,'reserved_fulfillment_qty':4}]
        events=[{'kind':'reserve','at':ORIGIN,'qty':2}, {'kind':'release_reservation','at':'2026-12-08','qty':1},
                {'kind':'cancel_backlog','at':'2026-12-09','qty':1}]
        result=project_inventory(InventoryState(6,0,3),events,periods,shortage_mode='backorder')
        row=result['ledger'][0]
        self.assertEqual((row['fulfilled'],row['newly_backordered'],row['cancelled_backlog']),(5,3,1))
        # Four units were explicitly reserved for firm demand and consumed.
        with self.assertRaisesRegex(ValueError,'release exceeds'):
            project_inventory(InventoryState(6,0,2),events,periods,shortage_mode='backorder')


class HistoricalReplayTests(unittest.TestCase):
    def test_counterfactual_commitment_reserved_units_consumed_once(self):
        data=fixture(stock=10,lead=0,pack=1);data['inventory_snapshots'][0]['reserved']=4
        data['customer_commitments'].append({'commitment_id':'firm','sku_id':'001','location_id':'A','known_at':ORIGIN,
            'due_at':ORIGIN,'open_qty':4,'reserved_qty':4})
        policy={**POLICY,'reservations_strategy':'commitments'}
        result=simulate(data,actuals([8,8]),policy,{'demand_basis':'synthetic_uncensored','horizon':8,'exogenous_commitments_confirmed':True})
        self.assertEqual((result['ledger'][0]['reserved_fulfilled'],result['ledger'][0]['reserved']),(4,0))
        self.assertEqual(result['ledger'][1]['firm_demand'],0)
        self.assertEqual(result['ledger'][0]['on_hand'],2)

    def test_product_specific_review_and_initial_cancellation(self):
        data=fixture(stock=10,pack=1)
        for table in ('products','inventory_snapshots','supplier_items','demand_periods'):
            data[table].extend([{**r,'sku_id':'002'} for r in deepcopy(data[table])])
        truth=actuals([8,8,8])+actuals([8,8,8],sku='002')
        policy={**POLICY,'series_overrides':{'002|A':{'review_periods':2}}}
        result=simulate(data,truth,policy,{'demand_basis':'synthetic_uncensored','horizon':8})
        self.assertEqual(sum(r['sku_id']=='001' for r in result['decisions']),3)
        self.assertEqual(sum(r['sku_id']=='002' for r in result['decisions']),2)
        data=fixture(stock=10,pack=1)
        data['purchase_order_lines'].extend([
            {'po_line_id':'p','sku_id':'001','location_id':'A','order_at':'2026-12-01','ordered_qty':10,'eta':'2026-12-21'},
            {'po_line_id':'p','sku_id':'001','location_id':'A','order_at':'2026-12-01','known_at':'2026-12-09','ordered_qty':10,'cancelled_qty':4,'eta':'2026-12-21'}])
        result=simulate(data,actuals([8]),POLICY,{'demand_basis':'synthetic_uncensored','horizon':8,'exogenous_initial_po_changes_confirmed':True})
        self.assertEqual(result['ledger'][0]['cancelled_po'],4)
        self.assertTrue(result['conservation_passed'])

    def test_calendar_shifted_proposal_enters_pipeline_only_when_placed(self):
        data=fixture(stock=10,pack=1)
        data['supplier_items'][0]['order_weekdays']=[1]
        result=simulate(data,actuals([8,8]),POLICY,{'demand_basis':'synthetic_uncensored','horizon':8})
        first=result['ledger'][0]
        decision=result['decisions'][0]
        self.assertEqual(timestamp(decision['order_at']).date().isoformat(),'2026-12-08')
        self.assertEqual(first['start_pipeline'],0)
        self.assertEqual(first['placed'],decision['feasible_qty'])
        self.assertEqual(first['received'],0)
        self.assertEqual(first['pipeline'],decision['feasible_qty'])
        self.assertEqual(result['scheduled_order_journal'][1]['event'],'ORDER_PLACED')
        self.assertTrue(result['conservation_passed'])

    def test_hand_calculated_partial_receipts_cancellation_and_snapshot(self):
        data=fixture(stock=10)
        data['purchase_order_lines'].extend([
            {'po_line_id':'p','sku_id':'001','location_id':'A','supplier_id':'S','order_at':'2026-12-01','ordered_qty':10,'eta':'2026-12-09'},
            {'po_line_id':'p','sku_id':'001','location_id':'A','supplier_id':'S','order_at':'2026-12-01','known_at':'2026-12-10','ordered_qty':10,'cancelled_qty':2,'eta':'2026-12-09'},
            {'po_line_id':'new','sku_id':'001','location_id':'A','supplier_id':'S','order_at':'2026-12-15','ordered_qty':4,'eta':'2026-12-20'}])
        data['receipts'].extend([{'receipt_id':'r1','po_line_id':'p','receipt_at':'2026-12-09','accepted_qty':3},
            {'receipt_id':'r2','po_line_id':'p','receipt_at':'2026-12-16','accepted_qty':5},
            {'receipt_id':'r3','po_line_id':'new','receipt_at':'2026-12-20','accepted_qty':4}])
        data['inventory_movements'].extend([{'movement_id':'ret','sku_id':'001','location_id':'A','event_at':'2026-12-11','movement_type':'RETURN_ACCEPTED','qty_base':2},
            {'movement_id':'out','sku_id':'001','location_id':'A','event_at':'2026-12-18','movement_type':'TRANSFER_OUT','qty_base':1}])
        # Week1:10-8+3+2=7, pipeline10-3-2=5.
        # Week2:7-4+5+4-1=11, pipeline5+4-9=0.
        data['inventory_snapshots'].extend([{'sku_id':'001','location_id':'A','as_of':'2026-12-14','stock_basis':'physical','on_hand':7},
            {'sku_id':'001','location_id':'A','as_of':'2026-12-21','stock_basis':'physical','on_hand':11}])
        result=replay_history(data,actuals([8,4]),{'demand_basis':'synthetic_uncensored'})
        self.assertTrue(result['reconciliation_passed'],result)
        self.assertEqual([r['pipeline'] for r in result['ledger']],[5,0])
        data['inventory_snapshots'][-1]['on_hand']=12
        failed=replay_history(data,actuals([8,4]),{'demand_basis':'synthetic_uncensored'})
        self.assertFalse(failed['reconciliation_passed'])
        self.assertEqual(failed['snapshot_reconciliation'][-1]['difference'],-1)

    def test_counterfactual_exogenous_movement_gate_and_no_future_orders(self):
        data=fixture(stock=20)
        data['inventory_movements'].append({'movement_id':'r','sku_id':'001','location_id':'A','event_at':'2026-12-09','movement_type':'RETURN_ACCEPTED','qty_base':3})
        config={'demand_basis':'synthetic_uncensored','horizon':8}
        with self.assertRaisesRegex(ValueError,'exogenous'):simulate(data,actuals([8,8]),POLICY,config)
        result=simulate(data,actuals([8,8]),POLICY,{**config,'exogenous_movements_confirmed':True})
        self.assertEqual(result['ledger'][0]['returns'],3)
        self.assertTrue(result['conservation_passed'])

    def test_randomized_reservation_ledgers_against_reference(self):
        rng=random.Random(901)
        for _ in range(100):
            initial=rng.randrange(1,100);reserved=rng.randrange(initial+1);release=rng.randrange(reserved+1)
            firm=reserved-release;regular=rng.randrange(100)
            events=[{'kind':'release_reservation','at':ORIGIN,'qty':release}]
            demand=[{'at':ORIGIN,'end':'2026-12-14','quantity':regular,'firm_qty':firm,'reserved_fulfillment_qty':firm}]
            result=project_inventory(InventoryState(initial,0,reserved),events,demand,commitment_strategy='incremental')
            self.assertEqual(result['ending_on_hand'],max(0,initial-firm-regular))
            self.assertEqual(result['ending_reserved'],0)


if __name__=='__main__':unittest.main()
