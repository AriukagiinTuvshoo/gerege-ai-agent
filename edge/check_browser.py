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
            tab.goto('https://pilot.geregechat.com/signup')
            tab.fill('#business','Тест дэлгүүр')
            expect(tab.locator('#quick')).to_be_hidden()

            tab.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{readText:async()=> 'Тест пост'}})")
            tab.click('#start')
            expect(tab.locator('#settings')).to_be_visible()
            tab.screenshot(path=sys.argv[1]+'/setup-'+str(width)+'.png',full_page=True)
            tab.click('#steps a[href="#ai"]')
            expect(tab.locator('#ai')).to_be_visible()
            tab.click('#steps a[href="#catalog"]')
            tab.click('#paste')
            expect(tab.locator('#post')).to_have_value('Тест пост')
            tab.fill('#post','Модтой багц — 25,000₮\nЗурагтай шоколад — 15,000₮ (5-аас дээш 12,000₮)\nШоколад хүргэлт: 1-2ш 6,000₮ · 2-оос дээш үнэгүй\nVIP Монита багц — 38,000₮ (Хүргэлт үнэгүй)')
            tab.click('#preview')
            tab.locator('#warnings button').first.click()
            expect(tab.locator('#count')).to_contain_text('3 бараа')
            tab.locator('#rows [name=price]').first.fill('26000')
            tab.click('#save')
            tab.select_option('#product','Зурагтай шоколад')
            tab.fill('#qty','5')
            tab.click('#quote')
            expect(tab.locator('#total')).to_contain_text('60,000')
            tab.fill('#msg','2 шоколад хэд вэ')
            tab.click('#send')
            expect(tab.locator('#answer')).to_contain_text('36,000')
            tab.click('#order')
            expect(tab.locator('#list')).to_contain_text('60,000')
            expect(tab.locator('#summary')).to_contain_text('0₮')
            assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth')
            if width<=768:
                for anchor in ['ai','chat','orders','payments','settings']:
                    tab.click('#quick a[href="#'+anchor+'"]')
                    expect(tab.locator('#'+anchor)).to_be_in_viewport()
                    expect(tab.locator('#quick a[aria-current]')).to_have_attribute('href','#'+anchor)
            else:
                expect(tab.locator('#quick')).to_be_hidden()
            assert not errors,errors
            tab.screenshot(path=sys.argv[1]+'/cf-'+str(width)+'.png',full_page=True)
            tab.goto('https://pilot.geregechat.com/dashboard')
            expect(tab.locator('body')).to_have_attribute('data-workspace-ready','1',timeout=14000)
            expect(tab.locator('#auth-modal')).to_be_hidden()
            expect(tab.locator('#overview-a .metric')).to_have_count(3)
            expect(tab.locator('#overview-a .metric').last.locator('strong')).to_have_text('0')
            expect(tab.locator('#overview-a .order').first).to_contain_text('60,000')
            assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth')
            tab.screenshot(path=sys.argv[1]+'/overview-'+str(width)+'.png')
            tab.locator('#overview-a [data-act=period]').click()
            expect(tab.locator('#overview-a [data-act=period]')).to_contain_text('14')
            tab.locator('#overview-a .metric').nth(1).click()
            expect(tab.locator('#overview-a')).to_be_hidden()
            tab.click('#overview-return')
            expect(tab.locator('#overview-a .metric')).to_have_count(3)
            assert tab.evaluate("currentUser.role")=="client"
            expect(tab.locator('#client-brand-display')).to_have_text('Тест дэлгүүр')
            assert tab.evaluate("!canOpenTab('settings')")
            tabs=tab.evaluate("Array.from(document.querySelectorAll('[id^=tab-btn-]'),e=>e.id.slice(8)).filter(canOpenTab)")
            print('tabs',tabs)
            for name in tabs:
                tab.evaluate("id=>switchTab(id)",name)
                tab.wait_for_timeout(100)
                assert tab.evaluate("id=>activeTabId===id",name),name
            tab.evaluate("switchTab('simulator')")
            tab.screenshot(path=sys.argv[1]+'/dashboard-'+str(width)+'.png')
            assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert not errors,errors
            tab.fill('#sim-input','2 шоколад хэд вэ')
            tab.click('#sim-send-btn')
            expect(tab.locator('#sim-messages')).to_contain_text('36,000')
            tab.evaluate("switchTab('knowledge')")
            expect(tab.locator('#kb-services')).to_have_value(re.compile('.*15000.*',re.S))
            tab.fill('#kb-name','Тест дэлгүүр')
            with tab.expect_response(lambda r: '/api/knowledge?' in r.url and r.request.method=='POST') as saved:
                tab.locator('#kb-name').evaluate('e=>e.form.requestSubmit()')
            assert saved.value.status==200
            tab.goto('https://pilot.geregechat.com/billing')
            tab.wait_for_timeout(200)
            tab.goto('https://pilot.geregechat.com/dashboard')
            tab.locator('#overview-a [data-act=order]').click()
            expect(tab.locator('#quote')).to_be_in_viewport()
            admin=True
            tab.goto('https://pilot.geregechat.com/dashboard')
            expect(tab.locator('body')).to_have_attribute('data-workspace-ready','1',timeout=14000)
            expect(tab.locator('#auth-modal')).to_be_hidden()
            expect(tab.locator('#overview-a .metric')).to_have_count(3)
            expect(tab.locator('#overview-a .order')).to_have_count(0)
            assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth')
            tab.screenshot(path=sys.argv[1]+'/admin-overview-'+str(width)+'.png')
            tab.locator('#overview-a [data-act=period]').click()
            expect(tab.locator('#overview-a [data-act=period]')).to_contain_text('14')
            tab.locator('#overview-a .metric').nth(1).click()
            expect(tab.locator('#overview-a')).to_be_hidden()
            tab.click('#overview-return')
            expect(tab.locator('#overview-a .metric')).to_have_count(3)
            assert tab.evaluate("currentUser.role")=="admin"
            tabs=tab.evaluate("Array.from(document.querySelectorAll('[id^=tab-btn-]'),e=>e.id.slice(8)).filter(canOpenTab)")
            print('admin',tabs)
            for name in tabs:
                tab.evaluate("id=>switchTab(id)",name)
                tab.wait_for_timeout(100)
                assert tab.evaluate("id=>activeTabId===id",name),name
            assert not errors,errors
            tab.goto('https://pilot.geregechat.com/scanner?page_id=B')
            tab.fill('#manual-code-input','LOCAL123456')
            tab.press('#manual-code-input','Enter')
            expect(tab.locator('#res-tracking-code')).to_have_text('LOCAL123456')
            assert not errors,errors
            print('PASS',width)
            tab.close()
        finally:
            print('errors',errors)
            proc.stdin.close()
            proc.wait(5)
    browser.close()
