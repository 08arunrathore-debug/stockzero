"""Experimental local import/review workflow, separate from the legacy model UI."""
import hashlib
import json
import base64
from datetime import date,timedelta
import pandas as pd
import streamlit as st

from stockzero.domain.schemas import TABLES,serialize,CanonicalDataset
from stockzero.domain.contracts import table_fields
from stockzero.forecasting import forecast,ForecastBundle
from stockzero.forecasting.ui_contract import configured_controls,method_identity
from stockzero.replenishment.policy import PlanResult
from stockzero.jobs import LocalJob
from stockzero.ingestion.pipeline import REQUIRED,ALIASES,inspect_sources,suggest_mappings,normalize_sources,headers,parse_date,bind_profile_evidence
from stockzero.ingestion.validation import validate_dataset
from stockzero.replenishment.policy import plan_replenishment
from stockzero.reporting import review_plan,export_workbook
from stockzero.storage import LocalStore,parse_json
from stockzero.templates import template_archive,synthetic_example_archive
from stockzero.backup import backup_store,inspect_backup,restore_store
from stockzero.monitoring import monitor_forecasts
from pathlib import Path


def _clear(*keys):
    for key in keys:st.session_state.pop('p2_'+key,None)


def _widget_default(key,value):
    # A keyed value already in Session State is authoritative. Passing another
    # explicit default at the same time produces Streamlit duplication warnings.
    return None if key in st.session_state else value


def _bind_profile_controls(blob,rules):
    """Load new profile semantics once, before creating keyed widgets.

    Streamlit retains an existing keyed widget when its default changes. A
    source-first upload therefore needs an explicit content-bound update; later
    manual edits must survive ordinary reruns of that same profile.
    """
    digest=hashlib.sha256(blob).hexdigest()
    if st.session_state.get('p2_active_profile_digest')==digest:return
    values={'p2_location':rules.get('single_location_id',''),'p2_location_confirmed':rules.get('single_location_confirmed',False),
        'p2_uom':rules.get('base_uom',''),'p2_frequency':rules.get('frequency','W'),'p2_timezone':rules.get('timezone','UTC'),
        'p2_date_format':rules.get('date_format','auto'),'p2_complete':rules.get('complete_extract',False),
        'p2_hidden_rows':rules.get('hidden_rows','reject'),'p2_hidden_columns':rules.get('hidden_columns','reject'),
        'p2_hidden_sheets':rules.get('include_hidden_sheets',False),'p2_ragged_csv':rules.get('ragged_csv','reject')}
    for key in ('p2_location','p2_uom','p2_timezone'):
        if not isinstance(values[key],str):raise ValueError('SAVED_PROFILE_RULE_TYPE: '+key)
    for key in ('p2_location_confirmed','p2_complete','p2_hidden_sheets'):
        if not isinstance(values[key],bool):raise ValueError('SAVED_PROFILE_RULE_TYPE: '+key)
    for key,choices in {'p2_frequency':('W','D','MS'),'p2_date_format':('auto','dmy','mdy'),
        'p2_hidden_rows':('reject','include','exclude'),'p2_hidden_columns':('reject','include','exclude'),'p2_ragged_csv':('reject','pad_trailing')}.items():
        if values[key] not in choices:raise ValueError('SAVED_PROFILE_RULE_VALUE: '+key)
    for key,value in values.items():st.session_state[key]=value
    st.session_state['p2_rules']='{}'
    st.session_state['p2_confirm']=False
    st.session_state['p2_reconfirm_profile']=False
    st.session_state['p2_active_profile_digest']=digest
    _clear('dataset','bundle','plan','reviewed','import_signature','forecast_signature','plan_signature','simulation','simulation_signature','monitor_report')


def _start(action,payload,signature):
    st.session_state['p2_job']=(LocalJob(action,payload),action,signature)
    st.rerun()


@st.fragment(run_every=1)
def _job_panel():
    pending=st.session_state.get('p2_job')
    if not pending:return
    job,action,signature=pending
    if job.poll() is None:
        st.info(f'{action.title()} running locally. Peak memory so far: {job.peak_rss_mib:.1f} MiB. Limit: 120 seconds / 1400 MiB.')
        if st.button('Cancel current operation',key='p2_cancel_job'):
            job.cancel();job.cleanup();st.session_state.pop('p2_job',None);st.rerun()
        return
    try:
        value,metrics=job.result();store=LocalStore()
        if action=='import':
            data=CanonicalDataset.from_dict(value);st.session_state['p2_dataset']=data;st.session_state['p2_import_signature']=signature
            store.save('datasets',data.run_id,value)
            for index,source in enumerate(data.provenance):store.save('profiles',signature[:20]+str(index),{'profile':{'schema_version':'2.0','confirmed':True,'tables':[source['mapping']]},'rules':source['rules']})
        elif action=='forecast':
            bundle=ForecastBundle(**value);st.session_state['p2_bundle']=bundle;st.session_state['p2_forecast_signature']=signature
            store.save('forecasts',bundle.run_id,value)
        elif action=='plan':
            plan=PlanResult(**value);st.session_state['p2_plan']=plan;st.session_state['p2_plan_signature']=signature;store.save('plans',plan.run_id,value)
        elif action=='simulate':
            st.session_state['p2_simulation']=value;st.session_state['p2_simulation_signature']=signature
            store.save('simulations',signature[:24],value)
        st.session_state['p2_last_job_metrics']=metrics
    except (ValueError,OSError) as exc:st.session_state['p2_job_error']=str(exc)
    finally:st.session_state.pop('p2_job',None)
    st.rerun()


def render():
    st.write('Import local Excel or CSV files, review their meaning, and forecast at their original daily, weekly or monthly frequency.')
    st.caption('Choose a statistical or local TabICL forecast, then review dated purchasing recommendations. Neural uncertainty and simulated costs remain experimental. Supplier orders remain local drafts.')
    st.download_button('Download blank intake templates',template_archive(),'stockzero_intake_templates.zip','application/zip')
    st.download_button('Download synthetic example and mapping',synthetic_example_archive(),'stockzero_synthetic_example.zip','application/zip')
    store=LocalStore()
    _job_panel()
    if st.session_state.get('p2_job_error'):st.error(st.session_state.pop('p2_job_error'))
    if st.session_state.get('p2_last_job_metrics'):st.caption('Last local operation: '+json.dumps(st.session_state['p2_last_job_metrics']))
    uploads=st.file_uploader('Source files',type=['csv','xlsx','xls'],accept_multiple_files=True,key='p2_sources')
    profile_upload=st.file_uploader('Saved mapping profile (optional)',type=['json'],key='p2_profile')
    from stockzero.advanced_ui import render_advanced_tools,render_shadow_tools
    render_advanced_tools()
    if profile_upload:
        try:
            if len(profile_upload.getvalue())>1024**2:raise ValueError('Profile exceeds 1 MiB')
            initial_profile=parse_json(profile_upload.getvalue())
            _bind_profile_controls(profile_upload.getvalue(),initial_profile.get('rules',{}))
        except (ValueError,TypeError,AttributeError) as exc:
            st.error('Saved profile: '+str(exc));return
    ragged_csv=st.selectbox('Ragged CSV handling',['reject','pad_trailing'],key='p2_ragged_csv',help='Padding retains all supplied cells. Choose only after confirming that absent trailing fields mean blank cells.')
    if not uploads:
        st.info('Upload sales history first. Inventory, supplier terms, open orders and commitments can be supplied as additional tables. Forecasting does not require prices or stock.')
        _history(store);return
    try:
        if sum(f.size for f in uploads)>100*1024**2:raise ValueError('Combined source limit: 100 MiB')
        sources=[(f.name,f.getvalue()) for f in uploads]
        suggestion_rules={**(initial_profile.get('rules',{}) if profile_upload else {}),**parse_json(st.session_state.get('p2_rules','{}')),'date_format':st.session_state.get('p2_date_format','auto'),'ragged_csv':ragged_csv}
        inspection=inspect_sources(sources,settings=suggestion_rules)
        loaded_rules={}
        if profile_upload:
            if len(profile_upload.getvalue())>1024**2:raise ValueError('Profile exceeds 1 MiB')
            uploaded_settings=parse_json(profile_upload.getvalue())
            if not isinstance(uploaded_settings,dict):raise ValueError('Saved mapping must be a JSON object.')
            profile=uploaded_settings.get('profile',uploaded_settings)
            loaded_rules=uploaded_settings.get('rules',{})
            if not isinstance(profile,dict) or not isinstance(loaded_rules,dict):raise ValueError('Saved profile and rules must be JSON objects.')
            _bind_profile_controls(profile_upload.getvalue(),loaded_rules)
            st.info('Saved mappings still require confirmation. Schema drift will block import.')
        else:
            if st.session_state.pop('p2_active_profile_digest',None) is not None:
                st.session_state['p2_confirm']=False
                _clear('dataset','bundle','plan','reviewed','import_signature','forecast_signature','plan_signature','simulation','simulation_signature','monitor_report')
            selections=[]
            st.subheader('Map tables')
            mapping_tables=[]
            for source_index,table in enumerate(inspection['tables']):
                count=st.number_input('Tables to map: '+table['source_name']+' / '+table['sheet'],1,8,1,key=f'p2_table_count_{source_index}',help='For separate tables on the same worksheet, choose a count and give each mapping its own header and range.')
                mapping_tables.extend([table]*count)
            for index,table in enumerate(mapping_tables):
                with st.expander(table['source_name']+' / '+table['sheet'],expanded=index==0):
                    st.dataframe(pd.DataFrame(table['preview'][:12]),hide_index=True)
                    if table.get('hidden_rows') or table.get('hidden_columns') or table.get('hidden'):
                        st.warning('This worksheet has hidden content. Choose explicitly how to handle it under Import semantics.')
                    target=st.selectbox('Use as', ['Ignore']+list(TABLES),index=1+list(TABLES).index('demand_periods') if index==0 else 0,key=f'p2_target_{index}')
                    if target=='Ignore':continue
                    header=st.number_input('Header row',min_value=1,max_value=max(1,len(table['preview'])),value=1,key=f'p2_header_{index}')
                    header_rows=st.number_input('Header levels',1,min(5,len(table['preview'])-header+1),1,key=f'p2_header_levels_{index}')
                    table_range=st.text_input('Table range (optional A1 range)',key=f'p2_range_{index}')
                    header_selection={'header_row':header,'header_rows':header_rows}
                    if table_range:header_selection['range']=table_range
                    display_rows=[table.get('header_metadata',{}).get(str(n+1),{}).get('headers',r) for n,r in enumerate(table['preview'])]
                    columns,_,_,_=headers({'rows':display_rows,'merged_ranges':table.get('merged_ranges',[])},header_selection)
                    if len([v for v in columns if v])!=len(set(v for v in columns if v)):
                        st.error('Duplicate headers. Use a confirmed profile with a precise table range.');continue
                    contextual=suggest_mappings({'tables':[table]},target=target,format_rules=suggestion_rules,header_rows=header_rows,table_range=table_range or None)['tables']
                    suggested=next((s.get('suggestions',{}) for s in contextual if s['header_row']==header),{})
                    mapping={}
                    optional={
                        'demand_periods':['location_id','coverage','availability_state','known_at'],
                        'sales_events':['location_id','source_event_id','event_type','linked_event_id','known_at','uom'],
                        'inventory_snapshots':['location_id','stock_basis','unusable','reserved','initial_backlog','known_at'],
                        'supplier_items':['location_id','unit_price','currency','pack_size','order_multiple','moq','line_cap','total_cap','allow_split','purchase_to_base','purchase_uom','lead_unit','confirmed','effective_from','effective_to','known_at','min_order_value','fixed_order_fee'],
                        'purchase_order_lines':['location_id','eta','cancelled_qty','known_at'],
                        'receipts':['known_at','rejected_qty','closure_qty'],
                        'customer_commitments':['location_id','known_at','status'],
                        'availability':['location_id','known_at']}
                    fields=list(dict.fromkeys(REQUIRED[target]+optional.get(target,[])+[f for f in table_fields(target) if f not in ('source_refs','source_details')]))
                    layout=st.selectbox('Demand layout',['long','wide'],key=f'p2_layout_{index}') if target=='demand_periods' else 'long'
                    if layout=='wide':fields=[f for f in fields if f not in ('quantity','period_start')]
                    for field in fields:
                        choices=['']+[c for c in columns if c]
                        proposal=suggested.get(field,{});candidate=proposal.get('source_column') if proposal.get('preselect') else None
                        if field in columns:candidate=field
                        selected=st.selectbox(field+(' *' if field in REQUIRED[target] else ''),choices,index=choices.index(candidate) if candidate in choices else 0,key=f'p2_map_{index}_{field}')
                        if selected:mapping[field]=selected
                    defaults=parse_json(st.text_area('Confirmed constants for this table (JSON)',value='{}',key=f'p2_defaults_{index}',help='Use only facts you confirm, such as stock_basis, location_id, currency or supplier rules. Prices are per base quantum.'))
                    selection={'source_name':table['source_name'],'sheet':table['sheet'],'target':target,**header_selection,'columns':mapping,'defaults':defaults,'layout':layout,
                        'schema_fingerprint':table.get('header_metadata',{}).get(str(header),{}).get('fingerprint') or hashlib.sha256(json.dumps(table['preview'][header-1],default=str).encode()).hexdigest()}
                    if layout=='wide':
                        proposed={}
                        for column in columns:
                            try:proposed[column]=parse_date(column,{}).split('T')[0]
                            except (ValueError,TypeError):pass
                        selection['period_columns']=parse_json(st.text_area('Wide date columns mapped to native period starts (JSON)',value=json.dumps(proposed,indent=2),key=f'p2_wide_dates_{index}'))
                    selections.append(selection)
            profile={'schema_version':'2.0','confirmed':True,'tables':selections}
        with st.expander('Import semantics',expanded=True):
            location=st.text_input('Single location ID (leave blank if mapped)',value=_widget_default('p2_location',loaded_rules.get('single_location_id','')),key='p2_location')
            location_confirmed=st.checkbox('All unmapped rows belong to this location',value=_widget_default('p2_location_confirmed',loaded_rules.get('single_location_confirmed',False)),key='p2_location_confirmed')
            base_uom=st.text_input('Confirmed base unit (for example piece or kg quantum)',value=_widget_default('p2_uom',loaded_rules.get('base_uom','')),key='p2_uom')
            frequency=st.selectbox('Native history frequency',['W','D','MS'],index=_widget_default('p2_frequency',['W','D','MS'].index(loaded_rules.get('frequency','W'))),key='p2_frequency')
            timezone=st.text_input('Source business timezone',value=_widget_default('p2_timezone',loaded_rules.get('timezone','UTC')),key='p2_timezone')
            date_format=st.selectbox('Text date convention',['auto','dmy','mdy'],index=_widget_default('p2_date_format',['auto','dmy','mdy'].index(loaded_rules.get('date_format','auto'))),key='p2_date_format')
            complete=st.checkbox('Each supplied period is complete; absent periods remain unknown',value=_widget_default('p2_complete',loaded_rules.get('complete_extract',False)),key='p2_complete')
            hidden_rows=st.selectbox('Hidden source rows',['reject','include','exclude'],index=_widget_default('p2_hidden_rows',['reject','include','exclude'].index(loaded_rules.get('hidden_rows','reject'))),key='p2_hidden_rows')
            hidden_columns=st.selectbox('Hidden source columns',['reject','include','exclude'],index=_widget_default('p2_hidden_columns',['reject','include','exclude'].index(loaded_rules.get('hidden_columns','reject'))),key='p2_hidden_columns')
            hidden_sheets=st.checkbox('Include explicitly mapped hidden worksheets',value=_widget_default('p2_hidden_sheets',loaded_rules.get('include_hidden_sheets',False)),key='p2_hidden_sheets')
            rules_text=st.text_area('Additional confirmed import rules (JSON)',value=_widget_default('p2_rules','{}'),key='p2_rules',help='For wide files use a saved profile with explicit period_columns. Returns, cancellations, locale and unit conversions require explicit rules.')
            rules={**(uploaded_settings.get('rules',{}) if profile_upload else {}),**parse_json(rules_text),'single_location_id':location,'single_location_confirmed':location_confirmed,
                   'base_uom':base_uom or 'UNCONFIRMED','frequency':frequency,'timezone':timezone,'date_format':date_format,'complete_extract':complete,
                   'hidden_rows':hidden_rows,'hidden_columns':hidden_columns,'include_hidden_sheets':hidden_sheets,**({'ragged_csv':ragged_csv} if ragged_csv!='reject' or 'ragged_csv' in loaded_rules else {})}
            if profile_upload:
                reconfirm=st.checkbox('Reconfirm a saved profile after reviewing reported structural or semantic changes',value=_widget_default('p2_reconfirm_profile',False),key='p2_reconfirm_profile')
                if reconfirm:profile={**profile,'tables':[{**s,'profile_review_confirmed':True} for s in profile['tables']]}
            confirmed=st.checkbox('I reviewed the mappings, units, dates, coverage and event meanings',value=_widget_default('p2_confirm',False),key='p2_confirm')
        if not profile_upload:
            profile['tables']=[bind_profile_evidence(next(t for t in inspection['tables'] if t['source_name']==s['source_name'] and t['sheet']==s['sheet']),s,rules) for s in profile['tables']]
        signature=hashlib.sha256(json.dumps({'files':[(n,hashlib.sha256(b).hexdigest()) for n,b in sources],'profile':profile,'rules':rules},sort_keys=True).encode()).hexdigest()
        if st.session_state.get('p2_import_signature')!=signature:_clear('dataset','bundle','plan','reviewed','forecast_signature','plan_signature','simulation','simulation_signature')
        st.download_button('Download mapping and rules',json.dumps({'profile':profile,'rules':rules},indent=2),'stockzero_import_settings.json','application/json')
        # Saved profile files can contain either a profile or the downloaded wrapper.
        if st.button('Validate and import',disabled=not confirmed or 'p2_job' in st.session_state):
            _start('import',{'sources':[(n,base64.b64encode(b).decode()) for n,b in sources],'profile':{**profile,'confirmed':True},'rules':rules},signature)
        data=st.session_state.get('p2_dataset')
        if data is None:return
        st.subheader('Import review')
        st.dataframe(pd.DataFrame([{'table':k,'records':len(v)} for k,v in data.tables.items() if v]),hide_index=True)
        if data.warnings:st.dataframe(pd.DataFrame(data.warnings),hide_index=True)
        st.json([p.get('reconciliation',{}) for p in data.provenance],expanded=False)
        today=date.today();default_origin=today-timedelta(days=today.weekday()) if frequency=='W' else today.replace(day=1) if frequency=='MS' else today
        as_of=st.text_input('Planning origin (ISO boundary in UTC)',value=default_origin.isoformat(),key='p2_origin')
        horizon=st.number_input('Forecast native periods',1,104,16,key='p2_horizon')
        method=st.selectbox('Forecast method',['empirical','adaptive','mean4','last','ses','sba','tsb','seasonal','auto','holt','damped','ensemble','robust_ses','causal_blend','tabicl_regression','tabicl_native','tabicl_direct'],key='p2_method')
        if method in ('holt','damped','ensemble'):st.caption('Experimental fixed-parameter statistical candidate. Historical complete multi-step errors provide scenarios; no default promotion or calibration guarantee.')
        if method=='adaptive':st.caption('Experimental adaptive level forecast: uses recorded stockout sales only as lower bounds, learns response speed from earlier observations, and requires complete past multi-step errors for purchasing uncertainty. It does not recover unobserved lost demand or guarantee service.')
        manual_text=st.text_area('Manual forecasts for new items (optional JSON keyed SKU|location)',value='{}',key='p2_manual')
        config={'method':method,'n_paths':128,'frequency':frequency,'timezone':timezone,'manual':parse_json(manual_text)}
        with st.expander('Forecast settings',expanded=method.startswith('tabicl_')):
            if method.startswith('tabicl_'):
                model_path=st.text_input('Trusted local TabICL checkpoint',key='p2_checkpoint',help='Select a checkpoint already installed on this computer. Processing never downloads a model.')
                estimators=st.number_input('CPU ensemble estimators',1,16,4,key='p2_estimators')
                cache=st.selectbox('Model cache',['false','repr','true'],key='p2_cache')
                config.update(model_path=model_path,estimators=estimators,cache={'false':False,'repr':'repr','true':True}[cache],n_jobs=1,batch_size=1)
                if method=='tabicl_direct':st.info('Direct cumulative forecasts are diagnostic. Purchasing requires a backend with coherent joint demand paths.')
            fallback=st.selectbox('Explicit fallback for an ineligible method',['None','empirical','mean4','last','ses','sba','tsb'],key='p2_fallback')
            if fallback!='None':config['fallback_method']=fallback
            config=configured_controls(config,parse_json(st.text_area('Additional forecast settings (JSON)',value='{}',key='p2_forecast_extra')))
        st.caption('Requested forecast method: '+config['method']+'; explicit fallback: '+str(config.get('fallback_method') or 'none'))
        forecast_signature=hashlib.sha256(json.dumps([data.run_id,as_of,horizon,config],sort_keys=True).encode()).hexdigest()
        if st.session_state.get('p2_forecast_signature')!=forecast_signature:_clear('bundle','plan','reviewed')
        quality=validate_dataset(data,'forecast',as_of)
        st.caption(f'{sum("FORECAST_ONLY" in c["flags"] for c in quality.capabilities.values())} series pass forecast-only input checks. Missing periods and stockouts do not become zero demand.')
        with st.expander('Input validation details'):
            st.dataframe(pd.DataFrame([serialize(i) for i in quality.issues]),hide_index=True)
        if st.button('Forecast imported history',disabled='p2_job' in st.session_state):
            _start('forecast',{'dataset':data.to_dict(),'horizon':horizon,'config':config,'as_of':as_of},forecast_signature)
        bundle=st.session_state.get('p2_bundle')
        if bundle:
            identity=method_identity(bundle)
            st.success('Forecast completed — requested: '+identity['requested_method']+'; actual: '+(', '.join(identity['actual_methods']) or 'no eligible series'))
            with st.expander('Forecast method confirmation'):st.json(identity)
            st.dataframe(pd.DataFrame([{k:v for k,v in s.items() if k in ('sku_id','location_id','status','method','usable_observations','missing_periods','censored_periods','calibration_status','reason_codes')} for s in bundle.series]),hide_index=True)
            chart_rows=[{'period':at,'series':s['sku_id']+' / '+s['location_id'],'forecast':s['point'][i]} for s in bundle.series if s['status']=='FORECAST' for i,at in enumerate(s['period_starts'])]
            if chart_rows:st.line_chart(pd.DataFrame(chart_rows),x='period',y='forecast',color='series')
            st.download_button('Download forecasts JSON',json.dumps(bundle.to_dict(),ensure_ascii=False),'stockzero_forecasts.json','application/json')
            st.subheader('Draft replenishment')
            with st.expander('Explicit delivery scenarios'):
                st.caption('Joint demand/lead and uncertain existing-order dates require confirmed, origin-bound JSON assumptions. Forecast path indices refer to the downloaded forecast. Null receipt dates mean no arrival within the projection.')
                from stockzero.replenishment.projection import remaining_supply
                from stockzero.replenishment.scenarios import pipeline_fingerprint
                context=[]
                for item in bundle.series:
                    supply,_=remaining_supply(data,item['sku_id'],item['location_id'],bundle.origin)
                    context.append({'sku_id':item['sku_id'],'location_id':item['location_id'],
                        'forecast_id':bundle.run_id,'origin':bundle.origin,'pipeline_fingerprint':pipeline_fingerprint(supply),'outstanding_supply':supply})
                st.download_button('Download scenario context JSON',json.dumps(serialize(context),ensure_ascii=False),'stockzero_scenario_context.json','application/json')
            st.caption('Stock must be reconciled at the origin. Supplier pack, price basis, calendar and lead time must be confirmed. Missing policy data blocks orders and leaves forecasts available.')
            measure=st.selectbox('Service measure',['Cycle service (scenario)','Immediate unit fill rate (scenario)'],key='p2_service_measure',help='Cycle service counts scenarios without a shortage. Fill rate counts new demand units fulfilled immediately, including pre-arrival shortages. Neither estimate guarantees real service.')
            metric='fill_rate' if measure.startswith('Immediate') else 'cycle_service'
            service=st.number_input('Requested fill rate (scenario estimate)' if metric=='fill_rate' else 'Requested cycle service target (scenario estimate)',min_value=.01,max_value=.999,value=.95,step=.01,key='p2_service')
            absence=st.multiselect('Confirmed absent records', ['purchase_order_lines','customer_commitments'],key='p2_absence')
            policy_extra=st.text_area('Planning policy (JSON)',value='{}',key='p2_policy',help='Set review_periods, reservations_strategy, shortage_mode, preferred_supplier_id or currency budgets only when confirmed. Allocation requires allocation_utility.')
            policy={**parse_json(policy_extra),'service_target':service,'target_metric':metric,'confirmed_absence':absence}
            objective=st.selectbox('Planning objective',['Service target / weighted coverage','Expected scenario cost'],key='p2_objective',help='Expected cost requires confirmed, currency-specific expected_costs. It is optimal only over the supplied feasible candidates.')
            if objective=='Expected scenario cost':
                policy.update(allocation_objective='expected_cost',service_target=None,target_metric='expected_cost')
                st.caption('Expected-cost mode makes no service-target promise. Confirm purchase, holding, shortage and terminal-value definitions in the policy JSON.')
            overrides=st.text_area('Quantity edits with reasons (JSON keyed SKU|location)',value='{}',key='p2_overrides')
            policy['overrides']=parse_json(overrides)
            plan_signature=hashlib.sha256(json.dumps([bundle.run_id,policy],sort_keys=True).encode()).hexdigest()
            if st.session_state.get('p2_plan_signature')!=plan_signature:_clear('plan','reviewed')
            if st.button('Plan and revalidate quantities',disabled='p2_job' in st.session_state):
                _start('plan',{'dataset':data.to_dict(),'forecasts':bundle.to_dict(),'policy':policy},plan_signature)
            plan=st.session_state.get('p2_plan')
            if plan:
                st.dataframe(pd.DataFrame([{k:l.get(k) for k in ('sku_id','location_id','supplier_id','raw_required_qty','feasible_qty','purchase_qty','purchase_uom','currency','estimated_total','status','target_metric','scenario_fill_rate','scenario_cycle_service','scenario_target_met','reason_codes')} for l in plan.lines]),hide_index=True)
                st.download_button('Download draft plan JSON',json.dumps(plan.to_dict(),ensure_ascii=False),f'stockzero_plan_{plan.run_id}.json','application/json')
                with st.expander('Inventory projection'):st.dataframe(pd.DataFrame(plan.projections),hide_index=True)
                with st.expander('Planning exceptions'):st.json(plan.quality,expanded=False)
                if plan.policy.get('allocation_result'):
                    with st.expander('Budget allocation and objective'):st.json(plan.policy['allocation_result'],expanded=False)
                reviewer=st.text_input('Local reviewer',key='p2_reviewer');reason=st.text_input('Review notes',key='p2_review_reason')
                accept_partial=st.checkbox('I accept the displayed partial quantities and uncovered demand',key='p2_accept_partial')
                if st.button('Record review and prepare draft export',disabled=not reviewer.strip() or not reason.strip()):
                    reviewed=review_plan(plan,reviewer,reason,accept_partial);blob=export_workbook(reviewed,bundle,data)
                    st.session_state['p2_reviewed']=(reviewed,blob);store.save('plans',reviewed.run_id,reviewed.to_dict())
                reviewed=st.session_state.get('p2_reviewed')
                if reviewed:
                    st.download_button('Download reviewed draft workbook',reviewed[1],f'stockzero_phase2_{reviewed[0].run_id}.xlsx','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                    render_shadow_tools(store)
            _simulation(data,policy)
        _history(store)
    except (ValueError,KeyError,TypeError,OSError,json.JSONDecodeError) as exc:st.error(str(exc))


def _simulation(data,policy):
    with st.expander('Historical replay and policy simulation'):
        st.caption('Replay compares dated business records with recorded stock. Counterfactual simulation uses its own orders and fulfilled sales. Results are scenario costs, never verified customer savings.')
        mode=st.selectbox('Evaluation mode',['counterfactual','historical_replay'],key='p2_sim_mode')
        basis=st.selectbox('Demand data meaning',['observed_sales_scenario','synthetic_uncensored'],key='p2_sim_basis')
        actual_text=st.text_area('Evaluation periods (JSON)',value='[]',key='p2_sim_actuals',help='Each record needs sku_id, location_id, period_start, period_end, quantity, and native frequency. Observed sales do not identify uncensored demand.')
        extra=st.text_area('Evaluation settings (JSON)',value='{}',key='p2_sim_config',help='Costs, terminal values and exogenous events require explicit definitions. Historical replay validates supplied snapshots without generating purchasing decisions.')
        actuals=parse_json(actual_text);settings={**parse_json(extra),'mode':mode,'demand_basis':basis}
        signature=hashlib.sha256(json.dumps([data.run_id,actuals,policy,settings],sort_keys=True).encode()).hexdigest()
        if st.session_state.get('p2_simulation_signature')!=signature:_clear('simulation')
        if st.button('Run local evaluation',disabled=not actuals or 'p2_job' in st.session_state):
            _start('simulate',{'dataset':data.to_dict(),'actuals':actuals,'policy':policy,'config':settings},signature)
        result=st.session_state.get('p2_simulation')
        if result:
            st.json({k:result[k] for k in ('evaluation','demand_basis','fill_rate','conservation_passed','costs_by_currency','snapshot_reconciliation') if k in result},expanded=True)
            st.dataframe(pd.DataFrame(result.get('ledger',[])),hide_index=True)
            st.download_button('Download evaluation JSON',json.dumps(result,ensure_ascii=False,indent=2),'stockzero_evaluation.json','application/json')


def _history(store):
    with st.expander('Local run history'):
        st.caption('Records are stored on this computer. Deletion removes the selected saved JSON record; original files and downloads are not changed.')
        kind=st.selectbox('Record type',['datasets','forecasts','plans','profiles','simulations','shadow_cycles','proposals'],key='p2_history_kind')
        records=store.list(kind)
        if records:
            selected=st.selectbox('Saved record',records,key='p2_history_record')
            st.download_button('Download saved record',json.dumps(store.load(kind,selected),ensure_ascii=False,indent=2),selected+'.json','application/json')
            if st.button('Delete selected saved record'):store.delete(kind,selected);st.rerun()
        else:st.write('No saved records in this category.')
    with st.expander('Back up or restore local records'):
        st.caption('Backups contain saved records and are not encrypted. Original uploads and model checkpoints are excluded. Restore creates a separate directory and never overwrites current records.')
        if st.button('Prepare local backup',key='p2_prepare_backup'):
            try:st.session_state['p2_backup_blob']=backup_store(store)
            except (ValueError,OSError) as exc:st.error(str(exc))
        if st.session_state.get('p2_backup_blob'):
            st.download_button('Download local backup',st.session_state['p2_backup_blob'],'stockzero_records.zip','application/zip')
        archive=st.file_uploader('Restore backup archive',type=['zip'],key='p2_restore_archive')
        if archive:
            try:
                blob=archive.getvalue();manifest,_=inspect_backup(blob)
                st.write(f"Verified {len(manifest['records'])} records ({manifest['total_bytes']} bytes).")
                target=Path('.stockzero-restores')/hashlib.sha256(blob).hexdigest()[:24]
                if st.button('Restore verified records to a separate directory',key='p2_restore_backup'):
                    result=restore_store(blob,target);st.success(f"Restored {result['restored_records']} records to {result['store']}. Current history remains active. Use the CLI history --store option to inspect restored records.")
            except (ValueError,OSError) as exc:st.error(str(exc))
    data=st.session_state.get('p2_dataset')
    if data is not None:
        with st.expander('Monitor previously issued forecasts'):
            st.caption('Upload archives recorded before their forecast origin and compare them with this import. Only matured, covered labels are scored; stockout labels are excluded. This triggers human review and never changes the model automatically.')
            archives=st.file_uploader('Frozen forecast archives (JSON list)',type=['json'],key='p2_monitor_archives')
            cutoff=st.text_input('Monitoring cutoff (ISO UTC)',value=date.today().isoformat(),key='p2_monitor_cutoff')
            if archives and st.button('Check matured forecast evidence',key='p2_monitor_run'):
                try:
                    report=monitor_forecasts(parse_json(archives.getvalue()),data,cutoff)
                    st.session_state['p2_monitor_report']=report
                except (ValueError,OSError,KeyError,TypeError) as exc:st.error(str(exc))
            report=st.session_state.get('p2_monitor_report')
            if report and report['dataset_id']==data.run_id:
                st.json({'as_of':report['as_of'],'accepted_archives':report['accepted_archives'],'review_triggers':report['review_triggers'],'excluded':report['excluded']})
                st.dataframe(pd.DataFrame(report['groups']),hide_index=True)
                st.download_button('Download monitoring report',json.dumps(report,ensure_ascii=False,indent=2),'stockzero_monitoring.json','application/json')
