"""Offline storefront UI → real Worker → isolated in-memory SQLite adapter."""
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
        tab.goto(ORIGIN+'/storefront')
        created = tab.evaluate("""async () => (await fetch('/api/signup/workspace',{
           method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({name:'Тест дэлгүүр'})
        })).status""")
        assert created == 201, created
        status=tab.evaluate('''async()=>{
            const {shop}=await fetch('/api/signup/me').then(r=>r.json())
            return (await fetch('/api/catalog',{method:'POST',headers:{'content-type':'application/json'},
              body:JSON.stringify({id:shop.id,revision:shop.revision,catalog:[{name:'Шоколад',price:15000,fee:6000}]})})).status
        }''')
        assert status==200,status
        tab.goto(ORIGIN+'/storefront')
        tab.locator('input[type=checkbox]').check()
        tab.locator('input[type=url]').fill('https://example.org')
        tab.get_by_text('Хадгалах',exact=True).click()
        expect(tab.locator('canvas')).to_be_visible()
        with tab.expect_download() as download:
            tab.locator('button',has_text='PNG').click()
        assert download.value.suggested_filename=='gerege-qr.png'
        assert tab.evaluate("document.documentElement.scrollWidth<=innerWidth")
        target=tab.locator('a[href*="/s/"]').get_attribute('href')
        snippet=tab.locator('textarea').input_value()
        tab.goto(target)
        tab.get_by_label('Үнийн асуулт').fill('Шоколад 2ш')
        tab.get_by_text('Илгээх',exact=True).click()
        expect(tab.locator('.feed')).to_contain_text('36,000₮')
        tab.get_by_text('Дүнг хянах',exact=True).click()
        tab.get_by_label('Нэр',exact=True).fill('Туршилт')
        tab.get_by_label('Утас',exact=True).fill('99999999')
        tab.locator('input[type=checkbox]').check()
        tab.get_by_text('Захиалгаа батлах',exact=True).click()
        expect(tab.locator('body')).to_contain_text('Захиалга бүртгэгдлээ')
        assert tab.evaluate("document.documentElement.scrollWidth<=innerWidth")
        tab.route('https://example.org/',lambda r:r.fulfill(status=200,content_type='text/html',body='<body>'+snippet))
        tab.goto('https://example.org/')
        tab.get_by_text('Чатлах',exact=True).click()
        expect(tab.frame_locator('iframe').locator('h1')).to_have_text('Тест дэлгүүр')
        tab.get_by_text('Хаах',exact=True).click()
        expect(tab.locator('iframe')).not_to_be_visible()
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