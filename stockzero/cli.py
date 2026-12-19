"""Versioned local CLI; the original numbered scripts remain supported."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import os

from stockzero.domain.schemas import CanonicalDataset,serialize
from stockzero.forecasting import ForecastBundle,forecast
from stockzero.ingestion.pipeline import inspect_sources,suggest_mappings,normalize_sources
from stockzero.ingestion.validation import validate_dataset
from stockzero.replenishment.policy import PlanResult,plan_replenishment
from stockzero.replenishment.optimizer import optimize_candidates
from stockzero.reporting import review_plan,export_workbook
from stockzero.simulation import simulate
from stockzero.storage import LocalStore,read_json,write_json
from stockzero.offline import local_processing
from stockzero.backup import backup_store,restore_store,read_backup,write_backup
from stockzero.legacy import import_legacy
from stockzero.monitoring import freeze_forecast,monitor_forecasts


def _json_option(value):return read_json(value) if value else {}


def main(argv=None):
    with local_processing():
        return _main(argv)


def _main(argv=None):
    parser=argparse.ArgumentParser(prog='python -m stockzero',description='Local experimental Phase 2 workflow. No model download or automatic purchasing.')
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('advanced-decision');p.add_argument('request');p.add_argument('--output',required=True)
    p=sub.add_parser('inspect');p.add_argument('sources',nargs='+');p.add_argument('--profile');p.add_argument('--output')
    p.add_argument('--rules');p.add_argument('--target');p.add_argument('--header-rows',type=int,default=1);p.add_argument('--table-range')
    p=sub.add_parser('import');p.add_argument('sources',nargs='+');p.add_argument('--profile',required=True);p.add_argument('--rules',required=True);p.add_argument('--output',required=True)
    p=sub.add_parser('validate');p.add_argument('dataset');p.add_argument('--mode',choices=['forecast','basic','advanced'],default='forecast');p.add_argument('--as-of',required=True);p.add_argument('--policy');p.add_argument('--output')
    p=sub.add_parser('forecast');p.add_argument('dataset');p.add_argument('--as-of',required=True);p.add_argument('--horizon',type=int,default=16);p.add_argument('--config');p.add_argument('--output',required=True)
    p.add_argument('--method',choices=['empirical','adaptive','mean4','last','ses','sba','tsb','seasonal','auto','holt','damped','ensemble','tabicl_regression','tabicl_native','tabicl_direct'])
    p.add_argument('--calibration');p.add_argument('--model-path');p.add_argument('--estimators',type=int);p.add_argument('--cache',choices=['false','repr','true'])
    p.add_argument('--fallback-method',choices=['empirical','mean4','last','ses','sba','tsb','seasonal'])
    p=sub.add_parser('plan');p.add_argument('dataset');p.add_argument('--forecast',required=True);p.add_argument('--policy',required=True);p.add_argument('--output',required=True)
    p=sub.add_parser('evaluate');p.add_argument('dataset');p.add_argument('--origins',required=True);p.add_argument('--horizon',type=int,default=4);p.add_argument('--config');p.add_argument('--partition',choices=['development','calibration','validation','final_test'],default='development');p.add_argument('--output',required=True)
    p=sub.add_parser('uncertainty-report');p.add_argument('evaluation');p.add_argument('--output',required=True)
    p=sub.add_parser('calibrate-cumulative');p.add_argument('evaluation');p.add_argument('--alpha',type=float,default=.9);p.add_argument('--min-rows',type=int,default=20);p.add_argument('--output',required=True)
    p=sub.add_parser('backtest');p.add_argument('dataset');p.add_argument('--actuals',required=True);p.add_argument('--policy',required=True);p.add_argument('--config',required=True);p.add_argument('--output',required=True)
    p.add_argument('--mode',choices=['counterfactual','historical_replay'])
    p=sub.add_parser('optimize');p.add_argument('request');p.add_argument('--output',required=True)
    p=sub.add_parser('export');p.add_argument('plan');p.add_argument('--forecast');p.add_argument('--dataset');p.add_argument('--reviewer',required=True);p.add_argument('--reason',required=True);p.add_argument('--accept-partial',action='store_true');p.add_argument('--output',required=True)
    p=sub.add_parser('history');p.add_argument('action',choices=['list','delete']);p.add_argument('kind',choices=['profiles','datasets','forecasts','plans','simulations']);p.add_argument('--id');p.add_argument('--store',default='.stockzero')
    p=sub.add_parser('backup');p.add_argument('--store',default='.stockzero');p.add_argument('--output',required=True)
    p=sub.add_parser('restore');p.add_argument('archive');p.add_argument('--store',required=True,help='New directory; existing stores are never overwritten')
    p=sub.add_parser('migrate-legacy');p.add_argument('workbook');p.add_argument('--currency',default='USD');p.add_argument('--date-format',default='auto');p.add_argument('--output',required=True)
    p=sub.add_parser('archive-forecast');p.add_argument('forecast');p.add_argument('--recorded-at',required=True);p.add_argument('--metadata');p.add_argument('--output',required=True)
    p=sub.add_parser('supplier-history');p.add_argument('dataset');p.add_argument('--as-of',required=True);p.add_argument('--deadline-days',type=float);p.add_argument('--independent-censoring-confirmed',action='store_true');p.add_argument('--output',required=True)
    p=sub.add_parser('supplier-reliability');p.add_argument('observations');p.add_argument('--deadline-days',type=float);p.add_argument('--independent-censoring-confirmed',action='store_true');p.add_argument('--output',required=True)
    p=sub.add_parser('explain-plan');p.add_argument('plan');p.add_argument('--output',required=True)
    p=sub.add_parser('pilot-readiness');p.add_argument('dataset');p.add_argument('--as-of',required=True);p.add_argument('--policy',required=True);p.add_argument('--output',required=True)
    p=sub.add_parser('monitor');p.add_argument('dataset');p.add_argument('--archives',required=True);p.add_argument('--as-of',required=True);p.add_argument('--config');p.add_argument('--reference-metadata');p.add_argument('--current-metadata');p.add_argument('--output',required=True)
    args=parser.parse_args(argv)
    try:
        command=args.command
        if command=='advanced-decision':
            from stockzero.advanced_requests import run_advanced_request
            value=run_advanced_request(read_json(args.request))
        elif command=='supplier-history':
            from stockzero.replenishment.reliability import supplier_history
            value=supplier_history(CanonicalDataset.from_dict(read_json(args.dataset)),args.as_of,deadline_days=args.deadline_days,independent_censoring_confirmed=args.independent_censoring_confirmed)
        elif command=='supplier-reliability':
            from stockzero.replenishment.reliability import lead_reliability
            value=lead_reliability(read_json(args.observations),deadline_days=args.deadline_days,independent_censoring_confirmed=args.independent_censoring_confirmed)
        elif command=='explain-plan':
            from stockzero.replenishment.diagnostics import explain_plan
            value=explain_plan(PlanResult(**read_json(args.plan)))
        elif command=='pilot-readiness':
            from stockzero.pilot import pilot_readiness
            value=pilot_readiness(CanonicalDataset.from_dict(read_json(args.dataset)),args.as_of,read_json(args.policy))
        elif command=='inspect':
            rules=_json_option(args.rules)
            inspection=inspect_sources(args.sources,settings=rules);value={'inspection':inspection,'suggestions':suggest_mappings(inspection,_json_option(args.profile),target=args.target,format_rules=rules,header_rows=args.header_rows,table_range=args.table_range)}
        elif command=='import':value=normalize_sources(args.sources,read_json(args.profile),read_json(args.rules)).to_dict()
        elif command=='validate':
            settings=_json_option(args.policy)
            value=serialize(validate_dataset(CanonicalDataset.from_dict(read_json(args.dataset)),args.mode,args.as_of,settings.get('confirmed_absence',()),settings.get('max_snapshot_age_days',0),settings))
        elif command=='forecast':
            config=_json_option(args.config)
            for key in ('method','model_path','estimators','fallback_method'):
                if getattr(args,key) is not None:config[key]=getattr(args,key)
            if args.calibration:config['calibration']=read_json(args.calibration)
            if args.cache is not None:config['cache']={'false':False,'repr':'repr','true':True}[args.cache]
            value=forecast(CanonicalDataset.from_dict(read_json(args.dataset)),args.horizon,config,args.as_of).to_dict()
        elif command=='evaluate':
            from stockzero.evaluation import evaluate_forecasts
            value=evaluate_forecasts(CanonicalDataset.from_dict(read_json(args.dataset)),read_json(args.origins),args.horizon,_json_option(args.config),partition=args.partition)
        elif command=='uncertainty-report':
            from stockzero.forecasting.evidence import coverage_evidence
            value=coverage_evidence(read_json(args.evaluation))
        elif command=='calibrate-cumulative':
            from stockzero.forecasting.calibration import fit_cumulative_adjustment
            value=fit_cumulative_adjustment(read_json(args.evaluation),alpha=args.alpha,min_rows=args.min_rows)
        elif command=='plan':value=plan_replenishment(CanonicalDataset.from_dict(read_json(args.dataset)),ForecastBundle(**read_json(args.forecast)),read_json(args.policy)).to_dict()
        elif command=='backtest':
            config=read_json(args.config)
            if args.mode:config['mode']=args.mode
            value=simulate(CanonicalDataset.from_dict(read_json(args.dataset)),read_json(args.actuals),read_json(args.policy),config)
        elif command=='optimize':value=optimize_candidates(**read_json(args.request)).to_dict()
        elif command=='backup':
            blob=backup_store(LocalStore(args.store));write_backup(args.output,blob)
            print(json.dumps({'backup':str(args.output),'bytes':len(blob)}));return 0
        elif command=='restore':value=restore_store(read_backup(args.archive),args.store)
        elif command=='migrate-legacy':value=import_legacy(args.workbook,args.currency,args.date_format).to_dict()
        elif command=='archive-forecast':value=freeze_forecast(read_json(args.forecast),recorded_at=args.recorded_at,metadata=_json_option(args.metadata))
        elif command=='monitor':value=monitor_forecasts(read_json(args.archives),CanonicalDataset.from_dict(read_json(args.dataset)),args.as_of,_json_option(args.config),reference_metadata=_json_option(args.reference_metadata),current_metadata=_json_option(args.current_metadata))
        elif command=='export':
            plan=review_plan(PlanResult(**read_json(args.plan)),args.reviewer,args.reason,args.accept_partial)
            data=CanonicalDataset.from_dict(read_json(args.dataset)) if args.dataset else None
            bundle=ForecastBundle(**read_json(args.forecast)) if args.forecast else None
            blob=export_workbook(plan,bundle,data);path=Path(args.output)
            path.parent.mkdir(parents=True,exist_ok=True)
            if path.is_symlink():raise ValueError('SYMLINK_OUTPUT_REJECTED')
            fd,temporary=tempfile.mkstemp(dir=path.parent,prefix='.stockzero-')
            try:
                with os.fdopen(fd,'wb') as stream:stream.write(blob);stream.flush();os.fsync(stream.fileno())
                os.chmod(temporary,0o600);os.replace(temporary,path)
            finally:
                if os.path.exists(temporary):os.unlink(temporary)
            write_json(path.with_suffix('.manifest.json'),plan.to_dict());return 0
        else:
            store=LocalStore(args.store)
            if args.action=='delete':
                if not args.id:raise ValueError('--id is required for deletion')
                store.delete(args.kind,args.id);value={'deleted':args.id}
            else:value={'records':store.list(args.kind)}
        if getattr(args,'output',None):write_json(args.output,value)
        else:print(json.dumps(serialize(value),ensure_ascii=False,indent=2,allow_nan=False))
        if command=='validate' and any(i['severity']=='ERROR' for i in value['issues']):return 2
        return 0
    except (ValueError,KeyError,TypeError,OSError) as exc:
        # CLI errors name the cause; raw customer rows are never logged.
        print(f'{type(exc).__name__}: {exc}',file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
