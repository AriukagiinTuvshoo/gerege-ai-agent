import hashlib
import hmac
import json
import os
import sys

import fitz
import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import main

client = TestClient(main.app)


def _setup_branch(page_id: str, name: str) -> dict:
    database.save_page(
        page_id=page_id,
        name=name,
        category="shop",
        page_access_token=f"tok_{page_id}",
        verify_token="",
        knowledge_json=json.dumps({"company": {"name": name}, "services": [], "faqs": []}, ensure_ascii=False),
        gemini_api_key="",
        monthly_token_limit=100000,
        is_active=1,
    )
    tok = database.create_session(role="client", page_id=page_id, ip_address="127.0.0.1")
    return {"Authorization": f"Bearer {tok}"}


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    raw = doc.tobytes()
    doc.close()
    return raw


def test_pdf_catalog_import_extract_merge_isolation_and_scanned_guard():
    hdr_a = _setup_branch("pdf_branch_a", "Ayasgalant Gift Shop")
    hdr_b = _setup_branch("pdf_branch_b", "Other Branch")

    # 1. Valid text PDF extracts cleanly and merges into Branch A ONLY
    pdf_bytes = _make_pdf_bytes(
        "Ayasgalant Gift Catalog 2026\n"
        "VIP Monita Gift Box - 38000 MNT - Free delivery in UB\n"
        "Premium Chocolate Box - 55000 MNT - Same day delivery\n"
        "Phone: 96326123 Working hours: 09:00-21:00"
    )
    resp = client.post(
        "/api/knowledge/import-pdf?page_id=pdf_branch_a",
        files={"file": ("price_list.pdf", pdf_bytes, "application/pdf")},
        data={"page_id": "pdf_branch_a", "auto_train": "true"},
        headers=hdr_a,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["branch_id"] == "pdf_branch_a"
    assert body["pages_read"] == 1
    assert body["chars_extracted"] > 50

    # Verify Branch A has catalog_source_pdf while Branch B is untouched
    kb_a = json.loads(database.get_page("pdf_branch_a")["knowledge_json"])
    kb_b = json.loads(database.get_page("pdf_branch_b")["knowledge_json"])
    assert kb_a.get("catalog_source_pdf", {}).get("filename") == "price_list.pdf"
    assert "catalog_source_pdf" not in kb_b

    # 2. Scanned/blank PDF with no selectable text returns helpful 422
    blank_pdf = _make_pdf_bytes("")
    r_blank = client.post(
        "/api/knowledge/import-pdf?page_id=pdf_branch_a",
        files={"file": ("scanned.pdf", blank_pdf, "application/pdf")},
        data={"page_id": "pdf_branch_a", "auto_train": "true"},
        headers=hdr_a,
    )
    assert r_blank.status_code == 422

    # 3. Cross-tenant PDF upload rejected (403)
    r_cross = client.post(
        "/api/knowledge/import-pdf?page_id=pdf_branch_a",
        files={"file": ("price_list.pdf", pdf_bytes, "application/pdf")},
        data={"page_id": "pdf_branch_a", "auto_train": "true"},
        headers=hdr_b,
    )
    assert r_cross.status_code == 403


def test_per_branch_google_sheets_sync_isolation_and_test_row(monkeypatch):
    hdr_a = _setup_branch("gs_branch_a", "Sheets Branch A")
    hdr_b = _setup_branch("gs_branch_b", "Sheets Branch B")
    captured = {}

    async def fake_post(self, url, content=None, headers=None, **kwargs):
        captured["url"] = url
        captured["content"] = content
        captured["headers"] = headers
        return httpx.Response(200, text='{"ok":true}')

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    # 1. SSRF metadata IP blocked (400)
    bad = client.post(
        "/api/sheets-sync/config",
        json={"page_id": "gs_branch_a", "enabled": True, "webhook_url": "http://169.254.169.254/latest"},
        headers=hdr_a,
    )
    assert bad.status_code == 400

    # 2. Save Google Sheets config for Branch A
    save = client.post(
        "/api/sheets-sync/config",
        json={
            "page_id": "gs_branch_a",
            "enabled": True,
            "sheet_url_or_id": "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz123456/edit#gid=0",
            "tab_name": "Orders",
            "webhook_url": "https://script.google.com/macros/s/AKfycbTest123/exec",
            "webhook_secret": "sheets_top_secret_key",
        },
        headers=hdr_a,
    )
    assert save.status_code == 200, save.text
    sdata = save.json()
    assert sdata["spreadsheet_id"] == "1AbCdEfGhIjKlMnOpQrStUvWxYz123456"
    assert sdata["has_secret"] is True
    assert "sheets_top_secret_key" not in save.text

    # 3. Cross-tenant access denied (403)
    assert client.get("/api/sheets-sync/config?page_id=gs_branch_a", headers=hdr_b).status_code == 403
    assert (
        client.post(
            "/api/sheets-sync/test",
            json={"page_id": "gs_branch_a"},
            headers=hdr_b,
        ).status_code
        == 403
    )

    # 4. Test row append sends clean signed payload and updates live health
    t_resp = client.post("/api/sheets-sync/test", json={"page_id": "gs_branch_a"}, headers=hdr_a)
    assert t_resp.status_code == 200, t_resp.text
    tbody = t_resp.json()
    assert tbody["ok"] is True
    assert tbody["health"]["last_sync_ok"] is True
    expected_sig = "sha256=" + hmac.new(b"sheets_top_secret_key", captured["content"], hashlib.sha256).hexdigest()
    assert captured["headers"]["X-Gerege-Signature"] == expected_sig
    sent_json = json.loads(captured["content"].decode("utf-8"))
    assert sent_json["spreadsheet_id"] == "1AbCdEfGhIjKlMnOpQrStUvWxYz123456"
    assert sent_json["tab_name"] == "Orders"
    assert sent_json["row"]["branch_id"] == "gs_branch_a"


def test_n8n_bridge_run_all_live_test_and_health_tracking(monkeypatch):
    hdr_a = _setup_branch("n8n_v2_branch", "Ayasgalant v2")
    events_seen = []

    async def fake_post(self, url, content=None, headers=None, **kwargs):
        events_seen.append(headers.get("X-Gerege-Event"))
        return httpx.Response(200, text='{"ok":true}')

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    client.post(
        "/api/n8n/config",
        json={
            "page_id": "n8n_v2_branch",
            "enabled": True,
            "n8n_webhook_url": "https://n8n.example.com/webhook/gerege-super-demo",
            "n8n_webhook_secret": "v2_live_secret",
            "features": {"vip_and_cart": True, "urgent_escalation": True, "daily_summary": True},
        },
        headers=hdr_a,
    )

    r = client.post(
        "/api/n8n/test",
        json={"page_id": "n8n_v2_branch", "run_all": True},
        headers=hdr_a,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["passed"] == 3
    assert data["total"] == 3
    assert events_seen == ["order.created", "chat.escalated", "daily.summary"]
    assert data["health"]["last_ok"] is True
