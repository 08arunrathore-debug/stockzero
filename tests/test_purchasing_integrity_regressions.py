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


if __name__=='__main__':unittest.main()
