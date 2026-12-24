"""Declarative canonical contracts, independent of forecasting and purchasing.

Optional nulls retain their meaning: unknown is never converted to zero. Sparse
legacy dimensions remain supported; supplied dimension tables are authoritative.
"""
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from .schemas import Issue, decimal, quanta, timestamp, native_period_end


@dataclass(frozen=True)
class FieldContract:
    kind: str
    required: bool = False
    choices: tuple = ()
    positive: bool = False


@dataclass(frozen=True)
class TableContract:
    fields: dict
    key: tuple
    versioned: bool = False


def _fields(required=(), **kinds):
    return {name: FieldContract(kind, name in required) for name, kind in kinds.items()}


COMMON = _fields(known_at='timestamp', effective_from='timestamp', effective_to='timestamp',
    source_refs='references', source_details='source_details', sku_raw='text', dimension_inferred='bool')
SERIES = _fields(sku_id='id', location_id='id')
CALENDAR = _fields(timezone='timezone', business_timezone='timezone', order_weekdays='weekdays',
    receive_weekdays='weekdays', holidays='holidays', order_holidays='holidays', receive_holidays='holidays', cutoff='cutoff')
QUANTITIES = ('unusable', 'reserved', 'initial_backlog', 'cancelled_qty', 'rejected_qty',
    'closure_qty', 'line_cap', 'total_cap', 'capacity')
MONEY = ('unit_price', 'purchase_unit_price', 'unit_cost', 'stockout_cost', 'holding_cost',
    'min_order_value', 'fixed_order_fee', 'max_order_value', 'transport_cost', 'expedite_cost',
    'backorder_cost', 'lost_margin', 'terminal_inventory_value', 'terminal_pipeline_value',
    'terminal_backlog_cost')


def _contract(required, key, versioned=False, **fields):
    result = {**COMMON, **SERIES, **CALENDAR, **_fields(**fields)}
    result.update({name: FieldContract('quanta') for name in QUANTITIES if name not in result})
    result.update({name: FieldContract('money') for name in MONEY if name not in result})
    result.update({name: FieldContract(result[name].kind, True, result[name].choices,
                                     result[name].positive) for name in required})
    return TableContract(result, key, versioned)


CONTRACTS = {
 'products': _contract(('sku_id', 'base_uom'), ('sku_id',), base_uom='id', name='text', category='text',
     quantity_scale='positive_quanta', active_from='timestamp', active_to='timestamp'),
 'locations': _contract(('location_id',), ('location_id',), name='text', business_calendar='calendar'),
 'suppliers': _contract(('supplier_id',), ('supplier_id',), supplier_id='id', currency='currency', name='text'),
 'sales_events': _contract(('sku_id', 'location_id', 'event_at', 'event_type', 'qty_base'),
     ('source_system', 'source_event_id'), event_at='timestamp', event_type='sales_type', qty_base='quanta',
     source_system='id', source_event_id='id', linked_event_id='id', linked_source_system='id',
     coverage='bool', frequency='frequency', week_start='weekday', source_signed_quantity='signed_decimal'),
 'demand_periods': _contract(('sku_id', 'location_id', 'period_start', 'period_end', 'fulfilled_sales', 'frequency', 'coverage'),
     ('sku_id', 'location_id', 'period_start'), period_start='timestamp', period_end='timestamp',
     fulfilled_sales='quanta', returns='quanta', net_sales='signed_quanta', frequency='frequency', coverage='bool',
     availability_state='availability', derived_from_events='bool', zero_reason='text',
     observed_demand='quanta', estimated_demand='quanta', demand_basis='text'),
 'inventory_snapshots': _contract(('sku_id', 'location_id', 'as_of', 'on_hand'),
     ('sku_id', 'location_id', 'as_of'), True, as_of='timestamp', on_hand='quanta', stock_basis='stock_basis'),
 'supplier_items': _contract(('sku_id', 'supplier_id', 'lead'),
     ('sku_id', 'location_id', 'supplier_id', 'effective_from'), True, supplier_id='id', lead='quanta',
     lead_unit='lead_unit', pack_size='positive_quanta', order_multiple='positive_quanta', moq='quanta',
     purchase_to_base='positive_quanta', purchase_uom='id', currency='currency', allow_split='bool',
     confirmed='bool', constraints_confirmed='bool', price_basis='price_basis', quantity_scale='positive_quanta',
     price_tiers='price_tiers', price_tier_scope='price_tier_scope'),
 'purchase_order_lines': _contract(('sku_id', 'location_id', 'po_line_id', 'order_at', 'ordered_qty'),
     ('po_line_id',), True, supplier_id='id', po_id='id', po_line_id='id', order_at='timestamp', eta='timestamp',
     ordered_qty='quanta', cancelled_at='timestamp', status='po_status', overreceipt_approved='bool', currency='currency'),
 'receipts': _contract(('receipt_id', 'po_line_id', 'receipt_at', 'accepted_qty'), ('receipt_id',),
     receipt_id='id', po_line_id='id', receipt_at='timestamp', accepted_qty='quanta', currency='currency'),
 'customer_commitments': _contract(('sku_id', 'location_id', 'commitment_id', 'due_at', 'open_qty'),
     ('commitment_id',), True, commitment_id='id', due_at='timestamp', open_qty='quanta', status='commitment_status',
     reservation_id='id', reserved_qty='quanta'),
 'inventory_movements': _contract(('sku_id', 'location_id', 'movement_id', 'event_at', 'movement_type', 'qty_base'),
     ('movement_id',), True, movement_id='id', event_at='timestamp', movement_type='movement_type', qty_base='quanta',
     linked_source_id='id', transfer_id='id', counterpart_location_id='id', reservation_id='id', commitment_id='id'),
 'availability': _contract(('sku_id', 'location_id', 'period_start', 'availability_state'),
     ('sku_id', 'location_id', 'period_start'), True, period_start='timestamp', period_end='timestamp',
     availability_state='availability', fraction_available='fraction', evidence='text'),
 'economics': _contract(('sku_id', 'currency'), ('sku_id', 'location_id', 'effective_from'), True,
     currency='currency', holding_period='frequency', shortage_penalty_basis='penalty_basis'),
 'planning_policies': _contract(('sku_id',), ('sku_id', 'location_id', 'effective_from'), True,
     review_periods='positive_quanta', planning_paths='positive_quanta', planning_horizon='positive_quanta',
     service_target='probability', shortage_mode='shortage_mode', commitment_strategy='commitment_strategy',
     reservations_strategy='reservations_strategy', preferred_supplier_id='id', allow_partial='bool',
     backlog_includes_overdue_commitments='bool', commitments_exclude_reserved='bool',
     target_metric='target_metric', lead_time_mode='lead_time_mode', minimum_lead_observations='positive_quanta',
     insufficient_lead_action='insufficient_lead_action', expected_costs='expected_costs', series_overrides='series_overrides',
     lead_time_scenarios_days='scenario_leads', lead_scenarios_confirmed='bool', allocation_objective='allocation_objective',
     max_cost_candidates='positive_quanta', max_joint_scenarios='positive_quanta', scenario_seed='quanta',
     joint_demand_lead_scenarios='joint_scenario_spec',pipeline_eta_scenarios='pipeline_scenario_spec',
     pipeline_delay_scenarios_days='scenario_leads',pipeline_delays_confirmed='bool',
     pipeline_delay_reason='text',pipeline_delay_known_at='timestamp'),
}

ENUMS = {
 'sales_type': {'SALE', 'RETURN', 'CANCEL'},
 'availability': {'OBSERVED_AVAILABLE', 'OBSERVED_STOCKOUT', 'SUSPECTED_STOCKOUT', 'UNKNOWN_AVAILABILITY'},
 'frequency': {'D', 'W', 'MS'}, 'stock_basis': {'physical', 'available'},
 'lead_unit': {'calendar_days', 'business_days', 'buckets'},
 'price_basis': {'purchase_uom', 'base_quantum'},
 'po_status': {'OPEN', 'PARTIAL', 'PARTIALLY_RECEIVED', 'CANCELLED', 'CLOSED', 'RECEIVED'},
 'commitment_status': {'OPEN', 'PARTIAL', 'FULFILLED', 'CANCELLED', 'CLOSED', 'BACKORDER'},
 'movement_type': {'RETURN_ACCEPTED', 'TRANSFER_IN', 'TRANSFER_OUT', 'ADJUST_IN', 'ADJUST_OUT',
                   'DISPOSAL', 'RESERVE', 'RELEASE_RESERVATION', 'CANCEL_BACKLOG'},
 'shortage_mode': {'lost_sales', 'backorder'}, 'commitment_strategy': {'includes', 'incremental'},
 'reservations_strategy': {'subtract', 'commitments'},
 'target_metric': {'cycle_service', 'fill_rate', 'expected_cost'},
 'lead_time_mode': {'fixed','deterministic', 'empirical', 'scenario','joint'},
 'allocation_objective': {'expected_cost','weighted_coverage'},
 'insufficient_lead_action': {'confirmed_fixed', 'block'}, 'price_tier_scope': {'order_total'},
 'penalty_basis': {'lost_unit', 'backorder_unit_period', 'lost_margin', 'explicit_scenario'},
}


def _check(value, kind):
    if kind in ('id', 'text'):
        if not isinstance(value, str) or (kind == 'id' and not value.strip()):
            raise ValueError('must be a nonempty exact string' if kind == 'id' else 'must be a string')
    elif kind == 'bool':
        if type(value) is not bool: raise ValueError('must be an explicit boolean')
    elif kind in ('quanta', 'positive_quanta'): quanta(value, positive=kind == 'positive_quanta')
    elif kind in ('money', 'signed_decimal', 'fraction', 'probability', 'signed_quanta'):
        number = decimal(value, nonnegative=kind not in ('signed_decimal', 'signed_quanta'))
        if kind == 'signed_quanta' and (number != number.to_integral_value() or abs(number) > 10**15):
            raise ValueError('must be signed integer base quanta in the supported range')
        if kind == 'fraction' and number > 1: raise ValueError('must lie between zero and one')
        if kind == 'probability' and not 0 < number < 1: raise ValueError('must lie strictly between zero and one')
        if kind == 'money' and (len(number.as_tuple().digits) > 38 or abs(number.as_tuple().exponent) > 38):
            raise ValueError('exceeds supported 38-digit monetary precision; declare a compatible scale')
    elif kind == 'timestamp': timestamp(value)
    elif kind == 'timezone':
        if not isinstance(value, str): raise ValueError('must name an IANA timezone')
        ZoneInfo(value)
    elif kind == 'currency':
        from .schemas import currency_code
        if not isinstance(value, str) or currency_code(value) != value: raise ValueError('must be an uppercase three-letter code')
    elif kind == 'weekday':
        if type(value) is not int or value not in range(7): raise ValueError('must be an integer weekday from zero to six')
    elif kind == 'weekdays':
        if not isinstance(value, (list, tuple)) or not value: raise ValueError('must be a nonempty weekday list')
        for day in value: _check(day, 'weekday')
        if len(value) != len(set(value)): raise ValueError('must not repeat weekdays')
    elif kind == 'holidays':
        if not isinstance(value, (list, tuple)): raise ValueError('must be a list of ISO calendar dates')
        for day in value:
            if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day: raise ValueError('use ISO calendar dates')
    elif kind == 'cutoff':
        if not isinstance(value, str) or time.fromisoformat(value).tzinfo is not None: raise ValueError('use a local clock time without an offset')
    elif kind == 'calendar':
        if not isinstance(value, dict): raise ValueError('must be a calendar object')
        allowed = {'timezone', 'order_weekdays', 'receive_weekdays', 'holidays', 'order_holidays','receive_holidays','cutoff'}
        if set(value) - allowed: raise ValueError('contains unsupported calendar fields')
        for field, item in value.items(): _check(item, CALENDAR[field].kind)
    elif kind == 'references':
        if not isinstance(value, list) or any(not isinstance(ref, str) for ref in value): raise ValueError('must contain string lineage references')
    elif kind == 'source_details':
        if not isinstance(value, list) or any(not isinstance(ref, dict) for ref in value): raise ValueError('must contain source coordinate objects')
        for ref in value:
            for field in ('source_name','sha256','sheet'):
                if field in ref and not isinstance(ref[field],str):raise ValueError('source coordinate '+field+' must be text')
            if 'row' in ref and (type(ref['row']) is not int or ref['row']<1):raise ValueError('source rows must be positive one-based integers')
            if 'columns' in ref and (not isinstance(ref['columns'],dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in ref['columns'].items())):raise ValueError('source columns must map field names to cell addresses')
    elif kind == 'scenario_leads':
        if not isinstance(value,(list,tuple)) or not value or len(value)>1024:raise ValueError('requires one to1024 explicitly confirmed lead-day scenarios')
        for lead in value:
            if quanta(lead)>1000:raise ValueError('lead-day scenarios cannot exceed1000days')
    elif kind == 'price_tiers':
        if not isinstance(value,(list,tuple)):raise ValueError('must be a list of all-units price tiers')
        previous=0;previous_price=None
        for tier in value:
            if not isinstance(tier,dict) or set(tier)-{'min_qty','unit_price','purchase_unit_price'}:raise ValueError('tier requires min_qty and one explicit price basis')
            threshold=quanta(tier.get('min_qty'),positive=True)
            if threshold<=previous:raise ValueError('tier thresholds must strictly increase')
            prices=[field for field in ('unit_price','purchase_unit_price') if tier.get(field) is not None]
            if len(prices)!=1:raise ValueError('each tier requires exactly one explicit price basis')
            price=decimal(tier[prices[0]])
            if previous_price is not None and prices[0]==previous_price[0] and price>previous_price[1]:raise ValueError('quantity discount prices must not increase')
            previous=threshold;previous_price=(prices[0],price)
    elif kind == 'expected_costs':
        if not isinstance(value,dict):raise ValueError('must map exact series keys to expected-cost objects')
        for key,configuration in value.items():
            if not isinstance(key,str):raise ValueError('expected-cost keys must be exact series strings')
            _check(configuration,'expected_cost_config')
    elif kind == 'expected_cost_config':
        if not isinstance(value,dict):raise ValueError('must be an expected-cost object')
        for required in ('currency','holding_per_period','shortage_penalty'):
            if value.get(required) is None:raise ValueError('explicit '+required+' is required')
        if value.get('include_purchase_cost') not in (True,False) or type(value.get('include_purchase_cost')) is not bool:raise ValueError('explicit include_purchase_cost boolean required')
        if value.get('cost_basis_confirmed') is not True:raise ValueError('cost basis must be explicitly confirmed')
        for name,item in value.items():
            if name in ('currency',):_check(item,'currency')
            elif name in ('holding_per_period','shortage_penalty','salvage_per_unit','pipeline_value_per_unit','terminal_backlog_cost'):_check(item,'money')
            elif name=='shortage_mode':_check(item,'shortage_mode')
            elif name=='backorder_penalty' and item not in ('once','age'):raise ValueError('backorder_penalty must be once or age')
            elif name not in ('include_purchase_cost','cost_basis_confirmed'):raise ValueError('unsupported expected-cost field: '+name)
    elif kind in ('joint_scenario_spec','pipeline_scenario_spec'):
        from stockzero.replenishment.scenarios import validate_scenario_spec
        validate_scenario_spec(value,joint=kind=='joint_scenario_spec')
    elif kind == 'series_overrides':
        if not isinstance(value,dict) or any(not isinstance(k,str) or not isinstance(v,dict) for k,v in value.items()):raise ValueError('must map exact series keys to policy objects')
        for overrides in value.values():
            for name,item in overrides.items():
                if name not in CONTRACTS['planning_policies'].fields or name=='series_overrides':raise ValueError('unsupported per-series policy field: '+name)
                if item is not None:_check(item,CONTRACTS['planning_policies'].fields[name].kind)
    elif kind in ENUMS:
        if value not in ENUMS[kind]: raise ValueError('must be one of ' + ', '.join(sorted(ENUMS[kind])))


def _issue(table, row, code, message, field=''):
    details=row.get('source_details')
    source=next((item for item in details if isinstance(item,dict)),{}) if isinstance(details,list) else {}
    references=row.get('source_refs')
    reference=next((item for item in references if isinstance(item,str)),'') if isinstance(references,list) else ''
    return Issue('ERROR', code, message, table, reference, str(row.get('sku_id') or ''),
        str(row.get('location_id') or ''), field=field, source_name=source.get('source_name', ''),
        sheet=source.get('sheet', ''), row=source.get('row'), column=source.get('columns', {}).get(field, '') if isinstance(source.get('columns',{}),dict) else '')


def validate_record(table, row):
    """Validate one normalized record without changing or defaulting its values."""
    if table not in CONTRACTS: raise ValueError('Unknown canonical table')
    if not isinstance(row, dict): return [Issue('ERROR', 'INVALID_RECORD', 'Canonical records must be objects', table)]
    issues = []
    for name, rule in CONTRACTS[table].fields.items():
        value = row.get(name)
        if value is None or value == '':
            if rule.required: issues.append(_issue(table, row, 'MISSING_FIELD', f'{name}: a measured or explicitly supplied value is required', name))
            continue
        try: _check(value, rule.kind)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            issues.append(_issue(table, row, 'INVALID_FIELD', f'{name}: {exc}', name))
    if issues: return issues
    def reject(code, message, field): issues.append(_issue(table, row, code, message, field))
    for start, end in (('effective_from', 'effective_to'), ('active_from', 'active_to'), ('period_start', 'period_end')):
        if row.get(start) and row.get(end) and timestamp(row[start]) >= timestamp(row[end]):
            reject('INVALID_INTERVAL', f'{end} must be later than {start}; intervals are half-open', end)
    if table == 'sales_events' and row['event_type'] == 'CANCEL' and not row.get('linked_event_id'):
        reject('CANCEL_LINK_REQUIRED', 'A cancellation must identify its original sale', 'linked_event_id')
    if table == 'demand_periods':
        try:
            if native_period_end(row['period_start'],row['frequency'],row.get('business_timezone') or 'UTC')!=timestamp(row['period_end']):
                raise ValueError('Period must cover exactly one native business-time bucket')
        except (ValueError,OverflowError) as exc:
            reject('INVALID_NATIVE_PERIOD',str(exc),'period_end')
    if table == 'demand_periods' and row.get('net_sales') is not None:
        if decimal(row['net_sales'], nonnegative=False) != decimal(row['fulfilled_sales']) - decimal(row.get('returns') or 0):
            reject('NET_SALES_MISMATCH', 'net_sales must equal fulfilled_sales minus returns', 'net_sales')
    if table == 'inventory_snapshots' and row.get('stock_basis') == 'physical':
        if quanta(row.get('reserved') or 0) + quanta(row.get('unusable') or 0) > quanta(row['on_hand']):
            reject('STOCK_COMPONENTS_EXCEED_PHYSICAL', 'Reserved plus unusable quantity exceeds physical on-hand', 'on_hand')
    if table == 'supplier_items':
        if row.get('unit_price') is not None and not row.get('currency'):
            reject('MONEY_CURRENCY_REQUIRED', 'A price requires its currency; currency is never inferred', 'currency')
        if row.get('purchase_unit_price') is not None and row.get('purchase_to_base') is None:
            reject('PRICE_CONVERSION_REQUIRED', 'Purchase-unit price requires an explicit base conversion', 'purchase_to_base')
        if row.get('line_cap') is not None and row.get('moq') is not None and quanta(row['line_cap']) < quanta(row['moq']):
            reject('MOQ_CAP_CONFLICT', 'Line cap is smaller than the minimum order quantity', 'line_cap')
    if table == 'customer_commitments' and row.get('reserved_qty') is not None and quanta(row['reserved_qty'])>quanta(row['open_qty']):
        reject('RESERVATION_EXCEEDS_COMMITMENT','Reserved commitment quantity exceeds its open quantity','reserved_qty')
    if table == 'purchase_order_lines':
        if quanta(row.get('cancelled_qty') or 0) > quanta(row['ordered_qty']):
            reject('PO_BALANCE_VIOLATION', 'Cancelled quantity exceeds ordered quantity', 'cancelled_qty')
        if row.get('eta') and timestamp(row['eta']) < timestamp(row['order_at']):
            reject('RECEIPT_BEFORE_ORDER', 'Expected receipt cannot precede order placement', 'eta')
    return issues


def _visible(row, cutoff):
    """Future evidence cannot invalidate a historical decision."""
    if cutoff is None: return True
    known = row.get('known_at') or next((row.get(f) for f in ('effective_from', 'event_at', 'receipt_at', 'order_at', 'as_of', 'period_end', 'due_at') if row.get(f)), None)
    try:
        if known and timestamp(known) > cutoff: return False
        if row.get('effective_from') and timestamp(row['effective_from']) > cutoff: return False
        if row.get('cancelled_at') and not row.get('effective_from') and timestamp(row['cancelled_at']) > cutoff: return False
    except (ValueError, TypeError): pass  # malformed evidence must become an actionable issue
    return True


def validate_contracts(dataset, as_of=None, *, strict_references=False):
    """Validate types, identities, temporal versions and declared relationships.

    No values are filled. Without dimension tables, legacy exact identifiers are
    retained; strict_references requires every dimension to have been supplied.
    """
    cutoff = timestamp(as_of) if as_of is not None else None
    rows = {table: [row for row in dataset[table] if not isinstance(row, dict) or _visible(row, cutoff)] for table in CONTRACTS}
    issues = []; valid = {}
    for table, records in rows.items():
        valid[table] = []
        for row in records:
            found = validate_record(table, row); issues.extend(found)
            if not found: valid[table].append(row)
        contract = CONTRACTS[table]; seen = {}
        for row in valid[table]:
            if table=='sales_events' and not row.get('source_event_id'):continue
            # Date-valued identity keys use actual instants, not ISO spelling.
            def canonical_value(field,value):
                return timestamp(value) if field in contract.fields and contract.fields[field].kind=='timestamp' and value not in (None,'') else value
            key = tuple(canonical_value(field,row.get(field, 'default' if field=='source_system' else None)) for field in contract.key)
            if contract.versioned:
                fallback=row.get('period_start') if table=='availability' else None
                key += (timestamp(row.get('known_at') or row.get('effective_from') or row.get('as_of') or row.get('order_at') or row.get('event_at') or fallback or '1900-01-01'),)
            semantic = {k: v for k, v in row.items() if k not in ('source_refs', 'source_details')}
            if key in seen:
                # Normalize only duplicate candidates; ordinary large imports avoid extra work.
                identical={k:canonical_value(k,v) for k,v in semantic.items()}=={k:canonical_value(k,v) for k,v in seen[key].items()}
                code = 'DUPLICATE_RECORD' if identical else 'CONFLICTING_RECORD_VERSION'
                issues.append(_issue(table, row, code, 'Repeated canonical key; reconcile duplicate or tied conflicting records', ','.join(contract.key)))
            else: seen[key] = semantic
    dimensions = {table: {row[field] for row in valid[table]} for table, field in (('products','sku_id'), ('locations','location_id'), ('suppliers','supplier_id'))}
    for table, records in valid.items():
        for row in records:
            for field, dimension in (('sku_id','products'), ('location_id','locations'), ('supplier_id','suppliers')):
                if table == dimension or field not in row or row[field] is None: continue
                authoritative=any(not ref.get('dimension_inferred') for ref in valid[dimension])
                if (strict_references or authoritative) and row[field] not in dimensions[dimension]:
                    issues.append(_issue(table, row, 'UNKNOWN_REFERENCE', f'{field} {row[field]!r} is absent from supplied {dimension}', field))
    native_grains={};native_anchors={};periods_by_series={}
    for row in valid['demand_periods']:
        key=(row['sku_id'],row['location_id']);grain=(row['frequency'],row.get('business_timezone') or 'UTC')
        if key in native_grains and native_grains[key]!=grain:
            issues.append(_issue('demand_periods',row,'MIXED_NATIVE_GRAIN','A series must use one native frequency and business timezone; map separate locations or reconcile explicitly','frequency'))
        native_grains[key]=grain
        local=timestamp(row['period_start']).astimezone(ZoneInfo(grain[1]))
        anchor=(local.time(),local.weekday() if grain[0]=='W' else None)
        if key in native_anchors and native_anchors[key]!=anchor:
            issues.append(_issue('demand_periods',row,'MISALIGNED_NATIVE_PERIOD','All periods must share a native business-time boundary','period_start'))
        native_anchors[key]=anchor
        periods_by_series.setdefault(key,[]).append(row)
    for records in periods_by_series.values():
        previous_end=None
        for row in sorted(records,key=lambda r:timestamp(r['period_start'])):
            start,end=timestamp(row['period_start']),timestamp(row['period_end'])
            if previous_end is not None and start<previous_end:
                issues.append(_issue('demand_periods',row,'OVERLAPPING_DEMAND_PERIOD','Demand periods cannot overlap','period_start'))
            previous_end=max(previous_end,end) if previous_end is not None else end
    sales = {(row.get('source_system','default'),row['source_event_id']):row
             for row in valid['sales_events'] if row.get('source_event_id') and row['event_type']=='SALE'}
    cancelled = {}
    for row in valid['sales_events']:
        if row['event_type']!='CANCEL':continue
        key=(row.get('linked_source_system',row.get('source_system','default')),row['linked_event_id'])
        original=sales.get(key)
        if original is None or (original['sku_id'],original['location_id'])!=(row['sku_id'],row['location_id']):
            issues.append(_issue('sales_events',row,'INVALID_CANCEL_LINK','Cancellation must reference a known sale for the same exact product/location','linked_event_id'));continue
        if timestamp(row['event_at'])<timestamp(original['event_at']):
            issues.append(_issue('sales_events',row,'CANCEL_BEFORE_SALE','Cancellation cannot precede the sale it reverses','event_at'))
        cancelled[key]=cancelled.get(key,0)+quanta(row['qty_base'])
        if cancelled[key]>quanta(original['qty_base']):
            issues.append(_issue('sales_events',row,'OVER_CANCEL','Total cancellations exceed the original sale','qty_base'))
    # Identity-bound records cannot migrate to another product/location across versions.
    for table,identifier in (('customer_commitments','commitment_id'),('inventory_movements','movement_id')):
        bound={}
        for row in valid[table]:
            key=row[identifier];identity=(row['sku_id'],row['location_id'])
            if key in bound and bound[key]!=identity:
                issues.append(_issue(table,row,'IDENTITY_REBINDING','Record ID changes product/location between versions; use a distinct or explicitly reconciled ID',identifier))
            bound[key]=identity
    # Immutable PO bindings and dated receipts are verified independently of planning.
    orders = {}; bindings = {}
    for row in valid['purchase_order_lines']:
        key = row['po_line_id']; binding = (row['sku_id'], row['location_id'], row.get('supplier_id'))
        if key in bindings and binding != bindings[key]:
            issues.append(_issue('purchase_order_lines', row, 'PO_LINE_ID_COLLISION', 'PO line is reused for different product/location/supplier; map a composite key', 'po_line_id'))
        bindings[key] = binding
        known = timestamp(row.get('known_at') or row['order_at'])
        effective=timestamp(row.get('effective_from') or row.get('cancelled_at') or known)
        version=(effective,known)
        if key not in orders or version > orders[key][0]: orders[key] = (version, row)
    receipts = {}
    for row in valid['receipts']:
        key = row['po_line_id']
        if key not in orders:
            issues.append(_issue('receipts', row, 'UNKNOWN_PO_REFERENCE', 'Receipt requires a supplied known purchase-order line', 'po_line_id')); continue
        order = orders[key][1]
        if timestamp(row['receipt_at']) < timestamp(order['order_at']):
            issues.append(_issue('receipts', row, 'RECEIPT_BEFORE_ORDER', 'Actual receipt precedes order placement', 'receipt_at'))
        receipts[key] = receipts.get(key, 0) + quanta(row['accepted_qty']) + quanta(row.get('closure_qty') or 0)
    for key, (_, row) in orders.items():
        balance = receipts.get(key, 0) + quanta(row.get('cancelled_qty') or 0)
        if row.get('status') in ('CLOSED','RECEIVED') and balance<quanta(row['ordered_qty']):
            issues.append(_issue('purchase_order_lines',row,'PO_CLOSED_WITH_UNEXPLAINED_BALANCE','Closed order needs accepted receipts, explicit closures or cancellations for every ordered unit','status'))
        if balance > quanta(row['ordered_qty']) and row.get('overreceipt_approved') is not True:
            issues.append(_issue('purchase_order_lines', row, 'PO_BALANCE_VIOLATION', 'Accepted receipts, closures and cancellations exceed the ordered quantity', 'ordered_qty'))
    for table in ('supplier_items', 'economics', 'planning_policies'):
        groups = {}
        for row in valid[table]:
            if row.get('effective_to') and cutoff and timestamp(row['effective_to']) <= cutoff: continue
            key = (row['sku_id'], row.get('location_id'), row.get('supplier_id'))
            groups.setdefault(key, []).append(row)
        for records in groups.values():
            for i, row in enumerate(records):
                for other in records[:i]:
                    begin = max(timestamp(row.get('effective_from') or '1900-01-01'), timestamp(other.get('effective_from') or '1900-01-01'))
                    end = min(timestamp(row.get('effective_to') or '9999-12-31'), timestamp(other.get('effective_to') or '9999-12-31'))
                    if begin < end:
                        issues.append(_issue(table, row, 'OVERLAPPING_EFFECTIVE_TERMS', 'More than one term applies in the same effective interval; close the replaced interval explicitly', 'effective_from'))
                        break
    supplier_groups={}
    for row in valid['supplier_items']:
        if not row.get('currency'):continue
        if cutoff and row.get('effective_to') and timestamp(row['effective_to'])<=cutoff:continue
        key=(row['supplier_id'],row['currency'])
        for other in supplier_groups.get(key,[]):
            begin=max(timestamp(row.get('effective_from') or '1900-01-01'),timestamp(other.get('effective_from') or '1900-01-01'))
            end=min(timestamp(row.get('effective_to') or '9999-12-31'),timestamp(other.get('effective_to') or '9999-12-31'))
            if begin>=end:continue
            for field in ('min_order_value','fixed_order_fee','max_order_value'):
                if row.get(field) is not None and other.get(field) is not None and decimal(row[field])!=decimal(other[field]):
                    issues.append(_issue('supplier_items',row,'CONFLICTING_SUPPLIER_GROUP_TERMS','Supplier-level '+field+' differs across effective lines in the same currency',field))
        supplier_groups.setdefault(key,[]).append(row)
    return issues


# Mapping controls expose operational fields belonging to each table. The wider
# defensive numeric checks above also reject malformed known extensions supplied
# programmatically, without advertising irrelevant purchasing controls in the UI.
MAPPABLE_FIELDS = {
 'products': ('sku_id','sku_raw','base_uom','name','category','quantity_scale','active_from','active_to','known_at'),
 'locations': ('location_id','name','timezone','business_calendar','known_at'),
 'suppliers': ('supplier_id','name','currency','timezone','order_weekdays','receive_weekdays','holidays','order_holidays','receive_holidays','cutoff','min_order_value','fixed_order_fee','max_order_value','known_at'),
 'sales_events': ('sku_id','location_id','event_at','known_at','event_type','qty_base','source_system','source_event_id','linked_event_id','linked_source_system','coverage','frequency','business_timezone','week_start','source_signed_quantity'),
 'demand_periods': ('sku_id','location_id','period_start','period_end','known_at','fulfilled_sales','returns','net_sales','frequency','coverage','availability_state','business_timezone','observed_demand','estimated_demand','demand_basis'),
 'inventory_snapshots': ('sku_id','location_id','as_of','known_at','on_hand','unusable','reserved','initial_backlog','stock_basis'),
 'supplier_items': ('sku_id','location_id','supplier_id','lead','lead_unit','pack_size','order_multiple','moq','line_cap','total_cap','purchase_to_base','purchase_uom','currency','unit_price','purchase_unit_price','price_tiers','price_tier_scope','allow_split','confirmed','constraints_confirmed','price_basis','quantity_scale','timezone','order_weekdays','receive_weekdays','holidays','order_holidays','receive_holidays','cutoff','min_order_value','fixed_order_fee','max_order_value','effective_from','effective_to','known_at'),
 'purchase_order_lines': ('sku_id','location_id','supplier_id','po_id','po_line_id','order_at','eta','known_at','effective_from','cancelled_at','ordered_qty','cancelled_qty','status','overreceipt_approved','currency','unit_price','purchase_unit_price','unit_cost','transport_cost','expedite_cost'),
 'receipts': ('receipt_id','po_line_id','receipt_at','known_at','accepted_qty','rejected_qty','closure_qty','unit_cost','currency'),
 'customer_commitments': ('sku_id','location_id','commitment_id','due_at','known_at','open_qty','status','reservation_id','reserved_qty'),
 'inventory_movements': ('sku_id','location_id','movement_id','event_at','known_at','movement_type','qty_base','linked_source_id','transfer_id','counterpart_location_id','reservation_id','commitment_id'),
 'availability': ('sku_id','location_id','period_start','period_end','known_at','availability_state','fraction_available','evidence'),
 'economics': ('sku_id','location_id','currency','effective_from','effective_to','known_at','holding_period','shortage_penalty_basis',*MONEY),
 'planning_policies': ('sku_id','location_id','effective_from','effective_to','known_at','review_periods','planning_paths','planning_horizon','service_target','shortage_mode','commitment_strategy','reservations_strategy','preferred_supplier_id','allow_partial','backlog_includes_overdue_commitments','commitments_exclude_reserved','target_metric','capacity','lead_time_mode','minimum_lead_observations','insufficient_lead_action','expected_costs','series_overrides','lead_time_scenarios_days','lead_scenarios_confirmed','allocation_objective','max_cost_candidates','max_joint_scenarios','scenario_seed','joint_demand_lead_scenarios','pipeline_eta_scenarios','pipeline_delay_scenarios_days','pipeline_delays_confirmed','pipeline_delay_reason','pipeline_delay_known_at'),
}


def table_fields(table):
    """Supported practical source mappings, excluding importer-owned lineage."""
    return MAPPABLE_FIELDS[table]
