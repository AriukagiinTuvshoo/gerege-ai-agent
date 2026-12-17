import json
import pytest
from fastapi.testclient import TestClient

import database
import main
from core.channel_settings import channel_env


BRANCH = "1450070161532129"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "branch.db"))
    database.init_db()
    database.save_page(page_id=BRANCH, name="Аясгалант бэлэг",
                       knowledge_json=json.dumps({"_integrations": {"private": "sentinel"}}))
    token = database.create_session(role="client", page_id=BRANCH, ip_address="127.0.0.1")
    return TestClient(main.app, headers={"Authorization": f"Bearer {token}"})


def test_channel_defaults_only_for_owner(monkeypatch):
    monkeypatch.setenv("META_PAGE_ID", BRANCH)
    for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_MANAGER_CHAT_ID", "QPAY_PASSWORD", "META_PAGE_ACCESS_TOKEN"):
        monkeypatch.setenv(key, "sentinel")
        assert channel_env("unrelated", key) == ""
        assert channel_env(BRANCH if key.startswith("META") else database.DEFAULT_PAGE_ID, key) == "sentinel"


def test_private_config_survives_catalog_update(client):
    url = "/api/knowledge?page_id=" + BRANCH
    assert "sentinel" not in client.get(url).text
    result = client.post(url, json={"company": {"name": "Updated"}, "_integrations": {"private": "overwrite"}})
    assert result.status_code == 200
    stored = json.loads(database.get_page(BRANCH)["knowledge_json"])
    assert stored["_integrations"] == {"private": "sentinel"}
    assert stored["company"]["name"] == "Updated"
    for path in ("knowledge", "sessions", "leads", "fintech/invoices", "n8n/config",
                 "sheets-sync/config", "automations/comments", "executive/settings"):
        assert client.get("/api/" + path, params={"page_id": database.DEFAULT_PAGE_ID}).status_code == 403, path


def test_invoice_binding_and_no_phantom_delivery(client, monkeypatch):
    inv = database.create_invoice(BRANCH, 10000, qpay_invoice_id="expected")
    res = client.post("/api/fintech/qpay/callback", json={"invoice_id": inv["invoice_id"], "object_id": "different"})
    assert res.status_code == 400 and res.text == "INVOICE_MISMATCH"
    assert database.get_invoice(inv["invoice_id"])["status"] == "PENDING"
    monkeypatch.setenv("META_PAGE_ID", database.DEFAULT_PAGE_ID)
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "sentinel")
    database.log_message("meta_buyer", "facebook", "user", "hello", page_id=BRANCH)
    res = client.post("/api/sessions/meta_buyer/send", json={"message": "reply"})
    assert res.status_code == 502
    assert len(database.get_conversation_history("meta_buyer", page_id=BRANCH)) == 1


def test_branch_pages_do_not_reveal_access_links(client):
    for url in ("/api/pages", "/api/pages/detail?page_id=" + BRANCH):
        response = client.get(url)
        assert response.status_code == 200
        page = response.json()["data"][0] if url == "/api/pages" else response.json()
        assert "client_magic_token" not in page and "verify_token" not in page
        assert page["page_id"] == BRANCH
        assert "sentinel" not in response.text


def test_missing_merchant_never_creates_a_simulated_production_invoice(client, monkeypatch):
    import fintech_service
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("QPAY_USERNAME", "default-only")
    monkeypatch.setenv("QPAY_PASSWORD", "default-only")
    monkeypatch.setenv("QPAY_INVOICE_CODE", "default-only")
    response = client.post("/api/fintech/create-invoice", json={"page_id": BRANCH, "amount": 9000})
    assert response.status_code == 502
    assert fintech_service.create_payment_order_sync(BRANCH, 9000, "test")["success"] is False
    assert not database.list_invoices(page_id=BRANCH)


def test_inactive_branch_does_not_record_chat(client):
    database.save_page(page_id=BRANCH, name="Аясгалант бэлэг", is_active=0)
    result = main.agent.process_message(text="hello", sender_id="test", channel="web", page_id=BRANCH)
    assert not result["registered"] and result["model"] == "unavailable"
    assert not database.get_conversation_history("test", page_id=BRANCH)
