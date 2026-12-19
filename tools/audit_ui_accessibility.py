#!/usr/bin/env python3
"""Bounded Linux Chromium UI checks; not a WCAG or native-desktop certification.

Uses an isolated browser profile and the installed Chrome DevTools protocol. No
browser driver, checkpoint, external website or private business file is needed.
"""
import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import subprocess
import tempfile
import time
import urllib.request
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


class Browser:
    def __init__(self, socket):
        self.socket = socket
        self.counter = 0

    async def call(self, method, params=None):
        self.counter += 1
        current = self.counter
        await self.socket.send(json.dumps({'id': current, 'method': method, 'params': params or {}}))
        while True:
            message = json.loads(await self.socket.recv())
            if message.get('id') != current:
                continue
            if 'error' in message:
                raise RuntimeError(message['error'])
            return message.get('result', {})

    async def evaluate(self, expression):
        result = await self.call('Runtime.evaluate', {'expression': expression, 'returnByValue': True, 'awaitPromise': True})
        if result.get('exceptionDetails'):
            raise RuntimeError(result['exceptionDetails'])
        return result['result'].get('value')

    async def wait(self, expression, timeout=30):
        stop = time.monotonic() + timeout
        while time.monotonic() < stop:
            if await self.evaluate(expression):
                return
            await asyncio.sleep(.15)
        raise AssertionError('Timed out: ' + expression + '\nPage: ' + str(await self.evaluate('document.body.innerText.slice(-6500)')))

    async def click_text(self, selector, text):
        await self.idle()
        expression = """(() => {const nodes = [...document.querySelectorAll(%s)];
            const node = nodes.find(n => n.textContent.trim() === %s);
            if (!node) return null; node.scrollIntoView({block:'center',behavior:'instant'});
            const r=node.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2};})()""" % (json.dumps(selector), json.dumps(text))
        position = await self.evaluate(expression)
        if not position:
            raise AssertionError('Missing control: ' + text)
        await self.call('Input.dispatchMouseEvent', {'type': 'mousePressed', 'button': 'left', 'clickCount': 1, **position})
        await self.call('Input.dispatchMouseEvent', {'type': 'mouseReleased', 'button': 'left', 'clickCount': 1, **position})

    async def upload(self, index, paths):
        await self.wait(f"document.querySelectorAll('input[type=file]').length > {index}")
        for attempt in range(3):
            root = (await self.call('DOM.getDocument'))['root']['nodeId']
            ids = (await self.call('DOM.querySelectorAll', {'nodeId': root, 'selector': 'input[type=file]'}))['nodeIds']
            if len(ids)>index:
                await self.call('DOM.setFileInputFiles', {'nodeId': ids[index], 'files': [str(path) for path in paths]})
                return
            await asyncio.sleep(.3)
        raise AssertionError('File input rerender did not settle')

    async def fill(self, label, value, commit=True):
        expression = r"""(() => {const name=n => n.getAttribute('aria-label') ||
            (n.getAttribute('aria-labelledby') || '').split(/\s+/).map(id => document.getElementById(id)?.textContent || '').join(' ').trim() ||
            (n.labels ? [...n.labels].map(l => l.textContent).join(' ').trim() : '');
            let node=[...document.querySelectorAll('input,textarea,[role=combobox]')].find(n => name(n) === %s);
            if(!node)return false;node=node.querySelector('input')||node;
            node.scrollIntoView({block:'center'});node.focus();if(node.select)node.select();return true;})()""" % json.dumps(label)
        if not await self.evaluate(expression):
            raise AssertionError('Missing input: ' + label)
        await self.call('Input.insertText', {'text': value})
        if commit:
            await self.call('Input.dispatchKeyEvent', {'type': 'keyDown', 'key': 'Tab', 'code': 'Tab', 'windowsVirtualKeyCode': 9})
            await self.call('Input.dispatchKeyEvent', {'type': 'keyUp', 'key': 'Tab', 'code': 'Tab', 'windowsVirtualKeyCode': 9})
            await asyncio.sleep(.2)
            await self.idle()

    async def open_select(self,label):
        expression = r"""(() => {const name=n => n.getAttribute('aria-label') ||
            (n.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>document.getElementById(id)?.textContent||'').join(' ').trim() ||
            (n.labels?[...n.labels].map(l=>l.textContent).join(' ').trim():'');
            const found=[...document.querySelectorAll('input,[role=combobox]')].find(n=>name(n)===%s);
            if(!found)return null;const node=found.closest('[data-baseweb=select]')||found;
            node.scrollIntoView({block:'center',behavior:'instant'});const r=node.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()""" % json.dumps(label)
        position=await self.evaluate(expression)
        if not position:raise AssertionError('Missing select: '+label)
        await self.call('Input.dispatchMouseEvent',{'type':'mousePressed','button':'left','clickCount':1,**position})
        await self.call('Input.dispatchMouseEvent',{'type':'mouseReleased','button':'left','clickCount':1,**position})

        # React Aria read-only comboboxes may focus without opening on a
        # coordinate click after a responsive resize. Use real keyboard input.
        await self.evaluate("(() => {const n=document.querySelector('[aria-label='+JSON.stringify("+json.dumps(label)+")+']');(n?.querySelector('input')||n)?.focus();return true;})()")
        await self.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'ArrowDown','code':'ArrowDown','windowsVirtualKeyCode':40})
        await self.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'ArrowDown','code':'ArrowDown','windowsVirtualKeyCode':40})

    async def idle(self):
        await self.wait("document.querySelector('[data-testid=stApp]')?.getAttribute('data-test-script-state') === 'notRunning'")
        await asyncio.sleep(.2)


async def audit(args, folder):
    # websockets is already a transitive Streamlit dependency; it is imported
    # only for this optional developer audit, never in application startup.
    from websockets.asyncio.client import connect

    chrome = args.chrome or shutil.which('google-chrome') or shutil.which('chromium')
    if not chrome:
        raise RuntimeError('An installed Chrome/Chromium executable is required')
    version = subprocess.run([chrome, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    chrome_log = open(folder / 'chrome.log', 'w')
    process = subprocess.Popen([chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--remote-debugging-port=0',
        '--disable-background-networking', '--disable-component-update', '--no-first-run', '--disable-sync',
        '--disable-crash-reporter', '--disable-breakpad', '--user-data-dir=' + str(folder / 'profile'), 'about:blank'],
        stdout=chrome_log, stderr=chrome_log, start_new_session=True)
    try:
        active_port = folder / 'profile' / 'DevToolsActivePort'
        stop = time.monotonic() + 20
        while not active_port.exists():
            if process.poll() is not None or time.monotonic() > stop:
                raise RuntimeError('Chrome did not expose its isolated debugging port')
            await asyncio.sleep(.1)
        port = active_port.read_text().splitlines()[0]
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list', timeout=5) as response:
            page = next(row for row in json.load(response) if row['type'] == 'page')
        async with connect(page['webSocketDebuggerUrl'], max_size=16 * 1024 ** 2) as socket:
            browser = Browser(socket)
            await browser.call('Page.enable')
            await browser.call('Accessibility.enable')
            downloads=Path(tempfile.mkdtemp(prefix=args.output.stem+'_downloads_',dir=args.output.parent)).resolve()
            await browser.call('Page.setDownloadBehavior',{'behavior':'allow','downloadPath':str(downloads)})
            await browser.call('Page.navigate', {'url': args.url})
            await browser.wait("[...document.querySelectorAll('h1')].some(n => n.textContent === 'StockZero')")
            await browser.wait("[...document.querySelectorAll('label')].some(n => n.textContent.trim() === 'Phase 2 import and planning')")
            await browser.click_text('label', 'Phase 2 import and planning')
            await browser.wait("document.body.innerText.includes('Upload sales history first')")
            initial = await collect(browser, 'empty_intake', args.output.parent)
            advanced=None
            if getattr(args,'advanced',False):
                from tools.audit_advanced_controls import audit_advanced_controls
                advanced=await audit_advanced_controls(browser,args.output.parent)
            fixture = ROOT / 'tests' / 'fixtures' / 'phase2'
            settings = folder / 'settings.json'
            settings.write_text(json.dumps({'profile': json.loads((fixture / 'profile.json').read_text()),
                'rules': json.loads((fixture / 'rules.json').read_text())}))
            await browser.upload(0, [fixture / name for name in ('sales.csv', 'inventory.csv', 'supplier.csv', 'orders.csv', 'receipts.csv')])
            await browser.wait("document.body.innerText.includes('Import semantics')")
            await browser.upload(1, [settings])
            await browser.wait("document.body.innerText.includes('Saved mappings still require confirmation')")
            await browser.idle()
            await browser.click_text('label', 'I reviewed the mappings, units, dates, coverage and event meanings')
            await browser.wait("[...document.querySelectorAll('button')].some(n => n.textContent.trim() === 'Validate and import' && !n.disabled)")
            await browser.click_text('button', 'Validate and import')
            await browser.wait("document.body.innerText.includes('Forecast imported history')", timeout=60)
            imported = await collect(browser, 'imported_intake', args.output.parent)
            await browser.fill('Planning origin (ISO boundary in UTC)', '2026-12-07')
            await browser.fill('Forecast native periods',str(args.horizon))
            if args.method!='empirical':
                await browser.open_select('Forecast method')
                await browser.wait("[...document.querySelectorAll('[role=option]')].some(n=>n.textContent.trim()==="+json.dumps(args.method)+")")
                await browser.click_text('[role=option]',args.method)
                await browser.wait("document.body.innerText.includes("+json.dumps('Requested forecast method: '+args.method+'; explicit fallback: none')+")")
            for attempt in range(3):
                await browser.click_text('button', 'Forecast imported history')
                try:
                    await browser.wait("document.body.innerText.includes('Forecast running locally') || document.body.innerText.includes('Draft replenishment')",timeout=5)
                    break
                except AssertionError:
                    if attempt==2:raise
            await browser.wait("document.body.innerText.includes('Draft replenishment')", timeout=60)
            await browser.idle()
            await browser.wait("document.body.innerText.includes("+json.dumps('requested: '+args.method+'; actual: '+args.method)+")")
            await browser.click_text('button','Download forecasts JSON')
            forecast_file=downloads/'stockzero_forecasts.json'
            for _ in range(100):
                if forecast_file.exists():break
                await asyncio.sleep(.1)
            backend=json.loads(forecast_file.read_text())
            if backend['config']['method']!=args.method or any(s.get('method')!=args.method for s in backend['series'] if s['status']=='FORECAST'):
                raise AssertionError('Downloaded backend method does not match selection')
            await browser.open_select('Confirmed absent records')
            await browser.wait("[...document.querySelectorAll('[role=option]')].some(n => n.textContent.includes('customer_commitments'))")
            await browser.click_text('[role=option]', 'customer_commitments')
            await browser.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'Escape','code':'Escape','windowsVirtualKeyCode':27})
            await browser.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'Escape','code':'Escape','windowsVirtualKeyCode':27})
            await asyncio.sleep(.2)
            await browser.idle()
            for attempt in range(3):
                await browser.click_text('button', 'Plan and revalidate quantities')
                try:
                    await browser.wait("document.body.innerText.includes('Plan running locally') || document.body.innerText.includes('Record review and prepare draft export')",timeout=5)
                    break
                except AssertionError:
                    if attempt==2:raise
            await browser.wait("document.body.innerText.includes('Record review and prepare draft export')", timeout=60)
            await browser.idle()
            await browser.fill('Local reviewer', 'Synthetic browser audit')
            await browser.fill('Review notes', 'Checked public repository fixture; no customer order')
            await browser.wait("[...document.querySelectorAll('button')].some(n => n.textContent.trim() === 'Record review and prepare draft export' && !n.disabled)")
            await browser.click_text('button', 'Record review and prepare draft export')
            await browser.wait("document.body.innerText.includes('Download reviewed draft workbook')")
            shadow=None
            if getattr(args,'advanced',False):
                from tools.audit_advanced_controls import audit_shadow_controls
                shadow=await audit_shadow_controls(browser)
            reviewed = await collect(browser, 'reviewed_draft', args.output.parent)
            await browser.click_text('button','Download reviewed draft workbook')
            for _ in range(100):
                books=list(downloads.glob('*.xlsx'))
                if books:break
                await asyncio.sleep(.1)
            if len(books)!=1:raise AssertionError('Expected one actual workbook download')
            import openpyxl
            from hashlib import sha256
            book=openpyxl.load_workbook(books[0],read_only=True)
            manifest={r[1]:r[2] for r in book['Assumptions_Manifest'].values if len(r)>2}
            if manifest.get('forecast.config.method')!=args.method:raise AssertionError('Workbook selected method mismatch')
            if json.loads(manifest.get('forecast.identity.actual_methods','[]'))!=[args.method]:raise AssertionError('Workbook actual method mismatch')
            forecast_rows=list(book['Forecasts'].values);header=list(forecast_rows[4]);method_column=header.index('method')
            if any(r[method_column]!=args.method for r in forecast_rows[5:] if r[method_column]):raise AssertionError('Workbook row method mismatch')
            book.close()
            proof={'requested_method':args.method,'actual_methods':sorted({s['method'] for s in backend['series'] if s['status']=='FORECAST'}),
                'backend_config_confirmed':True,'display_confirmed':True,'workbook_manifest_confirmed':True,'workbook_rows_confirmed':True,
                'forecast_sha256':sha256(forecast_file.read_bytes()).hexdigest(),'workbook_sha256':sha256(books[0].read_bytes()).hexdigest()}
            result = {'scope': 'Linux headless Chromium; synthetic five-file import, forecast, plan and reviewed-draft flow', 'browser': version,
                'native_windows_excel': 'not_run', 'native_macos_spreadsheet': 'not_run', 'windows_acl': 'not_run',
                'screen_reader_audit': 'not_run', 'full_wcag_conformance': 'not_claimed',
                'fixture_files': ['sales.csv', 'inventory.csv', 'supplier.csv', 'orders.csv', 'receipts.csv'],
                'states': [initial, imported, reviewed], 'method_proof':proof,'advanced_controls':advanced,'shadow_controls':shadow}
            result['passed'] = all(state['passed'] for state in result['states']) and (advanced is None or advanced['passed'])
            return result
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        chrome_log.close()


async def collect(browser, name, output_dir):
    results = []
    for width in (390, 768, 1280):
        await browser.call('Emulation.setDeviceMetricsOverride', {'width': width, 'height': 900, 'deviceScaleFactor': 1, 'mobile': False})
        # Streamlit's virtualized data grids resize asynchronously after the
        # outer layout. Wait for their ResizeObserver rather than scoring the
        # previous viewport's toolbar coordinates during that transition.
        await asyncio.sleep(1)
        layout = await browser.evaluate(r"""(() => {
            const visible = n => { const r=n.getBoundingClientRect(); const s=getComputedStyle(n);
                if(!(r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'))return false;
                for(let a=n.parentElement;a;a=a.parentElement){
                    const style=getComputedStyle(a);const ar=a.getBoundingClientRect();
                    if(a.getAttribute('aria-hidden')==='true'||style.display==='none'||style.visibility==='hidden')return false;
                    if(a.tagName==='DETAILS'&&!a.open&&!n.closest('summary'))return false;
                    if((style.overflowY==='hidden'||style.overflowY==='clip')&&ar.height===0)return false;
                }return true; };
            const controls = [...document.querySelectorAll('input:not([type=file]),textarea,select,button,[role=combobox]')].filter(visible);
            const name = n => n.getAttribute('aria-label') || n.getAttribute('title') ||
                (n.getAttribute('aria-labelledby') || '').split(/\s+/).map(id => document.getElementById(id)?.textContent || '').join(' ').trim() ||
                (n.labels ? [...n.labels].map(l => l.textContent).join(' ').trim() : '') || n.textContent.trim();
            const unnamed = controls.filter(n => !name(n)).map(n => ({tag:n.tagName,role:n.getAttribute('role')}));
            const overflow = controls.filter(n => {const r=n.getBoundingClientRect();return r.left < -1 || r.right > innerWidth+1;})
                .map(n => ({tag:n.tagName,name:name(n),left:n.getBoundingClientRect().left,right:n.getBoundingClientRect().right,ancestors:(() => {let a=n;const p=[];while(a && p.length<8){p.push({tag:a.tagName,testid:a.getAttribute('data-testid'),open:a.open,ariaHidden:a.getAttribute('aria-hidden'),overflow:getComputedStyle(a).overflow,width:a.getBoundingClientRect().width});a=a.parentElement;}return p;})()}));
            return {width:innerWidth,document_width:document.documentElement.scrollWidth,controls:controls.length,
                unnamed_controls:unnamed,overflowing_controls:overflow,exceptions:document.querySelectorAll('[data-testid=stException]').length,
                service_measure_selector_present:!!document.querySelector('[aria-label="Service measure"]'),
                service_measure_value:document.querySelector('[aria-label="Service measure"]')?.value || null};
        })()""")
        tree = await browser.call('Accessibility.getFullAXTree')
        layout['named_ax_controls'] = sum(1 for node in tree['nodes'] if not node.get('ignored') and node.get('role', {}).get('value') in
            ('button', 'textbox', 'combobox', 'radio', 'checkbox') and node.get('name', {}).get('value'))
        # Actual Tab key dispatch exercises browser focus rather than invoking
        # click handlers or inferring keyboard behavior from a tabindex alone.
        await browser.evaluate('document.activeElement.blur()')
        focus = []
        for _ in range(12):
            await browser.call('Input.dispatchKeyEvent', {'type': 'keyDown', 'key': 'Tab', 'code': 'Tab', 'windowsVirtualKeyCode': 9})
            await browser.call('Input.dispatchKeyEvent', {'type': 'keyUp', 'key': 'Tab', 'code': 'Tab', 'windowsVirtualKeyCode': 9})
            focus.append(await browser.evaluate("({tag:document.activeElement.tagName,role:document.activeElement.getAttribute('role'),type:document.activeElement.getAttribute('type')})"))
        layout['tab_focus_steps'] = sum(row['tag'] != 'BODY' for row in focus)
        screenshot = await browser.call('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': False})
        destination = output_dir / f'{name}_{width}.png'
        destination.write_bytes(base64.b64decode(screenshot['data']))
        layout['screenshot'] = destination.name
        layout['passed'] = (not layout['unnamed_controls'] and not layout['overflowing_controls'] and not layout['exceptions']
            and layout['document_width'] <= width + 1 and layout['tab_focus_steps'] >= 10 and layout['named_ax_controls'] > 0)
        results.append(layout)
    return {'state': name, 'viewports': results, 'passed': all(row['passed'] for row in results)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8503')
    parser.add_argument('--chrome')
    parser.add_argument('--method',choices=['empirical','adaptive','mean4','last','ses','robust_ses','causal_blend'],default='empirical')
    parser.add_argument('--advanced',action='store_true')
    parser.add_argument('--horizon',type=int,default=4)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    endpoint = urlparse(args.url)
    if endpoint.scheme != 'http' or endpoint.hostname not in ('localhost', '127.0.0.1', '::1'):
        parser.error('--url must name a local HTTP Streamlit instance')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='stockzero-browser-') as work:
        result = asyncio.run(audit(args, Path(work)))
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'passed': result['passed'], 'browser': result['browser'], 'output': str(args.output)}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
