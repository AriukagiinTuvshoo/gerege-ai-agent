from playwright.sync_api import sync_playwright,expect
import re,base64,json,subprocess
from urllib.parse import urlsplit
import sys
with sync_playwright() as p:
    browser=p.chromium.launch(channel='msedge',headless=True)
    for width,height in [(320,568),(390,844),(768,1024),(1440,900)]:
        proc=subprocess.Popen(['node','local-adapter.mjs'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf8')
        try:
            errors=[]
            admin=False
            tab=browser.new_page(viewport={'width':width,'height':height})
            tab.on('pageerror',lambda e:errors.append(str(e)))
            def route(r):
                u=urlsplit(r.request.url)
                if u.hostname!='pilot.geregechat.com':
                    errors.append('external request blocked')
                    return r.abort()
                proc.stdin.write(json.dumps(dict(admin=admin,path=u.path+("?"+u.query if u.query else ""),method=r.request.method,body=r.request.post_data))+'\n')
                proc.stdin.flush()
                status,headers,body=json.loads(proc.stdout.readline())
                if status>=400: errors.append([u.path,status])
                r.fulfill(status=status,headers=headers,body=base64.b64decode(body))
            tab.route('**/*',route)
            tab.set_default_timeout(4000)
            base='https://pilot.geregechat.com'
            tab.goto(base+'/signup')
            tab.fill('#business','Тест дэлгүүр')
            tab.click('#start')
            expect(tab.locator('#workspace')).to_be_visible()
            tab.goto(base+'/commerce')
            expect(tab.locator('#desk')).to_be_visible()
            for section,person in [('Ажилтан','Тест ажилтан'),('Харилцагч','Тест харилцагч')]:
                tab.get_by_role('button', name=section,exact=True).click()
                tab.locator('input[maxlength="100"]').first.fill(person)
                tab.get_by_role('button',name='Нэмэх',exact=True).click()
                expect(tab.locator('#content summary')).to_contain_text(person)
            tab.get_by_text('AI туслахын тохиргоо',exact=True).click()
            tab.select_option('[name=tone]', 'professional')
            tab.locator('#prefs button').click()
            tab.wait_for_timeout(200)
            tab.reload()
            expect(tab.locator('[name=tone]')).to_have_value('professional')
            for path in ['commerce','telegram','storefront','operator','automation','imports']:
                tab.goto(base+'/'+path)
                tab.wait_for_timeout(180)
                assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth'),(width,path)
                assert not errors,(width,path,errors)
            print('OK',width)
            tab.close()
        finally:
            proc.terminate()
            proc.wait()
    browser.close()
