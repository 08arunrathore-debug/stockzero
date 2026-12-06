"""Chronological forecast calibration; kept separate from policy simulation."""
from collections import defaultdict
import numpy as np
from stockzero.domain.schemas import quanta,timestamp
from stockzero.forecasting import forecast
from stockzero.ingestion.validation import demand_as_of


def evaluate_forecasts(dataset,origins,horizon=4,config=None):
    if not origins or len(origins)>104:raise ValueError('EVALUATION_ORIGIN_LIMIT')
    horizon=quanta(horizon,'horizon',positive=True);detail=[];excluded=defaultdict(int)
    final=max(timestamp(r['period_end']) for r in dataset['demand_periods'])
    # Future observations are accessed only after a bundle is produced at its origin.
    actual={(r['sku_id'],r['location_id'],timestamp(r['period_start'])):r for r in demand_as_of(dataset,final)}
    for origin in sorted({timestamp(v) for v in origins}):
        bundle=forecast(dataset,horizon,config,origin)
        for series in bundle.series:
            if series['status']!='FORECAST':excluded['no_forecast']+=1;continue
            total=0;valid=True
            for i,start in enumerate(series['period_starts']):
                row=actual.get((series['sku_id'],series['location_id'],timestamp(start)))
                if not row or row.get('coverage') is not True:
                    excluded['incomplete_cumulative_label']+=1;valid=False
                elif row.get('availability_state') in ('OBSERVED_STOCKOUT','SUSPECTED_STOCKOUT'):
                    excluded['censored_cumulative_label']+=1;valid=False
                if not valid:continue
                total+=quanta(row['fulfilled_sales'])
                for j,alpha in enumerate(series['alphas']):
                    target=series['cumulative_quantiles'][i][j];error=total-target
                    detail.append({'sku_id':series['sku_id'],'location_id':series['location_id'],'origin':origin.isoformat(),
                        'horizon':i+1,'alpha':alpha,'actual_recorded_sales':total,'target':target,'covered':total<=target,
                        'strictly_covered':total<target,'pinball_loss':max(alpha*error,(alpha-1)*error),
                        'method':series['method'],'last_training_period_end':series['training_last_period_end']})
    groups=defaultdict(list)
    for row in detail:groups[(row['horizon'],row['alpha'])].append(row)
    summary=[{'horizon':h,'alpha':a,'rows':len(rows),'coverage':float(np.mean([r['covered'] for r in rows])),
              'strict_coverage':float(np.mean([r['strictly_covered'] for r in rows])),
              'mean_pinball_loss':float(np.mean([r['pinball_loss'] for r in rows]))} for (h,a),rows in sorted(groups.items())]
    return {'summary':summary,'detail':detail,'excluded':dict(excluded),'basis':'covered recorded sales excluding observed/suspected stockouts',
            'note':'Overlapping horizons and tied integer demand require care. Coverage is not inventory fill rate, calibration proof, profit, or a latent-demand recovery measurement.'}
