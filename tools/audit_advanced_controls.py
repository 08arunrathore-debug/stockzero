"""Real Chromium checks for optional control gates; arithmetic has separate tests."""
import json
from tools.audit_ui_accessibility import collect

async def select(browser,label,value):
    await browser.open_select(label)
    await browser.wait("[...document.querySelectorAll('[role=option]')].some(n=>n.textContent.trim()==="+json.dumps(value)+")")
    await browser.click_text('[role=option]',value)
    await browser.idle()

async def audit_advanced_controls(browser,output):
    await browser.click_text('summary p','Advanced inventory decision tools')
    await browser.wait("document.body.innerText.includes('Confirmed supplier identifier')")
    await browser.wait("[...document.querySelectorAll('button')].some(n=>n.textContent.trim()==='Calculate continuous review'&&n.disabled)")
    await browser.fill('Confirmed supplier identifier','SYNTHETIC_BROWSER_TEST')
    await browser.click_text('label','I confirm the stock, disjoint commitments and reorder rule')
    await browser.wait("[...document.querySelectorAll('button')].some(n=>n.textContent.trim()==='Calculate continuous review'&&!n.disabled)")
    await browser.click_text('button','Calculate continuous review')
    await browser.wait("document.body.innerText.includes('Download continuous review comparison')")
    await browser.fill('Proposal reviewer','SYNTHETIC_BROWSER_REVIEWER')
    await browser.fill('Proposal review notes','Synthetic browser regression, no customer order')
    await browser.click_text('button','Record proposal review')
    await browser.wait("document.body.innerText.includes('Proposal review recorded locally')")
    await browser.fill('Usable on hand','50')
    await browser.wait("!document.body.innerText.includes('Download continuous review comparison')")
    await select(browser,'Reorder policy','sS')
    await browser.wait("document.body.innerText.includes('Order-up-to quantity')")
    states=[await collect(browser,'advanced_continuous',output)]
    for tool,button in [('Batch expiry','Calculate batch expiry'),('Supplier comparison','Calculate supplier comparison'),('Location transfers','Calculate location transfers')]:
        await select(browser,'Decision tool',tool)
        await browser.wait("[...document.querySelectorAll('button')].some(n=>n.textContent.trim()==="+json.dumps(button)+"&&n.disabled)")
        states.append(await collect(browser,'advanced_'+tool.lower().replace(' ','_'),output))
    await select(browser,'Ragged CSV handling','pad_trailing')
    await browser.wait("document.querySelector('[aria-label=\"Ragged CSV handling\"]')?.value==='pad_trailing'")
    await select(browser,'Ragged CSV handling','reject')
    await browser.click_text('summary p','Advanced inventory decision tools')
    return {'states':states,'continuous_confirmation_and_stale_invalidation':True,
      'proposal_review_recorded_then_invalidated':True,'sS_control':True,'ragged_rule_roundtrip':True,'all_empty_table_calculations_blocked':True,
      'scope':'Actual browser control switching, confirmation gates, stale-result clearing, keyboard and three viewport layouts. Table arithmetic and typed row ingestion tested separately.',
      'passed':all(state['passed'] for state in states)}


async def audit_shadow_controls(browser):
    await browser.click_text('summary p','Customer shadow-cycle record')
    await browser.fill('Pseudonymous pilot ID','SYNTHETIC_BROWSER_PILOT')
    await browser.fill('Pseudonymous buyer ID','SYNTHETIC_BROWSER_BUYER')
    await browser.fill('Buyer scope, overrides and unresolved issues','Synthetic UI regression only; no customer outcomes')
    await browser.click_text('button','Save shadow comparison locally')
    await browser.wait("document.body.innerText.includes('Shadow comparison saved. Financial savings remain unverified.')")
    return {'synthetic_pending_record_saved':True,'actual_customer_acceptance_claimed':False,'financial_savings_verified':False}
