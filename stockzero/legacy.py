"""Explicit migration of the original weekly workbook into forecast-only data.

Legacy aggregate on-hand/open orders have no reliable snapshot/receipt dates.
They are retained in provenance, never fabricated into dated operational tables.
"""
import importlib.util
import hashlib
from pathlib import Path
from stockzero.domain.schemas import CanonicalDataset,timestamp,quanta,currency_code


def import_legacy(path,currency='USD',date_format='auto'):
    currency=currency_code(currency)
    from stockzero.ingestion.readers import check_source,ImportLimits
    # Apply the same bounded container checks before the compatibility reader.
    path=Path(path)
    if path.stat().st_size>100*1024**2:raise ValueError('SOURCE_SIZE_LIMIT')
    _,blob,_=check_source(path,ImportLimits())
    source=Path(__file__).resolve().parents[1]/'2_stockzero_engine.py'
    spec=importlib.util.spec_from_file_location('stockzero_legacy_engine',source)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    sales,econ=module.load_workbook(path,date_format=date_format)
    records=[]
    from datetime import timedelta
    for row in sales.to_dict('records'):
        at=timestamp(row['week_date']);end=at+timedelta(days=7)
        records.append({'sku_id':str(row['sku']),'location_id':'legacy','period_start':at.isoformat(),'period_end':end.isoformat(),
            'known_at':end.isoformat(),'frequency':'W','fulfilled_sales':quanta(row['units_sold']),'coverage':True,
            'availability_state':'OBSERVED_STOCKOUT' if row.get('stockout',False) else 'UNKNOWN_AVAILABILITY'})
    return CanonicalDataset(tables={'demand_periods':records,'products':[{'sku_id':sku,'base_uom':'UNCONFIRMED'} for sku in sorted(sales['sku'].unique())]},
        provenance=[{'source_name':Path(path).name,'source_sha256':hashlib.sha256(blob).hexdigest(),
            'adapter':'legacy_weekly_v1','source_schema_version':'1.0','target_schema_version':'2.0',
            'currency':currency,'legacy_economics':econ.to_dict('records')}],
        assumptions=['Legacy inventory is undated. Forecast-only until inventory time, units, supplier terms and absence of orders/commitments are confirmed.'])
