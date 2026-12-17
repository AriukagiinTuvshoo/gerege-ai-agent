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


def test_sales_demo_no_branch_data(client):
    res = client.get("/sales/demo")
    assert res.status_code == 200
    assert "Туршилтын горим" in res.text and 'href="/signup"' in res.text
    assert all(x not in res.text for x in (BRANCH, "sentinel", "/api/", "fetch("))
    assert TestClient(main.app).get("/sales/demo").text == res.text


def test_import_preview_compares_only_own_catalog(client):
    previous = {"company":{"phone":"99999999"}, "services":[
        {"name":"Шоколад", "price":"10,000₮"},
        {"name":"Хот доторх хүргэлт", "price":"5,000₮"}]}
    assert client.post("/api/knowledge", json=previous).status_code == 200
    before = database.get_page(BRANCH)["knowledge_json"]
    url = "/api/knowledge/auto-onboard"
    data = {"preview":True, "raw_text":"Шоколад — 15,000₮\n5-аас дээш авбал 12,000₮\nХүргэлт үнэгүй\nБагц — 38,000₮"}
    result = client.post(url, json=data)
    assert result.status_code == 200
    review = result.json()["review"]
    assert (review["added"], review["updated"], review["retained"]) == (1,1,1)
    assert all(term in " ".join(review["warnings"]) for term in ["10,000₮","15,000₮","5,000₮","Яг 5"])
    assert "sentinel" not in result.text
    assert client.post(url, params={"page_id":database.DEFAULT_PAGE_ID}, json=data).status_code == 403
    assert database.get_page(BRANCH)["knowledge_json"] == before


@pytest.mark.parametrize("pid,company,amount", [
    (BRANCH, "Аясгалант бэлэг", 36000), ("cargo-pilot", "Карго", 18000)])
def test_chat_to_confirmed_order(client, monkeypatch, pid, company, amount):
    from unittest.mock import AsyncMock
    import fintech_service as payments
    from onboarding_service import parse_business_post
    post = ("Зурагтай шоколад — 15,000₮\n5-аас дээш авбал 12,000₮\nХүргэлт: 1-2ш 6,000₮ • 3-аас дээш ҮНЭГҮЙ"
            if pid == BRANCH else "Гэрэгэ Карго — Эрээнээс УБ 1 кг 4,500₮")
    database.save_page(pid, company, knowledge_json=json.dumps(parse_business_post(post, company)))
    token = database.create_session(role="client", page_id=pid, ip_address="127.0.0.1")
    api = TestClient(main.app, headers={"Authorization": f"Bearer {token}"})
    monkeypatch.setattr(main.agent.agent, "get_client_for_page", lambda page: (None, False))
    monkeypatch.setattr(database, "sync_to_csv", lambda **kw: "")
    monkeypatch.setattr(main, "notify_manager_telegram", AsyncMock())
    monkeypatch.setattr(payments, "generate_qr_image", lambda *a, **kw: ("data:image/png;base64,AA==", ""))
    database.update_page_qpay_settings(pid, "fixture", "fixture", "fixture", 0)
    monkeypatch.setattr(payments, "get_qpay_token", AsyncMock(return_value="fixture"))
    provider = AsyncMock(return_value={"invoice_id": "provider-id", "qr_text": "fixture"})
    monkeypatch.setattr(payments, "create_qpay_invoice_live", provider)
    question = "Шоколад 2ш хэд вэ?" if pid == BRANCH else "Эрээнээс УБ 4 кг хэд вэ?"
    quote = api.post("/api/chat", json={"message": question, "sender_id": "web_example"})
    assert f"{amount:,}₮" in quote.json()["reply"], quote.text
    result = api.post("/api/chat", json={"message": "Нэр Тест 99000000 захиалъя", "sender_id": "web_example"})
    assert result.json()["registered"], result.text
    lead = result.json()["reg_info"]["id"]
    other = database.save_registration("Test", "", page_id=database.DEFAULT_PAGE_ID)
    url = "/api/fintech/create-invoice"
    assert api.post(url, json={"amount": amount, "lead_id": other}).status_code == 404
    payload = {"lead_id": lead, "amount": amount, "page_id": pid}
    inv = api.post(url, json=payload)
    assert inv.status_code == 200, inv.text
    assert api.post(url, json=payload).status_code == 409
    assert provider.await_count == 1
    invoice = inv.json()["invoice_id"]
    assert database.linked_lead_id(pid, invoice) == lead
    assert database.linked_lead_id(database.DEFAULT_PAGE_ID, invoice) is None
    callback = "/api/fintech/qpay/callback"
    assert api.post(callback, json=[]).status_code == 400
    assert api.post(callback, json={"invoice_id": [1]}).status_code == 400
    check = AsyncMock(return_value={"verified": False})
    monkeypatch.setattr(payments, "check_qpay_payment_live_detailed", check)
    assert api.post(callback, json={"invoice_id": invoice}).status_code == 400
    assert database.get_lead_by_id(lead)["status"] != "verified"
    check.return_value = {"verified": True, "provider_payment_id": "test-reference"}
    for _ in range(2):
        assert api.post(callback, json={"invoice_id": invoice}).text == "SUCCESS"
    assert check.await_count == 2
    assert check.await_args.kwargs["expected_amount"] == amount
    assert database.get_lead_by_id(lead)["status"] == "verified"
    assert len(database.get_all_registrations(pid)) == 1
    assert database.get_lead_by_id(other)["status"] != "verified"
    report = "/api/fintech/funnel?page_id="
    assert api.get(report + database.DEFAULT_PAGE_ID).status_code == 403
    data = api.get(report + pid).json()
    assert data["paid"] == data["invoiced"] == data["leads"] == data["chats"] == 1
    assert data["revenue"] == amount and data["pending"] == 0
