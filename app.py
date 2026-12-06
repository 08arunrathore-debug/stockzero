"""StockZero local workbook forecasting interface."""
import json
import hashlib
from zipfile import BadZipFile
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import openpyxl
import streamlit as st
from currencies import CURRENCY_CONFIG, resolve_currency
from workbook_import import SCHEMA, OPTIONAL_FIELDS, read_workbook, header_candidates, default_header, exact_column, mapped_workbook

ROOT = Path(__file__).resolve().parent
DEFAULT_MODEL = ROOT / 'models' / 'tabicl-regressor-v2-20260212.ckpt'
st.set_page_config(page_title='StockZero', page_icon='📦', layout='centered')
st.title('StockZero')
workflow=st.radio('Workflow',['Weekly TabICL','Phase 2 import and planning'],horizontal=True)
if workflow=='Phase 2 import and planning':
    from stockzero.ui import render
    render()
    st.stop()
st.write('Forecast weekly demand and create a purchase order from your sales workbook.')
st.caption('Runs locally. Results are estimates; check stock and supplier details before ordering.')

with st.expander('Required workbook format'):
    st.write('Choose the source worksheets, header rows, and columns for sales and SKU economics below. Exact StockZero names are selected automatically.')
    st.markdown("- **Weekly sales:** `Week_Date`, `SKU_Code`, `Units_Sold`\n- **SKU economics:** `SKU`, `Unit_Cost`, `Unit_Margin_Stockout_Cost`, `Weekly_Holding_Cost`, `Lead_Time_Weeks`, `On_Hand_Stock`")
    st.write('Optional economics fields `Open_Orders` and `Backorders` must be provided together. If omitted, both are assumed to be zero in the purchase order.')
    st.write('Optional sales field `Stockout` marks a stockout during the week, including partial weeks with sales. If supplied, every sales row must say TRUE or FALSE (or 1 or 0). Without availability flags, recorded zeros are retained; sales can still understate demand.')
    st.caption('Sales must include one row per SKU per week with a complete weekly calendar; at least 53 training weeks plus the backtest period are required. Economics must have one row per SKU. No missing data are filled in.')
    sample = ROOT / 'data' / 'messy_sales_export.xlsx'
    if sample.is_file():
        st.download_button('Download synthetic example workbook', sample.read_bytes(), 'stockzero_synthetic_example.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        st.caption('The example contains synthetic data, not business records. Select month/day/year in Forecast settings for the example text dates.')

upload = st.file_uploader('Upload an Excel workbook', type=['xlsx'])
workbook_error = None
upload_key = None
mappings = {}
if upload is not None:
    try:
        upload_bytes = upload.getvalue()
        upload_key = hashlib.sha256(upload_bytes).hexdigest()[:16]
        workbook = read_workbook(upload_bytes)
        try:
            sheet_names = workbook.sheetnames
            st.caption('Map existing fields from the workbook. These selections do not create missing inventory or cost data.')
            with st.expander('Map workbook sheets and columns', expanded=True):
                for target, required in SCHEMA.items():
                    st.markdown(f"**{'Weekly sales' if target == 'Sales_Export' else 'SKU economics'}**")
                    sheet = st.selectbox('Source sheet', sheet_names,
                                         index=sheet_names.index(target) if target in sheet_names else None,
                                         placeholder='Choose a sheet', key=f'{upload_key}_{target}_sheet')
                    if sheet is None:
                        workbook_error = 'Select a source sheet for sales and economics.'
                        continue
                    candidates = header_candidates(workbook[sheet])
                    if not candidates:
                        st.error(f'No nonempty header rows found in the first 20 rows of {sheet}.')
                        workbook_error = 'Select a sheet with a header in the first 20 rows.'
                        continue
                    default_row = default_header(candidates, required)
                    rows = [number for number, _ in candidates]
                    candidate_headers = dict(candidates)
                    selected_row = st.selectbox('Header row', rows,
                                                index=rows.index(default_row) if default_row is not None else None,
                                                placeholder='Choose a header row',
                                                format_func=lambda row, candidate_headers=candidate_headers: f"Row {row}: " + ' | '.join(f'{openpyxl.utils.get_column_letter(idx)}: {value}' for idx, value in candidate_headers[row].items()),
                                                key=f'{upload_key}_{target}_{sheet}_header')
                    if selected_row is None:
                        workbook_error = 'Select the header row for each source sheet.'
                        continue
                    headers = candidate_headers[selected_row]
                    columns = {}
                    optional = OPTIONAL_FIELDS.get(target, ())
                    for field in tuple(required) + tuple(optional):
                        options = [None] + list(headers)
                        match = exact_column(headers, field)
                        label = f'{field} (optional)' if field in optional else field
                        selected = st.selectbox(label, options, index=options.index(match),
                                                format_func=lambda idx, headers=headers: 'Choose a column' if idx is None else f'{openpyxl.utils.get_column_letter(idx)}: {headers[idx]}',
                                                key=f'{upload_key}_{target}_{sheet}_{selected_row}_{field}')
                        columns[field] = selected
                    required_columns = [columns[field] for field in required]
                    selected_columns = [value for value in columns.values() if value is not None]
                    optional_count = sum(columns[field] is not None for field in optional)
                    if None in required_columns:
                        workbook_error = 'Map every required column before running the forecast.'
                    elif target == 'SKU_Economics' and optional_count and optional_count != len(optional):
                        st.error('Map both Open_Orders and Backorders, or omit both.')
                        workbook_error = 'Complete the optional inventory mapping.'
                    elif len(set(selected_columns)) != len(selected_columns):
                        st.error(f'Each {target} field must map to a different source column.')
                        workbook_error = 'Correct duplicate column mappings.'
                    mappings[target] = {'sheet':sheet, 'header_row':selected_row, 'columns':columns}
        finally:
            workbook.close()
    except (BadZipFile, OSError, ValueError, KeyError) as exc:
        workbook_error = f'Could not read this XLSX workbook: {exc}'
    if workbook_error:
        st.warning(workbook_error)

with st.expander('Forecast settings'):
    currency_choice = st.selectbox('Currency', list(CURRENCY_CONFIG) + ['Custom'])
    if currency_choice == 'Custom':
        custom_code = st.text_input('Currency code (3 letters)', value='CHF')
        custom_symbol = st.text_input('Currency symbol', value='CHF')
    else:
        custom_code, custom_symbol = currency_choice, None
    try:
        currency_info = resolve_currency(custom_code, custom_symbol)
        currency_error = None
    except ValueError as exc:
        currency_info = None
        currency_error = str(exc)
        st.error(currency_error)
    st.caption('Currency changes labels and formatting; amounts are not converted.')
    date_format = st.selectbox('Text date order', ['auto', 'dmy', 'mdy', 'iso'], format_func=lambda value: {'auto':'Automatic — reject ambiguous dates', 'dmy':'Day/month/year', 'mdy':'Month/day/year', 'iso':'ISO year-month-day only'}[value], help='Excel date cells and ISO dates work in all modes. Choose an order for ambiguous text dates.')
    holdout = st.number_input('Backtest weeks', min_value=1, max_value=52, value=8)
    weekly_review = st.checkbox('Add one week of protection for weekly ordering', value=True, help='Weekly ordering covers lead time plus the next review week. Targets use direct cumulative-demand forecasts; service and operational performance are not guaranteed.')
    order_policy = st.selectbox('Demand target method', ['model', 'empirical', 'prior'],
        format_func=lambda value: {'model':'Direct TabICL model', 'empirical':'Historical cumulative quantile', 'prior':'Earlier-window comparison (experimental)'}[value],
        help='Historical quantiles use 52 weeks of consecutive demand blocks. The experimental comparison chooses one method per horizon on the eight weeks before holdout and freezes that choice. Future performance is uncertain.')
    normalize_demand = st.checkbox('Normalize demand by product history (experimental)', value=False,
        help='Uses only each product’s sales before the forecast week to normalize demand. This can help when products sell at very different volumes; compare the backtest before ordering.')
    model_scaling = 'origin' if normalize_demand else 'none'
    model_path = st.text_input('Local TabICL checkpoint', value=str(DEFAULT_MODEL))
    st.caption('A complete weekly sales history and matching SKU economics are required.')

# A result belongs only to the precise input and settings that produced it.
run_signature = hashlib.sha256(json.dumps({
    'upload': upload_key, 'mappings': mappings, 'currency_choice': currency_choice,
    'currency_code': custom_code, 'currency_symbol': custom_symbol,
    'holdout': holdout, 'model_path': model_path, 'weekly_review': weekly_review, 'date_format': date_format, 'order_policy': order_policy, 'model_scaling':model_scaling,
}, sort_keys=True).encode('utf-8')).hexdigest()
if 'result' in st.session_state and st.session_state.result.get('run_signature') != run_signature:
    st.session_state.pop('result', None)

if st.button('Run forecast', type='primary', disabled=upload is None or currency_error is not None or workbook_error is not None):
    st.session_state.pop('result', None)
    model = Path(model_path).expanduser()
    if not model.is_file():
        st.error('The local checkpoint was not found. Set its path in Forecast settings.')
    else:
        with st.spinner('Running backtest and generating the purchase order. This can take several minutes.'):
            with tempfile.TemporaryDirectory(prefix='stockzero-') as tmp:
                tmp = Path(tmp)
                source = tmp / 'upload.xlsx'
                output = tmp / 'purchase_order.xlsx'
                try:
                    source.write_bytes(mapped_workbook(upload_bytes, mappings))
                except (ValueError, OSError, KeyError) as exc:
                    st.error(f'Could not map the workbook: {exc}')
                    st.stop()
                args = [sys.executable, str(ROOT / '2_stockzero_engine.py'), str(source), '--output', str(output), '--currency', currency_info.code, '--holdout-weeks', str(holdout), '--date-format', date_format, '--model-path', str(model), '--offline', '--review-period-weeks', '1' if weekly_review else '0', '--order-policy', order_policy, '--model-scaling',model_scaling]
                if currency_choice == 'Custom':
                    args.extend(['--currency-symbol', currency_info.symbol])
                try:
                    env = dict(os.environ, OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
                    result = subprocess.run(args, capture_output=True, text=True, cwd=ROOT, timeout=1800, env=env)
                    if result.returncode:
                        error_lines = [line for line in result.stderr.splitlines() if line.strip()]
                        cause = error_lines[-1] if error_lines else 'Check the workbook and settings.'
                        st.error(f'The forecast could not be completed: {cause}')
                        with st.expander('Error details'):
                            st.code((result.stderr or result.stdout)[-8000:])
                    else:
                        metrics_path = output.with_name(output.stem + '_metrics.json')
                        st.session_state.result = {'workbook':output.read_bytes(), 'metrics':json.loads(metrics_path.read_text()), 'log':result.stdout, 'run_signature':run_signature}
                except subprocess.TimeoutExpired:
                    st.error('The forecast timed out after 30 minutes.')

if 'result' in st.session_state:
    result = st.session_state.result
    st.success('Forecast complete.')
    st.download_button('Download purchase order', result['workbook'], 'StockZero_Purchase_Order.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    st.subheader('Simulated backtest cost')
    metrics = result['metrics']
    cost_label = f"Cost ({metrics['currency']} {metrics['currency_symbol']})"
    comparison_costs = dict(metrics['weekly_simulated_costs'])
    selected = metrics.get('selected_policy')
    if selected:
        comparison_costs['Selected order method'] = selected['weekly_cost']
    if metrics.get('matched_empirical_baseline',{}).get('cost') is not None:
        comparison_costs['Historical quantile, matched rows'] = metrics['matched_empirical_baseline']['cost']
    chart = pd.DataFrame({'Method':list(comparison_costs), cost_label:list(comparison_costs.values())}).set_index('Method')
    st.bar_chart(chart, horizontal=True)
    costs = metrics['weekly_simulated_costs']
    if costs['TabICL cost-aware'] > costs['4-week average plus cost-aware safety stock']:
        st.warning('The model had a higher simulated cost than the cost-aware baseline in this backtest. Review the Backtest_Detail sheet before using its order suggestions.')
    else:
        st.caption('The model did not exceed the cost-aware baseline in this simulated backtest. This does not establish real-world savings.')
    st.caption(f"Amounts in {metrics['currency']} ({metrics['currency_symbol']}); values are not converted. Scored against observed sales; stockouts and actual demand may be unknown. Costs are simulated using supplied assumptions.")
    st.caption(f"Stockout handling: {metrics.get('stockout_handling', 'see run details')}. Stockout flags do not reveal unmet demand.")
    sku_comparison = metrics.get('sku_level_comparison')
    if sku_comparison and sku_comparison['model_higher_cost_count']:
        st.caption(f"The model had higher simulated cost for {sku_comparison['model_higher_cost_count']} of {sku_comparison['sku_count']} SKUs in this short holdout. See SKU_Backtest for details; this is not a validated selection rule.")
    excluded = metrics.get('observed_sales_excluding_stockouts')
    if excluded and excluded['excluded_rows']:
        if excluded['costs'] is None:
            st.warning('No holdout weeks remain after excluding flagged stockouts; their true demand is unknown.')
        else:
            st.write(f"Observed-sales comparison excluding {excluded['excluded_rows']} flagged SKU-weeks ({excluded['rows']} remain):")
            st.dataframe(pd.DataFrame.from_dict(excluded['costs'], orient='index', columns=[cost_label]))
            st.caption('Excluding flagged weeks does not reconstruct unmet demand.')
    policy = metrics.get('purchase_order_policy', {})
    untested = [h for h,v in metrics.get('horizon_model_support',{}).items() if not v.get('training_rows')]
    if untested:
        st.warning('Insufficient complete pre-cutoff history to backtest protection horizons: '+', '.join(untested)+' weeks. Live order forecasts for those horizons remain unvalidated.')
    if metrics.get('quantile_support',{}).get('unsupported_nonzero_rows'):
        st.warning('Some requested quantiles exceed the model probability grid and use its nearest endpoint. Review the economics, especially any zero holding costs.')
    matched = metrics.get('matched_empirical_baseline')
    if matched and matched.get('cost') is not None:
        st.write('Additional comparison using the same availability information:')
        st.dataframe(pd.DataFrame({'Method':['Historical demand quantile (52-week lookback)','Direct TabICL, same rows'],cost_label:[matched['cost'],matched['model_cost_same_rows']]}))
        st.caption(matched['note'])
        if matched['model_cost_same_rows'] > matched['cost']:
            st.warning('The direct model cost more than the matched historical quantile baseline. Consider the historical target method and review product-level results.')
    if selected:
        st.write(f"Order policy: {selected['policy']}; weekly evaluation method: {selected['weekly_method']}.")
        st.caption(selected['note'])
        if selected.get('horizon_decisions'):
            st.dataframe(pd.DataFrame.from_dict(selected['horizon_decisions'],orient='index')[['selected_method','rows','weeks','reason']])
    if any(item.get('violating_quantile_pairs',0) for item in metrics.get('cumulative_horizon_consistency',{}).values()):
        st.warning('Some separate cumulative models predict less demand at a longer horizon. Review the horizon consistency diagnostics before using the model targets.')
    st.info(f"Targets use direct forecasts over lead time plus the selected review period. Inventory position: {policy.get('inventory_position_source', 'see run details')}; review period: {policy.get('review_period_weeks', 1)} weeks. All open orders are assumed to arrive in time. Requested quantiles are not guaranteed service levels; the weekly score does not establish operational savings.")
    st.caption('Purchase orders are drafts. Confirm that stock is current and check open-order arrival dates before placing an order.')
    with st.expander('Run details'):
        st.code(result['log'])
