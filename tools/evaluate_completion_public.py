"""Fixed public holdout diagnostics; censored labels stay excluded, never zeroed."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from stockzero.domain.schemas import CanonicalDataset
from stockzero.evaluation import evaluate_forecasts,point_metrics


def main():
    parser=argparse.ArgumentParser();parser.add_argument('dataset',type=Path)
    parser.add_argument('--manifest',type=Path,required=True);parser.add_argument('--checkpoint',type=Path)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    data=CanonicalDataset.from_dict(json.loads(args.dataset.read_text()))
    manifest=json.loads(args.manifest.read_text());args.output.mkdir(parents=True,exist_ok=True)
    methods=['empirical','last','mean4','ses','sba','tsb','seasonal','auto']
    if args.checkpoint:methods+=['tabicl_regression','tabicl_native','tabicl_direct']
    config={'seed':31415,'n_paths':128,'alphas':[.1,.5,.9,.95,.99],'max_train_rows':512}
    if args.checkpoint:config.update(model_path=str(args.checkpoint.resolve()),estimators=4,cache=False,n_jobs=1,batch_size=1)
    protocol={'dataset_sha256':sha256(args.dataset.read_bytes()).hexdigest(),'source_manifest':manifest,
              'methods':methods,'config':config,'selection':'none; no final-test tuning or promotion',
              'targets':'recorded normalized sales, complete uncensored labels only',
              'fit_calibration':False,'calibration_reason':'five origins per series cannot establish tail support',
              'script_sha256':sha256(Path(__file__).read_bytes()).hexdigest()}
    (args.output/'evaluation_protocol.json').write_text(json.dumps(protocol,indent=2))
    summary={};evaluations={}
    for method in methods:
        start=time.perf_counter()
        result=evaluate_forecasts(data,manifest['final_origins'],manifest['horizon'],{**config,'method':method},
                                  partition='final_test',dataset_label='FreshRetailNet-50K_fixed_prefix')
        (args.output/f'{method}.json').write_text(json.dumps(result,indent=2))
        evaluations[method]=result
        rows=result['point_detail']
        metrics=point_metrics([r['actual'] for r in rows],[r['point'] for r in rows],
            [float('nan') if r['mase_scale'] is None else r['mase_scale'] for r in rows]) if rows else None
        summary[method]={'seconds':time.perf_counter()-start,'point_metrics':metrics,'excluded':result['excluded'],
                         'failures':result['failures'],'cumulative':result['summary'],'per_series_horizon':result['point_summary']}
        print(method,summary[method]['seconds'],metrics,'failures',len(result['failures']),flush=True)
    def row_key(row):return tuple(row[k] for k in ('sku_id','location_id','origin','horizon'))
    reference={row_key(r):r for r in evaluations['empirical']['point_detail']}
    for method,result in evaluations.items():
        paired=[(row,reference[row_key(row)]) for row in result['point_detail'] if row_key(row) in reference]
        summary[method]['paired_vs_empirical']={'rows':len(paired),
            'method_mae':sum(a['absolute_error'] for a,b in paired)/len(paired) if paired else None,
            'empirical_mae':sum(b['absolute_error'] for a,b in paired)/len(paired) if paired else None}
    (args.output/'summary.json').write_text(json.dumps({'protocol':protocol,'methods':summary,
        'caution':'Different eligibility yields different scored cohorts; compare only intersecting paired rows. Normalized values are not physical purchase units. No inventory savings measured.'},indent=2))


if __name__=='__main__':main()
