"""
Tests for Master Engineering & Competitive Leap:
1. 1-Click Facebook Page Token Inspect, Connect, Webhook Subscribe, and 7-Point Doctor
2. 1-Click Master Bot Bootstrapper (KB + 3 Comment-to-DM + Retention Rule while preserving bank/links)
3. 1-Minute Natural-Language Automation Copilot (Preview=0 DB rows vs Publish=rule+tracked link)
4. Smart Inbox Triage (Top 5 + Meta 24h Window Badge) & 1-Click AI Draft Reply
5. Topic Clustering Insights + Formula-Injection-Safe UTF-8 BOM CSV Export + Multi-Tenant Isolation
6. Vercel Serverless Webhook Dispatch & Scheduler Guard
"""

import json
import os
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import main

client = TestClient(main.app)


def _admin_headers() -> dict:
    resp = client.post(
        "/api/auth/login",
        json={"type": "admin", "password": os.getenv("ADMIN_PASSWORD", "ADMIN2026")},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _setup_two_tenants():
    database.init_db()
    database.save_page(
        page_id="cp_tenant_a",
        name="Copilot Tenant A",
        page_access_token="secret_fb_tok_a",
        knowledge_json=json.dumps({"bank": {"bank_name": "Golomt", "account_number": "111222333"}}),
    )
    database.save_page(page_id="cp_tenant_b", name="Copilot Tenant B", page_access_token="secret_fb_tok_b")
    database.set_client_credentials(page_id="cp_tenant_a", username="cp_user_a", password="Password123!")
    database.set_client_credentials(page_id="cp_tenant_b", username="cp_user_b", password="Password123!")

    tok_a = client.post("/api/auth/login", json={"type": "client", "identifier": "cp_user_a", "password": "Password123!"}).json()["token"]
    tok_b = client.post("/api/auth/login", json={"type": "client", "identifier": "cp_user_b", "password": "Password123!"}).json()["token"]
    return {"Authorization": f"Bearer {tok_a}"}, {"Authorization": f"Bearer {tok_b}"}


def _mock_httpx_response(status_code: int, payload: dict):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    resp.text = json.dumps(payload)
    return resp


def test_meta_inspect_token_and_connect_page_1click():
    admin_hdr = _admin_headers()
    hdr_a, _ = _setup_two_tenants()

    # RBAC: non-admin client cannot inspect tokens or connect FB pages
    unauth = TestClient(main.app).post("/api/meta/inspect-token", json={"access_token": "EAA_FAKE_12345"})
    assert unauth.status_code in (401, 403)
    forbidden = client.post("/api/meta/inspect-token", headers=hdr_a, json={"access_token": "EAA_FAKE_12345"})
    assert forbidden.status_code == 403

    fb_pid = f"fb_{uuid.uuid4().hex[:8]}"
    secret_user_tok = "EAA_SUPER_SECRET_USER_TOKEN_999"
    secret_page_tok = "EAA_SUPER_SECRET_PAGE_TOKEN_777"

    async def fake_get(url, params=None, **kwargs):
        if url.endswith("/me"):
            return _mock_httpx_response(200, {"id": "usr_1", "name": "Owner Name"})
        if url.endswith("/me/accounts"):
            return _mock_httpx_response(
                200,
                {
                    "data": [
                        {
                            "id": fb_pid,
                            "name": "Gerege Live Shop",
                            "category": "Shopping & Retail",
                            "about": "Онлайн худалдаа",
                            "fan_count": 1200,
                            "access_token": secret_page_tok,
                        }
                    ]
                },
            )
        return _mock_httpx_response(404, {"error": {"message": "not found"}})

    async def fake_post(url, params=None, **kwargs):
        if url.endswith(f"/{fb_pid}/subscribed_apps"):
            return _mock_httpx_response(200, {"success": True})
        return _mock_httpx_response(400, {})

    with patch("routers.copilot_router.httpx.AsyncClient") as mock_cls:
        inst = AsyncMock()
        inst.__aenter__.return_value = inst
        inst.get = AsyncMock(side_effect=fake_get)
        inst.post = AsyncMock(side_effect=fake_post)
        mock_cls.return_value = inst

        insp = client.post("/api/meta/inspect-token", headers=admin_hdr, json={"access_token": secret_user_tok})
        assert insp.status_code == 200, insp.text
        insp_data = insp.json()
        assert insp_data["ok"] is True
        assert insp_data["pages"][0]["page_id"] == fb_pid
        assert secret_page_tok not in insp.text
        assert secret_user_tok not in insp.text

        conn = client.post(
            "/api/meta/connect-page",
            headers=admin_hdr,
            json={
                "access_token": secret_user_tok,
                "page_id": fb_pid,
                "category": "shop",
                "subscribe_webhook": True,
                "bootstrap_master_bot": True,
            },
        )
        assert conn.status_code == 200, conn.text
        cdata = conn.json()
        assert cdata["status"] == "connected"
        assert cdata["page_id"] == fb_pid
        assert cdata["webhook_subscribed"] is True
        assert cdata["bootstrap"]["comment_rules_created"] == 3
        assert secret_page_tok not in conn.text
        assert secret_user_tok not in conn.text

    stored = database.get_page(fb_pid)
    assert stored is not None
    assert stored["page_access_token"] == secret_page_tok


def test_copilot_bootstrap_preserves_bank_and_verify_doctor():
    admin_hdr = _admin_headers()
    hdr_a, hdr_b = _setup_two_tenants()

    with patch("routers.copilot_router._generate_with_gemini_json", return_value=None):
        boot = client.post(
            "/api/copilot/bootstrap-master-bot",
            headers=hdr_a,
            json={"category": "cargo", "business_brief": "Эрээн УБ шуурхай карго"},
        )
    assert boot.status_code == 200, boot.text
    bdata = boot.json()
    assert bdata["page_id"] == "cp_tenant_a"
    assert bdata["comment_rules_created"] == 3

    # Existing bank details must be preserved!
    page_after = database.get_page("cp_tenant_a")
    kb = json.loads(page_after["knowledge_json"])
    assert kb["bank"]["account_number"] == "111222333"
    assert len(kb["services"]) >= 2

    # 7-point doctor succeeds for tenant A offline (check_graph=False)
    doc = client.post(
        "/api/meta/verify-connection",
        headers=hdr_a,
        json={"check_graph": False},
    )
    assert doc.status_code == 200, doc.text
    ddata = doc.json()
    assert len(ddata["checks"]) == 7
    assert ddata["ready_score"] >= 70
    assert any(c["key"] == "comment_dry_run" and c["ok"] for c in ddata["checks"])

    # Tenant B cannot run doctor on Tenant A's page
    cross = client.post(
        "/api/meta/verify-connection",
        headers=hdr_b,
        json={"page_id": "cp_tenant_a", "check_graph": False},
    )
    assert cross.status_code == 403

    # Admin can inspect any page
    adm_doc = client.post(
        "/api/meta/verify-connection",
        headers=admin_hdr,
        json={"page_id": "cp_tenant_a", "check_graph": False},
    )
    assert adm_doc.status_code == 200


def test_natural_language_automation_preview_vs_publish_and_triage_insights():
    hdr_a, hdr_b = _setup_two_tenants()
    before_count = len(database.list_comment_automations(page_id="cp_tenant_a", active_only=False))

    # 1. Preview mode must write ZERO DB rows
    with patch("routers.copilot_router._generate_with_gemini_json", return_value=None):
        prev = client.post(
            "/api/copilot/build-automation",
            headers=hdr_a,
            json={
                "prompt": 'Шинэ пост дээр "үнэ", "хэд вэ" гэж бичсэн хүнд үнэ явуулаад утсыг нь асуу https://example.com/shop',
                "auto_publish": False,
            },
        )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["status"] == "preview"
    assert "үнэ" in pdata["draft"]["keyword_pattern"]
    assert pdata["simulation"]["sample_buyer_comment"]
    assert len(database.list_comment_automations(page_id="cp_tenant_a", active_only=False)) == before_count

    # 2. Approved publish writes 1 automation + auto-creates tracked short link
    pub = client.post(
        "/api/copilot/build-automation",
        headers=hdr_a,
        json={
            "prompt": 'Шинэ пост дээр "хямдрал" гэхэд захиалах холбоос илгээ https://example.com/promo',
            "auto_publish": True,
        },
    )
    assert pub.status_code == 200, pub.text
    pub_data = pub.json()
    assert pub_data["status"] == "published"
    assert pub_data["automation"]["page_id"] == "cp_tenant_a"
    assert pub_data["tracked_link"] is not None
    assert len(database.list_comment_automations(page_id="cp_tenant_a", active_only=False)) == before_count + 1

    # 3. Log conversation + formula-like text -> check Triage, Draft Reply, Insights & CSV safety
    database.log_message(sender_id="meta_vip1", channel="facebook/instagram", sender_type="user", content="=1+1 Үнэ хэд вэ? Яаралтай QPay өгөөч", page_id="cp_tenant_a")
    database.set_human_takeover("meta_vip1", True, page_id="cp_tenant_a")

    triage = client.get("/api/copilot/triage-inbox", headers=hdr_a)
    assert triage.status_code == 200, triage.text
    tdata = triage.json()
    assert tdata["total_sessions"] >= 1
    assert tdata["top_priority"][0]["sender_id"] == "meta_vip1"
    assert tdata["top_priority"][0]["meta_window_open"] is True

    draft = client.post(
        "/api/copilot/draft-reply",
        headers=hdr_a,
        json={"sender_id": "meta_vip1"},
    )
    assert draft.status_code == 200
    assert draft.json()["draft_reply"]

    ins = client.get("/api/copilot/insights", headers=hdr_a)
    assert ins.status_code == 200
    assert ins.json()["total_questions_analyzed"] >= 1

    csv_resp = client.get("/api/copilot/insights?format=csv", headers=hdr_a)
    assert csv_resp.status_code == 200
    assert csv_resp.headers["content-type"].startswith("text/csv")
    # Formula injection neutralized with leading single quote
    assert "'=1+1" in csv_resp.text

    # Tenant B does not see Tenant A's sessions or insights
    ins_b = client.get("/api/copilot/insights", headers=hdr_b)
    assert ins_b.status_code == 200
    assert ins_b.json()["total_questions_analyzed"] == 0


def test_admin_meta_webhook_config_dynamic_domain_and_rbac(monkeypatch):
    admin_hdr = _admin_headers()
    hdr_a, _ = _setup_two_tenants()
    monkeypatch.setenv("META_VERIFY_TOKEN", "live_meta_verify_987654")
    monkeypatch.setenv("META_APP_SECRET", "top_secret_app_secret_do_not_leak")
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)

    # 1. Unauthenticated rejected (401/403)
    unauth = TestClient(main.app).get("/api/meta/webhook-config")
    assert unauth.status_code in (401, 403)

    # 2. Non-admin client tenant rejected (403)
    client_resp = client.get("/api/meta/webhook-config", headers=hdr_a)
    assert client_resp.status_code == 403

    # 3. Admin receives dynamic custom domain Callback URL + META_VERIFY_TOKEN, zero secret leaks
    adm = client.get(
        "/api/meta/webhook-config",
        headers={**admin_hdr, "X-Forwarded-Proto": "https", "X-Forwarded-Host": "app.gerege.mn"},
    )
    assert adm.status_code == 200, adm.text
    data = adm.json()
    assert data["callback_url"] == "https://app.gerege.mn/webhook"
    assert data["meta_verify_token"] == "live_meta_verify_987654"
    assert data["meta_verify_token_configured"] is True
    assert data["meta_app_secret_configured"] is True
    assert "top_secret_app_secret_do_not_leak" not in adm.text


def test_strict_meta_webhook_page_id_isolation_and_partner_onboarding(monkeypatch):
    import hashlib
    import hmac

    admin_hdr = _admin_headers()
    monkeypatch.setenv("META_APP_SECRET", "test_isolation_secret_32bytes_ok")

    # 1. Create a brand new isolated partner branch with auto-generated credentials
    create_resp = client.post(
        "/api/pages",
        json={
            "page_id": "9988776655",
            "name": "Isolated Partner Shop",
            "category": "shop",
            "page_access_token": "EAA_partner_secret_token",
            "auto_generate_credentials": True,
            "client_username": "partner_iso",
            "knowledge_json": {"company": {"name": "Isolated Partner Shop", "description": "Test shop"}},
        },
        headers=admin_hdr,
    )
    assert create_resp.status_code == 200, create_resp.text
    body = create_resp.json()
    creds = body.get("generated_credentials")
    assert creds and creds["username"] == "partner_iso"
    assert len(creds["password"]) >= 8

    # 2. Verify client login for partner_iso is strictly scoped to 9988776655 (403 on default branch)
    c_partner = TestClient(main.app)
    lg = c_partner.post(
        "/api/auth/login",
        json={"type": "client", "username": "partner_iso", "password": creds["password"]},
    )
    assert lg.status_code == 200, lg.text
    assert lg.json().get("page_id") == "9988776655"
    assert c_partner.get("/api/sessions?page_id=9988776655").status_code == 200
    assert c_partner.get(f"/api/sessions?page_id={database.DEFAULT_PAGE_ID}").status_code == 403

    # 3. Meta webhook for unregistered page_id (messaging AND feed) must NOT leak to DEFAULT_PAGE_ID
    before_default_sessions = len(database.get_active_sessions(page_id=database.DEFAULT_PAGE_ID))
    for payload in (
        {
            "object": "page",
            "entry": [
                {
                    "id": "unregistered_999999",
                    "messaging": [
                        {
                            "sender": {"id": "user_leak_1"},
                            "recipient": {"id": "unregistered_999999"},
                            "message": {"mid": "m_leak_1", "text": "Үнэ хэд вэ?"},
                        }
                    ],
                }
            ],
        },
        {
            "object": "page",
            "entry": [
                {
                    "id": "",
                    "changes": [
                        {
                            "field": "feed",
                            "value": {"item": "comment", "verb": "add", "comment_id": "c_leak_1", "message": "үнэ"},
                        }
                    ],
                }
            ],
        },
    ):
        raw = json.dumps(payload).encode("utf-8")
        sig = "sha256=" + hmac.new(b"test_isolation_secret_32bytes_ok", raw, hashlib.sha256).hexdigest()
        w = client.post("/webhook", content=raw, headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig})
        assert w.status_code == 200

    after_default_sessions = len(database.get_active_sessions(page_id=database.DEFAULT_PAGE_ID))
    assert after_default_sessions == before_default_sessions


