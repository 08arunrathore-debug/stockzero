"""Recalculate copies with LibreOffice and independently verify PO formulas."""
import argparse
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile

import openpyxl

ROOT = Path(__file__).resolve().parents[1]


def verify_recalculated(source, calculated):
    raw = openpyxl.load_workbook(source, read_only=True, data_only=False)
    wb = openpyxl.load_workbook(calculated, read_only=True, data_only=True)
    errors, count, rounded, max_drift = [], 0, 0, 0.0
    try:
        before = list(raw['Purchase_Order'].iter_rows(min_row=2, values_only=True))
        after = list(wb['Purchase_Order'].iter_rows(min_row=2, values_only=True))
        if len(before) != len(after):
            errors.append('Row count changed')
        for i, (r, c) in enumerate(zip(before, after), 2):
            if r[0] is None:
                continue
            count += 1
            has_position = len(r) >= 11
            operands = (0,4,5,7,9,10) if has_position else (0,4,5,7)
            for j in operands:
                if r[j] == c[j]:
                    continue
                if (j != 0 and isinstance(r[j],(int,float)) and isinstance(c[j],(int,float))
                        and math.isclose(r[j],c[j],rel_tol=1e-13,abs_tol=1e-10)):
                    rounded += 1
                    max_drift = max(max_drift,abs(r[j]-c[j]))
                else:
                    errors.append(f'row {i}: source operand {j+1} changed materially')
            net = r[4]-r[5]-(r[9]-r[10] if has_position else 0)
            # Excel ROUNDUP of a positive amount implements ceil, then MAX(0,...).
            quantity = max(0, math.ceil(net))
            total = quantity*r[7]
            for col, expected in ((6,quantity),(8,total)):
                actual=c[col]
                if not isinstance(actual,(int,float)) or not math.isfinite(actual) or not math.isclose(actual,expected,abs_tol=1e-6,rel_tol=1e-10):
                    errors.append(f'row {i}, column {col+1}: cached {actual!r} != {expected}')
        return {'sku_rows':count, 'recalculated_formulas':2*count, 'errors':errors,
                'decimal_serialization_adjustments':rounded, 'maximum_operand_absolute_drift':max_drift}
    finally:
        raw.close(); wb.close()


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--study-root',type=Path,default=ROOT/'output/retest_20261205')
    p.add_argument('--phase',default='selected_policy')
    p.add_argument('--historical',action='store_true')
    args=p.parse_args(argv)
    executable=shutil.which('libreoffice')
    if not executable:
        raise RuntimeError('LibreOffice is unavailable; native recalculation not verified')
    study=args.study_root.resolve()
    if args.historical:
        inventory=json.loads((study/'inventory.json').read_text())
        sources=[ROOT/r['path'] for r in inventory if r['classification']=='generated_purchase_order']
        name='historical'
    else:
        manifest=json.loads((study/args.phase/'runs.json').read_text())
        sources=[Path(r['output']) for r in manifest['runs'] if r.get('validation_success')]
        sources=[x if x.is_absolute() else ROOT/x for x in sources]
        name=args.phase
    if not sources:
        raise ValueError('No validated source workbooks found')
    dest=study/'recalculated'/name
    dest.mkdir(parents=True,exist_ok=True)
    results=[]
    with tempfile.TemporaryDirectory(prefix='stockzero-lo-') as temporary:
        profile=Path(temporary)/'profile'
        for index,source in enumerate(sources):
            # Separate directories avoid basename collisions in historical exports.
            target_dir=dest/str(index)
            target_dir.mkdir(parents=True,exist_ok=True)
            calculated=target_dir/source.name
            calculated.unlink(missing_ok=True)
            result=subprocess.run([executable, f'-env:UserInstallation={profile.as_uri()}', '--headless',
                '--convert-to','xlsx','--outdir',str(target_dir),str(source.resolve())],
                capture_output=True,text=True,timeout=90)
            if result.returncode != 0 or not calculated.exists():
                raise RuntimeError(f'LibreOffice failed to recalculate {source}: {result.stderr} {result.stdout}')
            check=verify_recalculated(source,calculated)
            results.append({'source':str(source),'recalculated':str(calculated),**check})
            (dest/'verification.json').write_text(json.dumps({'engine':'LibreOffice Calc', 'results':results},indent=2))
            print(json.dumps({'workbook':source.name,**check}),flush=True)
    if any(r['errors'] for r in results):
        raise RuntimeError('Recalculated PO formulas failed independent checks')
    return results


if __name__ == '__main__':
    main()
