"""Small, blank customer intake templates; no invented operational records."""
import csv
from io import BytesIO, StringIO
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from stockzero.ingestion.pipeline import REQUIRED
from stockzero.storage import write_json

OPTIONAL = {
    'products':['name','quantity_scale'],
    'locations':['business_timezone'],
    'sales_events':['location_id','source_event_id','source_system','event_type','linked_event_id','known_at'],
    'demand_periods':['location_id','period_end','frequency','coverage','availability_state','known_at'],
    'inventory_snapshots':['location_id','stock_basis','unusable','reserved','initial_backlog','known_at'],
    'suppliers':['name','currency'],
    'supplier_items':['location_id','lead_unit','pack_size','order_multiple','moq','line_cap','total_cap','allow_split',
        'purchase_uom','purchase_to_base','unit_price','currency','confirmed','effective_from','effective_to','known_at'],
    'purchase_order_lines':['location_id','eta','cancelled_qty','known_at'],
    'receipts':['rejected_qty','closure_qty','known_at'],
    'customer_commitments':['location_id','status','known_at'],
    'inventory_movements':['location_id','reservation_id','transfer_id','counterpart_location_id','known_at'],
    'availability':['location_id','period_end','known_at'],
    'economics':['location_id','unit_cost','holding_cost','stockout_cost','holding_period','effective_from','known_at'],
    'planning_policies':['location_id','review_periods','service_target','shortage_mode','commitment_strategy','effective_from','known_at'],
}

INSTRUCTIONS = '''StockZero blank intake templates

These files contain headers only. Supply real records or explicitly confirm a
table is absent. A blank file does not confirm zero stock, zero demand or no
open orders. Do not change your exports to match these templates if confirmed
mapping of the original files is more convenient.

Preserve SKU and location IDs as text, including leading zeros and case.
Use ISO dates/times and declare the business timezone. known_at means when the
business could first have used a record, not its later extraction date.
Quantities are integer base quanta; declare exact conversions for fractional
source units. Missing optional values mean unknown. Enter a measured zero as 0.
Supplier unit_price is per base quantum; case prices require the explicit
price_basis=purchase_uom import rule and purchase_to_base conversion.

Use sales_events for transactions OR demand_periods for already aggregated
complete periods. Do not import the same demand twice through both sources.
Receipts link to globally unique po_line_id. accepted_qty adds usable stock;
rejected_qty does not. closure_qty closes outstanding supply without adding stock.
Availability is observed evidence, not latent demand. Returns are separate sales
events and add stock only through an explicit accepted inventory movement.

The mapping profile is deliberately unconfirmed. Select only populated files,
review units/currency/calendar/coverage and record confirmation in the app.
Remove personal details, payment information and unrelated customer data.
See CUSTOMER_ONBOARDING.md, DATA_CONTRACT.md and PILOT_PROTOCOL.md in the repository.
'''


def template_files():
    files = {'README.txt': INSTRUCTIONS.encode('utf-8')}
    selections = []
    for table, required in REQUIRED.items():
        columns = list(dict.fromkeys([*required, *OPTIONAL.get(table, [])]))
        stream = StringIO(newline='')
        csv.writer(stream, lineterminator='\n').writerow(columns)
        name = table + '.csv'
        files[name] = stream.getvalue().encode('utf-8')
        selections.append({'source_name':name,'sheet':'CSV','target':table,'header_row':1,
            'columns':{c:c for c in columns}})
    files['mapping_profile.json'] = json.dumps({'schema_version':'2.0','confirmed':False,
        'tables':selections},ensure_ascii=False,indent=2).encode('utf-8')
    files['rules_to_confirm.json'] = json.dumps({'timezone':'UTC','date_format':'auto',
        'frequency':'W','complete_extract':False,'base_uom':'UNCONFIRMED',
        'single_location_confirmed':False,'hidden_rows':'reject','hidden_columns':'reject',
        'note':'These are unconfirmed starting settings. Set timezone, frequency, coverage and units from actual source meaning.'},indent=2).encode('utf-8')
    return files


def template_archive():
    stream = BytesIO()
    with ZipFile(stream,'w',compression=ZIP_DEFLATED) as archive:
        for name, content in template_files().items():
            archive.writestr(name, content)
    return stream.getvalue()


def write_templates(directory):
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    for name, content in template_files().items():
        path = directory / name
        if path.is_symlink():raise ValueError('SYMLINK_OUTPUT_REJECTED')
        path.write_bytes(content)
    return len(template_files())


def synthetic_example_files():
    """A clearly labelled demo with a reusable *unconfirmed* mapping profile."""
    from datetime import datetime,timedelta,timezone
    from openpyxl import Workbook
    origin=datetime(2026,12,7,tzinfo=timezone.utc)
    rows={
        'products':[{'sku_id':'001','base_uom':'piece','name':'SYNTHETIC example item'}],
        'locations':[{'location_id':'A','business_timezone':'UTC'}],
        'suppliers':[{'supplier_id':'S','name':'SYNTHETIC example supplier','currency':'INR'}],
        'demand_periods':[{'sku_id':'001','location_id':'A','period_start':(origin-timedelta(weeks=24-i)).isoformat(),'quantity':8,'frequency':'W','coverage':True,'availability_state':'OBSERVED_AVAILABLE','known_at':(origin-timedelta(weeks=23-i)).isoformat()} for i in range(24)],
        'inventory_snapshots':[{'sku_id':'001','location_id':'A','as_of':origin.isoformat(),'on_hand':8,'stock_basis':'physical','known_at':origin.isoformat()}],
        'supplier_items':[{'sku_id':'001','location_id':'A','supplier_id':'S','lead':7,'lead_unit':'calendar_days','pack_size':12,'order_multiple':12,'moq':12,'unit_price':'0.5','currency':'INR','confirmed':True,'constraints_confirmed':True,'known_at':origin.isoformat()}]}
    name='stockzero_synthetic_inventory.xlsx';book=Workbook();book.remove(book.active);mappings=[]
    for table,records in rows.items():
        sheet=book.create_sheet(table);columns=list(records[0]);sheet.append(columns)
        for record in records:sheet.append([record.get(c) for c in columns])
        sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
        for column in sheet.columns:sheet.column_dimensions[column[0].column_letter].width=min(48,max(18,max(len(str(c.value or '')) for c in column)+2))
        mappings.append({'source_name':name,'sheet':table,'target':table,'header_row':1,'columns':{c:c for c in columns}})
    data=BytesIO();book.save(data);book.close()
    return {name:data.getvalue(),
        'mapping_profile.json':json.dumps({'profile':{'schema_version':'2.0','confirmed':False,'tables':mappings},
            'rules':{'frequency':'W','timezone':'UTC','date_format':'auto','complete_extract':True,'base_uom':'piece'}},indent=2).encode(),
        'README.txt':b'SYNTHETIC DEMONSTRATION ONLY\nUpload the XLSX as Source files, then mapping_profile.json as Saved mapping profile. Review and confirm mappings. Origin: 2026-12-07, horizon: 4. No open purchase orders/customer commitments are included; confirm their absence for this demo only. Prices, lead times, demand and inventory are invented demonstration assumptions, never customer facts. Supplier orders remain drafts.\n'}


def synthetic_example_archive():
    stream=BytesIO()
    with ZipFile(stream,'w',compression=ZIP_DEFLATED) as archive:
        for name,content in synthetic_example_files().items():archive.writestr(name,content)
    return stream.getvalue()
