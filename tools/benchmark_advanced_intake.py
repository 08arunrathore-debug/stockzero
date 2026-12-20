"""Frozen synthetic structure study; ground truth is independent of inference."""
import argparse
import csv
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO,StringIO
import json
from pathlib import Path
import random
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.ingestion.pipeline import inspect_sources,suggest_mappings,normalize_sources,REQUIRED

# These independently authored source contracts are not obtained from ALIASES.
SOURCE_HEADERS={
    'sales_events':{'sku_id':'Item Code','event_at':'Invoice Date','quantity':'Billed Quantity'},
    'demand_periods':{'sku_id':'Material Code','period_start':'Week','quantity':'Units Sold'},
    'inventory_snapshots':{'sku_id':'Product ID','as_of':'Snapshot Date','on_hand':'Physical Stock'},
    'supplier_items':{'sku_id':'Product Code','supplier_id':'Vendor Code','lead':'Lead Days'},
    'purchase_order_lines':{'sku_id':'Stock Code','supplier_id':'Supplier Code','po_line_id':'PO Line ID','order_at':'Order Date','ordered_qty':'Ordered Qty','status':'Status'},
    'receipts':{'receipt_id':'Receipt ID','po_line_id':'PO Line','receipt_at':'Receipt Date','accepted_qty':'Received Qty'},
    'customer_commitments':{'sku_id':'SKU','commitment_id':'Commitment ID','due_at':'Due At','open_qty':'Open Qty'},
    'products':{'sku_id':'SKU Code','base_uom':'Base Unit'},
    'economics':{'sku_id':'Part Number','currency':'Currency Code','unit_cost':'Unit Cost'},
    'availability':{'sku_id':'Article Code','period_start':'Period Start','availability_state':'Availability State'},
}
LAYOUTS=('plain','preamble','blank_columns','reverse','distractors','repeated_header','total_footer','multilevel','separate_tables','typed_ids_dates')
PROTOCOL={'version':1,'development_seed':2026121400,'final_seed':2026121401,
    'final_design':'10 independently authored canonical source contracts x 10 structural layouts x CSV/XLSX readers = 200 cases',
    'required_field_target':.95,'maximum_wrong_required_assignments':0,
    'acceptance_basis':'Conditional on explicitly supplied target, number/date rules and header depth; unconfigured sensitivity also reported.',
    'claim_limit':'Synthetic structural holdout, not an independent customer-vocabulary or population-accuracy estimate. Never infer format rules from truth.',
    'formats':['csv','xlsx'],'layouts':LAYOUTS,'source_contracts':SOURCE_HEADERS}


def number(value,locale):
    text=str(value)
    if locale=='international':return f'{int(value):,}'
    if locale=='european':return f'{int(value):,}'.replace(',','.')
    if locale=='indian':
        tail=text[-3:];prefix=text[:-3];groups=[]
        while prefix:groups.insert(0,prefix[-2:]);prefix=prefix[:-2]
        return ','.join(groups+[tail])
    return text


def make_case(target,layout,kind,rng,index):
    columns=dict(SOURCE_HEADERS[target]);fields=list(columns)
    if layout=='reverse':fields.reverse()
    headings=[columns[f] for f in fields]
    quantities=[rng.randint(100001,299999),rng.randint(11,99)]
    locale=('plain','international','indian','european')[index%4]
    rules={'single_location_confirmed':True,'single_location_id':'A','base_uom':'piece',
        'frequency':'W','complete_extract':True,'date_format':'dmy','ragged_csv':'pad_trailing'}
    if locale!='plain':rules['thousands_separator']='.' if locale=='european' else ','
    if locale=='european':rules['decimal_separator']=','
    if locale=='indian':rules['number_grouping']='indian'
    values=[]
    for i in range(2):
        row={'sku_id':f'{7+i:04d}','supplier_id':f'SUP-{i+1}','base_uom':'piece' if i==0 else 'kg_quantum',
            'currency':'INR' if i==0 else 'USD','unit_cost':'1,25' if locale=='european' else '1.25',
            'po_line_id':f'PO-{i+1}','receipt_id':f'R-{i+1}','commitment_id':f'C-{i+1}',
            'status':'OPEN','availability_state':'OBSERVED_AVAILABLE'}
        for field in ('event_at','period_start','as_of','order_at','receipt_at','due_at'):row[field]=f'{12+7*i}/10/2026'
        for field in ('quantity','on_hand','ordered_qty','accepted_qty','open_qty'):row[field]=number(quantities[i],locale)
        row['lead']=str(7+7*i)
        values.append([row[f] for f in fields])
    preamble=[['Synthetic export; explicitly map the source table']] if layout=='preamble' else []
    depth=2 if layout=='multilevel' else 1
    if depth==2:preamble=[['Source document']*len(headings) if kind=='csv' else ['Source document']+['']*(len(headings)-1)]
    header_row=1 if depth==2 else len(preamble)+1
    if layout=='blank_columns':
        headings.insert(0,'');headings.insert(2,'')
        for row in values:row.insert(0,None);row.insert(2,None)
    if layout=='distractors':
        headings+=['Description','Notes'];values[0]+=['not a product code','review'];values[1]+=['not a quantity','review']
    rows=preamble+[headings]+values
    if layout=='repeated_header':
        rows=preamble+[headings,values[0],headings,values[1]];rules['allow_repeated_headers']=True
    if layout=='total_footer':
        key='sku_id' if 'sku_id' in fields else 'po_line_id'
        footer=['0']*len(headings);footer[headings.index(columns[key])]='TOTAL'
        rows.append(footer);rules['exclude_contains']={key:['TOTAL']}
    selection={'source_name':f'case_{index:03d}.{kind}','sheet':'CSV' if kind=='csv' else 'Transactions',
        'target':target,'header_row':header_row,'header_rows':depth,'columns':columns}
    if depth==2:selection['columns']={f:'Source document / '+c for f,c in columns.items()}
    if layout=='separate_tables':
        rows+=[[],headings,*values]
        from openpyxl.utils.cell import get_column_letter
        selection['range']=f'A1:{get_column_letter(len(headings))}3'
    if kind=='csv':
        stream=StringIO();writer=csv.writer(stream);writer.writerows(rows);blob=stream.getvalue().encode()
    else:
        import openpyxl
        book=openpyxl.Workbook();sheet=book.active;sheet.title='Transactions'
        for row in rows:sheet.append(row)
        if depth==2:sheet.merge_cells(start_row=1,start_column=1,end_row=1,end_column=len(headings))
        if layout=='typed_ids_dates':
            for row in sheet.iter_rows(min_row=2):
                for i,field in enumerate(fields):
                    cell=row[i]
                    if field=='sku_id':cell.value=int(cell.value);cell.number_format='0000'
                    if field in ('event_at','period_start','as_of','order_at','receipt_at','due_at'):
                        cell.value=datetime.strptime(cell.value,'%d/%m/%Y');cell.number_format='dd/mm/yyyy'
        book.create_sheet('Instructions').append(['Synthetic source; only Transactions is mapped'])
        stream=BytesIO();book.save(stream);book.close();blob=stream.getvalue()
    return (selection['source_name'],blob),selection,rules,quantities


def main():
    p=argparse.ArgumentParser();p.add_argument('--partition',choices=['development','final','regression'],required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    protocol={**PROTOCOL,'partition':args.partition,'implementation_sha256':{name:sha256((ROOT/name).read_bytes()).hexdigest() for name in ('stockzero/ingestion/pipeline.py','stockzero/ingestion/readers.py',str(Path(__file__).relative_to(ROOT)))}}
    protocol_bytes=(json.dumps(protocol,indent=2)+'\n').encode();(args.output/'protocol.json').write_bytes(protocol_bytes)
    rng=random.Random(PROTOCOL[('final' if args.partition=='regression' else args.partition)+'_seed']);started=time.perf_counter();results=[]
    layouts=LAYOUTS if args.partition!='development' else ('plain','multilevel')
    for target in SOURCE_HEADERS:
        for layout in layouts:
            for kind in ('csv','xlsx'):
                index=len(results);source,selection,rules,quantities=make_case(target,layout,kind,rng,index)
                corpus=args.output/'corpus';corpus.mkdir(exist_ok=True);(corpus/source[0]).write_bytes(source[1])
                inspection=inspect_sources([source],settings=rules)
                suggestions=suggest_mappings(inspection,target=target,format_rules=rules,header_rows=selection['header_rows'],table_range=selection.get('range'))['tables']
                proposal=next((r for r in suggestions if r['sheet']==selection['sheet']),{})
                fields=proposal.get('suggestions',{});correct=[];wrong=[];abstain=[]
                for field in REQUIRED[target]:
                    guess=fields.get(field,{})
                    if not guess.get('preselect'):abstain.append(field)
                    elif guess['source_column']==selection['columns'][field]:correct.append(field)
                    else:wrong.append({'field':field,'selected':guess['source_column'],'expected':selection['columns'][field]})
                data=normalize_sources([source],{'confirmed':True,'tables':[selection]},rules)
                rec=data.provenance[0]['reconciliation'];records=data[target]
                reconciled=rec['record_counts_balanced'] and rec['quantity_balanced'] and rec['accepted_records']==2 and rec['rejected_records']==0
                if target in ('sales_events','demand_periods','inventory_snapshots','purchase_order_lines','receipts','customer_commitments'):
                    qty_field={'sales_events':'qty_base','demand_periods':'fulfilled_sales','inventory_snapshots':'on_hand','purchase_order_lines':'ordered_qty','receipts':'accepted_qty','customer_commitments':'open_qty'}[target]
                    reconciled=reconciled and sum(r[qty_field] for r in records)==sum(quantities)
                if target=='economics':reconciled=reconciled and {r['currency']:Decimal(r['unit_cost']) for r in records}=={'INR':Decimal('1.25'),'USD':Decimal('1.25')}
                results.append({'name':source[0],'target':target,'layout':layout,'format':kind,'source_sha256':sha256(source[1]).hexdigest(),
                    'required_fields':len(REQUIRED[target]),'correct':correct,'wrong':wrong,'abstentions':abstain,'reconciled':bool(reconciled),'header_correct':proposal.get('header_row')==selection['header_row']})
    required=sum(r['required_fields'] for r in results);correct=sum(len(r['correct']) for r in results);wrong=sum(len(r['wrong']) for r in results)
    summary={'cases':len(results),'required_fields':required,'correct_automatic_fields':correct,'wrong_automatic_fields':wrong,
        'abstentions':required-correct-wrong,'correct_selection_fraction':correct/required,'automatic_precision':correct/(correct+wrong) if correct+wrong else None,
        'correct_headers':sum(r['header_correct'] for r in results),'all_reconciled':all(r['reconciled'] for r in results),'seconds':time.perf_counter()-started,
        'selection_target_met':correct/required>=PROTOCOL['required_field_target'] and wrong==0}
    (args.output/'results.json').write_text(json.dumps({'protocol_sha256':sha256(protocol_bytes).hexdigest(),'summary':summary,'cases':results},indent=2)+'\n');print(json.dumps(summary))


if __name__=='__main__':main()
