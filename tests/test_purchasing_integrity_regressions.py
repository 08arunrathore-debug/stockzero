"""Counterexamples reproduced against main 14126de; now enforce safe behavior."""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import unittest

from tests.test_phase2_planning import fixture, planned, POLICY, ORIGIN
from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.replenishment.lead_time import LeadTimePolicy, feasible_dates
from stockzero.ingestion.validation import validate_dataset, demand_as_of
from stockzero.ingestion.pipeline import _aggregate_events
from stockzero.domain.schemas import CanonicalDataset, timestamp, native_period_end
from stockzero.reporting import verify_plan, review_plan, export_workbook


class PurchasingIntegrityTests(unittest.TestCase):
    def test_sz01_history_changes_invalidate_bundle_but_stock_refresh_does_not(self):
        old=fixture(demand=8,stock=0,lead=0,pack=1)
        new=fixture(demand=80,stock=0,lead=0,pack=1)
        bundle=forecast(old,8,as_of=ORIGIN)
        stale=plan_replenishment(new,bundle,POLICY).lines[0]
        self.assertEqual(stale['reason_codes'],['FORECAST_HISTORY_MISMATCH'])
        self.assertEqual(stale['feasible_qty'],0)
        self.assertEqual(planned(new).lines[0]['feasible_qty'],80)
        old['inventory_snapshots'][0]['on_hand']=4
        self.assertEqual(plan_replenishment(old,bundle,POLICY).lines[0]['feasible_qty'],4)
        old['demand_periods'].reverse()
        self.assertEqual(plan_replenishment(old,bundle,POLICY).lines[0]['feasible_qty'],4)
        old['demand_periods'][0]['availability_state']='OBSERVED_STOCKOUT'
        self.assertEqual(plan_replenishment(old,bundle,POLICY).lines[0]['reason_codes'],['FORECAST_HISTORY_MISMATCH'])

    def test_sz02_rematerialized_allocation_cannot_exceed_budget(self):
        data=fixture(stock=0,lead=0,pack=1)
        config={**POLICY,'budgets':{'INR':2},'allocation_utility':'units','allow_partial':True,
                'series_overrides':{'001|A':{'overrides':{'001|A':{'quantity':8,'reason':'buyer'}}}}}
        plan=planned(data,config)
        self.assertEqual(plan.policy['allocation_result']['selected'],[{'key':'001|A','quantity':4}])
        self.assertEqual(plan.lines[0]['feasible_qty'],4)
        self.assertEqual(Decimal(plan.lines[0]['estimated_total']),Decimal('2.00'))
        verify_plan(plan)
        self.assertTrue(export_workbook(review_plan(plan,'buyer','accepted partial',accept_partial=True)))
        with self.assertRaisesRegex(ValueError,'INTERNAL_ALLOCATION_STATE'):
            planned(data,{**config,'_allocation_applied':True})

    def test_sz03_future_effective_amendment_does_not_block(self):
        data=fixture(stock=0,lead=0,pack=1)
        po=dict(po_line_id='old',sku_id='001',location_id='A',order_at='2026-11-01',known_at='2026-11-01',
                ordered_qty=10,eta='2026-12-14')
        data['purchase_order_lines'].append(po)
        base=planned(data).lines[0]
        data['purchase_order_lines'].append({**po,'known_at':'2026-12-06','effective_from':'2026-12-20','eta':'2026-11-30'})
        result=planned(data).lines[0]
        self.assertEqual(result,base)
        self.assertEqual(result['feasible_qty'],8)

    def test_sz04_current_absence_requires_scoped_confirmation(self):
        data=fixture(stock=0,lead=0,pack=1)
        data['purchase_order_lines'].append(dict(po_line_id='future',sku_id='001',location_id='A',
                                                 order_at='2027-01-01',ordered_qty=10,eta='2027-01-02'))
        data['customer_commitments'].append(dict(commitment_id='future',sku_id='001',location_id='A',
                                                known_at='2027-01-01',due_at='2027-01-02',open_qty=10))
        result=planned(data,{**POLICY,'confirmed_absence':[]}).lines[0]
        self.assertEqual(result['status'],'BLOCKED')
        self.assertIn('ABSENCE_CONFIRMATION_REQUIRED',result['explanation'])
        self.assertEqual(planned(data).lines[0]['feasible_qty'],8)
        # A known future delivery commitment is evidence at the cutoff.
        data['customer_commitments'][0]['known_at']=ORIGIN
        qp=validate_dataset(data,'advanced',ORIGIN,['purchase_order_lines'],settings=POLICY)
        self.assertIn('DATED_PLAN',qp.capabilities['001|A']['flags'])

    def test_sz05_native_intervals_and_alignment(self):
        data=fixture()
        data['demand_periods'][0]['period_end']=(timestamp(data['demand_periods'][0]['period_start'])+timedelta(days=14)).isoformat()
        issues=validate_dataset(data,'forecast',ORIGIN).issues
        self.assertIn('INVALID_NATIVE_PERIOD',{i.code for i in issues})
        self.assertEqual(forecast(data,8,as_of=ORIGIN).series[0]['status'],'NO_FORECAST')
        data=fixture();r=data['demand_periods'][1]
        for col in ('period_start','period_end'):
            r[col]=(timestamp(r[col])+timedelta(days=1)).isoformat()
        self.assertIn('MISALIGNED_NATIVE_PERIOD',{i.code for i in validate_dataset(data,'forecast',ORIGIN).issues})
        # Daily local midnight across a spring DST transition is not 24 UTC hours.
        self.assertEqual(native_period_end('2026-03-08T05:00:00Z','D','America/New_York'),timestamp('2026-03-09T04:00:00Z'))

    def test_sz06_no_fabricated_zero_or_coverage_for_partial_bucket(self):
        data=CanonicalDataset(tables={'products':[{'sku_id':'001','active_from':'2026-11-01','base_uom':'unit'}],
            'sales_events':[dict(sku_id='001',location_id='A',event_at='2026-11-16',event_type='SALE',qty_base=10,
                                source_event_id='x',source_refs=[],coverage=True,frequency='W')]})
        rules={'complete_extract':True,'coverage_start':'2026-11-11','coverage_end':'2026-11-23',
               'frequency':'W','timezone':'UTC','week_start':0}
        _aggregate_events(data,rules)
        self.assertEqual([r['fulfilled_sales'] for r in data['demand_periods']],[10])
        data=CanonicalDataset(tables={'products':[{'sku_id':'001','active_from':'2026-11-01','base_uom':'unit'}],
            'sales_events':[dict(sku_id='001',location_id='A',event_at='2026-11-12',event_type='SALE',qty_base=3,
                                 source_event_id='y',source_refs=[],coverage=True,frequency='W')]})
        _aggregate_events(data,rules)
        self.assertFalse(data['demand_periods'][0]['coverage'])
        rebuilt=sorted(demand_as_of(data,'2026-11-23'),key=lambda r:r['period_start'])
        self.assertFalse(rebuilt[0]['coverage'])
        # Whole confirmed empty week remains a valid zero.
        self.assertEqual(data['demand_periods'][1]['fulfilled_sales'],0)
        self.assertTrue(data['demand_periods'][1]['coverage'])

    def test_sz07_known_movements_can_be_covered_by_a_feasible_order(self):
        data=fixture(demand=8,stock=6,lead=0,pack=1)
        data['inventory_movements'].append(dict(movement_id='out',sku_id='001',location_id='A',
            event_at='2026-12-08',known_at=ORIGIN,movement_type='TRANSFER_OUT',qty_base=6))
        plan=planned(data)
        self.assertEqual(plan.lines[0]['feasible_qty'],8,plan.lines)
        self.assertEqual(plan.projections[0]['fulfilled'],8)
        self.assertEqual(plan.projections[0]['transfers_out'],6)
        self.assertEqual(plan.projections[0]['on_hand'],0)
        # A supplier that only arrives after the movement cannot satisfy it.
        data['supplier_items'][0]['lead']=7
        self.assertIn('FIRM_MOVEMENT_UNATTAINABLE',planned(data).lines[0]['reason_codes'])

    def test_sz08_series_supplier_selection_matches_readiness(self):
        data=fixture(stock=0,lead=0,pack=1)
        data['supplier_items'].append({**data['supplier_items'][0],'supplier_id':'T'})
        result=planned(data,{**POLICY,'series_overrides':{'001|A':{'preferred_supplier_id':'S'}}}).lines[0]
        self.assertEqual((result['supplier_id'],result['feasible_qty']),('S',8))
        self.assertEqual(planned(data).lines[0]['status'],'BLOCKED')

    def test_sz09_auto_ineligible_requires_explicit_fallback(self):
        data=fixture()
        config={'method':'auto','selection_methods':['seasonal']}
        result=forecast(data,8,config,ORIGIN).series[0]
        self.assertEqual(result['status'],'NO_FORECAST')
        self.assertIn('NO_ELIGIBLE_AUTO_CANDIDATE',result['reason_codes'])
        result=forecast(data,8,{**config,'fallback_method':'empirical'},ORIGIN).series[0]
        self.assertEqual(result['method'],'empirical')
        self.assertTrue(any(x.startswith('EXPLICIT_FALLBACK_FROM_AUTO') for x in result['fallback_reason']))

    def test_sz10_lead_time_bound_applies_to_all_units(self):
        for unit in ('calendar_days','business_days','buckets'):
            with self.subTest(unit=unit),self.assertRaisesRegex(ValueError,'Lead time exceeds planning limit'):
                feasible_dates(ORIGIN,LeadTimePolicy(10**15,unit))
        self.assertEqual(feasible_dates(ORIGIN,LeadTimePolicy(7))[1],timestamp('2026-12-14'))

    def test_sz11_review_and_export_validate_all_balances(self):
        plan=planned(fixture()); verify_plan(plan)
        for field,value in [('pipeline',99999),('backlog',-10),('reserved',99999),('start_on_hand',100)]:
            with self.subTest(field=field):
                bad=deepcopy(plan);bad.projections[0][field]=value
                with self.assertRaisesRegex(ValueError,'EXPORTED_LEDGER_IMBALANCE'):
                    review_plan(bad,'buyer','review',accept_partial=True)
        bad=deepcopy(plan);bad.projections[1]['start_on_hand']+=1;bad.projections[1]['on_hand']+=1
        with self.assertRaisesRegex(ValueError,'ledger continuity'):verify_plan(bad)
        bad=deepcopy(plan);bad.projections=[]
        with self.assertRaisesRegex(ValueError,'missing or incompatible projection'):verify_plan(bad)

    def test_sz12_reject_wrong_or_inconsistent_forecast_grid(self):
        data=fixture(stock=0,lead=0,pack=1)
        f=forecast(data,8,as_of=ORIGIN);f.series[0]['period_starts'][0]='2026-12-06T00:00:00+00:00'
        result=plan_replenishment(data,f,POLICY).lines[0]
        self.assertEqual(result['status'],'BLOCKED')
        self.assertIn('INVALID_FORECAST_TIME_GRID',result['reason_codes'])
        f=forecast(data,8,as_of=ORIGIN);f.series[0].pop('demand_fingerprint')
        self.assertIn('FORECAST_HISTORY_MISMATCH',plan_replenishment(data,f,POLICY).lines[0]['reason_codes'])


    def test_sz13_review_and_export_verify_purchase_unit(self):
        data=fixture(demand=48,stock=0,lead=0,pack=24)
        data['supplier_items'][0].update(purchase_to_base=24,purchase_uom='carton')
        plan=planned(data)
        verify_plan(plan)
        line=plan.lines[0]
        self.assertEqual((line['feasible_qty'],Decimal(line['purchase_qty']),line['purchase_uom']),
                         (48,Decimal(2),'carton'))
        for missing in (False,True):
            with self.subTest(missing=missing):
                bad=deepcopy(plan)
                if missing:bad.lines[0].pop('purchase_uom')
                else:bad.lines[0]['purchase_uom']='piece'
                with self.assertRaisesRegex(ValueError,'PLAN_MATERIALIZATION_MISMATCH: purchase_uom'):
                    review_plan(bad,'buyer','review')
        from io import BytesIO
        from openpyxl import load_workbook
        book=load_workbook(BytesIO(export_workbook(review_plan(plan,'buyer','review'))),data_only=True)
        try:
            sheet=book['Purchase_Recommendations']
            headers={cell.value:cell.column for cell in sheet[5]}
            self.assertEqual(sheet.cell(6,headers['feasible_qty']).value,48)
            self.assertEqual(sheet.cell(6,headers['purchase_qty']).value,2)
            self.assertEqual(sheet.cell(6,headers['purchase_uom']).value,'carton')
            self.assertEqual(sheet.cell(6,headers['purchase_unit_price']).value,12)
            self.assertEqual(sheet.cell(6,headers['estimated_total']).value,24)
        finally:book.close()


    def test_sz14_supplier_terms_valid_at_planned_placement(self):
        for expiry, expected in [('2026-12-07T12:00:00Z',0),('2026-12-08T00:00:00Z',0),
                                 ('2026-12-08T00:00:01Z',48),('2026-12-09T00:00:00Z',48),(None,48)]:
            with self.subTest(expiry=expiry):
                data=fixture(demand=48,stock=0,lead=0,pack=24)
                data['supplier_items'][0].update(order_weekdays=[1])
                if expiry:data['supplier_items'][0]['effective_to']=expiry
                line=planned(data).lines[0]
                self.assertEqual(line['feasible_qty'],expected)
                if not expected:
                    self.assertEqual(line['status'],'BLOCKED')
                    self.assertEqual(line['raw_required_qty'],'48')
                    self.assertEqual(line['reason_codes'],['SUPPLIER_TERMS_EXPIRE_BEFORE_ORDER'])
                else:self.assertEqual(timestamp(line['order_at']),timestamp('2026-12-08'))
        data=fixture(demand=48,stock=200,lead=0,pack=24)
        data['supplier_items'][0].update(order_weekdays=[1],effective_to='2026-12-08')
        line=planned(data).lines[0]
        self.assertEqual(line['feasible_qty'],0)
        self.assertNotIn('SUPPLIER_TERMS_EXPIRE_BEFORE_ORDER',line['reason_codes'])
    def test_sz15_expired_term_blocks_only_affected_series(self):
        data=fixture(demand=48,stock=0,lead=0,pack=24)
        for table in ('demand_periods','products','inventory_snapshots','supplier_items'):
            data[table].extend([{**row,'sku_id':'002'} for row in data[table]])
        data['supplier_items'][0].update(order_weekdays=[1],effective_to='2026-12-08')
        plan=planned(data)
        lines={line['sku_id']:line for line in plan.lines}
        self.assertEqual(lines['001']['status'],'BLOCKED')
        self.assertEqual(lines['001']['feasible_qty'],0)
        self.assertEqual(lines['001']['raw_required_qty'],'48')
        self.assertEqual(lines['001']['reason_codes'],['SUPPLIER_TERMS_EXPIRE_BEFORE_ORDER'])
        self.assertEqual(lines['002']['feasible_qty'],48)
        self.assertEqual({row['sku_id'] for row in plan.projections},{'002'})

    def test_sz16_overdue_reserved_units_fill_opening_backlog(self):
        for demand, initial, includes, allocated, expected in (
                (0,0,True,5,0),(3,0,True,5,3),(0,5,True,5,0),
                (0,2,False,5,2),(0,0,True,3,2),(0,0,True,0,5)):
            with self.subTest(demand=demand,initial=initial,includes=includes,allocated=allocated):
                data=fixture(demand=demand,stock=5,lead=0,pack=1)
                data['inventory_snapshots'][0].update(reserved=5,initial_backlog=initial)
                data['customer_commitments'].append(dict(commitment_id='C',sku_id='001',location_id='A',
                    due_at='2026-12-06',known_at=ORIGIN,open_qty=5,reserved_qty=allocated,reservation_id='R'))
                plan=planned(data,{**POLICY,'shortage_mode':'backorder','reservations_strategy':'commitments',
                                   'backlog_includes_overdue_commitments':includes})
                self.assertEqual(plan.lines[0]['feasible_qty'],expected)
                row=plan.projections[0]
                self.assertEqual(row.get('reserved_backorders_fulfilled',0),allocated)
                self.assertEqual(row['filled_backorders'],max(initial,5) if includes else initial+5)
                self.assertEqual(row['reserved'],5-allocated)
                self.assertEqual(row['on_hand'],5-allocated)
                self.assertEqual(row['backlog'],0)
                self.assertEqual(row['fulfilled'],demand)
                verify_plan(plan)
                if allocated:
                    if (demand,initial,includes,allocated)==(0,0,True,5):
                        from io import BytesIO
                        from openpyxl import load_workbook
                        book=load_workbook(BytesIO(export_workbook(review_plan(plan,'buyer','review'))),data_only=True)
                        try:
                            ws=book['Inventory_Projection']; headers={cell.value:cell.column for cell in ws[5]}
                            self.assertEqual(ws.cell(6,headers['reserved_backorders_fulfilled']).value,5)
                            self.assertEqual(ws.cell(6,headers['filled_backorders']).value,5)
                            self.assertEqual(ws.cell(6,headers['reserved']).value,0)
                        finally:book.close()
                    bad=deepcopy(plan);bad.projections[0].pop('reserved_backorders_fulfilled')
                    with self.assertRaisesRegex(ValueError,'EXPORTED_LEDGER_IMBALANCE'):
                        verify_plan(bad)

    def test_sz17_opening_allocation_conflict_fails_closed(self):
        data=fixture(demand=0,stock=5,lead=0,pack=1)
        data['inventory_snapshots'][0]['reserved']=2
        data['customer_commitments'].append(dict(commitment_id='C',sku_id='001',location_id='A',
            due_at='2026-12-06',known_at=ORIGIN,open_qty=5,reserved_qty=5,reservation_id='R'))
        plan=planned(data,{**POLICY,'shortage_mode':'backorder','reservations_strategy':'commitments'})
        self.assertEqual(plan.lines[0]['status'],'BLOCKED')
        self.assertEqual(plan.lines[0]['reason_codes'],['OPENING_RESERVED_BACKLOG_MISMATCH'])
        self.assertEqual(plan.lines[0]['feasible_qty'],0)

    def test_sz18_future_reserved_commitments_unchanged(self):
        data=fixture(demand=0,stock=5,lead=0,pack=1)
        data['inventory_snapshots'][0]['reserved']=5
        data['customer_commitments'].append(dict(commitment_id='C',sku_id='001',location_id='A',
            due_at=ORIGIN,known_at=ORIGIN,open_qty=5,reserved_qty=5,reservation_id='R'))
        plan=planned(data,{**POLICY,'shortage_mode':'backorder','reservations_strategy':'commitments'})
        self.assertEqual(plan.lines[0]['feasible_qty'],0)
        row=plan.projections[0]
        self.assertEqual(row['reserved_fulfilled'],5)
        self.assertEqual(row['filled_backorders'],0)
        self.assertNotIn('reserved_backorders_fulfilled',row)
        verify_plan(plan)

    def test_sz19_opening_reservation_consumed_only_once(self):
        from stockzero.replenishment.projection import InventoryState,project_inventory,verify_ledger
        periods=[{'at':ORIGIN,'end':'2026-12-14','quantity':0},
                 {'at':'2026-12-14','end':'2026-12-21','quantity':0,'firm_qty':2,'reserved_fulfillment_qty':2}]
        result=project_inventory(InventoryState(5,3,5),[],periods,shortage_mode='backorder',opening_reserved_backlog=3)
        self.assertEqual(result['ledger'][0]['reserved_backorders_fulfilled'],3)
        self.assertEqual(result['ledger'][1]['reserved_fulfilled'],2)
        self.assertNotIn('reserved_backorders_fulfilled',result['ledger'][1])
        self.assertEqual((result['ending_on_hand'],result['ending_reserved'],result['ending_backlog']),(0,0,0))
        verify_ledger(result['ledger'])
        with self.assertRaisesRegex(ValueError,'OPENING_RESERVED_BACKLOG_MOVEMENT_CONFLICT'):
            project_inventory(InventoryState(5,3,5),[{'kind':'release_reservation','at':ORIGIN,'qty':4}],
                periods,shortage_mode='backorder',opening_reserved_backlog=3)
    def test_sz20_budget_uses_effective_partial_policy(self):
        for default, override, expected in ((True,False,0),(False,True,4),(True,True,4),(False,False,0)):
            with self.subTest(default=default,override=override):
                data=fixture(demand=8,stock=0,lead=0,pack=1)
                config={**POLICY,'budgets':{'INR':2},'allocation_utility':'units',
                        'allow_partial':default,'series_overrides':{'001|A':{'allow_partial':override}}}
                plan=planned(data,config);line=plan.lines[0]
                self.assertEqual(line['feasible_qty'],expected,plan.lines)
                self.assertEqual(line['context']['allow_partial'],override)
                self.assertEqual(Decimal(line['estimated_total']),Decimal(expected)*Decimal('.5'))
                self.assertEqual(plan.policy['allocation_result']['selected'],[{'key':'001|A','quantity':expected}])
                verify_plan(plan)
                self.assertTrue(export_workbook(review_plan(plan,'buyer','review',accept_partial=True)))

    def test_sz21_effective_dated_policy_and_mixed_series(self):
        data=fixture(demand=8,stock=0,lead=0,pack=1)
        for table in ('demand_periods','products','inventory_snapshots','supplier_items'):
            data[table].extend([{**row,'sku_id':'002'} for row in data[table]])
        data['planning_policies'].append({'sku_id':'001','location_id':'A','allow_partial':False,'known_at':ORIGIN,'effective_from':ORIGIN})
        config={**POLICY,'budgets':{'INR':2},'allocation_utility':'units','allow_partial':False,
                'series_overrides':{'001|A':{'allow_partial':True},'002|A':{'allow_partial':True}}}
        plan=planned(data,config)
        self.assertEqual({l['sku_id']:l['feasible_qty'] for l in plan.lines},{'001':0,'002':4})
        self.assertEqual({l['sku_id']:l['context']['allow_partial'] for l in plan.lines},{'001':False,'002':True})
        verify_plan(plan)

    def test_sz22_full_quantity_does_not_require_partial_permission(self):
        data=fixture(demand=8,stock=0,lead=0,pack=1)
        config={**POLICY,'budgets':{'INR':4},'allocation_utility':'units','allow_partial':False}
        plan=planned(data,config)
        self.assertEqual(plan.lines[0]['feasible_qty'],8)
        verify_plan(plan)
    def test_sz23_explicit_reasoned_buyer_override_remains_reviewable(self):
        data=fixture(demand=8,stock=0,lead=0,pack=1)
        config={**POLICY,'budgets':{'INR':2},'allocation_utility':'units','allow_partial':False,
                'overrides':{'001|A':{'quantity':4,'reason':'buyer explicitly selected smaller lot'}}}
        plan=planned(data,config)
        self.assertEqual(plan.lines[0]['feasible_qty'],4)
        self.assertEqual(plan.lines[0]['status'],'PARTIAL')
        with self.assertRaisesRegex(ValueError,'PARTIAL_ACCEPTANCE_REQUIRED'):
            review_plan(plan,'buyer','review')
        verify_plan(review_plan(plan,'buyer','review',accept_partial=True))


    def _fee_fixture(self,distinct=True):
        data=fixture(demand=8,stock=0,lead=0,pack=1)
        for table in ('demand_periods','products','inventory_snapshots','supplier_items'):
            data[table].extend([{**row,'sku_id':'002'} for row in data[table]])
        if distinct:data['supplier_items'][1]['order_weekdays']=[1]
        return data

    def test_sz24_budget_fees_follow_actual_placement(self):
        for distinct,budget,quantity,total in ((True,11,8,7),(False,11,16,11),(True,14,16,14)):
            with self.subTest(distinct=distinct,budget=budget):
                data=self._fee_fixture(distinct)
                config={**POLICY,'budgets':{'INR':budget},'allocation_utility':'units',
                        'allow_partial':False,'supplier_policies':{'S|INR':{'fixed_fee':3}}}
                plan=planned(data,config)
                self.assertEqual(sum(l['feasible_qty'] for l in plan.lines),quantity)
                self.assertEqual(Decimal(plan.policy['allocation_result']['currency_totals']['INR']),Decimal(total))
                self.assertEqual(Decimal(plan.policy['allocation_result']['supplier_totals']['S|INR']),Decimal(quantity)*Decimal('.5'))
                self.assertEqual(len({timestamp(l['order_at']) for l in plan.lines}),2 if distinct else 1)
                verify_plan(plan)
                self.assertTrue(export_workbook(review_plan(plan,'buyer','review',accept_partial=True)))

    def test_sz25_review_and_summary_recount_distinct_fees(self):
        from io import BytesIO
        from openpyxl import load_workbook
        data=self._fee_fixture()
        config={**POLICY,'budgets':{'INR':14},'allocation_utility':'units',
                'supplier_policies':{'S|INR':{'fixed_fee':'3'}}}
        plan=planned(data,config)
        invalid=deepcopy(plan);invalid.policy['budgets']['INR']='11'
        with self.assertRaisesRegex(ValueError,'EXPORTED_ALLOCATION_INVALID: CURRENCY_BUDGET'):
            review_plan(invalid,'buyer','review')
        book=load_workbook(BytesIO(export_workbook(review_plan(plan,'buyer','review'))),data_only=True)
        try:
            sheet=book['Supplier_Summary']
            headers={cell.value:cell.column for cell in sheet[5]}
            for key,expected in (('positive_lines',2),('order_value',8),('fixed_fee',6),('total_including_fee',14),('placement_count',2)):
                self.assertEqual(sheet.cell(6,headers[key]).value,expected)
            import json
            self.assertEqual(json.loads(sheet.cell(6,headers['order_placements_UTC']).value),
                [timestamp('2026-12-07').isoformat(),timestamp('2026-12-08').isoformat()])
        finally:book.close()

    def test_sz26_fee_group_normalizes_instants_and_preserves_legacy(self):
        from stockzero.replenishment.optimizer import optimize_candidates,verify_allocation
        rule=self._fee_fixture()['supplier_items'][0]
        def items(left=None,right=None):
            rows=[{'key':key,'rule':rule,'candidates':[{'quantity':0,'score':0},{'quantity':8,'score':8}]}
                  for key in ('a','b')]
            if left is not None:rows[0]['order_at']=left
            if right is not None:rows[1]['order_at']=right
            return rows
        fees={'S|INR':{'fixed_fee':3}};budget={'INR':11}
        for dates in ((None,None),('2026-12-07T00:00:00Z','2026-12-07T05:30:00+05:30')):
            with self.subTest(dates=dates):
                result=optimize_candidates(items(*dates),budget,fees,utility_unit='units')
                self.assertEqual(sum(l['quantity'] for l in result.selected),16)
                self.assertEqual(Decimal(result.currency_totals['INR']),Decimal(11))
        distinct=items('2026-12-07T00:00:00Z','2026-12-07T00:00:01Z')
        selected=[{'key':'a','quantity':8},{'key':'b','quantity':8}]
        errors,totals,*_=verify_allocation(distinct,selected,budget,fees)
        self.assertIn('CURRENCY_BUDGET',errors)
        self.assertEqual(Decimal(totals['INR']),Decimal(14))
        with self.assertRaisesRegex(ValueError,'MIXED_DATED_UNDATED_SUPPLIER_PLACEMENTS'):
            optimize_candidates(items('2026-12-07',None),budget,fees,utility_unit='units')
        with self.assertRaisesRegex(ValueError,'MIXED_DATED_UNDATED_SUPPLIER_PLACEMENTS'):
            verify_allocation(items('2026-12-07',None),selected,budget,fees)

    def test_sz27_expected_cost_fees_and_aggregate_goods_caps(self):
        from stockzero.replenishment.optimizer import optimize_expected_cost,optimize_candidates
        rule=self._fee_fixture()['supplier_items'][0]
        items=[{'key':key,'rule':rule,'order_at':at,'candidates':[{'quantity':0,'expected_cost':'10'},{'quantity':8,'expected_cost':'4'}]}
              for key,at in (('a','2026-12-07'),('b','2026-12-08'))]
        fees={'S|INR':{'fixed_fee':3}}
        result=optimize_expected_cost(items,{'INR':11},fees)
        self.assertEqual(sum(l['quantity'] for l in result.selected),8)
        self.assertEqual(Decimal(result.currency_totals['INR']),Decimal(7))
        self.assertEqual(Decimal(result.diagnostics['expected_cost_by_currency']['INR']),Decimal(17))
        result=optimize_expected_cost(items,{'INR':14},fees)
        self.assertEqual(sum(l['quantity'] for l in result.selected),16)
        self.assertEqual(Decimal(result.diagnostics['expected_cost_by_currency']['INR']),Decimal(14))
        weighted=[{**item,'candidates':[{'quantity':0,'score':0},{'quantity':8,'score':8}]} for item in items]
        for limit,qty in (({'min_value':6},16),({'max_value':6},8)):
            result=optimize_candidates(weighted,{'INR':20},{'S|INR':{'fixed_fee':3,**limit}},utility_unit='units')
            self.assertEqual(sum(l['quantity'] for l in result.selected),qty)


    def _opening_sim_fixture(self,demand=0,stock=5,reserved=5,allocated=5,initial=0):
        data=fixture(demand=demand,stock=stock,lead=0,pack=1)
        data['inventory_snapshots'][0].update(reserved=reserved,initial_backlog=initial)
        data['customer_commitments'].append(dict(commitment_id='old',sku_id='001',location_id='A',
            due_at='2026-12-06',known_at=ORIGIN,open_qty=5,reserved_qty=allocated,reservation_id='old-reserve'))
        return data

    def _opening_sim_policy(self,**extra):
        return {**POLICY,'shortage_mode':'backorder','reservations_strategy':'commitments',**extra}

    def _opening_sim_config(self,**extra):
        return {'demand_basis':'synthetic_uncensored','horizon':8,'exogenous_commitments_confirmed':True,
                'costs':{'001|A':{'currency':'INR','holding_per_period':'1','shortage_penalty':'5'}},
                'include_purchase_cost':True,**extra}

    def test_sz28_counterfactual_opening_backlog_matches_planner_once(self):
        from stockzero.simulation import simulate
        from tests.test_phase2_reporting_simulation import actuals
        from stockzero.replenishment.projection import verify_ledger
        # stock, reserved, allocated, snapshot backlog, included, new demand, expected order, opening backlog, residual physical stock
        for stock,reserved,allocated,initial,includes,demand,order,opening,residual in (
                (5,5,5,0,True,0,0,5,0),(5,5,5,5,True,0,0,5,0),
                (5,5,5,2,False,0,2,7,0),(5,5,3,0,True,0,2,5,2),
                (0,0,0,0,True,0,5,5,0),(5,0,0,0,True,0,0,5,0),
                (5,5,5,0,True,3,3,5,0)):
            with self.subTest(stock=stock,reserved=reserved,allocated=allocated,initial=initial,includes=includes,demand=demand):
                data=self._opening_sim_fixture(demand,stock,reserved,allocated,initial)
                original=deepcopy(data.to_dict())
                policy=self._opening_sim_policy(backlog_includes_overdue_commitments=includes)
                result=simulate(data,actuals([demand]*3),policy,self._opening_sim_config())
                self.assertEqual(data.to_dict(),original)
                self.assertEqual(result['dataset_id'],data.run_id)
                self.assertEqual(planned(data,policy).lines[0]['feasible_qty'],order)
                self.assertEqual(result['decisions'][0]['feasible_qty'],order)
                first=result['ledger'][0]
                self.assertEqual(first['start_backlog'],opening)
                self.assertEqual(first['filled_backorders'],opening)
                self.assertEqual(first.get('reserved_backorders_fulfilled',0),allocated)
                self.assertEqual((first['on_hand'],first['reserved'],first['backlog']),(residual,reserved-allocated,0))
                self.assertEqual(first['fulfilled'],demand)
                self.assertEqual(sum(row['filled_backorders'] for row in result['ledger']),opening)
                self.assertEqual([r['feasible_qty'] for r in result['decisions'][1:]],[demand,demand])
                self.assertEqual(result['opening_commitment_transfers'][0]['commitment_ids'],['old'])
                self.assertEqual(result['opening_commitment_transfers'][0]['opening_backlog'],opening)
                self.assertEqual(Decimal(result['costs_by_currency']['INR']['holding']),Decimal(3*residual))
                self.assertTrue(result['conservation_passed']);verify_ledger(result['ledger'])

    def test_sz29_counterfactual_opening_and_due_boundary_reservations(self):
        from stockzero.simulation import simulate
        from tests.test_phase2_reporting_simulation import actuals
        from stockzero.replenishment.projection import verify_ledger
        data=self._opening_sim_fixture(stock=7,reserved=7,allocated=3)
        data['customer_commitments'][0]['open_qty']=3
        data['customer_commitments'].extend([
            dict(commitment_id='today',sku_id='001',location_id='A',due_at=ORIGIN,known_at=ORIGIN,open_qty=2,reserved_qty=2),
            dict(commitment_id='future',sku_id='001',location_id='A',due_at='2026-12-14',known_at=ORIGIN,open_qty=2,reserved_qty=2)])
        result=simulate(data,actuals([0,0,0]),self._opening_sim_policy(),self._opening_sim_config())
        self.assertEqual([r['feasible_qty'] for r in result['decisions']],[0,0,0])
        self.assertEqual([r['filled_backorders'] for r in result['ledger']],[3,0,0])
        self.assertEqual([r.get('reserved_backorders_fulfilled',0) for r in result['ledger']],[3,0,0])
        self.assertEqual([r['firm_demand'] for r in result['ledger']],[2,2,0])
        self.assertEqual([r['reserved_fulfilled'] for r in result['ledger']],[2,2,0])
        self.assertEqual([r['reserved'] for r in result['ledger']],[2,0,0])
        self.assertEqual(result['opening_commitment_transfers'][0]['commitment_ids'],['old'])
        self.assertEqual(result['fill_rate'],1)
        verify_ledger(result['ledger'])

    def test_sz30_counterfactual_ambiguous_opening_state_fails_closed(self):
        from stockzero.simulation import simulate
        from tests.test_phase2_reporting_simulation import actuals
        variants=[
            (self._opening_sim_fixture(initial=5),self._opening_sim_policy(),'SIMULATION_OPENING_BACKLOG_ACCOUNTING_CONFIRMATION_REQUIRED'),
            (self._opening_sim_fixture(reserved=2,allocated=5),self._opening_sim_policy(),'SIMULATION_OPENING_RESERVED_BACKLOG_MISMATCH'),
            (self._opening_sim_fixture(),self._opening_sim_policy(shortage_mode='lost_sales'),'SIMULATION_OPENING_COMMITMENTS_REQUIRE_BACKORDER_MODE')]
        available=self._opening_sim_fixture()
        available['inventory_snapshots'][0]['stock_basis']='available'
        variants.append((available,self._opening_sim_policy(),'SIMULATION_OPENING_RESERVED_BACKLOG_MISMATCH'))
        for data,policy,reason in variants:
            with self.subTest(reason=reason),self.assertRaisesRegex(ValueError,reason):
                simulate(data,actuals([0,0]),policy,self._opening_sim_config())
        data=self._opening_sim_fixture()
        data['inventory_movements'].append(dict(movement_id='boundary',sku_id='001',location_id='A',
            event_at=ORIGIN,known_at=ORIGIN,movement_type='ADJUST_IN',qty_base=1))
        with self.assertRaisesRegex(ValueError,'SIMULATION_OPENING_COMMITMENT_BOUNDARY_MOVEMENT_REQUIRES_RECONCILIATION'):
            simulate(data,actuals([0,0]),self._opening_sim_policy(),self._opening_sim_config(exogenous_movements_confirmed=True))

    def test_sz31_counterfactual_late_opening_evidence_requires_reconciliation(self):
        from stockzero.simulation import simulate
        from tests.test_phase2_reporting_simulation import actuals
        late=self._opening_sim_fixture()
        late['customer_commitments'][0]['known_at']='2026-12-14'
        with self.assertRaisesRegex(ValueError,'SIMULATION_LATE_KNOWN_OVERDUE_COMMITMENT'):
            simulate(late,actuals([0,0,0]),self._opening_sim_policy(),self._opening_sim_config())
        revised=self._opening_sim_fixture()
        revised['customer_commitments'].append({**revised['customer_commitments'][0],'known_at':'2026-12-14','due_at':'2026-12-21'})
        with self.assertRaisesRegex(ValueError,'SIMULATION_OPENING_COMMITMENT_REVISION_REQUIRES_RECONCILIATION'):
            simulate(revised,actuals([0,0,0]),self._opening_sim_policy(),self._opening_sim_config())


    def test_sz32_simulated_supplier_fee_coalesces_equivalent_instants(self):
        from stockzero.simulation import simulate
        def periods(values):
            start=timestamp(ORIGIN)
            return [{'sku_id':sku,'location_id':'A','period_start':(start+timedelta(weeks=i)).isoformat(),
                     'period_end':(start+timedelta(weeks=i+1)).isoformat(),'quantity':value,'frequency':'W'}
                    for sku in ('001','002') for i,value in enumerate(values)]
        for timezone,distinct,weeks,budget,fee_count in (
                ('UTC',False,1,11,1),('Asia/Kolkata',False,1,11,1),
                ('Asia/Kolkata',True,1,14,2),('Asia/Kolkata',False,2,11,2)):
            with self.subTest(timezone=timezone,distinct=distinct,weeks=weeks):
                data=fixture(demand=8,stock=0,lead=0,pack=1)
                for table in ('demand_periods','products','inventory_snapshots','supplier_items'):
                    data[table].extend([{**r,'sku_id':'002'} for r in data[table]])
                data['supplier_items'][0]['timezone']='UTC'
                data['supplier_items'][1]['timezone']=timezone
                if distinct:data['supplier_items'][1]['order_weekdays']=[1]
                config={**POLICY,'budgets':{'INR':budget},'allocation_utility':'units',
                        'allow_partial':False,'supplier_policies':{'S|INR':{'fixed_fee':3}}}
                plan=planned(data,config)
                self.assertEqual(Decimal(plan.policy['allocation_result']['currency_totals']['INR']),Decimal(budget))
                costs={sku+'|A':{'currency':'INR','holding_per_period':0,'shortage_penalty':0} for sku in ('001','002')}
                result=simulate(data,periods([8]*weeks),config,{'demand_basis':'synthetic_uncensored','horizon':8,
                    'costs':costs,'include_purchase_cost':True})
                placements=[r for r in result['scheduled_order_journal'] if r['event']=='ORDER_PLACED']
                self.assertEqual(len(placements),2*weeks)
                self.assertEqual(len({timestamp(r['at']) for r in placements}),fee_count)
                self.assertEqual(sum(r['placed'] for r in result['ledger']),16*weeks)
                self.assertEqual(Decimal(result['costs_by_currency']['INR']['ordering']),Decimal(8*weeks+3*fee_count))
                self.assertTrue(result['conservation_passed'])
                if timezone=='Asia/Kolkata' and not distinct:
                    self.assertNotEqual(placements[0]['at'],placements[1]['at'])
                    self.assertEqual(timestamp(placements[0]['at']),timestamp(placements[1]['at']))


if __name__=='__main__':unittest.main()
