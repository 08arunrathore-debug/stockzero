"""Point-in-time views and per-product capability checks; missing is not zero."""
from copy import deepcopy
from datetime import timedelta
from stockzero.domain.schemas import CanonicalDataset,Issue,QualityReport,quanta,timestamp,series_key
from .pipeline import _aggregate_events
from stockzero.domain.contracts import validate_contracts, validate_record

AVAILABILITY={'OBSERVED_AVAILABLE','OBSERVED_STOCKOUT','SUSPECTED_STOCKOUT','UNKNOWN_AVAILABILITY'}


def known_rows(records,as_of,event_field=None):
    cutoff=timestamp(as_of); result=[]
    for row in records:
        event=row.get(event_field) if event_field else None
        known=row.get('known_at') or event or next((row.get(f) for f in ('effective_from','event_at','receipt_at','order_at','as_of','period_end','due_at') if row.get(f)),None)
        if known and timestamp(known)>cutoff:continue
        if event_field and event and timestamp(event)>cutoff:continue
        result.append(row)
    return result


def demand_as_of(dataset,as_of):
    cutoff=timestamp(as_of)
    direct=[deepcopy(r) for r in dataset['demand_periods'] if not r.get('derived_from_events')]
    if dataset['sales_events']:
        temp=CanonicalDataset(tables={'sales_events':deepcopy(known_rows(dataset['sales_events'],as_of,'event_at')),
                                      'products':deepcopy(dataset['products'])})
        _aggregate_events(temp,{})
        direct.extend(temp['demand_periods'])
    rows=[r for r in direct if timestamp(r['period_end'])<=cutoff and timestamp(r.get('known_at') or r['period_end'])<=cutoff]
    # Match business instants, not their equivalent ISO spellings. Keep the
    # latest as-of annotation; contract validation rejects tied conflicting versions.
    annotations={}
    for annotation in known_rows(dataset['availability'],as_of,'period_start'):
        key=(annotation['sku_id'],annotation['location_id'],timestamp(annotation['period_start']))
        known=timestamp(annotation.get('known_at') or annotation['period_start'])
        if key not in annotations or known>annotations[key][0]:
            annotations[key]=(known,annotation['availability_state'])
    if annotations:
        for row in rows:
            key=(row['sku_id'],row['location_id'],timestamp(row['period_start']))
            if key in annotations:row['availability_state']=annotations[key][1]
    return rows


def effective_rows(records,as_of):
    cutoff=timestamp(as_of)
    return [r for r in known_rows(records,as_of) if (not r.get('effective_from') or timestamp(r['effective_from'])<=cutoff)
            and (not r.get('effective_to') or cutoff<timestamp(r['effective_to']))]


def effective_policy(dataset,sku,location,as_of,settings):
    """The same effective settings are used at validation and execution."""
    settings=settings or {}
    matched=[r for r in effective_rows(dataset['planning_policies'],as_of)
             if r['sku_id']==sku and r.get('location_id',location)==location]
    if len(matched)>1:raise ValueError('AMBIGUOUS_EFFECTIVE_POLICY')
    return {**settings,**settings.get('series_overrides',{}).get(series_key(sku,location),{}),
            **(matched[0] if matched else {})}


def latest_versions(records,id_field,as_of,event_field=None):
    versions={}
    for row in known_rows(records,as_of,event_field):
        key=row[id_field];known=timestamp(row.get('known_at') or row.get(event_field) or row.get('effective_from') or '1900-01-01')
        if key not in versions or known>versions[key][0]:versions[key]=(known,row)
        elif known==versions[key][0] and {k:v for k,v in row.items() if k!='source_refs'}!={k:v for k,v in versions[key][1].items() if k!='source_refs'}:
            raise ValueError('CONFLICTING_RECORD_VERSION: '+id_field)
    return [row for _,row in versions.values()]


def latest_snapshot(records,sku,location,as_of):
    rows=[r for r in known_rows(records,as_of,'as_of') if (r['sku_id'],r['location_id'])==(sku,location)]
    if not rows:return None
    latest=max(timestamp(r['as_of']) for r in rows)
    candidates=[{**r,'as_of':latest.isoformat()} for r in rows if timestamp(r['as_of'])==latest]
    return latest_versions(candidates,'as_of',as_of,'as_of')[0]


def validate_dataset(dataset,mode='forecast',as_of=None,confirmed_absence=(),max_snapshot_age_days=7,settings=None):
    if mode not in ('forecast','basic','advanced'):raise ValueError('Mode must be forecast, basic or advanced')
    cutoff=timestamp(as_of); report=QualityReport(mode,cutoff.isoformat())
    report.issues.extend(validate_contracts(dataset, cutoff))
    # Report malformed canonical fields before timestamp/ledger helpers consume them.
    # The invalid rows never become inferred zeros or successful plan inputs.
    dataset=CanonicalDataset(tables={table:[row for row in records if not validate_record(table,row)]
        for table,records in dataset.tables.items()}, provenance=dataset.provenance,
        warnings=dataset.warnings, assumptions=dataset.assumptions)
    for issue in dataset.warnings:
        if isinstance(issue,str):issue={'severity':'WARNING','code':'IMPORT_NOTE','message':issue}
        if not isinstance(issue,dict) or issue.get('severity') not in ('ERROR','WARNING','INFO') or not isinstance(issue.get('code'),str) or not isinstance(issue.get('message'),str):
            report.issues.append(Issue('ERROR','INVALID_IMPORT_ISSUE','Import issue metadata has invalid severity/code/message'));continue
        try:
            if issue.get('known_at') and timestamp(issue['known_at'])>cutoff:continue
        except (ValueError,TypeError):
            report.issues.append(Issue('ERROR','INVALID_IMPORT_ISSUE','Import issue has malformed known_at timestamp'));continue
        report.issues.append(Issue(**{k:v for k,v in issue.items() if k in Issue.__dataclass_fields__}))
    periods=demand_as_of(dataset,cutoff)
    keys={(r['sku_id'],r['location_id']) for r in periods}
    keys.update((r['sku_id'],r['location_id']) for r in known_rows(dataset['inventory_snapshots'],cutoff,'as_of'))
    keys.update((r['sku_id'],r['location_id']) for r in effective_rows(dataset['supplier_items'],cutoff) if r.get('location_id'))
    keys.update((i.sku_id,i.location_id) for i in report.issues if i.sku_id and i.location_id)
    if not keys:report.issues.append(Issue('ERROR','NO_SERIES','No product/location demand series was supplied'))
    for sku,location in sorted(keys):
        def add(severity,code,message):report.issues.append(Issue(severity,code,message,sku_id=sku,location_id=location))
        rows=[r for r in periods if (r['sku_id'],r['location_id'])==(sku,location)]
        errors=[i for i in report.issues if i.severity=='ERROR' and (not i.sku_id or i.sku_id==sku) and (not i.location_id or i.location_id==location)]
        base_valid=not errors
        indices=[timestamp(r['period_start']) for r in rows]
        if len(indices)!=len(set(indices)):
            add('ERROR','DUPLICATE_PERIOD','Repeated period totals must not be summed blindly');base_valid=False
        usable=0
        for row in rows:
            try:
                quanta(row['fulfilled_sales'],'fulfilled_sales')
                if row.get('availability_state','UNKNOWN_AVAILABILITY') not in AVAILABILITY:raise ValueError('Unknown availability state')
                if not isinstance(row.get('coverage'),bool):raise ValueError('Coverage must be explicitly true or false')
                if timestamp(row['period_start'])>=timestamp(row['period_end']):raise ValueError('Invalid half-open period')
                usable+=row['coverage'] and row.get('availability_state') not in ('OBSERVED_STOCKOUT','SUSPECTED_STOCKOUT')
            except (ValueError,KeyError) as exc:
                add('ERROR','INVALID_PERIOD',str(exc));base_valid=False
        if not usable and series_key(sku,location) in (settings or {}).get('manual_series',[]):
            add('WARNING','MANUAL_FORECAST_UNCALIBRATED','Explicit manual forecast supplied; no historical calibration is established')
        elif not usable:add('ERROR','NO_USABLE_HISTORY','No covered uncensored observations; enter an explicit manual forecast');base_valid=False
        elif usable<8:add('WARNING','VERY_SHORT_HISTORY','Fewer than eight observations; uncertainty is not established')
        flags=['FORECAST_ONLY'] if base_valid else []
        if mode!='forecast' and base_valid:
            try:stock=latest_snapshot(dataset['inventory_snapshots'],sku,location,cutoff)
            except ValueError as exc:add('ERROR','CONFLICTING_SNAPSHOT',str(exc));stock=None
            terms=[r for r in effective_rows(dataset['supplier_items'],cutoff) if r['sku_id']==sku and r.get('location_id',location)==location]
            ready=True
            try:policy=effective_policy(dataset,sku,location,cutoff,settings)
            except ValueError as exc:add('ERROR','AMBIGUOUS_EFFECTIVE_POLICY',str(exc));policy=settings or {};ready=False
            if not stock:add('ERROR','CURRENT_STOCK_REQUIRED','Supply an inventory snapshot known by the planning origin');ready=False
            elif cutoff-timestamp(stock['as_of'])>timedelta(days=max_snapshot_age_days):add('ERROR','STALE_SNAPSHOT','Stock snapshot exceeds the declared age tolerance');ready=False
            elif stock.get('stock_basis') not in ('physical','available'):add('ERROR','STOCK_BASIS_REQUIRED','Confirm physical stock or stock already net of reservations');ready=False
            if stock:
                try:
                    on_hand=quanta(stock['on_hand']);unusable=quanta(stock.get('unusable') or 0);reserved=quanta(stock.get('reserved') or 0)
                    quanta(stock.get('initial_backlog') or 0)
                    if stock.get('stock_basis')=='physical' and unusable+reserved>on_hand:raise ValueError('Unusable and reserved stock exceed physical stock')
                except (ValueError,KeyError) as exc:add('ERROR','INVALID_STOCK_QUANTITY',str(exc));ready=False
            preferred=policy.get('preferred_supplier_id')
            eligible=[t for t in terms if not preferred or t['supplier_id']==preferred]
            if not eligible or any(t.get('confirmed') is not True for t in eligible):add('ERROR','UNKNOWN_SUPPLIER_TERMS','Confirm lead time, units and applicable quantity rules');ready=False
            if any(any(t.get(f) is None for f in ('lead','lead_unit','pack_size','order_multiple','moq')) for t in eligible):
                add('ERROR','UNKNOWN_SUPPLIER_RULE','Supply explicit lead units, pack, multiple and MOQ (zero is permitted)');ready=False
            if len(terms)>1 and not preferred:add('ERROR','PREFERRED_SUPPLIER_REQUIRED','Select an effective eligible supplier explicitly');ready=False
            if preferred and not any(t['supplier_id']==preferred for t in terms):add('ERROR','INELIGIBLE_PREFERRED_SUPPLIER','Preferred supplier has no effective terms');ready=False
            dated=True
            from stockzero.replenishment.lead_time import known_po_versions
            try:orders=[row for _,row in known_po_versions(dataset['purchase_order_lines'],cutoff).values()]
            except ValueError as exc:add('ERROR','PO_VERSION_CONFLICT',str(exc));orders=[];ready=False
            try:commitments=latest_versions(dataset['customer_commitments'],'commitment_id',cutoff)
            except ValueError as exc:add('ERROR','COMMITMENT_VERSION_CONFLICT',str(exc));commitments=[];ready=False
            for table,records in (('purchase_order_lines',orders),('customer_commitments',commitments)):
                scoped=any((r['sku_id'],r['location_id'])==(sku,location) for r in records)
                absence=policy.get('confirmed_absence',confirmed_absence)
                if not scoped and table not in absence:
                    add('ERROR','ABSENCE_CONFIRMATION_REQUIRED','Confirm absence or import as-of '+table+' for this product/location');ready=False
            dated_receipts=known_rows(dataset['receipts'],cutoff,'receipt_at')
            for order in orders:
                if (order['sku_id'],order['location_id'])!=(sku,location) or order.get('status') in ('CANCELLED','CLOSED'):continue
                accounted=sum(quanta(r['accepted_qty'])+quanta(r.get('closure_qty') or 0) for r in dated_receipts if r['po_line_id']==order['po_line_id'])+quanta(order.get('cancelled_qty') or 0)
                if accounted>=quanta(order['ordered_qty']):continue
                if not order.get('eta') or timestamp(order['eta'])<cutoff:
                    dated=False;add('WARNING','UNCERTAIN_RECEIPT_DATE','An open order is overdue or undated; it is not counted as on-time supply')
            product=next((p for p in dataset['products'] if p['sku_id']==sku),{})
            if product.get('base_uom') in (None,'','UNCONFIRMED'):add('ERROR','UOM_UNRESOLVED','Confirm base units and exact quantity conversions');ready=False
            if ready:
                flags.append('DATED_PLAN' if dated else 'APPROXIMATE_PLAN')
                if mode=='advanced' and not dated:add('ERROR','DATED_SUPPLY_REQUIRED','Advanced mode needs corrected receipt dates')
        report.capabilities[series_key(sku,location)]={'flags':flags,'usable_observations':int(usable),
            'issues':[i.code for i in report.issues if (not i.sku_id or i.sku_id==sku) and (not i.location_id or i.location_id==location)]}
    return report
