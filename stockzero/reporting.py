"""Reviewed draft exports; order quantities are materialized planner decisions."""
from copy import deepcopy
from datetime import datetime,timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import re
import math

from openpyxl import Workbook
from openpyxl.styles import Alignment,Border,Font,PatternFill,Side
from openpyxl.workbook.properties import CalcProperties
from openpyxl.utils import get_column_letter

from currencies import resolve_currency
from stockzero.domain.schemas import decimal,serialize,series_key,timestamp
from stockzero.replenishment.constraints import SupplierRule,OrderContext,constrain_order,verify_decision,effective_purchase_unit_price
from stockzero.replenishment.policy import PlanResult


def content_id(plan):
    value=plan.to_dict();value.pop('reviewed',None);value.pop('review_records',None)
    return sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def review_plan(plan,reviewer,reason,accept_partial=False):
    if not str(reviewer).strip() or not str(reason).strip():raise ValueError('REVIEWER_AND_REASON_REQUIRED')
    verify_plan(plan)
    if any(l['status']=='PARTIAL' for l in plan.lines) and not accept_partial:raise ValueError('PARTIAL_ACCEPTANCE_REQUIRED')
    result=deepcopy(plan);result.reviewed=True
    result.review_records.append({'reviewer':str(reviewer).strip(),'reason':str(reason).strip(),
        'at':datetime.now(timezone.utc).isoformat(),'content_id':content_id(result),'accept_partial':bool(accept_partial)})
    return result


def verify_plan(plan):
    keys=set()
    for line in plan.lines:
        key=(line['sku_id'],line['location_id'])
        if key in keys:raise ValueError('DUPLICATE_PLAN_LINE')
        keys.add(key)
        if not line.get('rule'):
            if line['feasible_qty']!=0:raise ValueError('UNVALIDATED_POSITIVE_ORDER')
            continue
        rule=SupplierRule.from_record(line['rule']);context=OrderContext(**line['context'])
        quantity=line['feasible_qty']
        exact=constrain_order(quantity,rule,context)
        if exact.feasible_qty!=quantity or verify_decision(exact,rule,context):raise ValueError('EXPORTED_QUANTITY_VIOLATES_RULES')
        for field in ('split_lines','purchase_qty','purchase_uom','supplier_id','currency','unit_price','estimated_total'):
            if serialize(getattr(exact,field))!=line.get(field):raise ValueError('PLAN_MATERIALIZATION_MISMATCH: '+field)
        if line['status']=='BLOCKED' and quantity:raise ValueError('BLOCKED_POSITIVE_ORDER')
    from stockzero.replenishment.projection import verify_ledger
    ledger_by_series={}
    for row in plan.projections:
        key=(row['sku_id'],row['location_id'])
        if key not in keys:raise ValueError('EXPORTED_LEDGER_IMBALANCE: unknown product/location')
        ledger_by_series.setdefault(key,[]).append(row)
    for rows in ledger_by_series.values():verify_ledger(rows)
    for line in plan.lines:
        if not line.get('rule') or line['status']=='BLOCKED':continue
        key=(line['sku_id'],line['location_id']);rows=ledger_by_series.get(key,[])
        if (not rows or len(rows)!=line.get('protection_periods') or
                timestamp(rows[0]['at'])!=timestamp(plan.origin)):
            raise ValueError('EXPORTED_LEDGER_IMBALANCE: missing or incompatible projection')
        placement=timestamp(line['order_at'])
        expected=line['feasible_qty'] if timestamp(rows[0]['at'])<=placement<timestamp(rows[-1]['end']) else 0
        if sum(row['placed'] for row in rows)!=expected:
            raise ValueError('EXPORTED_LEDGER_IMBALANCE: projected purchase does not match plan')
    if plan.policy.get('budgets') or plan.policy.get('supplier_policies'):
        from stockzero.replenishment.optimizer import verify_allocation
        items=[];selected=[]
        for line in plan.lines:
            if not line.get('rule'):continue
            key=series_key(line['sku_id'],line['location_id']);qty=line['feasible_qty']
            items.append({'key':key,'rule':line['rule'],'context':line['context'],'order_at':line.get('order_at'),
                          'candidates':[{'quantity':0,'score':0}]+([{'quantity':qty,'score':0}] if qty else [])})
            selected.append({'key':key,'quantity':qty})
        if items:
            errors,*_=verify_allocation(items,selected,plan.policy.get('budgets',{}),plan.policy.get('supplier_policies',{}))
            if errors:raise ValueError('EXPORTED_ALLOCATION_INVALID: '+','.join(errors))


def _value(cell,value):
    if isinstance(value,(dict,list,tuple)):value=json.dumps(serialize(value),ensure_ascii=False,sort_keys=True)
    if isinstance(value,Decimal):value=float(value)
    if isinstance(value,float) and not math.isfinite(value):raise ValueError('EXCEL_NUMERIC_RANGE')
    if isinstance(value,str):
        value=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','�',value)
        if len(value)>32767:raise ValueError('EXCEL_CELL_TEXT_LIMIT: use the full JSON manifest')
        cell.value=value;cell.data_type='s'  # even =, +, -, @ and leading whitespace remain literal
    else:cell.value=value


def export_workbook(plan,forecasts=None,dataset=None,backtest=None):
    verify_plan(plan)
    if forecasts is not None and forecasts.run_id!=plan.forecast_id:
        raise ValueError('EXPORT_FORECAST_MISMATCH: supply the forecast bundle used for this plan')
    if dataset is not None and dataset.run_id!=plan.dataset_id:
        raise ValueError('EXPORT_DATASET_MISMATCH: supply the dataset used for this plan')
    if not plan.reviewed or not plan.review_records or plan.review_records[-1].get('content_id')!=content_id(plan):
        raise ValueError('CURRENT_REVIEW_REQUIRED: review this exact plan before exporting')
    book=Workbook();book.remove(book.active)
    book.calculation=CalcProperties(calcMode='autoNoTable',iterate=True,iterateCount=100,iterateDelta=.001)
    book._named_styles[0].font=Font(name='Helvetica Neue',size=10)
    # openpyxl styles are shared immutable values after assignment. Reuse them
    # across cells rather than constructing identical fonts/alignments per value.
    body_font=Font(name='Helvetica Neue',size=10,color='222222')
    header_font=Font(name='Helvetica Neue',size=10,bold=True,color='233B50')
    header_fill=PatternFill('solid',fgColor='F2F2F2')
    header_alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
    body_alignments={side:Alignment(horizontal=side,vertical='center',wrap_text=True) for side in ('left','right')}
    money_formats={}
    def sheet(name,records,columns=None):
        ws=book.create_sheet(name);ws.sheet_view.showGridLines=False
        columns=columns or list(dict.fromkeys(k for row in records for k in row)) or ['status']
        ws['B2']=name.replace('_',' ');ws['B2'].font=Font(name='Helvetica Neue',size=14,bold=True,color='233B50')
        ws['B3']=name;ws.column_dimensions['A'].width=2
        for col,key in enumerate(columns,2):
            cell=ws.cell(5,col);_value(cell,key)
            cell.fill=header_fill;cell.alignment=header_alignment
            cell.font=header_font
            ws.cell(2,col).border=Border(bottom=Side(style='thin',color='D9E2E8'))
            widths={'status':26,'reason_codes':52,'currency':12,'value':70,'key':28,'explanation':60}
            ws.column_dimensions[get_column_letter(col)].width=widths.get(key,min(48,max(16,len(key)+2)))
        ws.row_dimensions[5].height=30
        for row_index,record in enumerate(records,6):
            height=14
            for col,key in enumerate(columns,2):
                cell=ws.cell(row_index,col);value=record.get(key);_value(cell,value)
                cell.font=body_font
                cell.alignment=body_alignments['right' if isinstance(value,(int,float,Decimal)) and not isinstance(value,bool) else 'left']
                if isinstance(value,(int,float,Decimal)):cell.number_format='#,##0.00' if isinstance(value,(float,Decimal)) else '#,##0'
                height=max(height,min(140,14*(1+len(str(value or ''))//max(12,int(ws.column_dimensions[get_column_letter(col)].width)))))
                if key in ('unit_price_per_base','purchase_unit_price','estimated_total','order_value','fixed_fee','total_including_fee') and value is not None and record.get('currency'):
                    code=record['currency']
                    if code not in money_formats:money_formats[code]=resolve_currency(code, None if code in ('INR','USD','GBP','EUR','AED','CAD','AUD','SGD','JPY') else code).excel_format
                    cell.number_format=money_formats[code]
            ws.row_dimensions[row_index].height=height
        ws.freeze_panes='D6';ws.auto_filter.ref=f'B5:{get_column_letter(len(columns)+1)}{max(5,len(records)+5)}'
        ws.sheet_properties.pageSetUpPr.fitToPage=True;ws.page_setup.orientation='landscape';ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0
        ws.page_margins.left=ws.page_margins.right=ws.page_margins.top=ws.page_margins.bottom=.25
        ws.print_title_rows='1:5'
        return ws
    recommendations=[]
    for line in plan.lines:
        recommendations.append({k:line.get(k) for k in ('sku_id','location_id','supplier_id','status','raw_required_qty','feasible_qty','purchase_qty','purchase_uom','split_lines','currency')}
            |{'unit_price_per_base':decimal(line['unit_price']) if line.get('unit_price') is not None else None,
              'purchase_unit_price':effective_purchase_unit_price(SupplierRule.from_record(line['rule']),line['feasible_qty']) if line.get('rule') else None,
              'estimated_total':decimal(line['estimated_total']) if line.get('estimated_total') is not None else None,
              'receipt_at_UTC':line.get('receipt_at'),'uncovered_qty':line.get('uncovered_qty'),
              'target_metric':line.get('target_metric'),'requested_service_target':line.get('requested_service_target'),
              'scenario_cycle_service':line.get('scenario_cycle_service'),'scenario_fill_rate':line.get('scenario_fill_rate'),
              'scenario_target_met':line.get('scenario_target_met'),'protection_end_UTC':line.get('protection_end'),
              'projection_basis':line.get('projection_basis'),'reason_codes':line.get('reason_codes'),'draft':True})
        for field in ('raw_required_qty','purchase_qty','uncovered_qty'):
            if recommendations[-1][field] is not None:recommendations[-1][field]=decimal(recommendations[-1][field])
    sheet('Purchase_Recommendations',recommendations)
    groups={}
    for line in plan.lines:
        if not line.get('supplier_id'):continue
        key=(line['supplier_id'],line.get('currency',''))
        item=groups.setdefault(key,{'supplier_id':key[0],'currency':key[1],'positive_lines':0,'order_value':Decimal(0),'unknown_prices':0,'_placements':set()})
        item['positive_lines']+=int(line['feasible_qty']>0)
        if line['feasible_qty']>0:item['_placements'].add(timestamp(line['order_at']).isoformat())
        if line.get('estimated_total') is None:item['unknown_prices']+=1
        else:item['order_value']+=decimal(line['estimated_total'])
    for group in groups.values():
        if group['unknown_prices']:group['order_value']=None
        settings=plan.policy.get('supplier_policies',{}).get(f"{group['supplier_id']}|{group['currency']}",{})
        placements=sorted(group.pop('_placements'))
        group['fixed_fee']=decimal(settings.get('fixed_fee',0))*len(placements)
        group['total_including_fee']=group['order_value']+group['fixed_fee'] if group['order_value'] is not None else None
        if len(placements)>1:
            group['placement_count']=len(placements);group['order_placements_UTC']=placements
    sheet('Supplier_Summary',list(groups.values()))
    sheet('Inventory_Projection',plan.projections)
    sheet('Exceptions',[{'sku_id':l['sku_id'],'location_id':l['location_id'],'status':l['status'],'reason_codes':l['reason_codes'],'explanation':l.get('explanation','')} for l in plan.lines if l['reason_codes'] or l['status'] in ('BLOCKED','PARTIAL')])
    forecast_rows=[]
    if forecasts:
        for series in forecasts.series:
            if series['status']!='FORECAST':forecast_rows.append({k:series.get(k) for k in ('sku_id','location_id','status','reason_codes')});continue
            for i,at in enumerate(series['period_starts']):
                forecast_rows.append({'sku_id':series['sku_id'],'location_id':series['location_id'],'period_start_UTC':at,'frequency':series['frequency'],
                    'point':series['point'][i],'method':series['method'],'calibration':series['calibration_status'],
                    'planning_eligible':series.get('planning_eligible',True),
                    'uncertainty_method':series.get('uncertainty_method'),
                    'fallback_reason':series.get('fallback_reason'),
                    **{f'cumulative_p{a:g}':series['cumulative_quantiles'][i][j] for j,a in enumerate(series['alphas'])}})
    sheet('Forecasts',forecast_rows)
    sheet('Data_Quality',plan.quality.get('issues',[]))
    if backtest:sheet('Backtest_Summary',backtest.get('summary',[]));sheet('Backtest_Detail',backtest.get('detail',[]))
    manifest=[{'key':'schema_version','value':plan.schema_version},{'key':'plan_id','value':plan.run_id},
              {'key':'dataset_id','value':plan.dataset_id},{'key':'forecast_id','value':plan.forecast_id},
              {'key':'origin_UTC','value':plan.origin},{'key':'review','value':plan.review_records}]
    manifest.extend({'key':'assumption','value':s} for s in plan.assumptions)
    def manifest_fields(prefix,values):
        for key,value in values.items():
            if isinstance(value,dict):manifest_fields(prefix+key+'.',value)
            else:
                # JSON assumptions may span many cases. Preserve them losslessly
                # across bounded cells instead of truncating or rejecting valid plans.
                encoded=json.dumps(serialize(value),ensure_ascii=False,sort_keys=True) if isinstance(value,(list,tuple)) else value
                if isinstance(encoded,str) and len(encoded)>30000:
                    chunks=[encoded[i:i+30000] for i in range(0,len(encoded),30000)]
                    manifest.append({'key':prefix+key+'.encoding','value':'Concatenate numbered parts verbatim; JSON where structured'})
                    manifest.extend({'key':prefix+key+f'.part.{i+1:04d}','value':part} for i,part in enumerate(chunks))
                else:manifest.append({'key':prefix+key,'value':value})
    # Authoritative JSON avoids ambiguity when exact IDs/keys contain dots.
    manifest_fields('authoritative.',{
        'policy_json':json.dumps(serialize(plan.policy),ensure_ascii=False,sort_keys=True),
        'line_scenarios_json':json.dumps([{k:line.get(k) for k in ('sku_id','location_id','pipeline_fingerprint',
            'scenario_assumptions','lead_time_evidence')} for line in plan.lines],ensure_ascii=False,sort_keys=True)})
    manifest_fields('policy.',plan.policy)
    for line in plan.lines:
        manifest_fields('line.'+series_key(line['sku_id'],line['location_id'])+'.',
            {k:line[k] for k in ('pipeline_fingerprint','scenario_assumptions','lead_time_evidence') if k in line})
    manifest_fields('runtime.',plan.manifest)
    if forecasts:
        manifest_fields('forecast.runtime.',forecasts.manifest)
        manifest_fields('forecast.config.',forecasts.config)
        from stockzero.forecasting.ui_contract import method_identity
        manifest_fields('forecast.identity.',method_identity(forecasts))
        for item in forecasts.series:
            if item.get('adaptive_diagnostics'):
                manifest_fields('forecast.adaptive.'+series_key(item['sku_id'],item['location_id'])+'.',item['adaptive_diagnostics'])
            if item.get('model_metadata'):
                manifest_fields('forecast.model.'+series_key(item['sku_id'],item['location_id'])+'.',item['model_metadata'])
    if dataset:
        for source in dataset.provenance:
            for k in ('source_name','sha256','schema_fingerprint','reconciliation'):
                if k in source:manifest.append({'key':'source.'+k,'value':source[k]})
    sheet('Assumptions_Manifest',manifest)
    stream=BytesIO();book.save(stream);book.close();return stream.getvalue()
