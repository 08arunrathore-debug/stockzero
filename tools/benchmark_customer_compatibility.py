"""Deterministic synthetic CSV/XLSX compatibility corpus; no customer data or universal-format claim."""
import argparse
import csv
from hashlib import sha256
from io import StringIO,BytesIO
from openpyxl import Workbook
import json
from pathlib import Path
import resource
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.ingestion.pipeline import inspect_sources,suggest_mappings,normalize_sources,parse_number


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True);started=time.perf_counter();cases=[]
    families=[('plain','123456',{}),('international','123,456',{'thousands_separator':','}),('indian','1,23,456',{'thousands_separator':',','number_grouping':'indian'}),('european','123.456',{'thousands_separator':'.','decimal_separator':','})]
    headers=[['SKU','Date','Qty'],['Material Code','Posting Date','Quantity'],['Product ID','Invoice Date','Units Sold']]
    for file_format in ('csv','xlsx'):
        for family,quantity,locale in families:
            for preamble in (0,2,5):
                for names in headers:
                    text=StringIO();writer=csv.writer(text)
                    for _ in range(preamble):writer.writerow(['Synthetic source note','',''])
                    writer.writerow(names);writer.writerow(['001','2026-11-30',quantity]);writer.writerow(['001','2026-11-30','24'])
                    if file_format=='csv':
                        source=(f'{family}_{preamble}_{len(cases)}.csv',text.getvalue().encode());sheet='CSV'
                    else:
                        book=Workbook();cover=book.active;cover.title='Instructions';cover.append(['Synthetic source only; explicitly map Transactions'])
                        ws=book.create_sheet('Transactions')
                        for _ in range(preamble):ws.append(['Synthetic source note',None,None])
                        if preamble:ws.merge_cells('A1:C1')
                        ws.append(names);ws.append(['001','30/11/2026',quantity]);ws.append(['001','2026-11-30','24'])
                        stream=BytesIO();book.save(stream);book.close();source=(f'{family}_{preamble}_{len(cases)}.xlsx',stream.getvalue());sheet='Transactions'
                    corpus=a.output/'corpus';corpus.mkdir(exist_ok=True);(corpus/source[0]).write_bytes(source[1])
                    mapping={'confirmed':True,'tables':[{'source_name':source[0],'sheet':sheet,'target':'sales_events','header_row':preamble+1,'columns':dict(zip(('sku_id','event_at','quantity'),names))}]}
                    rules={**locale,'single_location_confirmed':True,'single_location_id':'A','frequency':'W','base_uom':'piece','complete_extract':True}
                    tick=time.perf_counter();inspection=inspect_sources([source]);proposals=next(t for t in suggest_mappings(inspection)['tables'] if t['sheet']==sheet)
                    suggestion=proposals['suggestions'];expected=dict(zip(('sku_id','event_at','quantity'),names))
                    selected={k:v['source_column'] for k,v in suggestion.items() if v['preselect']}
                    wrong={k:v for k,v in selected.items() if k in expected and v!=expected[k]}
                    correct=sum(selected.get(k)==v for k,v in expected.items())
                    data=normalize_sources([source],mapping,rules);rec=data.provenance[0]['reconciliation']
                    assert rec['record_counts_balanced'] and int(rec['source_signed_quantity'])==123480
                    assert sum(r['qty_base'] for r in data['sales_events'])==123480
                    assert not wrong
                    cases.append({'name':source[0],'format':file_format,'mapped_sheet':sheet,'source_sha256':sha256(source[1]).hexdigest(),'header_correct':proposals['header_row']==preamble+1,'correct_preselected_fields':correct,'expected_fields':3,'incorrect_preselected_fields':wrong,'accepted':rec['accepted_records'],'rejected':rec['rejected_records'],'reconciled':True,'seconds':time.perf_counter()-tick})
    rejects=[]
    for text,rules in [('1,23,456',{'thousands_separator':','}),('1,234,567',{'thousands_separator':',','number_grouping':'indian'}),('1,234.5,6',{'thousands_separator':','}),('(12)',{}),('1.234,56',{})]:
        try:parse_number(text,rules)
        except ValueError:rejects.append({'input':text,'rules':rules,'rejected':True})
        else:raise AssertionError('Ambiguous or malformed number accepted: '+text)
    report={'date':'2026-12-13','scope':'72 generated CSV/XLSX variants; header offsets, aliases and explicitly confirmed locales. XLSX includes an unmapped instruction sheet, merged preamble and mixed unambiguous date formats. BIFF XLS and other structures remain covered by separate regression tests. Suggestions are heuristics, not probabilities.','cases':cases,'negative_cases':rejects,'summary':{'cases':len(cases),'correct_header_cases':sum(r['header_correct'] for r in cases),'correct_preselected_fields':sum(r['correct_preselected_fields'] for r in cases),'expected_mapping_fields':3*len(cases),'incorrect_preselected_fields':sum(len(r['incorrect_preselected_fields']) for r in cases),'accepted_rows':sum(r['accepted'] for r in cases),'rejected_rows':sum(r['rejected'] for r in cases),'all_reconciled':all(r['reconciled'] for r in cases),'malformed_numeric_cases_rejected':len(rejects),'seconds':time.perf_counter()-started,'peak_process_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024}}
    (a.output/'compatibility.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report['summary']))


if __name__=='__main__':main()
