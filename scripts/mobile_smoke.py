"""Playwright mobile smoke test. Run python scripts/mobile_smoke.py.
Only public stylesheet assets are requested. Never contacts production APIs.
"""
from pathlib import Path
from urllib.parse import urlparse
import os
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://test.invalid'
SCREENS = [(320, 568), (390, 844), (430, 932), (844, 390)]
SHOP = dict(page_id='sample', name='Туршилтын байгууллага', category='general', knowledge_json='{}')
FILES = {'/billing':'static/billing.html', '/': 'dashboard.html', '/signup': 'static/signup.html', '/sales/demo': 'static/sales.html'}


def serve(route, step, role):
    url = urlparse(route.request.url)
    if url.hostname in ('cdn.tailwindcss.com', 'cdnjs.cloudflare.com', 'fonts.googleapis.com', 'fonts.gstatic.com'):
        if url.hostname == 'cdn.tailwindcss.com' and os.environ.get('TAILWIND_JS'):
            return route.fulfill(path=os.environ['TAILWIND_JS'], content_type='application/javascript')
        return route.continue_()
    if url.hostname != 'test.invalid':
        return route.abort()
    if url.path in FILES:
        return route.fulfill(path=ROOT / FILES[url.path], content_type='text/html;charset=utf-8')
    if url.path.startswith('/api/signup/billing'):
        sample = dict(reference="GB"+"f"*26, plan='plus', amount=59000, state='paid',
                      starts=1700000000, ends=1702592000, auto_invoice=1)
        return route.fulfill(json=dict(company=SHOP['name'], now=1702492000, scheduler=True,
            enabled=step!=0, limits=dict(plus=1500,pro=6000,ultra=15000),
            prices=dict(plus=59000,pro=149000,ultra=349000), usage=dict(plan='plus',used=1480,limit=1500,warning=95),
            pending=dict(sample,qr='data:image/png;base64,AA==',links=[dict(name="Банк",href="https://test.invalid")]) if step==2 else None,
            last=sample if step>=2 else None))
    data = {
        '/api/auth/me': dict(authenticated=True, role=role, page_id='sample', page_name=SHOP['name']),
        '/api/pages': dict(data=[SHOP]),
        '/api/leads': dict(data=[dict(id=1, name='Тест', phone='00000000', service='Багц', status='new')]),
        '/api/sessions': dict(data=[]),
        '/api/fintech/summary': dict(total_revenue=0, today_revenue=0, pending_count=0, issued_count=0),
        '/api/fintech/funnel': dict(meter={}, invoiced=0, revenue=0),
        '/api/fintech/invoices': [],
        '/api/signup/me': dict(google_enabled=True, facebook_enabled=True, signed_in=step > 0, workspace_id="sample" if step >= 2 else None,
                               workspace_name=SHOP["name"], facebook_id="123" if step == 3 else None)
    }
    route.fulfill(json=data.get(url.path, {}))


def audit(page, label, errors):
    result = page.evaluate("""() => {
      const w = innerWidth;
      const nodes = [...document.querySelectorAll('body *')].filter(el=>{
        const r = el.getBoundingClientRect();
        return r.width && (r.right > w+1 || r.left < -1) && !el.parentElement.closest('table,.overflow-x-auto')
      }).map(el=>el.id || el.className?.toString().slice(0,38));
      return [document.documentElement.scrollWidth-w, nodes.slice(0,8)];
    }""")
    if result[0] > 1 or result[1]:
        errors.append((label, *result))


def run(browser, width, height):
    context = browser.new_context(viewport=dict(width=width, height=height), is_mobile=True, has_touch=True)
    page = context.new_page()
    page.set_default_timeout(5000)
    role = "admin"
    step = 0
    page.route('**/*', lambda route: serve(route, step, role))
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)[:110]))
    for step in range(4):
        page.goto(ORIGIN + '/signup', timeout=30000)
        page.wait_for_function("document.getElementById('heading').innerText.length > 3 && !document.getElementById('heading').innerText.endsWith('…')")
        audit(page, 'signup' + str(step), errors)
        page.goto(ORIGIN + '/billing')
        page.locator('#current').wait_for()
        audit(page, 'billing' + str(step), errors)
        if step == 1:
            page.get_by_text('QPay QR авах').first.click()
            page.locator('#plans').wait_for()
        if step == 2:
            page.get_by_text('Төлбөр шалгах').click()
            page.get_by_text('Төлбөр хараахан',exact=False).wait_for()
    for path in ['/sales/demo','/']:
        page.goto(ORIGIN + path, timeout=30000)
        page.evaluate('document.fonts.ready')
        audit(page, path, errors)
        if path == '/sales/demo':
            for tab in page.locator('.tabs button').all():
                tab.click()
                assert tab.get_attribute('aria-pressed') == 'true'
                page.locator('#advance').click()
                audit(page, 'demo', errors)
    page.wait_for_function("getComputedStyle(document.querySelector('#main-nav-tabs')).display==='none'")
    toggle = page.locator('#mobile-nav-toggle')
    toggle.click()
    ids = page.locator('.tab-btn:visible').evaluate_all("els=>els.map(el=>el.id.slice(8))")
    print(width, ids, flush=True)
    assert len(ids) == 14
    audit(page, 'menu', errors)
    for i, tab in enumerate(ids):
        if i:
            toggle.click()
        page.locator('#tab-btn-' + tab).click()
        page.locator('#tab-' + tab).wait_for()
        page.locator('#main-nav-tabs').wait_for(state='hidden')
        audit(page, tab, errors)
        if tab == 'automations' and page.locator('#auto-section').is_visible():
            for index in range(page.locator('#auto-section option').count()):
                page.locator('#auto-section').select_option(index=index)
                page.locator('#tab-automations .auto-selected').wait_for()
                audit(page, tab + str(index), errors)
        if tab == 'fintech':
            for handler, dialog in [('openQPaySettingsModal','qpay-settings-modal'), ('openCreateInvoiceModal','create-invoice-modal')]:
                page.locator(f'button[onclick="{handler}()"]').click()
                page.locator('#' + dialog).wait_for()
                page.keyboard.press('Escape')
                page.locator('#' + dialog).wait_for(state='hidden')
    assert page.locator('.fixed.inset-0[id*="modal"]').count() == 9
    for modal in page.locator('.fixed.inset-0[id*="modal"]').all():
        modal.evaluate("el=>el.classList.remove('hidden')")
        name = modal.get_attribute('id')
        modal.wait_for()
        if modal.is_visible():
            audit(page, name, errors)
            rect = modal.locator(':scope > div').first.bounding_box()
            if rect and (rect['y'] < -1 or rect['y'] + rect['height'] > height+1):
                errors.append((name, 'clipped', rect))
        modal.evaluate("el=>el.classList.add('hidden')")
    role = 'client'
    page.goto(ORIGIN + '/', timeout=30000)
    page.locator('#client-brand-container').wait_for()
    toggle.click()
    assert not page.locator('#agency-page-container').is_visible()
    restricted = {'links','settings','social'}
    permitted = page.locator('.tab-btn:visible').evaluate_all("els=>els.map(el=>el.id.slice(8))")
    assert set(permitted) == set(ids) - restricted, permitted
    for i, tab in enumerate(permitted):
        if i:
            toggle.click()
        page.locator('#tab-btn-' + tab).click()
        page.locator('#tab-' + tab).wait_for()
        audit(page, 'client-' + tab, errors)
    context.close()
    print(width,errors, flush=True)
    return errors


if __name__ == '__main__':
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get('BROWSER_CHANNEL','msedge'))
        results = [run(browser,*size) for size in SCREENS]
        browser.close()
        assert not any(results)
