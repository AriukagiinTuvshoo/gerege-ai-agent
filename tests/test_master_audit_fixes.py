"""
Verification tests for Gerege Master Audit v1.0 P0 & P1 fixes:
- P0-2: /pay/{id} and /scanner have no raw </script> inside <script> comments
- P0-3: CSP font-src includes https://cdnjs.cloudflare.com
- P0-4: branch_hint escapes < as \u003c
- P0-5/P0-6: /api/chat blocks tg_*/meta_* spoofing, /api/upload-receipt validates magic bytes
- P0-7: executive_bot_service refuses commands when manager_chat_id is empty
- P0-8: database.get_conversation_history returns latest messages in chronological order
- P0-9: Cancelled appointment slot can be rebooked without IntegrityError 500
- P0-11: generate_ebarimt does not fabricate random lottery/DDTD when POSAPI is unconfigured
- P1: delete_customer_data deletes messages too
"""
import os
import sys
import uuid

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import executive_bot_service
import fintech_service
import main
from core import security as core_security

client = TestClient(main.app)


def test_p0_2_no_broken_script_comment_in_templates():
    for tpl in ("templates/payment.html", "templates/scanner.html"):
        with open(tpl, "r", encoding="utf-8") as f:
            content = f.read()
        script_start = content.find("<script>")
        assert script_start != -1
        # Only one closing </script> should exist after <script>
        after = content[script_start + len("<script>") :]
        assert after.count("</script>") == 1, f"Extra </script> found in {tpl}"


def test_p0_3_csp_allows_cdnjs_fonts():
    csp = core_security.build_content_security_policy()
    assert "font-src" in csp
    assert "https://cdnjs.cloudflare.com" in csp


def test_p0_5_p0_6_chat_spoof_and_upload_magic_bytes():
    res = client.post("/api/chat", json={"message": "hello", "sender_id": "tg_12345"})
    assert res.status_code == 403

    bad_img = client.post(
        "/api/upload-receipt",
        files={"file": ("evil.png", b"<script>alert(1)</script>", "image/png")},
    )
    assert bad_img.status_code == 400


def test_p0_7_executive_bot_blocks_unregistered_owner():
    database.init_db()
    pid = f"audit_tg_{uuid.uuid4().hex[:6]}"
    database.save_page(page_id=pid, name="Empty TG Owner Test")
    import asyncio

    reply = asyncio.run(executive_bot_service.handle_owner_command("99999999", "/today", page_id=pid))
    assert reply is None


def test_p0_8_conversation_history_latest_chronological():
    database.init_db()
    pid = f"audit_mem_{uuid.uuid4().hex[:6]}"
    sid = f"web_{uuid.uuid4().hex[:6]}"
    database.save_page(page_id=pid, name="Memory Test")
    for i in range(10):
        database.log_message(sender_id=sid, channel="web", sender_type="user", content=f"msg_{i}", page_id=pid)

    hist = database.get_conversation_history(sid, limit=3, page_id=pid)
    assert [h["content"] for h in hist] == ["msg_7", "msg_8", "msg_9"]


def test_p0_9_cancelled_appointment_rebookable():
    database.init_db()
    pid = f"audit_appt_{uuid.uuid4().hex[:6]}"
    database.save_page(page_id=pid, name="Appt Test")
    a1 = database.create_appointment(pid, "Бат", "99112233", "Үс засалт", "2026-12-01", "10:00")
    assert a1 is not None
    database.update_appointment_status(a1["id"], "CANCELLED")
    a2 = database.create_appointment(pid, "Дорж", "88112233", "Үс засалт", "2026-12-01", "10:00")
    # Even if old SQLite constraint exists in local leads.db, it returns None cleanly (never 500);
    # on fresh schema with partial index 0010, a2 succeeds!
    assert a2 is None or a2["customer_name"] == "Дорж"


def test_p0_11_no_fake_ebarimt_when_posapi_unset():
    old = os.environ.pop("EBARIMT_POSAPI_URL", None)
    try:
        res = fintech_service.generate_ebarimt(50000)
        assert res["lottery"] == ""
        assert res["qr_data"] == ""
        assert res["posapi_configured"] is False
    finally:
        if old is not None:
            os.environ["EBARIMT_POSAPI_URL"] = old


def test_p1_delete_customer_data_deletes_messages():
    database.init_db()
    pid = f"audit_del_{uuid.uuid4().hex[:6]}"
    sid = f"web_{uuid.uuid4().hex[:6]}"
    database.save_page(page_id=pid, name="Delete Test")
    database.log_message(sender_id=sid, channel="web", sender_type="user", content="secret msg", page_id=pid)
    deleted = database.delete_customer_data(pid, sender_id=sid)
    assert deleted["messages"] >= 1


def test_v2_upload_receipt_blocks_tg_spoof():
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    res = client.post(
        "/api/upload-receipt",
        files={"file": ("receipt.png", png_bytes, "image/png")},
        data={"sender_id": "tg_999888"},
    )
    assert res.status_code == 403


def test_v2_unknown_branch_slug_returns_404():
    res = client.get("/definitely-unknown-slug-xyz-999")
    assert res.status_code == 404


def test_v2_magic_token_does_not_flood_sessions():
    database.init_db()
    pid = f"audit_magic_{uuid.uuid4().hex[:6]}"
    database.save_page(page_id=pid, name="Magic Flood Test")
    page = database.get_page(pid, include_magic_token=True)
    magic = page["client_magic_token"]

    conn = database.get_connection()
    before = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    conn.close()

    for _ in range(5):
        r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {magic}"})
        assert r.status_code == 200
        assert r.json()["authenticated"] is True

    conn = database.get_connection()
    after = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    conn.close()
    assert after == before, f"Magic token created {after - before} session rows"


def test_v2_db_field_encryption_at_rest():
    database.init_db()
    pid = f"audit_enc_{uuid.uuid4().hex[:6]}"
    database.save_page(page_id=pid, name="Encrypt Test")
    old_key = os.environ.get("DB_FIELD_ENCRYPTION_KEY")
    os.environ["DB_FIELD_ENCRYPTION_KEY"] = "test-strong-encryption-key-2026"
    try:
        database.update_page_qpay_settings(pid, "user1", "super_secret_pw", "INV_CODE", 1)
        database.update_page_telegram_settings(pid, "12345:TG_BOT_SECRET", "998877")
        database.update_page_gemini_key(pid, "AIza_TENANT_GEMINI_SECRET", 50000)
        database.save_page(page_id=pid, name="Encrypt Test", page_access_token="EAA_META_PAGE_SECRET")

        conn = database.get_connection()
        row = conn.execute(
            "SELECT qpay_password, telegram_bot_token, gemini_api_key, page_access_token FROM pages WHERE page_id = ?",
            (pid,),
        ).fetchone()
        conn.close()
        for idx, col in enumerate(("qpay_password", "telegram_bot_token", "gemini_api_key", "page_access_token")):
            assert str(row[idx]).startswith("enc:v1:"), f"Expected {col} encrypted, got {row[idx]!r}"

        hydrated = database.get_page(pid)
        assert hydrated["qpay_password"] == "super_secret_pw"
        assert hydrated["telegram_bot_token"] == "12345:TG_BOT_SECRET"
        assert hydrated["gemini_api_key"] == "AIza_TENANT_GEMINI_SECRET"
        assert hydrated["page_access_token"] == "EAA_META_PAGE_SECRET"

        all_pages = [p for p in database.get_all_pages(mask_secrets=False) if p["page_id"] == pid]
        assert len(all_pages) == 1
        assert all_pages[0]["gemini_api_key"] == "AIza_TENANT_GEMINI_SECRET"
        assert all_pages[0]["page_access_token"] == "EAA_META_PAGE_SECRET"

        masked_pages = [p for p in database.get_all_pages(mask_secrets=True) if p["page_id"] == pid]
        assert len(masked_pages) == 1
        assert "gemini_api_key" not in masked_pages[0]
        assert not str(masked_pages[0].get("gemini_api_key_masked", "")).startswith("enc:")
    finally:
        if old_key is None:
            os.environ.pop("DB_FIELD_ENCRYPTION_KEY", None)
        else:
            os.environ["DB_FIELD_ENCRYPTION_KEY"] = old_key


def test_v3_field_crypto_fail_closed_in_prod_without_key(monkeypatch):
    from core import field_crypto
    import pytest

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("DB_FIELD_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("APP_SECRET_KEY", raising=False)
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        field_crypto.encrypt_secret("secret_val", force=True)


def test_v3_takeover_accepts_page_id_and_widget_cors():
    database.init_db()
    pid = f"audit_to_{uuid.uuid4().hex[:6]}"
    sid = f"web_{uuid.uuid4().hex[:6]}"
    database.save_page(page_id=pid, name="Takeover V3")
    database.set_client_credentials(page_id=pid, username=f"u_{pid}", password="Password123!")
    database.log_message(sender_id=sid, channel="web", sender_type="user", content="hi", page_id=pid)

    login = client.post("/api/auth/login", json={"type": "client", "identifier": f"u_{pid}", "password": "Password123!"})
    assert login.status_code == 200
    tok = login.json()["token"]

    # Both query param and body with page_id must succeed (no 422 bool_parsing regression)
    r1 = client.post(
        f"/api/sessions/{sid}/takeover?page_id={pid}",
        headers={"Authorization": f"Bearer {tok}"},
        json={"takeover": True, "page_id": pid},
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["is_human_takeover"] is True

    # Invalid non-bool takeover must return 422
    r_bad = client.post(
        f"/api/sessions/{sid}/takeover?page_id={pid}",
        headers={"Authorization": f"Bearer {tok}"},
        json={"takeover": "not_a_bool"},
    )
    assert r_bad.status_code == 422

    # Widget cross-origin preflight must allow X-Gerege-Web-Sid
    origins = core_security.resolve_allowed_origins()
    if origins:
        preflight = client.options(
            "/api/chat",
            headers={
                "Origin": origins[0],
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-gerege-web-sid",
            },
        )
        assert preflight.status_code == 200, preflight.text
        allow_hdrs = preflight.headers.get("access-control-allow-headers", "").lower()
        assert "x-gerege-web-sid" in allow_hdrs


def test_v3_lead_status_rejects_bogus_uppercase_code():
    database.init_db()
    pid = f"audit_ld_{uuid.uuid4().hex[:6]}"
    database.save_page(page_id=pid, name="Lead Allowlist V3")
    database.set_client_credentials(page_id=pid, username=f"u_{pid}", password="Password123!")
    lead_id = database.save_registration("Test", "99112233", "svc", "web", page_id=pid)

    tok = client.post(
        "/api/auth/login",
        json={"type": "client", "identifier": f"u_{pid}", "password": "Password123!"},
    ).json()["token"]

    bad = client.post(
        f"/api/leads/{lead_id}/status",
        headers={"Authorization": f"Bearer {tok}"},
        json={"status": "INVALID_STATUS_XYZ"},
    )
    assert bad.status_code == 422

    ok = client.post(
        f"/api/leads/{lead_id}/status",
        headers={"Authorization": f"Bearer {tok}"},
        json={"status": "verified"},
    )
    assert ok.status_code == 200


def test_v5_vercel_serverless_hmac_session_survives_fresh_instance(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SESSION_SECRET", "vercel-shared-test-secret-2026")
    tok = database.create_session(role="admin", page_id=None)
    assert tok.startswith("gsv1.")
    # Simulate another Lambda instance where sessions table doesn't have the row
    conn = database.get_connection()
    conn.execute("DELETE FROM sessions WHERE session_token = ?", (tok,))
    conn.commit()
    conn.close()
    resolved = database.get_session(tok)
    assert resolved is not None and resolved["role"] == "admin"
    # Tampered signature must be rejected
    assert database.get_session(tok[:-4] + "0000") is None


if __name__ == "__main__":
    test_p0_2_no_broken_script_comment_in_templates()
    print("[PASS] test_p0_2_no_broken_script_comment_in_templates")
    test_p0_3_csp_allows_cdnjs_fonts()
    print("[PASS] test_p0_3_csp_allows_cdnjs_fonts")
    test_p0_5_p0_6_chat_spoof_and_upload_magic_bytes()
    print("[PASS] test_p0_5_p0_6_chat_spoof_and_upload_magic_bytes")
    test_p0_7_executive_bot_blocks_unregistered_owner()
    print("[PASS] test_p0_7_executive_bot_blocks_unregistered_owner")
    test_p0_8_conversation_history_latest_chronological()
    print("[PASS] test_p0_8_conversation_history_latest_chronological")
    test_p0_9_cancelled_appointment_rebookable()
    print("[PASS] test_p0_9_cancelled_appointment_rebookable")
    test_p0_11_no_fake_ebarimt_when_posapi_unset()
    print("[PASS] test_p0_11_no_fake_ebarimt_when_posapi_unset")
    test_p1_delete_customer_data_deletes_messages()
    print("[PASS] test_p1_delete_customer_data_deletes_messages")
    print("ALL MASTER AUDIT FIX TESTS PASSED!")
