"""StockZero local workbook forecasting interface."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
DEFAULT_MODEL = ROOT / 'models' / 'tabicl-regressor-v2-20260212.ckpt'
st.set_page_config(page_title='StockZero', page_icon='📦', layout='centered')
st.title('StockZero')
st.write('Forecast weekly demand and create a purchase order from your sales workbook.')
st.caption('Runs locally. Results are estimates; check stock and supplier details before ordering.')

upload = st.file_uploader('Upload an Excel workbook', type=['xlsx'])
with st.expander('Forecast settings'):
    currency = st.selectbox('Currency', ['USD', 'GBP', 'EUR'])
    holdout = st.number_input('Backtest weeks', min_value=1, max_value=52, value=8)
    model_path = st.text_input('Local TabICL checkpoint', value=str(DEFAULT_MODEL))
    st.caption('The workbook needs Sales_Export and SKU_Economics sheets and a complete weekly sales history.')

if st.button('Run forecast', type='primary', disabled=upload is None):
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
                source.write_bytes(upload.getvalue())
                args = [sys.executable, str(ROOT / '2_stockzero_engine.py'), str(source), '--output', str(output), '--currency', currency, '--holdout-weeks', str(holdout), '--model-path', str(model), '--offline']
                try:
                    env = dict(os.environ, OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
                    result = subprocess.run(args, capture_output=True, text=True, cwd=ROOT, timeout=1800, env=env)
                    if result.returncode:
                        st.error('The forecast could not be completed. Check the workbook and settings.')
                        with st.expander('Error details'):
                            st.code((result.stderr or result.stdout)[-8000:])
                    else:
                        metrics_path = output.with_name(output.stem + '_metrics.json')
                        st.session_state.result = {'workbook':output.read_bytes(), 'metrics':json.loads(metrics_path.read_text()), 'log':result.stdout}
                except subprocess.TimeoutExpired:
                    st.error('The forecast timed out after 30 minutes.')

if 'result' in st.session_state:
    result = st.session_state.result
    st.success('Forecast complete.')
    st.download_button('Download purchase order', result['workbook'], 'StockZero_Purchase_Order.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    st.subheader('Simulated backtest cost')
    metrics = result['metrics']
    chart = pd.DataFrame({'Method':list(metrics['weekly_simulated_costs']), 'Cost':list(metrics['weekly_simulated_costs'].values())}).set_index('Method')
    st.bar_chart(chart, horizontal=True)
    st.caption(f"Amounts in {metrics['currency']}. Scored against observed sales; stockouts and actual demand may be unknown. Costs are simulated using supplied assumptions.")
    st.info('The lead-time order target assumes independent weekly variation and does not include open orders or backorders. The weekly backtest does not validate the replenishment policy.')
    with st.expander('Run details'):
        st.code(result['log'])
