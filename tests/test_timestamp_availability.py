"""Timestamp-equivalent stockout annotations must not become observed demand."""
from copy import deepcopy
from datetime import timedelta
import unittest

from stockzero.domain.contracts import validate_contracts
from stockzero.domain.schemas import CanonicalDataset, timestamp
from stockzero.forecasting.interface import forecast
from stockzero.ingestion.validation import demand_as_of

ORIGIN='2026-01-10T00:00:00Z'


def fixture():
    start=timestamp('2026-01-01')
    periods=[]
    for i in range(9):
        a=start+timedelta(days=i);b=a+timedelta(days=1)
        periods.append(dict(sku_id='A',location_id='L',period_start=a.isoformat(),
                            period_end=b.isoformat(),known_at=b.isoformat(),
                            fulfilled_sales=0 if i==0 else 8,frequency='D',
                            coverage=True,availability_state='OBSERVED_AVAILABLE'))
    annotation=dict(sku_id='A',location_id='L',
                    period_start='2026-01-01T05:30:00+05:30',
                    period_end='2026-01-02T05:30:00+05:30',
                    known_at='2026-01-02T05:30:00+05:30',
                    availability_state='OBSERVED_STOCKOUT')
    return CanonicalDataset(tables={'demand_periods':periods,'availability':[annotation]})


class TimestampAvailabilityTests(unittest.TestCase):
    def test_equivalent_timestamp_stockout_remains_censored(self):
        offset=fixture()
        same=deepcopy(offset)
        for field in ('period_start','period_end','known_at'):
            same['availability'][0][field]=timestamp(same['availability'][0][field]).isoformat()
        self.assertEqual(validate_contracts(offset,ORIGIN),[])
        self.assertEqual(demand_as_of(offset,ORIGIN)[0]['availability_state'],'OBSERVED_STOCKOUT')
        config={'method':'mean4','n_paths':8}
        left=forecast(offset,2,config,ORIGIN).series[0]
        right=forecast(same,2,config,ORIGIN).series[0]
        self.assertEqual(left['status'],'FORECAST')
        self.assertEqual(left['censored_periods'],1)
        self.assertEqual(left['usable_observations'],8)
        self.assertEqual(left['demand_fingerprint'],right['demand_fingerprint'])
        self.assertEqual(left['paths'],right['paths'])

    def test_later_known_version_wins_future_version_does_not(self):
        data=fixture();row=data['availability'][0]
        data.tables['availability']=[{**row,'period_start':'2026-01-01T00:00:00Z',
                              'known_at':'2026-01-01T12:00:00Z',
                              'availability_state':'OBSERVED_AVAILABLE'},
                             row,
                             {**row,'period_start':'2026-01-01T00:00:00+00:00',
                              'known_at':'2026-01-11T00:00:00Z',
                              'availability_state':'OBSERVED_AVAILABLE'}]
        self.assertEqual(validate_contracts(data,ORIGIN),[])
        self.assertEqual(demand_as_of(data,ORIGIN)[0]['availability_state'],'OBSERVED_STOCKOUT')

    def test_tied_conflicting_equivalent_keys_are_rejected_per_series(self):
        data=fixture();row=data['availability'][0]
        data['availability'].append({**row,'period_start':'2026-01-01T00:00:00Z',
                                     'known_at':'2026-01-02T00:00:00Z',
                                     'availability_state':'OBSERVED_AVAILABLE'})
        issues=validate_contracts(data,ORIGIN)
        self.assertIn('CONFLICTING_RECORD_VERSION',[x.code for x in issues])
        result=forecast(data,2,{'method':'mean4','n_paths':8},ORIGIN).series[0]
        self.assertEqual(result['status'],'NO_FORECAST')
        self.assertIn('UNRESOLVED_IMPORT_ERROR',result['reason_codes'])

    def test_equivalent_same_value_duplicate_is_still_rejected(self):
        data=fixture();row=data['availability'][0]
        data['availability'].append({**row,'period_start':'2026-01-01T00:00:00Z',
                                     'known_at':'2026-01-02T00:00:00Z'})
        self.assertIn('DUPLICATE_RECORD',[x.code for x in validate_contracts(data,ORIGIN)])

    def test_implicit_known_time_and_explicit_same_instant_conflict(self):
        data=fixture();row=data['availability'][0]
        row.pop('known_at')
        data['availability'].append({**row,'period_start':'2026-01-01T00:00:00Z',
                                     'known_at':'2026-01-01T00:00:00Z',
                                     'availability_state':'OBSERVED_AVAILABLE'})
        self.assertIn('CONFLICTING_RECORD_VERSION',[x.code for x in validate_contracts(data,ORIGIN)])


if __name__=='__main__':unittest.main()
