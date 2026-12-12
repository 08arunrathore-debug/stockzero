"""Bind user-visible forecast controls to submitted and returned methods."""

def configured_controls(base,extra):
    if not isinstance(extra,dict):raise ValueError('FORECAST_SETTINGS_MUST_BE_OBJECT')
    owned={'method','fallback_method','frequency','timezone','manual','model_path','estimators','cache','n_jobs','batch_size'}
    conflicts=[key for key in owned if key in extra and extra[key]!=base.get(key)]
    if conflicts:raise ValueError('FORECAST_SETTING_CONFLICT: use the displayed controls for '+', '.join(sorted(conflicts)))
    return {**base,**extra}


def method_identity(bundle):
    return {'requested_method':bundle.config.get('method','empirical'),
        'explicit_fallback':bundle.config.get('fallback_method'),
        'actual_methods':sorted({s['method'] for s in bundle.series if s.get('status')=='FORECAST'}),
        'series':[{'sku_id':s['sku_id'],'location_id':s['location_id'],'status':s['status'],
                   'actual_method':s.get('method'),'fallback_reason':s.get('fallback_reason',[]),
                   'reason_codes':s.get('reason_codes',[])} for s in bundle.series]}
