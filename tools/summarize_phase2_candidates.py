"""Compare fixed diagnostics without ranking unavailable or mixed-currency sums."""
import argparse
import json
from pathlib import Path
import sys
import math
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.evaluate_causal_scaling import target_summary


def rows(study,previous):
    old=pd.read_csv(previous).set_index('workbook');result=[]
    for path in sorted(Path(study).glob('*/metrics.json')):
        record=json.loads(path.read_text());detail=pd.read_csv(path.parent/'targets.csv',dtype={'sku':str})
        row={'workbook':record['workbook'],'cohort':record['group'],'currency':record['currency'],'rows':len(detail)}
        original=old.loc[record['workbook']]
        for field in ('raw_cost','scaled_cost','normal_cost','empirical_cost'):row[field]=float(original[field])
        for name,metrics in record['methods'].items():
            actual=target_summary(detail.scoring_demand,detail[name],detail.shortage_coefficient,detail.holding_coefficient)
            if actual['rows']!=metrics['rows'] or not math.isclose(actual['cost'],metrics['cost'],rel_tol=1e-10,abs_tol=1e-7):raise ValueError('Saved candidate score failed independent reconciliation')
            # Zero eligible rows means unavailable, never a zero-cost winner.
            row[name+'_cost']=actual['cost'] if actual['rows'] else None
            row[name+'_rows']=actual['rows']
        result.append(row)
    return pd.DataFrame(result)


def main():
    p=argparse.ArgumentParser();p.add_argument('--study',type=Path,default=ROOT/'output/phase2_20261206/candidates');p.add_argument('--previous',type=Path,default=ROOT/'output/improvement_20261206/weekly_scaling/summary.csv');p.add_argument('--output',type=Path,default=ROOT/'PHASE_2_COMPARISON.csv');a=p.parse_args()
    frame=rows(a.study,a.previous);frame.to_csv(a.output,index=False,float_format='%.10g')
    for cohort,group in frame.groupby('cohort'):
        print(json.dumps({'cohort':cohort,'cases':len(group),'log_beats_raw':int((group.log_origin_cost<group.raw_cost).sum()),
            'log_beats_scaled':int((group.log_origin_cost<group.scaled_cost).sum()),'log_beats_normal':int((group.log_origin_cost<group.normal_cost).sum()),
            'log_beats_prior_empirical':int((group.log_origin_cost<group.empirical_cost).sum()),
            'seasonal_eligible_rows':int(group.seasonal_rows.sum())}))


if __name__=='__main__':main()
