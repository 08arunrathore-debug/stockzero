"""Run prepared M5 folds sequentially and stop if aggregate RSS is too high."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psutil


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=Path, default=Path('output/m5_expanded'))
    parser.add_argument('--checkpoint', type=Path, default=Path('models/tabicl-regressor-v2-20260212.ckpt'))
    parser.add_argument('--estimators', type=int, default=4)
    parser.add_argument('--max-rss-mib', type=int, default=1400)
    args = parser.parse_args()
    folds = json.loads((args.samples / 'manifest.json').read_text())['folds']
    out = args.samples / 'results'
    out.mkdir(exist_ok=True)
    engine = Path('2_stockzero_engine.py')
    engine_hash = hashlib.sha256(engine.read_bytes()).hexdigest()
    checkpoint_hash = hashlib.sha256(args.checkpoint.read_bytes()).hexdigest()
    results = []
    for fold in folds:
        if hashlib.sha256(engine.read_bytes()).hexdigest() != engine_hash:
            raise RuntimeError('Engine changed while running; refusing mixed-version evaluation')
        name = Path(fold['workbook']).stem
        target = out / f'{name}_po.xlsx'
        command = [sys.executable, str(engine), str(args.samples / fold['workbook']), '--output', str(target),
                   '--model-path', str(args.checkpoint), '--offline', '--cache', 'false', '--estimators', str(args.estimators)]
        env = os.environ.copy()
        env.update(OMP_NUM_THREADS='2', MKL_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', NUMEXPR_NUM_THREADS='2')
        start = time.monotonic()
        peak = 0
        exceeded = False
        with (out / f'{name}.log').open('w') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
            monitored = psutil.Process(process.pid)
            while process.poll() is None:
                try:
                    group = [monitored] + monitored.children(recursive=True)
                    rss = sum(p.memory_info().rss for p in group if p.is_running())
                    peak = max(peak, rss)
                    if rss > args.max_rss_mib * 1024**2:
                        exceeded = True
                        for p in reversed(group):
                            try:
                                p.kill()
                            except psutil.NoSuchProcess:
                                pass
                        break
                except psutil.NoSuchProcess:
                    break
                time.sleep(.25)
            code = process.wait()
        result = {'workbook':fold['workbook'], 'return_code':code, 'peak_rss_mib':round(peak/1024**2,1),
                  'wall_seconds':round(time.monotonic()-start,1), 'rss_limit_exceeded':exceeded}
        results.append(result)
        (out / 'runs.json').write_text(json.dumps({'engine_sha256':engine_hash, 'checkpoint_sha256':checkpoint_hash,
                                                  'estimators':args.estimators, 'runs':results}, indent=2))
        print(json.dumps(result), flush=True)
        if code != 0 or exceeded:
            raise SystemExit(f'{name} failed; see {out / (name + ".log")}')


if __name__ == '__main__':
    main()
