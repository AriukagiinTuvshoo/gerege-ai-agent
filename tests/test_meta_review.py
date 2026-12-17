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
