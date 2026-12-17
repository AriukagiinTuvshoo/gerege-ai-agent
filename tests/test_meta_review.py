import asyncio
import pytest
from fastapi.testclient import TestClient
import main
from routers import facebook_signup as fb


def test_anonymous_public_documents(monkeypatch):
    monkeypatch.setenv("SERVICE_OPERATOR_NAME", "<script>BAD</script>")
    monkeypatch.setenv("PRIVACY_CONTACT_EMAIL", "owner@example.org")
    client = TestClient(main.app)
    for path in ("/data-deletion", "/privacy", "/terms"):
        response = client.get(path)
        assert response.status_code == 200
        assert "mailto:owner@example.org" in response.text
        assert "/data-deletion" in response.text and "<script" not in response.text
    monkeypatch.delenv("PRIVACY_CONTACT_EMAIL")
    result = client.get("/data-deletion")
    assert "mailto:" in result.text and "Бүртгэл устгах" in result.text


@pytest.mark.parametrize("comments", [True, False])
def test_page_metadata_uses_only_authorized_fields(monkeypatch, comments):
    monkeypatch.setenv("SIGNUP_ENCRYPTION_KEY", "fixture" * 6)
    async def graph(client, path, token=None, **kwargs):
        if path == "oauth/access_token":
            return {"access_token": "fixture"}
        if path == "me/permissions":
            permissions = ["pages_show_list", "pages_messaging", "pages_manage_metadata", "pages_read_engagement"]
            if comments:
                permissions += ["pages_read_user_content", "pages_manage_engagement"]
            return {"data": [{"permission": p, "status": "granted"} for p in permissions]}
        assert path == "me/accounts" and "category" in kwargs["fields"]
        return {"data": [{"name": "Demo", "id": "12", "category": "Art", "tasks": ["MANAGE"],
                          "access_token": "fixture"}]}
    monkeypatch.setattr(fb, "_graph", graph)
    pages = asyncio.run(fb._accounts(None, "code"))
    assert pages["12"]["name"] == "Demo · Art"
    assert pages["12"]["feed"] is comments



@pytest.mark.parametrize("host", ["geregechat.com", "www.geregechat.com"])
def test_public_domain_landing_and_owner_entry(monkeypatch, host):
    old = "https://ai-agent-person-liart.vercel.app"
    monkeypatch.setenv("PUBLIC_BASE_URL", old)
    client = TestClient(main.app, base_url=f"https://{host}", follow_redirects=False)
    landing = client.get("/?utm_source=facebook")
    assert landing.status_code == 200
    assert landing.text == client.get("/sales/demo").text
    assert 'href="/data-deletion"' in landing.text and "mailto:" in landing.text
    dashboard = client.get("/dashboard").text
    assert dashboard != landing.text
    assert TestClient(main.app, base_url=old).get("/").text == dashboard
    for path in ("/signup", "/billing", "/api/signup/google/start", "/api/signup/facebook/start"):
        response = client.get(path + "?state=test&code=test")
        assert response.status_code == 303
        assert response.headers["location"] == old + path
        assert response.headers["cache-control"] == "no-store"
    assert client.post("/api/signup/activate", json={"active": True}).status_code == 403


def test_new_owner_origin_after_oauth_cutover(monkeypatch):
    origin = "https://geregechat.com"
    monkeypatch.setenv("PUBLIC_BASE_URL", origin)
    client = TestClient(main.app, base_url=origin, follow_redirects=False)
    assert 'href="/dashboard?tab=knowledge"' in client.get("/signup").text
    for alias in ("www.geregechat.com", "ai-agent-person-liart.vercel.app"):
        response = client.get(f"https://{alias}/signup")
        assert response.headers["location"] == origin + "/signup"
    assert client.get("/api/signup/google/callback").headers["location"] == "/signup?error=google"
