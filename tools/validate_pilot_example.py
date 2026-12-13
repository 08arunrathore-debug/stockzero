"""Execute the generated synthetic customer example through real import/export."""
import argparse
from io import BytesIO
from decimal import Decimal
import json
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.templates import synthetic_example_archive
from stockzero.ingestion.pipeline import normalize_sources
from stockzero.forecasting import forecast
from stockzero.replenishment.policy import plan_replenishment
from stockzero.reporting import review_plan,export_workbook
from stockzero.pilot import pilot_readiness


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    with ZipFile(BytesIO(synthetic_example_archive())) as archive:
        settings=json.loads(archive.read('mapping_profile.json'));settings['profile']['confirmed']=True
        name='stockzero_synthetic_inventory.xlsx';blob=archive.read(name);(a.output/name).write_bytes(blob)
    data=normalize_sources([(name,blob)],settings['profile'],settings['rules']);origin='2026-12-07'
    bundle=forecast(data,4,{'method':'adaptive'},origin)
    policy={'mode':'advanced','service_target':.95,'confirmed_absence':['purchase_order_lines','customer_commitments']}
    plan=plan_replenishment(data,bundle,policy,origin)
    assert plan.lines[0]['feasible_qty']==12 and Decimal(plan.lines[0]['estimated_total'])==Decimal(6)
    draft=a.output/'reviewed_draft.xlsx';draft.write_bytes(export_workbook(review_plan(plan,'Synthetic demo validation','Confirmed sample only'),bundle,data))
    report={'synthetic':True,'usable_observations':bundle.series[0]['usable_observations'],'actual_method':bundle.series[0]['method'],
        'quantity':plan.lines[0]['feasible_qty'],'estimated_goods_total_INR':plan.lines[0]['estimated_total'],'readiness':pilot_readiness(data,origin,policy),'native':'not_run'}
    executable=shutil.which('libreoffice') or shutil.which('soffice')
    if executable:
        dest=a.output/'native';dest.mkdir(exist_ok=True);profile=(a.output/'lo_profile').resolve().as_uri()
        result=subprocess.run([executable,'-env:UserInstallation='+profile,'--headless','--convert-to','xlsx','--outdir',str(dest.resolve()),str((a.output/name).resolve()),str(draft.resolve())],capture_output=True,text=True,timeout=60)
        assert result.returncode==0 and (dest/name).exists() and (dest/draft.name).exists(),result.stderr
        reopened=normalize_sources([(name,(dest/name).read_bytes())],settings['profile'],settings['rules'])
        assert [r['fulfilled_sales'] for r in reopened['demand_periods']]==[8]*24
        import openpyxl
        book=openpyxl.load_workbook(dest/draft.name,data_only=True);sheet=book['Purchase_Recommendations'];cols={c.value:c.column for c in sheet[5]}
        assert sheet.cell(6,cols['feasible_qty']).value==12
        assert sheet.cell(6,cols['estimated_total']).value==6
        report['native']='LibreOffice source reimport and reviewed-export values passed'
    (a.output/'validation.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='readiness'}))


if __name__=='__main__':main()
