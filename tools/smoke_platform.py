"""Cross-platform local import/CLI/worker smoke; no model or data download."""
from io import BytesIO
import json
from pathlib import Path
import platform
import sys
import tempfile
import time

import openpyxl

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from stockzero.cli import main
from stockzero.jobs import LocalJob
from stockzero.storage import read_json
from stockzero.templates import template_archive


def smoke():
    fixture=ROOT/'tests/fixtures/phase2'
    with tempfile.TemporaryDirectory(prefix='stockzero-smoke-') as folder:
        folder=Path(folder);data=folder/'data.json';forecast=folder/'forecast.json';plan=folder/'plan.json';book=folder/'draft.xlsx'
        sources=[str(fixture/name) for name in ('sales.csv','inventory.csv','supplier.csv','orders.csv','receipts.csv')]
        commands=[['import',*sources,'--profile',str(fixture/'profile.json'),'--rules',str(fixture/'rules.json'),'--output',str(data)],
            ['forecast',str(data),'--as-of','2026-12-07','--method','last','--horizon','8','--output',str(forecast)],
            ['plan',str(data),'--forecast',str(forecast),'--policy',str(fixture/'policy.json'),'--output',str(plan)],
            ['export',str(plan),'--forecast',str(forecast),'--dataset',str(data),'--reviewer','synthetic smoke',
                '--reason','checked source fixture and exact quantities','--output',str(book)]]
        for command in commands:
            if main(command)!=0:raise ValueError('PLATFORM_CLI_FAILED: '+command[0])
        workbook=openpyxl.load_workbook(book,data_only=False)
        ws=workbook['Purchase_Recommendations'];headers={c.value:c.column for c in ws[5]}
        assert ws.cell(6,headers['feasible_qty']).value==12
        assert ws.cell(6,headers['estimated_total']).value==6
        assert '₹' in ws.cell(6,headers['estimated_total']).number_format
        assert not any(c.data_type=='f' for sheet in workbook for row in sheet for c in row)
        workbook.close()
        payload={'dataset':read_json(data),'horizon':4,'config':{'method':'last'},'as_of':'2026-12-07'}
        job=LocalJob('forecast',payload,timeout=60)
        while job.poll() is None:time.sleep(.05)
        value,metrics=job.result()
        assert value['series'][0]['status']=='FORECAST' and not job.folder.exists()
        job=LocalJob('forecast',payload);job.cancel()
        try:job.result()
        except ValueError as exc:assert str(exc)=='USER_CANCELLED'
        else:raise AssertionError('Cancelled worker returned a successful result')
        assert not job.folder.exists()
        from zipfile import ZipFile
        with ZipFile(BytesIO(template_archive())) as archive:
            assert len([n for n in archive.namelist() if n.endswith('.csv')])==14
    return {'platform':platform.platform(),'python':sys.version,'fixture_only':True,
        'cli_import_forecast_plan_review_export':'passed','worker_success_cancel_cleanup':'passed',
        'money_quantity_and_literal_checks':'passed','worker_metrics':metrics,
        'limitations':['Smoke does not test native Excel/LibreOffice, OS access-control equivalence, all UI behaviors or neural scaling.']}


if __name__=='__main__':
    report=smoke();print(json.dumps(report,indent=2))
