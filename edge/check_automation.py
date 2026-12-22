"""Offline interaction checks for the owner automation panel."""
from pathlib import Path
from time import time
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

assets = Path(__file__).parent / "public"


def check(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 700})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    state = dict(shop="Туршилтын салбар " * 5, connected=True, ready=False,
                 feed=False, outbound=True, enabled=False, revision=1, excluded=[],
                 catalogCount=2, stats=dict(accepted=4, unknown=1, failed=0))

    thread = dict(sender="123", text="<b>Асуулт</b>", takeover=False, reason="operator", order_id="ID123")
    thread["draft"] = "<i>Ноорог</i>"
    state["threads"] = [thread]
    state["draftMode"] = False
    state["health"] = dict(checked=int(time()) - 90000, status="app_ready",
                           callback="ready", token=True, messages=1, feed=1)
    state["usage"] = dict(conversations=20, orders=2, accepted=4, rowsRead=None)

    def respond(route):
        request = route.request
        path = urlsplit(request.url).path
        if path == "/api/autopilot/check":
            assert request.method == "POST" and request.post_data_json == {}
            state["health"].update(checked=int(time()), token=False, callback="other", status="app_other")
            return route.fulfill(json={"ok": True})
        if path == "/api/autopilot/thread":
            assert request.post_data_json == {"sender": "123", "takeover": not thread["takeover"]}
            thread["takeover"] = not thread["takeover"]
            return route.fulfill(json={"ok": True})
        if path == "/api/autopilot":
            if request.method == "POST":
                body = request.post_data_json
                if body["revision"] != state["revision"]:
                    return route.fulfill(status=409, json={})
                state.update(body)
                state["revision"] += 1
            return route.fulfill(json=state)
        if path == "/api/autopilot/preview":
            return route.fulfill(json={"reply": "<b>Үнэ</b>", "publicReply": "Сайн байна уу?"})
        if path == "/api/autopilot/offers":
            if request.method == "POST":
                assert request.post_data_json["price"] == 19900
                assert request.post_data_json["post"] == "11_101"
                return route.fulfill(json={"ok": True})
            return route.fulfill(json={"page":"11","products":["Модтой багц"],"rows":[],"revision":1})
        if path in ("/automation", "/automation.css", "/automation.js", "/offers.js"):
            return route.fulfill(path=assets / ("automation.html" if path == "/automation" else path[1:]))
        route.abort()

    page.route("**/*", respond)
    page.goto("https://offline.invalid/automation")
    expect(page.locator("#enabled")).to_be_disabled()
    expect(page.locator("#health-note")).to_contain_text("хуучирсан")
    expect(page.locator("#connection-detail")).not_to_contain_text("Хаяг таарсан")
    expect(page.locator("#usage-rows tr").first.locator("td")).to_have_text(["Илгээсэн", "4", "20", "2"])
    expect(page.locator("#usage-rows tr").last.locator("td").last).to_have_text("—")
    page.click("#check")
    expect(page.locator("#connection-detail")).to_contain_text("Өөр хаягтай")
    expect(page.locator("#connection-detail")).to_contain_text("Эрхээ шинэчилнэ үү")
    state["health"].update(callback="ready", token=True, status="app_ready")
    state["usage"].update(orders=0)
    state.update(ready=True, feed=True)
    page.click("#reload")
    expect(page.locator("#connection-detail")).to_contain_text("Хаяг таарсан")
    expect(page.locator("#usage-rows tr").first.locator("td").last).to_have_text("—")
    page.check("#enabled")
    page.on("dialog", lambda dialog: dialog.accept())
    page.fill("#excluded", "12345\n12345")
    page.click("#config button")
    expect(page.locator("#saved")).to_contain_text("хадгалагдлаа")
    assert state["excluded"] == ["12345"] and state["enabled"]
    page.check("#draft")
    expect(page.locator("#enabled")).not_to_be_checked()
    page.click("#config button")
    expect(page.locator("#state")).to_contain_text("Ноорог горим")
    assert state["draftMode"] and not state["enabled"]
    expect(page.locator("#threads")).to_contain_text("<i>Ноорог</i>")
    state["revision"] += 1
    page.fill("#excluded", "67890")
    page.click("#config button")
    expect(page.locator("#saved")).to_contain_text("өөрчлөгдсөн")
    expect(page.locator("#excluded")).to_have_value("67890")
    expect(page.locator("#threads")).to_contain_text("<b>Асуулт</b>")
    expect(page.locator("#threads")).to_contain_text("ID123")
    page.click("#threads button")
    expect(page.locator("#threads button")).to_contain_text("дуусгах")
    page.click("#threads button")
    expect(page.locator("#threads button")).to_contain_text("хариуцаж авах")
    expect(page.locator("#excluded")).to_have_value("67890")
    page.fill("#text", "Үнэ?")
    page.click("#preview button")
    expect(page.locator("#result")).to_contain_text("<b>Үнэ</b>")
    page.fill("#offer [name=post]", "101")
    page.fill("#offer [name=price]", "19900")
    page.fill("#offer [name=starts]", "2030-01-01T00:00")
    page.fill("#offer [name=ends]", "2030-01-02T00:00")
    page.click("#offer button")
    expect(page.locator("#offer-status")).to_contain_text("Хадгаллаа")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        for width in (320, 390, 768, 1440):
            check(browser, width)
            print(width, "OK")
        browser.close()
