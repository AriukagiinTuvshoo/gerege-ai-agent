import hashlib
import hmac
import json
import os
import sys

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import main
import n8n_bridge

client = TestClient(main.app)


def _setup_branch(page_id: str, name: str, username: str) -> dict:
    database.save_page(
        page_id=page_id,
        name=name,
        category="shop",
        page_access_token=f"tok_{page_id}",
        verify_token="",
        knowledge_json=json.dumps({"company": {"name": name}}, ensure_ascii=False),
        gemini_api_key="",
        monthly_token_limit=100000,
        is_active=1,
    )
    tok = database.create_session(role="client", page_id=page_id, ip_address="127.0.0.1")
    return {"Authorization": f"Bearer {tok}"}


def test_n8n_config_tenant_isolation_encryption_and_ssrf_guard():
    hdr_a = _setup_branch("n8n_branch_a", "Branch Alpha", "n8n_u_a")
    hdr_b = _setup_branch("n8n_branch_b", "Branch Beta", "n8n_u_b")

    # 1. SSRF metadata URL rejected (400)
    bad = client.post(
        "/api/n8n/config",
        json={"page_id": "n8n_branch_a", "n8n_webhook_url": "http://169.254.169.254/latest/meta-data/"},
        headers=hdr_a,
    )
    assert bad.status_code == 400

    # 2. Save valid n8n config for Branch A
    save = client.post(
        "/api/n8n/config",
        json={
            "page_id": "n8n_branch_a",
            "n8n_webhook_url": "https://n8n.example.com/webhook/branch-a",
            "n8n_webhook_secret": "super_secret_n8n_key_999",
            "events": ["order.created", "chat.escalated"],
        },
        headers=hdr_a,
    )
    assert save.status_code == 200, save.text
    sdata = save.json()
    assert sdata["has_n8n_secret"] is True
    assert "super_secret_n8n_key_999" not in save.text

    # 3. Branch A reads back config without plaintext secret
    got = client.get("/api/n8n/config?page_id=n8n_branch_a", headers=hdr_a)
    assert got.status_code == 200
    gdata = got.json()
    assert gdata["n8n_webhook_url"] == "https://n8n.example.com/webhook/branch-a"
    assert gdata["has_n8n_secret"] is True
    assert "super_secret_n8n_key_999" not in got.text

    # 4. Branch B cannot read or overwrite Branch A's n8n config (403)
    assert client.get("/api/n8n/config?page_id=n8n_branch_a", headers=hdr_b).status_code == 403
    assert (
        client.post(
            "/api/n8n/config",
            json={"page_id": "n8n_branch_a", "n8n_webhook_url": "https://evil.example.com/hook"},
            headers=hdr_b,
        ).status_code
        == 403
    )


def test_n8n_test_emitter_signs_canonical_payload(monkeypatch):
    hdr_a = _setup_branch("n8n_branch_sig", "Ayasgalant Test", "n8n_u_sig")
    captured = {}

    async def fake_post(self, url, content=None, headers=None, **kwargs):
        captured["url"] = url
        captured["content"] = content
        captured["headers"] = headers
        return httpx.Response(200, text='{"received":true}')

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    client.post(
        "/api/n8n/config",
        json={
            "page_id": "n8n_branch_sig",
            "n8n_webhook_url": "https://n8n.example.com/webhook/test-sig",
            "n8n_webhook_secret": "my_hmac_secret_123",
        },
        headers=hdr_a,
    )

    resp = client.post(
        "/api/n8n/test",
        json={"page_id": "n8n_branch_sig", "event": "order.created"},
        headers=hdr_a,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["signed"] is True
    assert captured["url"] == "https://n8n.example.com/webhook/test-sig"

    expected_sig = "sha256=" + hmac.new(b"my_hmac_secret_123", captured["content"], hashlib.sha256).hexdigest()
    assert captured["headers"]["X-Gerege-Signature"] == expected_sig
    assert captured["headers"]["X-Gerege-Event"] == "order.created"
    assert captured["headers"]["X-Gerege-Branch-Id"] == "n8n_branch_sig"

    parsed = json.loads(captured["content"].decode("utf-8"))
    assert parsed["branch_id"] == "n8n_branch_sig"
    assert parsed["branch_name"] == "Ayasgalant Test"
    assert parsed["event"] == "order.created"
    assert parsed["data"]["is_test"] is True


def test_inbound_n8n_action_auth_and_strict_branch_isolation(monkeypatch):
    _setup_branch("n8n_act_a", "Action Branch A", "n8n_act_ua")
    _setup_branch("n8n_act_b", "Action Branch B", "n8n_act_ub")
    monkeypatch.setenv("GEREGE_WEBHOOK_SECRET", "global_gerege_n8n_secret_42")

    reg_a = database.save_registration(
        sender_id="meta_u1",
        name="Бат",
        phone="99112233",
        service="Бэлгийн багц",
        channel="facebook/instagram",
        page_id="n8n_act_a",
    )

    # 1. Missing/wrong secret -> 403 fail-closed
    r_unauth = client.post("/api/n8n/action", json={"branch_id": "n8n_act_a", "action": "ping"})
    assert r_unauth.status_code == 403

    # 2. Missing branch_id -> 400
    r_nob = client.post(
        "/api/n8n/action",
        json={"action": "ping"},
        headers={"X-Gerege-Secret": "global_gerege_n8n_secret_42"},
    )
    assert r_nob.status_code == 400

    # 3. Valid ping -> 200
    r_ping = client.post(
        "/api/n8n/action",
        json={"branch_id": "n8n_act_a", "action": "ping"},
        headers={"X-Gerege-Secret": "global_gerege_n8n_secret_42"},
    )
    assert r_ping.status_code == 200
    assert r_ping.json()["branch_id"] == "n8n_act_a"

    # 4. Cross-branch update_order_status (trying to update Branch A's registration via Branch B) -> 404!
    r_cross = client.post(
        "/api/n8n/action",
        json={
            "branch_id": "n8n_act_b",
            "action": "update_order_status",
            "registration_id": reg_a,
            "status": "DELIVERED",
        },
        headers={"X-Gerege-Secret": "global_gerege_n8n_secret_42"},
    )
    assert r_cross.status_code == 404

    # 5. Same-branch update_order_status -> 200!
    r_own = client.post(
        "/api/n8n/action",
        json={
            "branch_id": "n8n_act_a",
            "action": "update_order_status",
            "registration_id": reg_a,
            "status": "CONFIRMED",
            "notes": "n8n synced to Google Sheets",
        },
        headers={"X-Gerege-Secret": "global_gerege_n8n_secret_42"},
    )
    assert r_own.status_code == 200, r_own.text
    assert r_own.json()["status"] == "CONFIRMED"
