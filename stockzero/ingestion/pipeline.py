"""Confirmed source mappings, exact normalization and source reconciliation."""
from collections import defaultdict
from copy import deepcopy
from datetime import date, datetime, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from hashlib import sha256
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from date_parsing import parse_week_date
from stockzero.domain.schemas import CanonicalDataset,TABLES,decimal,quanta,serialize,timestamp,currency_code
from .readers import ImportLimits,read_tables,source_bytes,check_source

ALIASES={
 'sku_id':['sku','sku code','stock code','item code','item','article no','product id','material code','artikelnummer','référence','codigo producto','商品コード'],
 'location_id':['location','branch','warehouse','store','warehouse code'],
 'event_at':['date','invoice date','posting date','transaction date','fecha','datum','日付','तारीख'],
 'period_start':['week date','week','period','sales date'],
 'quantity':['qty','quantity','units sold','sales qty','units','cantidad','quantité','menge','数量','मात्रा'],
 'source_event_id':['line id','event id','transaction id'],
 'event_type':['type','event type','transaction type'],
 'on_hand':['on hand','stock on hand','physical stock','closing stock'],
 'as_of':['snapshot date','as of','stock date'],
 'supplier_id':['supplier','vendor','vendor code'],
 'unit_price':['unit price','purchase price','base unit cost'],
 'pack_size':['pack size','base units per pack'],
 'moq':['moq','minimum order quantity'],
 'lead':['lead days','lead time','lead time days'],
 'eta':['eta','expected receipt date','delivery date'],
 'ordered_qty':['ordered qty','order quantity'],
 'po_line_id':['po line id','po line','purchase order line'],
 'receipt_at':['receipt date','received date'],
 'accepted_qty':['accepted qty','received qty'],
}
REQUIRED={
 'products':['sku_id','base_uom'],
 'sales_events':['sku_id','event_at','quantity'],
 'demand_periods':['sku_id','period_start','quantity'],
 'inventory_snapshots':['sku_id','as_of','on_hand'],
 'supplier_items':['sku_id','supplier_id','lead'],
 'purchase_order_lines':['sku_id','supplier_id','po_line_id','order_at','ordered_qty','status'],
 'receipts':['receipt_id','po_line_id','receipt_at','accepted_qty'],
 'customer_commitments':['sku_id','commitment_id','due_at','open_qty'],
 'inventory_movements':['sku_id','movement_id','event_at','quantity','movement_type'],
 'economics':['sku_id','currency'],
 'availability':['sku_id','period_start','availability_state'],
 'suppliers':['supplier_id'], 'locations':['location_id'], 'planning_policies':['sku_id'],
}
DATE_FIELDS={'event_at','known_at','as_of','order_at','eta','receipt_at','due_at','effective_from','effective_to','active_from','active_to','period_start','period_end'}
QTY_FIELDS={'on_hand','unusable','reserved','initial_backlog','ordered_qty','cancelled_qty','accepted_qty','rejected_qty','closure_qty','open_qty','pack_size','order_multiple','moq','line_cap','total_cap','purchase_to_base','quantity_scale','lead','review_periods','capacity'}
MONEY_FIELDS={'unit_price','purchase_unit_price','unit_cost','stockout_cost','holding_cost','min_order_value','fixed_order_fee','max_order_value'}
BOOL_FIELDS={'confirmed','allow_split','coverage','constraints_confirmed','overreceipt_approved'}


def _name(value):
    return re.sub(r'[^\w]+',' ',str(value).lower(),flags=re.UNICODE).replace('_',' ').strip()


def headers(table,selection):
    rows=table['rows']; start=int(selection.get('header_row',1))-1
    count=int(selection.get('header_rows',1))
    if start<0 or count<1 or start+count>len(rows):raise ValueError('INVALID_HEADER_RANGE')
    width=max(len(r) for r in rows[start:start+count]); result=[]
    header_values=[list(r)+[None]*(width-len(r)) for r in rows[start:start+count]]
    if count>1:
        from openpyxl.utils.cell import range_boundaries
        for merged in table.get('merged_ranges',[]):
            a,b,c,d=range_boundaries(merged)
            if start<b<=start+count:
                value=rows[b-1][a-1] if a<=len(rows[b-1]) else None
                for column in range(a-1,min(c,width)):header_values[b-1-start][column]=value
    for col in range(width):
        parts=[]
        for r in header_values:
            value=r[col] if col<len(r) else None
            if value is not None and str(value).strip():parts.append(str(value).strip())
        result.append(' / '.join(dict.fromkeys(parts)))
    selected=selection.get('range')
    first,last=0,width
    if selected:
        from openpyxl.utils.cell import range_boundaries
        a,b,c,d=range_boundaries(selected)
        if not b<=start+1<=d:raise ValueError('Header outside selected range')
        first,last=a-1,c
    values=result[first:last]
    if len([x for x in values if x])!=len(set(x for x in values if x)):
        raise ValueError('DUPLICATE_HEADERS: select an unambiguous table range')
    return values,first,last,start+count


def inspect_sources(files,limits=None):
    limits=limits or ImportLimits()
    if len(files)>limits.files:raise ValueError('FILE_COUNT_LIMIT')
    if sum(len(s[1]) if isinstance(s,tuple) else Path(s).stat().st_size for s in files)>limits.total_bytes:raise ValueError('COMBINED_FILE_SIZE_LIMIT')
    tables=[]
    names=[]
    for source in files:
        name=source[0] if isinstance(source,tuple) else Path(source).name
        if name in names:raise ValueError('Duplicate source filenames; use distinct names')
        names.append(name)
        for table in read_tables(source,limits=limits,preview=True):
            candidates=[];header_metadata={}
            for index,row in enumerate(table['rows']):
                nonempty=[v for v in row if v is not None and str(v).strip()]
                if len(nonempty)>=2 and any(isinstance(v,str) for v in nonempty):
                    candidates.append(index+1)
                    header_metadata[str(index+1)]={'headers':[str(v).strip() if v is not None else '' for v in row],
                        'fingerprint':sha256(json.dumps(row,default=str).encode()).hexdigest()}
            sample=table.pop('rows')
            tables.append({**table,'preview':serialize([r[:limits.preview_columns] for r in sample]),
                           'header_candidates':candidates,'header_metadata':header_metadata})
    return {'schema_version':'2.0','tables':tables,'limits':serialize(limits),
            'note':'Previews are bounded; mappings and data completeness require confirmation.'}


def suggest_mappings(inspection,profile=None):
    proposals=[]
    for table in inspection['tables']:
        if not table['header_candidates']:continue
        best=None
        for number in table['header_candidates']:
            row=table['preview'][number-1]; suggestions={}
            for field,aliases in ALIASES.items():
                scored=[]
                for col,value in enumerate(row):
                    if value is None:continue
                    text=_name(value)
                    names=[_name(field),*aliases]
                    exact=text in names
                    similarity=max(SequenceMatcher(None,text,alias).ratio() for alias in names)
                    # Scores are suggestion heuristics, not confidence probabilities.
                    score=1. if exact else .70*similarity
                    scored.append((score,str(value)))
                scored.sort(reverse=True)
                if scored and scored[0][0]>=.45:
                    margin=scored[0][0]-(scored[1][0] if len(scored)>1 else 0)
                    column=next(i for i,v in enumerate(row) if str(v)==scored[0][1])
                    sample=[r[column] for r in table['preview'][number:number+20] if column<len(r) and r[column] not in (None,'')]
                    compatible=None
                    if field in QTY_FIELDS or field in MONEY_FIELDS or field=='quantity':
                        count=0
                        for value in sample:
                            try:parse_number(value,{});count+=1
                            except ValueError:pass
                        compatible=count/len(sample) if sample else None
                    elif field in DATE_FIELDS:
                        count=0
                        for value in sample:
                            try:parse_date(value,{});count+=1
                            except (ValueError,TypeError):pass
                        compatible=count/len(sample) if sample else None
                    suggestions[field]={'source_column':scored[0][1],'score':scored[0][0],
                        'margin':margin,'sample_nonempty':len(sample),'typed_compatibility':compatible,
                        'preselect':scored[0][0]>=.9 and margin>=.15 and (compatible is None or compatible>=.9)}
            strength=sum(v['preselect'] for v in suggestions.values())
            if best is None or strength>best[0]:best=(strength,number,suggestions)
        _,number,suggestions=best
        fingerprint=table.get('header_metadata',{}).get(str(number),{}).get('fingerprint') or sha256(json.dumps(table['preview'][number-1],default=str).encode()).hexdigest()
        proposals.append({'source_name':table['source_name'],'sheet':table['sheet'],'header_row':number,
                          'schema_fingerprint':fingerprint,'suggestions':suggestions,'confirmed':False})
    if profile:
        saved={(t['source_name'],t['sheet']):t for t in profile.get('tables',[])}
        for proposal in proposals:
            previous=saved.get((proposal['source_name'],proposal['sheet']))
            proposal['profile_status']='MATCH' if previous and previous.get('schema_fingerprint')==proposal['schema_fingerprint'] else 'REVIEW_REQUIRED'
    return {'schema_version':'2.0','tables':proposals,'confirmed':False}


def parse_number(value,rules):
    if isinstance(value,str):
        value=value.strip()
        sep=rules.get('decimal_separator','.')
        thousands=rules.get('thousands_separator','')
        if sep==thousands or len(sep)!=1 or (thousands and len(thousands)!=1):
            raise ValueError('Invalid decimal/thousands separator settings')
        if thousands and thousands in value:
            integral=value.split(sep)[0].lstrip('+-')
            if not re.fullmatch(r'\d{1,3}(?:'+re.escape(thousands)+r'\d{3})+',integral):
                raise ValueError('Invalid thousands grouping')
            value=value.replace(thousands,'')
        value=value.replace(sep,'.')
    return decimal(value,'numeric value',nonnegative=False)


def parse_date(value,rules):
    if isinstance(value,(int,float,Decimal)) and not isinstance(value,bool):
        raise ValueError('Unformatted numeric dates are ambiguous; choose real Excel dates or ISO text')
    if isinstance(value,datetime):result=value
    elif isinstance(value,date):result=datetime.combine(value,datetime.min.time())
    else:
        try:result=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        except ValueError:
            if rules.get('datetime_format'):result=datetime.strptime(str(value),rules['datetime_format'])
            else:result=parse_week_date(value,rules.get('date_format','auto')).to_pydatetime()
    if result.tzinfo is None:
        zone=ZoneInfo(rules.get('timezone','UTC'));candidates=[result.replace(tzinfo=zone,fold=fold) for fold in (0,1)]
        valid=[v for v in candidates if v.astimezone(ZoneInfo('UTC')).astimezone(zone).replace(tzinfo=None)==result]
        if not valid:raise ValueError('NONEXISTENT_LOCAL_TIME')
        if len(valid)==2 and valid[0].utcoffset()!=valid[1].utcoffset() and rules.get('dst_fold') not in (0,1):raise ValueError('AMBIGUOUS_LOCAL_TIME: supply offset or explicit dst_fold')
        result=candidates[int(rules.get('dst_fold',0))]
    return timestamp(result).isoformat()


def _period(value,frequency,week_start=0,timezone='UTC'):
    dt=timestamp(value).astimezone(ZoneInfo(timezone))
    if frequency=='D':start=dt.replace(hour=0,minute=0,second=0,microsecond=0);end=start+timedelta(days=1)
    elif frequency=='W':
        start=(dt-timedelta(days=(dt.weekday()-week_start)%7)).replace(hour=0,minute=0,second=0,microsecond=0);end=start+timedelta(days=7)
    elif frequency=='MS':
        start=dt.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
        end=(pd.Timestamp(start)+pd.offsets.MonthBegin(1)).to_pydatetime()
    else:raise ValueError('Frequency must be D, W or MS; no monthly-to-weekly allocation')
    return timestamp(start).isoformat(),timestamp(end).isoformat()


def normalize_sources(files,confirmed_mapping,rules=None):
    if confirmed_mapping.get('confirmed') is not True:raise ValueError('MAPPING_CONFIRMATION_REQUIRED')
    rules=rules or {}; limits=ImportLimits(**rules.get('limits',{}))
    if len(files)>limits.files:raise ValueError('FILE_COUNT_LIMIT')
    sources={};total_bytes=0
    for source in files:
        name,content,_=check_source(source,limits);total_bytes+=len(content)
        if total_bytes>limits.total_bytes:raise ValueError('COMBINED_FILE_SIZE_LIMIT')
        if name in sources:raise ValueError('Duplicate source names')
        sources[name]=(name,content)
    if len(sources)!=len(files):raise ValueError('Duplicate source names')
    dataset=CanonicalDataset(assumptions=deepcopy(rules.get('assumptions',[])))
    seen=set(); ids={}; recon=[]
    for selection in confirmed_mapping.get('tables',[]):
        if selection.get('confirmed',True) is not True:raise ValueError('TABLE_CONFIRMATION_REQUIRED')
        target=selection['target']
        if target not in TABLES:raise ValueError('Unknown canonical target table')
        source=sources[selection['source_name']]
        options={**rules,**selection.get('rules',{})}
        tables=read_tables(source,{**options,'selected_sheets':[selection['sheet']]},limits)
        table=next((t for t in tables if t['sheet']==selection['sheet']),None)
        if table is None:raise ValueError('Mapped worksheet is unavailable')
        names,left,right,first=headers(table,selection)
        fingerprint=sha256(json.dumps(table['rows'][int(selection.get('header_row',1))-1],default=str).encode()).hexdigest()
        if selection.get('schema_fingerprint') and selection['schema_fingerprint']!=fingerprint:
            raise ValueError('PROFILE_DRIFT: headers changed; review mappings and units')
        identity=sha256(json.dumps(serialize({'sha':table['source_sha256'],'selection':selection,'rules':options}),sort_keys=True).encode()).hexdigest()
        if identity in seen:continue
        seen.add(identity)
        columns=selection.get('columns',{})
        if len(columns.values())!=len(set(columns.values())):raise ValueError('MAPPING_COLLISION')
        if set(columns.values())-set(names):raise ValueError('Mapped column not present in selected table')
        defaults=selection.get('defaults',{})
        required=REQUIRED[target]
        transforms=selection.get('transforms',{})
        if set(transforms)&set(columns):raise ValueError('TRANSFORM_MAPPING_COLLISION')
        missing=set(required)-set(columns)-set(defaults)-set(transforms)
        if selection.get('layout')=='wide':missing.discard('quantity');missing.discard('period_start')
        if missing:raise ValueError('Missing mappings: '+', '.join(sorted(missing)))
        positions={field:names.index(source_name)+left for field,source_name in columns.items()}
        end=len(table['rows'])
        if selection.get('range'):
            from openpyxl.utils.cell import range_boundaries
            end=min(end,range_boundaries(selection['range'])[3])
        totals={'source_records':0,'accepted_records':0,'rejected_records':0,'excluded_records':0,'duplicate_records':0,
                'source_signed_quantity':Decimal(0),'accepted_signed_quantity':Decimal(0),'rejected_signed_quantity':Decimal(0),'excluded_signed_quantity':Decimal(0),'duplicate_signed_quantity':Decimal(0)}
        controls={};unquantified=0
        for row_number,row in enumerate(table['rows'][first:end],first+1):
            if all(v is None or v=='' for v in row):continue
            totals['source_records']+=1
            ref=f"{table['source_sha256']}:{selection['sheet']}!R{row_number}"
            record={**defaults,**{field:row[position] if position<len(row) else None for field,position in positions.items()}}
            raw_qty=Decimal(0);raw_fields={}
            def classify(category):
                for field,value in raw_fields.items():controls[field][category]+=value
            try:
                if [str(v).strip() if v is not None else '' for v in row[left:right]]==names:
                    if options.get('allow_repeated_headers') is not True:raise ValueError('REPEATED_HEADER_REQUIRES_RULE')
                    totals['excluded_records']+=1;continue
                for field,transform in transforms.items():
                    values=[row[names.index(column)+left] for column in transform['columns']]
                    if any(v in (None,'') for v in values):raise ValueError('MISSING_TRANSFORM_INPUT')
                    if transform['operation']=='concat':record[field]=str(transform.get('separator','|')).join(str(v) for v in values)
                    elif transform['operation']=='multiply':
                        product=Decimal(1)
                        for value in values:product*=parse_number(value,options)
                        record[field]=product
                    else:raise ValueError('UNSUPPORTED_TRANSFORM')
                for field in QTY_FIELDS&set(record):
                    control=controls.setdefault(field,{**{k:Decimal(0) for k in ('source','accepted','rejected','excluded','duplicate')},'unquantified_records':0})
                    if record[field] in (None,''):control['unquantified_records']+=1;continue
                    try:value=parse_number(record[field],options)
                    except ValueError:control['unquantified_records']+=1;raise
                    raw_fields[field]=value;control['source']+=value
                if 'quantity' in record and record['quantity'] not in (None,''):
                    try:raw_qty=parse_number(record['quantity'],options)
                    except ValueError:unquantified+=1;raise
                    totals['source_signed_quantity']+=raw_qty
                elif 'quantity' in record:unquantified+=1
                exclude=options.get('exclude_contains',{})
                if any(any(term.casefold() in str(record.get(field,'')).casefold() for term in terms) for field,terms in exclude.items()):
                    totals['excluded_records']+=1;totals['excluded_signed_quantity']+=raw_qty;classify('excluded');continue
                for field in required:
                    if selection.get('layout')=='wide' and field in ('quantity','period_start'):continue
                    if record.get(field) in (None,''):raise ValueError(f'MISSING_{field.upper()}: missing values/formula caches are not zero')
                for field in ('sku_id','supplier_id','location_id','source_event_id','linked_event_id','po_line_id','receipt_id','commitment_id','movement_id'):
                    if field in record:
                        value=record[field]
                        if value is None or value=='':
                            record[field]=None;continue
                        if isinstance(value,(int,float)):
                            dataset.warnings.append({'severity':'WARNING','code':'NUMERIC_IDENTIFIER','message':'Numeric identifiers may have lost leading zeros','source_ref':ref,'sku_id':str(record.get('sku_id',''))})
                            value=str(int(value)) if value==int(value) else str(value)
                        record[field]=str(value)
                if 'sku_id' in record:
                    record['sku_raw']=record['sku_id']
                    record['sku_id']=options.get('sku_crosswalk',{}).get(record['sku_id'],record['sku_id'])
                if target not in ('products','suppliers','locations','receipts') and not record.get('location_id'):
                    if options.get('single_location_confirmed') is not True:raise ValueError('LOCATION_CONFIRMATION_REQUIRED')
                    record['location_id']=options.get('single_location_id','default')
                    if not record['location_id']:raise ValueError('EMPTY_LOCATION_ID')
                for field,value in list(record.items()):
                    if value in (None,''):
                        record[field]=None;continue
                    if field in DATE_FIELDS:record[field]=parse_date(value,options)
                    elif field=='currency':record[field]=currency_code(value)
                    elif field in QTY_FIELDS:
                        factor=options.get('quantity_factors',{}).get(field,1)
                        record[field]=quanta(parse_number(value,options)*decimal(factor),field)
                    elif field in MONEY_FIELDS:record[field]=str(decimal(parse_number(value,options),field))
                    elif field in BOOL_FIELDS:
                        if str(value).casefold() not in ('true','false','1','0'):raise ValueError('Explicit boolean required for '+field)
                        record[field]=str(value).casefold() in ('true','1')
                if target=='supplier_items' and record.get('unit_price') is not None and record.get('purchase_to_base',1)>1:
                    basis=options.get('price_basis')
                    if basis not in ('purchase_uom','base_quantum'):raise ValueError('PRICE_BASIS_CONFIRMATION_REQUIRED')
                    if basis=='purchase_uom':
                        record['purchase_unit_price']=record['unit_price']
                        record['unit_price']=str(decimal(record['unit_price'])/record['purchase_to_base'])
                expanded=[record]
                if selection.get('layout')=='wide':
                    if target!='demand_periods':raise ValueError('Wide input must map native demand periods')
                    expanded=[]; raw_qty=Decimal(0)
                    for column,period in selection.get('period_columns',{}).items():
                        if column not in names:raise ValueError('Wide period header changed')
                        value=row[names.index(column)+left]
                        if value in (None,''):raise ValueError('MISSING_WIDE_QUANTITY: blank period is not zero')
                        number=parse_number(value,options)
                        totals['source_signed_quantity']+=number
                        raw_qty+=number
                        expanded.append({**record,'period_start':parse_date(period,options),'quantity':number})
                    if not expanded:raise ValueError('Confirm wide date-column mapping')
                pending=[];pending_ids={};duplicate=False
                for output in expanded:
                    output=deepcopy(output);output['source_refs']=[ref]
                    if 'quantity' in output:
                        quantity=parse_number(output.pop('quantity'),options)
                        factor=decimal(options.get('uom_conversions',{}).get(str(output.get('uom','')),options.get('quantity_factor',1)))
                        scale=quanta(options.get('quantity_scale',1),'quantity_scale',positive=True)
                        signed=quantity*factor*scale
                        if signed!=signed.to_integral_value():raise ValueError('UOM_UNRESOLVED: quantity is not exact base quanta')
                        if target=='sales_events':
                            kind=str(output.get('event_type','SALE')).upper()
                            kind=options.get('event_types',{}).get(kind,kind)
                            if quantity<0 and kind=='SALE':
                                if options.get('negative_quantity')!='RETURN':raise ValueError('NEGATIVE_SALE_SEMANTICS_REQUIRED')
                                kind='RETURN'
                            if kind not in ('SALE','RETURN','CANCEL','CORRECTION'):raise ValueError('UNKNOWN_EVENT_TYPE')
                            output.update(event_type=kind,qty_base=quanta(abs(signed)),source_signed_quantity=str(quantity),source_system=options.get('source_system','default'),
                                frequency=options.get('frequency','W'),coverage=options.get('complete_extract') is True,
                                business_timezone=options.get('timezone','UTC'),week_start=int(options.get('week_start',0)))
                            if kind=='CANCEL' and not output.get('linked_event_id'):raise ValueError('CANCEL_LINK_REQUIRED')
                            if kind=='CORRECTION':raise ValueError('Corrections require explicit replacement records; automatic accounting is unsupported')
                        elif target=='demand_periods':
                            output.update(fulfilled_sales=quanta(signed),frequency=options.get('frequency','W'),coverage=options.get('complete_extract') is True,
                                          business_timezone=options.get('timezone','UTC'),availability_state=output.get('availability_state','UNKNOWN_AVAILABILITY'))
                            start,stop=_period(output['period_start'],output['frequency'],int(options.get('week_start',0)),options.get('timezone','UTC'))
                            if timestamp(start)!=timestamp(output['period_start']):raise ValueError('UNALIGNED_PERIOD: use a confirmed period-start date')
                            output.update(period_start=start,period_end=stop)
                        else:output['qty_base']=quanta(abs(signed))
                    event_id=output.get('source_event_id') if target=='sales_events' else None
                    if event_id:
                        key=(options.get('source_system','default'),event_id)
                        semantic={k:v for k,v in output.items() if k!='source_refs'}
                        if key in ids:
                            if ids[key]!=semantic:raise ValueError('EVENT_ID_CONFLICT')
                            duplicate=True;continue
                        pending_ids[key]=semantic
                    pending.append(output)
                if duplicate and not pending:
                    totals['duplicate_records']+=1;totals['duplicate_signed_quantity']+=raw_qty
                    classify('duplicate')
                else:
                    dataset[target].extend(pending);ids.update(pending_ids)
                    totals['accepted_records']+=1;totals['accepted_signed_quantity']+=raw_qty
                    classify('accepted')
            except (ValueError,TypeError,KeyError,IndexError) as exc:
                totals['rejected_records']+=1;totals['rejected_signed_quantity']+=raw_qty
                classify('rejected')
                error_location=record.get('location_id') or (options.get('single_location_id') if options.get('single_location_confirmed') is True else '')
                dataset.warnings.append({'severity':'ERROR','code':str(exc).split(':')[0],'message':str(exc),
                    'table':target,'source_ref':ref,'sku_id':str(record.get('sku_id') or ''),'location_id':str(error_location or '')})
        reconciliation={**totals,'source':table['source_name'],'sheet':table['sheet'],'target':target,
            'quantity_balanced':totals['source_signed_quantity']==sum(totals[k] for k in ('accepted_signed_quantity','rejected_signed_quantity','excluded_signed_quantity','duplicate_signed_quantity')),
            'unquantified_quantity_records':unquantified,'complete_quantity_reconciliation':unquantified==0,
            'field_controls':controls,'record_counts_balanced':totals['source_records']==sum(totals[k] for k in ('accepted_records','rejected_records','excluded_records','duplicate_records'))}
        for field,values in controls.items():values['balanced']=values['source']==sum(values[k] for k in ('accepted','rejected','excluded','duplicate'))
        if not reconciliation['quantity_balanced']:
            dataset.warnings.append({'severity':'ERROR','code':'RECONCILIATION_FAILURE','message':'Source quantity does not reconcile','table':target})
        recon.append(serialize(reconciliation))
        dataset.provenance.append({'source_name':table['source_name'],'sha256':table['source_sha256'],
            'reader':table['reader'],'mapping_version':'2.0','schema_fingerprint':fingerprint,'import_identity':identity,
            'mapping':selection,'rules':options,'reconciliation':serialize(reconciliation)})
    _aggregate_events(dataset,rules)
    return dataset


def _aggregate_events(dataset,rules):
    grouped={};sales={(e.get('source_system','default'),e.get('source_event_id')):e for e in dataset['sales_events'] if e['event_type']=='SALE' and e.get('source_event_id')}
    cancellations=defaultdict(int);cancel_known={}
    for event in dataset['sales_events']:
        if event['event_type']=='CANCEL':
            key=(event.get('linked_source_system',event.get('source_system','default')),event['linked_event_id'])
            original=sales.get(key)
            if original is None or original['sku_id']!=event['sku_id'] or original['location_id']!=event['location_id']:
                dataset.warnings.append({'severity':'ERROR','code':'INVALID_CANCEL_LINK','message':'Cancellation must reference the same product/location sale','sku_id':event['sku_id'],'known_at':event.get('known_at') or event['event_at']});continue
            cancellations[key]+=event['qty_base']
            cancel_known[key]=max(cancel_known.get(key,''),event.get('known_at') or event['event_at'])
            if cancellations[key]>original['qty_base']:
                dataset.warnings.append({'severity':'ERROR','code':'OVER_CANCEL','message':'Cancelled quantity exceeds the original sale','sku_id':event['sku_id'],'known_at':event.get('known_at') or event['event_at']})
    for event in dataset['sales_events']:
        if event['event_type']=='CANCEL':continue
        frequency=event.get('frequency',rules.get('frequency','W'))
        start,end=_period(event['event_at'],frequency,int(event.get('week_start',rules.get('week_start',0))),event.get('business_timezone',rules.get('timezone','UTC')))
        key=(event['sku_id'],event['location_id'],start)
        row=grouped.setdefault(key,{'sku_id':key[0],'location_id':key[1],'period_start':start,'period_end':end,
            'frequency':frequency,'fulfilled_sales':0,'returns':0,'coverage':event.get('coverage',rules.get('complete_extract') is True),
            'availability_state':'UNKNOWN_AVAILABILITY','source_refs':[],'known_at':event.get('known_at') or event['event_at'],
            'derived_from_events':True,'business_timezone':event.get('business_timezone',rules.get('timezone','UTC'))})
        key=(event.get('source_system','default'),event.get('source_event_id'))
        if event['event_type']=='SALE':row['fulfilled_sales']+=max(0,event['qty_base']-cancellations.get(key,0))
        else:row['returns']+=event['qty_base']
        row['source_refs'].extend(event['source_refs'])
        row['known_at']=max(row['known_at'],event.get('known_at') or event['event_at'],cancel_known.get(key,''))
    dataset['demand_periods'].extend(grouped.values())
    for row in dataset['demand_periods']:
        row['net_sales']=row['fulfilled_sales']-row.get('returns',0)
        row.setdefault('known_at',row['period_end'])
    # Filling zeros is legal only over a confirmed complete extract and active assortment.
    if rules.get('complete_extract') is True and rules.get('coverage_start') and rules.get('coverage_end'):
        frequency=rules.get('frequency','W');begin=timestamp(rules['coverage_start']);finish=timestamp(rules['coverage_end'])
        existing={(r['sku_id'],r['location_id'],r['period_start']) for r in dataset['demand_periods']}
        keys={(r['sku_id'],r['location_id']) for r in dataset['demand_periods']}
        for sku,location in sorted(keys):
            active=next((p for p in dataset['products'] if p['sku_id']==sku),{})
            current=begin
            while current<finish:
                start,end=_period(current,frequency,int(rules.get('week_start',0)),rules.get('timezone','UTC'))
                if timestamp(end)>finish:break
                if (sku,location,start) not in existing and active.get('active_from') and timestamp(active['active_from'])<=current and (not active.get('active_to') or current<timestamp(active['active_to'])):
                    dataset['demand_periods'].append({'sku_id':sku,'location_id':location,'period_start':start,'period_end':end,
                        'known_at':end,'frequency':frequency,'fulfilled_sales':0,'returns':0,'net_sales':0,'coverage':True,
                        'availability_state':'UNKNOWN_AVAILABILITY','source_refs':[],'zero_reason':'CONFIRMED_COMPLETE_ACTIVE_EXTRACT'})
                current=timestamp(end)
    for row in dataset['demand_periods']:
        if not any(p['sku_id']==row['sku_id'] for p in dataset['products']):
            dataset['products'].append({'sku_id':row['sku_id'],'sku_raw':row.get('sku_raw',row['sku_id']),
                'base_uom':rules.get('base_uom','UNCONFIRMED'),'quantity_scale':rules.get('quantity_scale',1)})
        if not any(p['location_id']==row['location_id'] for p in dataset['locations']):
            dataset['locations'].append({'location_id':row['location_id'],'timezone':rules.get('timezone','UTC')})
    dataset['demand_periods'].sort(key=lambda r:(r['sku_id'],r['location_id'],r['period_start']))
