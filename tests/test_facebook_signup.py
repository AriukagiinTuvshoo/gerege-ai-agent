"""Facebook OAuth contract tests. No external requests or live passwords."""
import secrets
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import facebook_signup as fb

BASE = fb.PREFIX


@pytest.fixture
def flow(monkeypatch):
    monkeypatch.setattr(fb.store.database, "_is_vercel_ephemeral_sqlite", lambda: False)
    for key, value in {
        "SELF_SERVICE_ENABLED": "1", "META_APP_ID": "12", "META_LOGIN_CONFIG_ID": "99",
        "PUBLIC_BASE_URL": "https://example.org", "META_APP_SECRET": "test-secret",
        "META_VERIFY_TOKEN": "testing-secure-verification-token", "DB_FIELD_ENCRYPTION_KEY": "fixture" * 6,
    }.items():
        monkeypatch.setenv(key, value)
    tickets = {}
    ctx = {"owner": "one", "bound": [], "calls": [], "tickets": tickets}

    def put(kind, data, ttl):
        key = secrets.token_urlsafe(32)
        tickets[kind, key] = data
        return key

    monkeypatch.setattr(fb.store, "put_ticket", put)
    monkeypatch.setattr(fb.store, "take_ticket", lambda k, t: tickets.pop((k, t), None))
    def lookup(kind, key, consume=False):
        return (tickets.pop if consume else tickets.get)((kind, key), None)

    monkeypatch.setattr(fb.store, "ticket_data", lookup)
    monkeypatch.setattr(fb.store, "require_owner", lambda request: ctx["owner"])
    monkeypatch.setattr(fb.store, "assert_facebook_available", lambda *args: None)
    monkeypatch.setattr(fb.store, "bind_facebook", lambda *args: ctx["bound"].append(args))

    async def graph(self, method, url, **kw):
        ctx["calls"].append(url)
        assert "secret" not in url and "token" not in url.split("/")[-1].replace("access_token", "")
        if url.endswith("/oauth/access_token"):
            assert method == "POST"
            data = {"access_token": "user-token"}
        elif url.endswith("/me/permissions"):
            data = {"data": [{"permission": p, "status": "granted"} for p in (
                "pages_show_list", "pages_manage_metadata", "pages_messaging", "pages_read_engagement"
            )]}
        elif url.endswith("/me/accounts"):
            data = {"data": [
                {"id": "33", "name": "Page", "access_token": "private-page-key", "tasks": ["MANAGE"]},
                {"id": "44", "name": "Other", "access_token": "other", "tasks": ["ANALYZE"]},
            ]}
        elif url.endswith("/me"):
            assert kw["headers"]["Authorization"] == "Bearer private-page-key"
            data = {"id": ctx.get("identity", "33")}
        else:
            assert url.endswith("/33/subscribed_apps") and method == "POST"
            data = {"success": ctx.get("subscribe", True)}
        return httpx.Response(200, json=data)

    monkeypatch.setattr(httpx.AsyncClient, "request", graph)
    app = FastAPI()
    app.include_router(fb.router)
    with TestClient(app, base_url="https://example.org", follow_redirects=False) as client:
        yield client, ctx


def start(client):
    result = client.get(BASE + "/start")
    url = urlsplit(result.headers["location"])
    assert url.hostname == "www.facebook.com"
    return {"state": parse_qs(url.query)["state"][0], "code": "test-code"}


def login(client):
    params = start(client)
    result = client.get(BASE + "/callback", params=params)
    assert result.headers["location"] == "/signup?step=facebook"
    assert client.get(BASE + "/callback", params=params).status_code == 403
    pages = client.get(BASE + "/pages")
    assert pages.json() == {"pages": [{"id": "33", "name": "Page"}]}


def test_selected_page_once(flow):
    client, ctx = flow
    login(client)
    assert "private-page-key" not in repr(ctx["tickets"])
    result = client.post(BASE + "/connect", json={"page_id": "33"})
    assert result.json() == {"connected": True}
    assert ctx["bound"] == [("one", "33", "private-page-key")]
    assert client.post(BASE + "/connect", json={"page_id": "33"}).status_code == 403


@pytest.mark.parametrize("failure", ["owner", "forged", "identity", "subscribe", "conflict"])
def test_no_binding_on_failure(flow, monkeypatch, failure):
    client, ctx = flow
    login(client)
    if failure == "conflict":
        def unavailable(*args):
            raise ValueError("conflict")
        monkeypatch.setattr(fb.store, "assert_facebook_available", unavailable)
    ctx[failure] = False
    response = client.post(BASE + "/connect", json={"page_id": "44" if failure == "forged" else "33"})
    assert response.status_code in (403, 409, 502)
    assert not ctx["bound"]
    assert "private-page-key" not in response.text
    if failure != "subscribe":
        assert not any("subscribed_apps" in url for url in ctx["calls"])


def test_state_bound_to_browser_and_owner(flow):
    client, ctx = flow
    params = start(client)
    client.cookies.clear()
    assert client.get(BASE + "/callback", params=params).status_code == 403
    params = start(client)
    ctx["owner"] = "other"
    assert client.get(BASE + "/callback", params=params).status_code == 403
    assert not ctx["calls"]


def test_disabled(flow, monkeypatch):
    client, _ = flow
    monkeypatch.delenv("SELF_SERVICE_ENABLED")
    assert client.get(BASE + "/start").status_code == 503
