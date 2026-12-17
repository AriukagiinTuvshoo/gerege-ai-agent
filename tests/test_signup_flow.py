"""Production routes + migrated SQLite. Only provider boundaries are replaced."""
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

import database
from core import signup_store as store
from routers import signup

BASE = "https://gerege.example"
PATH = "/api/signup/"


@pytest.fixture
def browser(monkeypatch, tmp_path):
    import main
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "signup.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    for key, value in dict(PUBLIC_BASE_URL=BASE, SELF_SERVICE_ENABLED="1",
                           SIGNUP_ENCRYPTION_KEY="test-only" * 5, GOOGLE_CLIENT_ID="client",
                           GOOGLE_CLIENT_SECRET="dummy").items():
        monkeypatch.setenv(key, value)
    database.init_db()
    return TestClient(main.app, base_url=BASE, follow_redirects=False, headers={"Origin": BASE})


def google(browser, monkeypatch, subject):
    start = browser.get(PATH + "google/start")
    assert start.status_code == 303, start.text
    url = urlsplit(start.headers["location"])
    assert url.hostname == "accounts.google.com"
    query = parse_qs(url.query)
    assert query["code_challenge_method"] == ["S256"]
    monkeypatch.setattr(signup, "verify_code", lambda code, data: subject)
    params = {"code": "dummy", "state": query["state"][0]}
    result = browser.get(PATH + "google/callback", params=params)
    assert result.headers["location"] == "/signup"
    assert "error=google" in browser.get(PATH + "google/callback", params=params).headers["location"]


def register(browser, monkeypatch, name):
    google(browser, monkeypatch, name)
    body = {"name": name, "industry": "cargo"}
    assert browser.post(PATH + "workspace", json=body, headers={"Origin": "https://other.example"}).status_code == 403
    assert browser.post(PATH + "workspace", json=dict(body, role="admin")).status_code == 422
    result = browser.post(PATH + "workspace", json=body)
    assert result.status_code == 200, result.text
    assert browser.post(PATH + "workspace", json=body).status_code == 401
    pid = result.json()["workspace_id"]
    assert browser.get(PATH + "me").json()["workspace_id"] == pid
    assert browser.get("/api/auth/me").json()["role"] == "client"
    return pid


def test_two_google_owners(browser, monkeypatch):
    assert browser.get("/signup").status_code == 200
    a = register(browser, monkeypatch, "Alpha")
    browser.cookies.clear()
    b = register(browser, monkeypatch, "Beta")
    assert a != b
    for other in [a, database.DEFAULT_PAGE_ID]:
        for url in ["/api/knowledge", "/api/leads", "/api/sessions"]:
            assert browser.get(url, params={"page_id": other}).status_code == 403, url
        assert browser.post("/api/knowledge", json={"page_id": other}).status_code == 403
    assert browser.get("/api/knowledge").json()["company"]["name"] == "Beta"
    assert browser.post(PATH + "activate", json={"active": True}).status_code == 409
    store.bind_facebook(a, "4321", "test-page-secret")
    assert store.resolve_inbound("4321") is None
    assert store.resolve_inbound(a) is None
    assert store.resolve_outbound(a) is None
    with pytest.raises(ValueError):
        store.bind_facebook(b, "4321", "different")
    with store.transaction() as cur:
        cur.execute("SELECT page_access_token FROM pages WHERE page_id=?", (a,))
        assert cur.fetchone()[0].startswith("enc:signup:v1:")
    database.save_page(page_id=a, name="Alpha", page_access_token="ignored")
    assert database.get_page(a)["page_access_token"] == "test-page-secret"
    with monkeypatch.context() as keys:
        keys.setenv("DB_FIELD_ENCRYPTION_KEY", "different-legacy-key")
        assert database.get_page(a)["page_access_token"] == "test-page-secret"
        keys.delenv("SIGNUP_ENCRYPTION_KEY")
        assert not database.get_page(a)["page_access_token"]
    assert browser.post(PATH + "activate", json={"active": True, "page_id": a}).status_code == 422
    google(browser, monkeypatch, "Alpha")
    assert browser.get(PATH + "me").json()["workspace_id"] == a
    assert browser.post(PATH + "activate", json={"active": True}).status_code == 200
    assert store.resolve_inbound("4321") == a
    assert store.resolve_outbound(a) == "4321"
    assert browser.post(PATH + "activate", json={"active": False}).status_code == 200
    assert store.resolve_inbound("4321") is None
    assert browser.post("/api/auth/logout").status_code == 200
    assert not browser.get(PATH + "me").json()["signed_in"]


def test_google_browser_binding_and_disabled(browser, monkeypatch):
    result = browser.get(PATH + "google/start")
    state = parse_qs(urlsplit(result.headers["location"]).query)["state"][0]
    browser.cookies.clear()
    monkeypatch.setattr(signup, "verify_code", lambda *a: pytest.fail("browser mismatch"))
    failed = browser.get(PATH + "google/callback", params={"code": "fake", "state": state})
    assert "error=google" in failed.headers["location"]
    monkeypatch.delenv("SIGNUP_ENCRYPTION_KEY")
    assert browser.get(PATH + "google/start").status_code == 503
    assert browser.post(PATH + "workspace", json={"name": "Test", "industry": "shop"}).status_code == 403


def test_ticket_timeout_and_legacy_conflict(browser):
    assert store.take_ticket("test", store.put_ticket("test", {"x": 1}, -1)) is None
    pid = store.create_workspace("test", "Shop", "shop")
    assert store.create_workspace("test", "Other", "cargo") == pid
    with store.transaction() as cur:
        cur.execute("INSERT INTO pages (page_id,name) VALUES (?,?)", ("1450070161532129", "Existing"))
    with pytest.raises(ValueError):
        store.bind_facebook(pid, "1450070161532129", "fake")
    assert store.resolve_inbound("1450070161532129") == "1450070161532129"
    assert not store.status(pid)["facebook_id"]


def test_provider_chain_and_revocation(browser, monkeypatch):
    import httpx
    import secrets
    import time
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from google.auth import jwt, crypt

    # Sign real RS256 tokens with a throwaway key. Only the provider transport is fake.
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    signer = crypt.RSASigner(key, key_id="fixture")
    monkeypatch.setattr(signup.id_token, "_fetch_certs", lambda *a, **kw: {"fixture": public})
    start = browser.get(PATH + "google/start")
    assert start.headers["referrer-policy"] == "no-referrer"
    query = parse_qs(urlsplit(start.headers["location"]).query)
    now = int(time.time())
    claims = dict(sub="stable", email_verified=True, iss="https://accounts.google.com", aud="client",
                  iat=now, exp=now+300, nonce=query["nonce"][0])

    def token(url, data, **kw):
        assert data["redirect_uri"] == BASE + PATH + "google/callback"
        assert "code_verifier" in data
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"id_token": jwt.encode(signer, claims).decode()})

    monkeypatch.setattr(signup.httpx, "post", token)
    result = browser.get(PATH + "google/callback", params={"code": "fixture", "state": query["state"][0]})
    assert result.headers["location"] == "/signup"
    result = browser.post(PATH + "workspace", json={"name": "Salon", "industry": "beauty"})
    pid = result.json()["workspace_id"]
    assert database.get_page(pid)["category"] == "salon"
    assert not browser.get("/api/auth/me").json().get("token")
    for var, value in dict(META_APP_ID="555", META_LOGIN_CONFIG_ID="666",
                           META_VERIFY_TOKEN=secrets.token_urlsafe(), META_APP_SECRET=secrets.token_urlsafe()).items():
        monkeypatch.setenv(var, value)
    from routers import facebook_signup as fb
    permissions = ["pages_messaging", "pages_show_list", "pages_read_engagement", "pages_manage_metadata"]

    async def fake_graph(client, path, token=None, form=None, **kw):
        return {
            "oauth/access_token": {"access_token": "test-user"},
            "me/permissions": {"data": [{"permission": p, "status": "granted"} for p in permissions]},
            "me/accounts": {"data": [{"id": "789", "name": "Salon", "tasks": ["MANAGE"],
                                       "access_token": "test-page"}]},
            "me": {"id": "789"},
            "789/subscribed_apps": {"success": True},
        }[path]

    monkeypatch.setattr(fb, "_graph", fake_graph)
    result = browser.get(PATH + "facebook/start")
    state = parse_qs(urlsplit(result.headers["location"]).query)["state"][0]
    result = browser.get(PATH + "facebook/callback", params={"state": state, "code": "dummy"})
    assert result.headers["location"] == "/signup?step=facebook"
    assert browser.get(PATH + "facebook/pages").json() == {"pages": [{"id": "789", "name": "Salon"}]}
    assert browser.post(PATH + "facebook/connect", json={"page_id": "789"}).status_code == 200
    assert store.resolve_inbound("789") is None
    assert browser.post(PATH + "activate", json={"active": True}).status_code == 200
    assert store.resolve_inbound("789") == pid
    assert store.resolve_outbound(pid) == "789"
    assert browser.post(PATH + "facebook/connect", json={"page_id": "789"}).status_code == 403
    assert browser.post("/api/auth/logout").status_code == 200
    browser.cookies.set("session_token", database.create_session("client", pid))
    assert browser.post(PATH + "activate", json={"active": False}).status_code == 401
    monkeypatch.setenv("SELF_SERVICE_ENABLED", "0")
    assert store.resolve_inbound("789") is None
    assert store.resolve_outbound(pid) is None
    assert store.resolve_inbound("123") == "123"


@pytest.mark.parametrize("invalid", [{"email_verified": False}, {"nonce": "wrong"}, {"sub": ""}])
def test_unverified_identity(browser, monkeypatch, invalid):
    import httpx
    monkeypatch.setattr(signup.httpx, "post", lambda url, **kw: httpx.Response(
        200, request=httpx.Request("POST", url), json={"id_token": "test"}))
    claims = {"email_verified": True, "nonce": "valid", "sub": "fixture", **invalid}
    monkeypatch.setattr(signup.id_token, "verify_oauth2_token", lambda *a, **kw: claims)
    with pytest.raises(ValueError):
        signup.verify_code("dummy", {"nonce": "valid", "verifier": "dummy"})
