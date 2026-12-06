import itertools
import json
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from io import BytesIO
import random
import unittest
import zipfile

import numpy as np
import openpyxl

from stockzero.domain.schemas import CanonicalDataset,decimal,quanta,serialize,timestamp
from stockzero.ingestion.readers import ImportLimits,read_tables
from stockzero.ingestion.pipeline import inspect_sources,suggest_mappings,normalize_sources,parse_date
from stockzero.ingestion.validation import demand_as_of,validate_dataset
from stockzero.forecasting import forecast
from stockzero.forecasting.baselines import point_forecast
from stockzero.replenishment.constraints import SupplierRule,OrderContext,constrain_order,verify_decision
from stockzero.replenishment.lead_time import LeadTimePolicy,feasible_dates,empirical_leads


def history(values,frequency='W',origin='2026-12-07'):
    end=timestamp(origin);step=timedelta(days=7 if frequency=='W' else 1)
    return [{'sku_id':'001','location_id':'A','period_start':(end-step*(len(values)-i)).isoformat(),
             'period_end':(end-step*(len(values)-i-1)).isoformat(),'known_at':(end-step*(len(values)-i-1)).isoformat(),
             'frequency':frequency,'fulfilled_sales':v,'coverage':True,'availability_state':'UNKNOWN_AVAILABILITY'} for i,v in enumerate(values)]


def mapping(target='demand_periods',columns=None,**extra):
    return {'confirmed':True,'tables':[{'source_name':'sales.csv','sheet':'CSV','target':target,'header_row':1,
        'columns':columns or {'sku_id':'SKU','period_start':'Date','quantity':'Qty'},**extra}]}


RULES={'complete_extract':True,'single_location_confirmed':True,'single_location_id':'A','base_uom':'unit','frequency':'W'}


class Phase2ConstraintTests(unittest.TestCase):
    def test_plan_examples(self):
        for raw,pack,multiple,moq,expected in [(0,50,50,100,0),(73,50,50,100,100),(101,50,50,100,150),(20,24,24,100,120),(125,12,12,0,132),(49,12,18,0,72)]:
            with self.subTest(raw=raw):
                r=SupplierRule('S',pack,multiple,moq,confirmed=True)
                d=constrain_order(raw,r);self.assertEqual(d.feasible_qty,expected);self.assertEqual(verify_decision(d,r),[])
        self.assertEqual(constrain_order(1,SupplierRule('S',12,12,25,30,confirmed=True)).status,'BLOCKED')
        r=SupplierRule('S',50,50,100,150,allow_split=True,confirmed=True)
        self.assertEqual(constrain_order(230,r).split_lines,[150,100])
        r=SupplierRule('S',50,50,100,total_cap=150,allow_split=True,confirmed=True)
        self.assertEqual(constrain_order(230,r).status,'BLOCKED')
        partial=constrain_order(230,r,OrderContext(allow_partial=True))
        self.assertEqual((partial.feasible_qty,partial.uncovered_qty,partial.status),(150,Decimal(80),'PARTIAL'))

    def test_money_units_unknown_and_corrupt_decision(self):
        r=SupplierRule('S',24,24,purchase_to_base=24,purchase_uom='case',unit_price=Decimal('.632'),currency='USD',confirmed=True)
        d=constrain_order(48,r)
        self.assertEqual((d.purchase_qty,d.estimated_total),(2,Decimal('30.336')))
        d.split_lines=[49];self.assertTrue(verify_decision(d,r))
        self.assertEqual(constrain_order(20,SupplierRule('S')).status,'REVIEW_REQUIRED')
        self.assertEqual(constrain_order(100,r,OrderContext(budget=Decimal('10'))).status,'BLOCKED')
        for value in (0,-1,float('nan'),1.5,True):
            with self.assertRaises(ValueError):SupplierRule('S',pack_size=value)

    def test_randomized_minimal_exact_feasibility(self):
        rng=random.Random(18)
        for _ in range(300):
            pack=rng.randint(1,6);multiple=rng.randint(1,6);moq=rng.randint(0,15)
            cap=rng.randint(1,40);need=rng.randint(0,60);split=bool(rng.randrange(2))
            rule=SupplierRule('S',pack,multiple,moq,line_cap=cap,allow_split=split,confirmed=True)
            decision=constrain_order(need,rule)
            self.assertFalse(verify_decision(decision,rule))
            allowed=[q for q in range(1,cap+1) if q>=moq and q%pack==0 and q%multiple==0]
            reachable={0}
            if split:
                for q in range(1,200):
                    if any(q-a in reachable for a in allowed):reachable.add(q)
            else:reachable.update(allowed)
            expected=min((q for q in reachable if q>=need),default=None)
            if expected is None:self.assertEqual(decision.status,'BLOCKED')
            else:self.assertEqual(decision.feasible_qty,expected)

    def test_calendar_cutoff_and_empirical_censoring(self):
        policy=LeadTimePolicy(2,'business_days',(0,1,2,3,4),(0,1,2,3,4),cutoff='15:00:00')
        order,receipt=feasible_dates('2026-12-04T16:00:00Z',policy)
        self.assertEqual((order.date().isoformat(),receipt.date().isoformat()),('2026-12-07','2026-12-09'))
        orders=[{'po_line_id':'P','order_at':'2026-01-01','ordered_qty':10}]
        receipts=[{'po_line_id':'P','receipt_at':'2026-01-03','accepted_qty':5}]
        self.assertEqual(empirical_leads(orders,receipts,'2026-02-01',minimum=1)['values_days'],[])

    def test_purchase_price_conversion_keeps_exact_budget(self):
        rule=SupplierRule('S',24,24,purchase_to_base=24,unit_price=Decimal(10)/24,
                          purchase_unit_price=Decimal(10),currency='INR',confirmed=True)
        exact=constrain_order(24,rule,OrderContext(budget=Decimal(10)))
        self.assertEqual(exact.estimated_total,Decimal(10));self.assertEqual(exact.feasible_qty,24)
        self.assertFalse(verify_decision(exact,rule,OrderContext(budget='10')))
        partial=constrain_order(48,rule,OrderContext(allow_partial=True,budget='10'))
        self.assertEqual((partial.feasible_qty,partial.estimated_total),(24,Decimal(10)))


class Phase2IngestionTests(unittest.TestCase):
    def test_explicit_transaction_time_and_dst_ambiguity(self):
        self.assertEqual(parse_date('30/11/2026 13:45',{'datetime_format':'%d/%m/%Y %H:%M','timezone':'Asia/Kolkata'}),'2026-11-30T08:15:00+00:00')
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_LOCAL_TIME'):parse_date('2026-11-01T01:30:00',{'timezone':'America/New_York'})
        with self.assertRaisesRegex(ValueError,'NONEXISTENT_LOCAL_TIME'):parse_date('2026-03-08T02:30:00',{'timezone':'America/New_York'})
        self.assertNotEqual(parse_date('2026-11-01T01:30:00',{'timezone':'America/New_York','dst_fold':0}),parse_date('2026-11-01T01:30:00',{'timezone':'America/New_York','dst_fold':1}))
    def test_csv_alias_profile_locale_and_exact_totals(self):
        source=('sales.csv',b'SKU,Date,Qty\n001,2026-11-23,"1.234,00"\n001,2026-11-30,"2.000,00"\n')
        inspected=inspect_sources([source]);suggested=suggest_mappings(inspected)
        proposal=suggested['tables'][0]
        self.assertEqual(proposal['header_row'],1)
        self.assertEqual(proposal['suggestions']['sku_id']['source_column'],'SKU')
        profile=mapping(schema_fingerprint=proposal['schema_fingerprint'])
        data=normalize_sources([source],profile,{**RULES,'decimal_separator':',','thousands_separator':'.'})
        self.assertEqual([r['fulfilled_sales'] for r in data['demand_periods']],[1234,2000])
        self.assertEqual(data['products'][0]['sku_id'],'001')
        self.assertTrue(data.provenance[0]['reconciliation']['quantity_balanced'])
        self.assertEqual(data.run_id,normalize_sources([source],profile,{**RULES,'decimal_separator':',','thousands_separator':'.'}).run_id)
        changed=('sales.csv',source[1].replace(b'Qty',b'Amount'))
        with self.assertRaisesRegex(ValueError,'PROFILE_DRIFT'):normalize_sources([changed],profile,RULES)
        with self.assertRaisesRegex(ValueError,'CONFIRMATION'):normalize_sources([source],{'tables':[]},RULES)

    def test_returns_linked_cancels_idempotency_and_no_future_revisions(self):
        csv=b'ID,SKU,Date,Qty,Type,Link,Known\ns,001,2026-11-23,10,SALE,,2026-11-24\nr,001,2026-11-24,-2,RETURN,,2026-11-24\nc,001,2026-11-25,3,CANCEL,s,2026-12-20\n'
        profile=mapping('sales_events',{'source_event_id':'ID','sku_id':'SKU','event_at':'Date','quantity':'Qty','event_type':'Type','linked_event_id':'Link','known_at':'Known'})
        data=normalize_sources([('sales.csv',csv)],profile,RULES)
        before=demand_as_of(data,'2026-12-07')
        after=demand_as_of(data,'2026-12-28')
        self.assertEqual((before[0]['fulfilled_sales'],before[0]['returns']),(10,2))
        self.assertEqual(after[0]['fulfilled_sales'],7)
        duplicate=normalize_sources([('sales.csv',csv+b's,001,2026-11-23,10,SALE,,2026-11-24\n')],profile,RULES)
        self.assertEqual(len(duplicate['sales_events']),3)
        self.assertTrue(duplicate.provenance[0]['reconciliation']['quantity_balanced'])

    def test_wide_native_months_and_atomic_missing_quantity(self):
        source=('sales.csv',b'SKU,Jan,Feb\n001,10,20\n002,30,\n')
        profile=mapping(columns={'sku_id':'SKU'},layout='wide',period_columns={'Jan':'2026-01-01','Feb':'2026-02-01'})
        data=normalize_sources([source],profile,{**RULES,'frequency':'MS'})
        self.assertEqual(len(data['demand_periods']),2)
        self.assertEqual({r['frequency'] for r in data['demand_periods']},{'MS'})
        self.assertTrue(any(i['severity']=='ERROR' for i in data.warnings))
        self.assertTrue(data.provenance[0]['reconciliation']['quantity_balanced'])

    def test_xlsx_zero_mask_and_missing_formula_cache(self):
        book=openpyxl.Workbook();sheet=book.active;sheet.title='Data'
        sheet.append(['SKU','Date','Qty']);sheet.append([1,datetime(2026,11,30),'=1+2']);sheet['A2'].number_format='00000'
        stream=BytesIO();book.save(stream);book.close()
        source=('sales.xlsx',stream.getvalue());rows=read_tables(source)[0]['rows']
        self.assertEqual(rows[1][0],'00001');self.assertIsNone(rows[1][2])
        profile=mapping();profile['tables'][0].update(source_name='sales.xlsx',sheet='Data')
        data=normalize_sources([source],profile,RULES)
        self.assertEqual(len(data['demand_periods']),0)
        self.assertTrue(any('MISSING_QUANTITY' in i['code'] for i in data.warnings))

    def test_malformed_inputs_limits_and_dangerous_zip(self):
        with self.assertRaises(ValueError):read_tables(('x.xlsx',b'plain text'))
        with self.assertRaises(ValueError):read_tables(('x.csv',b'A,B\n1,2,3\n'))
        with self.assertRaises(ValueError):read_tables(('x.csv',b'A,B\n1,2'),limits=ImportLimits(file_bytes=2))
        stream=BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:archive.writestr('../evil.xml','x')
        with self.assertRaisesRegex(ValueError,'UNSAFE'):read_tables(('x.xlsx',stream.getvalue()))


class Phase2ForecastTests(unittest.TestCase):
    def test_rejected_sku_is_reported_and_future_stock_does_not_add_series(self):
        data=normalize_sources([('sales.csv',b'SKU,Date,Qty\n001,2026-11-30,\n')],mapping(),RULES)
        result=forecast(data,2,as_of='2026-12-07')
        self.assertEqual(result.series[0]['sku_id'],'001');self.assertEqual(result.series[0]['status'],'NO_FORECAST')
        data=CanonicalDataset(tables={'demand_periods':history([10]*12)})
        before=forecast(data,2,as_of='2026-12-07').to_dict()
        data['inventory_snapshots'].append({'sku_id':'FUTURE','location_id':'A','as_of':'2027-01-01','known_at':'2027-01-01','on_hand':999})
        self.assertEqual(before,forecast(data,2,as_of='2026-12-07').to_dict())
    def test_joint_paths_coherent_and_future_invariant(self):
        rows=history(([0,10,0,20]*12))
        bundle=forecast(rows,8,as_of='2026-12-07')
        s=bundle.series[0];q=np.asarray(s['cumulative_quantiles'])
        self.assertTrue((np.diff(q,axis=0)>=0).all());self.assertTrue((np.diff(q,axis=1)>=0).all())
        changed=rows+history([999999],origin='2026-12-21')
        self.assertEqual(bundle.to_dict(),forecast(changed,8,as_of='2026-12-07').to_dict())

    def test_short_history_missing_stockouts_and_obsolescence(self):
        self.assertEqual(forecast(history([0,0,0]),2,as_of='2026-12-07').series[0]['point'],[0,0])
        self.assertLess(point_forecast([10]+[0]*20,1,'tsb')[0],point_forecast([10]+[0]*20,1,'sba')[0])
        rows=history([10]*12);rows.pop(5);rows[-1]['availability_state']='OBSERVED_STOCKOUT'
        s=forecast(rows,3,as_of='2026-12-07').series[0]
        self.assertEqual((s['missing_periods'],s['censored_periods']),(1,1))
        self.assertEqual(forecast(history([10]*12),3,as_of='2026-12-28').series[0]['missing_periods'],3)

    def test_no_economics_works_and_planning_readiness_is_not_invented(self):
        data=CanonicalDataset(tables={'demand_periods':history([1,2,3]*8)})
        self.assertTrue(validate_dataset(data,'forecast','2026-12-07').valid)
        quality=validate_dataset(data,'advanced','2026-12-07')
        self.assertFalse(quality.valid)
        self.assertIn('CURRENT_STOCK_REQUIRED',[i.code for i in quality.issues])
        self.assertEqual(forecast(data,2,as_of='2026-12-07').series[0]['status'],'FORECAST')

    def test_manual_and_resource_guards(self):
        data=CanonicalDataset(tables={'inventory_snapshots':[{'sku_id':'new','location_id':'A'}]})
        self.assertEqual(forecast(data,2,as_of='2026-12-07').series[0]['status'],'NO_FORECAST')
        s=forecast(data,2,{'manual':{'new|A':3}},'2026-12-07').series[0]
        self.assertEqual(s['point'],[3,3]);self.assertEqual(s['method'],'manual')
        with self.assertRaises(ValueError):forecast(history([1]*10),105,as_of='2026-12-07')


if __name__=='__main__':unittest.main()
