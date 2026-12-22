"""Offline import UI → real Worker → isolated in-memory SQLite adapter."""
import base64
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent
ORIGIN = 'https://pilot.geregechat.com'

def check(browser, width, height):
    errors = []
    proc = subprocess.Popen(['node', 'local-adapter.mjs'], cwd=ROOT, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, encoding='utf8')
    tab = browser.new_page(viewport={'width': width, 'height': height}, service_workers='block')
    tab.set_default_timeout(4000)
    tab.on('pageerror', lambda error: errors.append(str(error)))

    def route(r):
        u = urlsplit(r.request.url)
        if u.hostname != 'pilot.geregechat.com':
            errors.append('External request blocked')
            return r.abort()
        proc.stdin.write(json.dumps(dict(path=u.path,method=r.request.method,body=r.request.post_data))+'\n')
        proc.stdin.flush()
        status, headers, body = json.loads(proc.stdout.readline())
        if status >= 400:
            errors.append([u.path, status])
        r.fulfill(status=status,headers=headers,body=base64.b64decode(body))

    tab.route('**/*', route)
    try:
        tab.goto(ORIGIN+'/imports')
        created = tab.evaluate("""async () => (await fetch('/api/signup/workspace',{
           method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({name:'Тест дэлгүүр'})
        })).status""")
        assert created == 201, created
        tab.reload()
        app = tab.locator('#gerege-imports')
        app.locator('textarea').fill('Шоколад 15,000₮ (5-аас дээш 12,000₮)')
        app.locator('input[type=file]').set_input_files({
            'name':'catalog.csv','mimeType':'text/csv',
            'buffer':'name,price,fee\nСүү,3000,500\nСүү,3000,500'.encode()})
        app.get_by_text('Өөрчлөлт шалгах',exact=True).click()
        expect(app.locator('legend')).to_have_count(2)
        expect(app).to_contain_text('Давхардсан')
        state = "()=>fetch('/api/signup/me').then(r=>r.json()).then(x=>x.shop)"
        assert tab.evaluate(state)['catalog'] == []
        app.locator('fieldset').nth(1).locator('input[type=number]').nth(3).fill('6')
        for checkbox in app.locator('[type=checkbox]').all():
            checkbox.check()
        assert tab.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if len(sys.argv)>1:
            tab.screenshot(path=str(Path(sys.argv[1])/f'imports-{width}.png'),full_page=True)
        app.get_by_text('Сонгосон барааг баталж хадгалах',exact=True).click()
        expect(app).to_contain_text('2 барааг хадгаллаа')
        tab.reload()
        expect(app.locator('textarea')).to_be_visible()
        shop=tab.evaluate(state)
        assert shop['revision']==1 and len(shop['catalog'])==2 and shop['catalog'][0]['bulk']==6
        app.locator('textarea').fill('Сүү 3000₮')
        app.get_by_text('Өөрчлөлт шалгах',exact=True).click()
        expect(app.locator('legend')).to_contain_text('Хэвээр')
        assert tab.evaluate(state)==shop
        assert tab.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not errors,errors
        print(width,height,'PASS')
    except Exception:
        print('Blocked/errors',errors,'UI',tab.locator('body').inner_text()[:250])
        raise
    finally:
        tab.close()
        proc.stdin.close()
        proc.wait(timeout=4)

if __name__=='__main__':
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        for viewport in [(320,568),(390,844),(768,1024),(1440,900)]:
            check(browser,*viewport)
        browser.close()