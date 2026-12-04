"""Closed-loop synthetic diagnostic; each policy sees its own simulated sales."""
import argparse
import importlib.util
import json
from pathlib import Path
import numpy as np
import pandas as pd
from tabicl import TabICLRegressor
from inventory_simulation import simulate_inventory

spec=importlib.util.spec_from_file_location('engine',Path(__file__).with_name('2_stockzero_engine.py'))
engine=importlib.util.module_from_spec(spec); spec.loader.exec_module(engine)


def feature_row(sku,date,history,econ):
    clean,_=engine.cleaned_history(history)
    week=date.isocalendar().week
    d={'sku':sku,'week_of_year':week,'month_of_year':date.month,'sin_week':np.sin(2*np.pi*week/52),'cos_week':np.cos(2*np.pi*week/52),'Unit_Cost':econ['Unit_Cost']}
    for lag in (1,2,4,8,12,52): d[f'lag_{lag}']=clean.iloc[-lag] if len(clean)>=lag else np.nan
    for win in (4,12): d[f'ma_{win}w']=clean.tail(win).mean()
    d['std_12w']=clean.tail(12).std()
    return d


def main(offset=0):
    sales,econ=engine.load_workbook('data/messy_sales_export.xlsx', date_format='mdy')
    truth=pd.read_csv('data/messy_sales_export_ground_truth.csv',parse_dates=['week_date']).set_index(['sku','week_date'])
    dates=pd.DatetimeIndex(sorted(sales.week_date.unique())); end=len(dates)-offset
    if offset < 0 or end < 61: raise ValueError('Insufficient history for requested window')
    holdout_dates=dates[end-8:end]; cutoff=holdout_dates[0]
    train_panel=engine.build_global_panel(sales[sales.week_date<cutoff],econ)
    train=train_panel[(train_panel.week_date>=dates[52]) & ~train_panel.suspected_stockout]
    reg=TabICLRegressor(device='cpu',n_estimators=4,kv_cache='repr',model_path='models/tabicl-regressor-v2-20260212.ckpt',allow_auto_download=False)
    reg.fit(train[engine.FEATURES],train.actual_units)
    econ=econ.set_index('SKU'); skus=list(econ.index); policies=('lead_only','lead_plus_review','baseline_review')
    histories={(p,sku):sales[(sales.sku==sku)&(sales.week_date<cutoff)].sort_values('week_date').units_sold.tolist() for p in policies for sku in skus}
    rows={(p,sku):[] for p in policies for sku in skus}
    for date in holdout_dates:
        features=pd.DataFrame([feature_row(sku,date,histories[(p,sku)],econ.loc[sku]) for p in policies[:2] for sku in skus])
        qs=np.maximum(0,np.asarray(reg.predict(features[engine.FEATURES],output_type='quantiles',alphas=engine.ALPHAS.tolist())))
        for pi,p in enumerate(policies):
            for si,sku in enumerate(skus):
                e=econ.loc[sku]; history=histories[(p,sku)]; lead=int(e.Lead_Time_Weeks)
                cr=float(np.clip(e.Unit_Margin_Stockout_Cost/(e.Unit_Margin_Stockout_Cost+e.Weekly_Holding_Cost),engine.ALPHAS[0],engine.ALPHAS[-1]))
                horizon=lead+(p!='lead_only')
                if p=='baseline_review':
                    recent=pd.Series(history[-4:],dtype=float); median=float(recent.mean()); high=engine.safety_stock_target(recent,cr)
                else:
                    q=qs[pi*len(skus)+si]; median=q[engine.MEDIAN_INDEX]; high=float(np.interp(cr,engine.ALPHAS,q))
                target=float(max(0,median*horizon+(high-median)*np.sqrt(horizon)))
                row={'week':str(date.date()),'lead_weeks':lead,'on_hand':float(e.On_Hand_Stock),'demand':float(truth.loc[(sku,date),'true_demand']),'unit_margin':float(e.Unit_Margin_Stockout_Cost),'holding_cost':float(e.Weekly_Holding_Cost),'target':target}
                rows[(p,sku)].append(row)
                latest=simulate_inventory(rows[(p,sku)],'target')[-1]
                history.append(latest['fulfilled']+latest['filled_backorders'])
        print(f'Completed {date.date()}',flush=True)
    result={}
    for p in policies:
        ledgers=[simulate_inventory(rows[(p,sku)],'target') for sku in skus]
        demand=sum(x['demand'] for ledger in ledgers for x in ledger); fill=sum(x['fulfilled'] for ledger in ledgers for x in ledger)
        result[p]={'cost':sum(x['cost'] for ledger in ledgers for x in ledger),'immediate_fill_rate':fill/demand,'new_backorders':sum(x['new_backorders'] for ledger in ledgers for x in ledger),'ending_backorders':sum(ledger[-1]['backorders'] for ledger in ledgers),'ending_on_hand':sum(ledger[-1]['on_hand'] for ledger in ledgers),'outstanding_orders':sum(ledger[-1]['open_orders'] for ledger in ledgers)}
    Path(f'output/closed_loop_validation_{offset:02d}.json').write_text(json.dumps({'window_start':str(cutoff.date()),'window_end':str(holdout_dates[-1].date()),'results':result},indent=2))
    print(json.dumps(result,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--offset',type=int,default=0)
    main(parser.parse_args().offset)
