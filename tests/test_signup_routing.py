"""Facebook transport boundary. No real Graph, LLM, owner, or production DB."""
import asyncio
import hashlib
import hmac
import json

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


def test_signed_batch_routes_per_workspace(monkeypatch):
    import main
    from core import signup_store

    mapping = {"101": "org_a", "202": "org_b"}
    owners = {local: fb for fb, local in mapping.items()}
    monkeypatch.setenv("META_APP_SECRET", "test-secret")
    monkeypatch.setattr(signup_store, "resolve_inbound", mapping.get)
    monkeypatch.setattr(signup_store, "resolve_outbound", owners.get)
    monkeypatch.setattr(main, "_safe_webhook_audit", lambda *a, **kw: None)
    monkeypatch.setattr(main.database, "get_page", lambda key: {
        "page_access_token": "token-" + key, "is_active": 1,
    })
    ai, comments, sent, locks = [], [], [], set()

    def claim(key, **kwargs):
        if key in locks:
            return False
        locks.add(key)
        return True

    def process(**kwargs):
        ai.append(kwargs["page_id"])
        return {"reply": kwargs["page_id"]}

    async def on_comment(page_id, change, token):
        comments.append((page_id, token))

    async def post(self, url, headers, json, **kwargs):
        sent.append((url.split("/")[-2], headers["Authorization"], json["message"]["text"]))
        return httpx.Response(200)

    monkeypatch.setattr(main.database, "claim_notification_lock", claim)
    monkeypatch.setattr(main.agent, "process_message", process)
    monkeypatch.setattr(main, "process_meta_comment_event", on_comment)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    def entry(page, recipient):
        return {
            "id": page,
            "messaging": [{
                "sender": {"id": "same"}, "recipient": {"id": recipient},
                "message": {"mid": "same-mid", "text": "hello"},
            }],
            "changes": [{"field": "feed"}] if page == recipient else [],
        }

    payload = json.dumps({"object": "page", "entry": [
        entry("101", "202"), entry("303", "303"), entry("101", "101"), entry("202", "202"),
    ]}).encode()
    signature = hmac.new(b"test-secret", payload, hashlib.sha256).hexdigest()
    client = TestClient(main.app)
    assert client.post("/webhook", content=payload).status_code == 403
    assert client.post("/webhook", content=payload,
                       headers={"X-Hub-Signature-256": "sha256=" + signature}).status_code == 200
    assert ai == ["org_a", "org_b"]
    assert locks == {"meta_mid:org_a:same-mid", "meta_mid:org_b:same-mid"}
    assert comments == [("org_a", "token-org_a"), ("org_b", "token-org_b")]
    assert sent == [("101", "Bearer token-org_a", "org_a"), ("202", "Bearer token-org_b", "org_b")]


def test_disabled_page_and_self_comment_never_dispatch(monkeypatch):
    import main
    import retention_service
    from core import signup_store
    from core.channel_settings import channel_env

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "unrelated")
    monkeypatch.setenv("META_PAGE_ID", "org_a")
    assert not channel_env("org_a", "META_PAGE_ACCESS_TOKEN")
    monkeypatch.setattr(signup_store, "resolve_outbound", lambda key: None)
    monkeypatch.setattr(main.database, "get_page", lambda key: {"page_access_token": "unused"})
    assert not asyncio.run(main.send_meta_message("person", "text", "unused", "org_a"))
    assert not asyncio.run(retention_service.dispatch_channel_message("org_a", "meta_1", "meta", "text"))
    monkeypatch.setattr(signup_store, "resolve_outbound", lambda key: "101")
    monkeypatch.setattr(main.database, "claim_notification_lock", lambda *a, **kw: pytest.fail("self reply"))
    change = {"field": "feed", "value": {
        "item": "comment", "verb": "add", "comment_id": "1", "message": "hi", "from": {"id": "101"},
    }}
    assert asyncio.run(main.process_meta_comment_event("org_a", change, "unused")) is None


@pytest.mark.parametrize("page_id", ["101", "org_a"])
def test_manual_connector_cannot_replace_owned_page(monkeypatch, page_id):
    from core import signup_store
    from routers import copilot_router as router

    monkeypatch.setattr(signup_store, "is_reserved", lambda key: key == "101")
    payload = router.ConnectFacebookPageRequest(offline_manual=True, page_id=page_id)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(router.connect_facebook_page(None, payload, {}))
    assert exc.value.status_code == 409
