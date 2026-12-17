import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import agent
import database
import fintech_service
import main
from onboarding_service import parse_business_post, catalog_reply, merge_catalog

GIFT = ("[🎄](https://static.xx.fbcdn.net/images/emoji.php/a.png) Сайн байна уу, Аясгалант бэлэгт тавтай морил! "
        "🌲 Модтой багц — 25,000₮ 🎉 2-оос дээш авбал хүргэлт ҮНЭГҮЙ 🚚💨 "
        "🍫 Зурагтай шоколад — 15,000₮ 🔥 5-аас дээш авбал 12,000₮ "
        "🚚 Хүргэлт: 1-2ш 6,000₮ • 3-аас дээш ҮНЭГҮЙ "
        "👑 VIP Монита багц — 38,000₮ 🎁 Хүргэлт ҮНЭГҮЙ, 7 төрлийн бэлэг нэг дор! "
        "📞 99000000 📩 Захиалах бол нэр, утас, хаягаа бичээрэй")
CARGO = ("Гэрэгэ Карго — Эрээнээс УБ 1 кг 4,500₮, Бээжингээс УБ 1 кг 7,500₮, "
         "Яаралтай хүргэлт 15,000₮. 10 кг-аас дээш 10% хөнгөлөлттэй. "
         "Цагийн хуваарь 10:00-19:00. Утас: 99000001. Хаяг: УБ төв")


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "pilot.db"))
    monkeypatch.setattr(database, "CSV_PATH", str(tmp_path / "pilot.csv"))
    database.init_db()
    for page in ("gift", "cargo"):
        database.save_page(page, page, knowledge_json=json.dumps({"_integrations": {"private": "sentinel"}}))
    token = database.create_session(role="client", page_id="gift", ip_address="127.0.0.1")
    return TestClient(main.app, headers={"Authorization": f"Bearer {token}"})


def test_gift_price_rules_do_not_become_products():
    draft = parse_business_post(GIFT, "Дэлгүүр")
    assert draft["category"] == "shop"
    assert draft["company"]["phone"] == "99000000"
    assert not draft["company"]["working_hours"] and not draft["company"]["address"]
    assert [i["price"] for i in draft["services"]] == ["25,000₮", "15,000₮", "38,000₮"]
    assert "2-оос" in draft["services"][0]["description"]
    reply = catalog_reply(draft, "Шоколадны үнэ хэд вэ?")
    assert "12,000₮" in reply and "6,000₮" in reply and "38,000₮" not in reply
    assert "3-аас дээш" in reply and "5-аас дээш" in reply
    assert "хаягаа" in draft["faqs"][0]["answer"]


def test_cargo_one_paste_preserves_units_and_contacts():
    draft = parse_business_post(CARGO, "Туршилт")
    assert draft["category"] == "cargo"
    assert draft["company"]["working_hours"] == "10:00-19:00"
    assert draft["company"]["address"] == "УБ төв"
    assert "10%" in draft["company"]["description"]
    assert [r["name"] for r in draft["services"]] == ["Эрээнээс УБ 1 кг", "Бээжингээс УБ 1 кг", "Яаралтай хүргэлт"]
    assert "4,500₮" in catalog_reply(draft, "Тариф хэд вэ?")
    assert "баталгаажуулж чадсангүй" in catalog_reply(draft, "Ачаа хаана байна?")
    assert len(merge_catalog(draft, draft)["services"]) == 3


def test_preview_commit_scope_stale_and_prompt(pilot):
    url = "/api/knowledge/auto-onboard?page_id="
    payload = {"raw_text": GIFT, "preview": True}
    assert pilot.post(url+"cargo", json=payload).status_code == 403
    preview = pilot.post(url+"gift", json=payload)
    assert preview.status_code == 200 and "sentinel" not in preview.text
    assert "services" not in json.loads(database.get_page("gift")["knowledge_json"])
    apply = dict(payload, preview=False, revision=preview.json()["revision"])
    assert pilot.post(url+"gift", json=dict(apply, raw_text=CARGO)).status_code == 409
    result = pilot.post(url+"gift", json=apply)
    assert result.status_code == 200 and "sentinel" not in result.text
    assert pilot.post(url+"gift", json=apply).status_code == 409
    assert "sentinel" in database.get_page("gift")["knowledge_json"]
    prompt = agent.build_system_instruction_for_page(database.get_page("gift"))
    assert "12,000₮" in prompt and "99000000" in prompt and "sentinel" not in prompt
    assert "шоколад" not in agent.build_system_instruction_for_page(database.get_page("cargo"))
    assert pilot.post(url+"gift", json={"raw_text":"a"*12001}).status_code == 400


def test_branch_token_admission(pilot):
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(lambda _: database.reserve_page_tokens("gift", 60000), range(2))) == 1
    assert database.get_page("gift")["tokens_used"] == 60000
    assert database.get_page("cargo")["tokens_used"] == 0


def test_transaction_cannot_pay_two_invoices(pilot):
    first, second = [database.create_invoice("gift", 9000)["invoice_id"] for _ in range(2)]
    opts = dict(provider_payment_id="tx-a", callback_verified=1)
    assert database.mark_invoice_paid(first, **opts)
    assert database.mark_invoice_paid(second, **opts) is None
    assert database.get_invoice(second)["status"] == "PENDING"
    summary = database.get_fintech_summary("gift")
    assert summary["issued_count"] == 0 and summary["paid_count"] == 1
    assert database.get_fintech_summary("cargo")["paid_count"] == 0


def test_posapi_missing_tin_never_issues(pilot, monkeypatch):
    monkeypatch.setenv("EBARIMT_POSAPI_URL", "https://unused.invalid")
    assert not fintech_service.generate_ebarimt(5000)["qr_data"]



def test_sandbox_is_excluded_from_real_activity(pilot, monkeypatch):
    import asyncio
    monkeypatch.setattr(agent.agent, "get_client_for_page", lambda page: (None, False))
    monkeypatch.setattr(agent.ai_router, "call_openai_compatible_fallback", lambda *a: "")
    monkeypatch.setattr(agent.ai_router, "call_anthropic_fallback", lambda *a: "")
    result = pilot.post("/api/chat", json={"sender_id": "sim_preview", "message": "Болд 99000000"})
    assert result.status_code == 200 and result.json()["registered"] is False
    assert not database.get_active_sessions("gift")
    inv = database.create_invoice("gift", 8000)
    paid = asyncio.run(fintech_service.process_successful_payment(inv["invoice_id"], provider_payment_id="SIMULATED_1"))
    assert paid["success"] and not paid["receipt_issued"]
    assert database.get_fintech_summary("gift")["total_revenue"] == 0
    assert database.get_roi_analytics("gift")["bot_messages"] == 0
    assert pilot.get("/api/leads?page_id=gift").json()["total"] == 0


def test_receipt_requires_branch_identity_and_is_issued_once(pilot, monkeypatch):
    import asyncio
    monkeypatch.setenv("EBARIMT_MERCHANT_TIN", "main")
    monkeypatch.setenv("EBARIMT_MERCHANT_TIN_gift", "branch")
    database.update_page_qpay_settings(page_id="gift", username="", password="", invoice_code="", ebarimt_enabled=1)
    calls = []
    def issue(**options):
        calls.append(options["merchant_tin"])
        return {"lottery": "test", "qr_data": "test-qr"}
    monkeypatch.setattr(fintech_service, "generate_ebarimt", issue)
    async def skip(*args, **kwargs):
        pass
    monkeypatch.setattr(main, "notify_manager_telegram", skip)
    inv = database.create_invoice("gift", 7000)
    for _ in range(2):
        result = asyncio.run(fintech_service.process_successful_payment(
            inv["invoice_id"], provider_payment_id="test-123", callback_verified=1))
        assert result["success"]
    assert calls == ["branch"]
    assert database.get_fintech_summary("gift")["issued_count"] == 1


def test_operator_must_supply_amount(pilot):
    assert pilot.post("/api/fintech/create-invoice", json={"page_id":"gift"}).status_code == 400
    assert database.list_invoices("gift") == []


def test_retry_sheet_only_failed_local_registration(pilot, monkeypatch):
    import sheets_sync

    kb = {"_integrations": {"google_sheets": {"enabled": True}}}
    database.save_page("gift", "store", knowledge_json=json.dumps(kb))
    lead = database.save_registration("Test", "00000000", page_id="gift")
    other = database.save_registration("Other", "00000000", page_id="cargo")
    sheets_sync._record_sheets_status("gift", False, 503, row={"registration_id": lead, "amount": 29000})
    sheets_sync._record_sheets_status("gift", True, 200, row={"registration_id": other, "is_test": True})
    calls = []

    async def send(pid, row, channel):
        calls.append((pid, row["id"], row["amount"]))
        sheets_sync._record_sheets_status(pid, True, 200, row={"registration_id": row["id"]})
        return {"delivered": True}

    monkeypatch.setattr(sheets_sync, "append_branch_sheet_row", send)
    path = "/api/sheets-sync/retry/"
    assert pilot.post(f"{path}{other}?page_id=cargo").status_code == 403
    assert pilot.post(f"{path}{other}?page_id=gift").status_code == 404
    assert pilot.post(f"{path}{lead}?page_id=gift").status_code == 200
    assert pilot.post(f"{path}{lead}?page_id=gift").status_code == 404
    assert calls == [("gift", lead, 29000)]
    assert len(database.get_all_registrations("gift")) == 1


def test_explicit_threshold_and_inventory_survive_import():
    draft = parse_business_post("Шоколад — 15,000₮ 🔥 5 болон түүнээс олон авбал 12,000₮", "Шоколад")
    assert len(draft["services"]) == 1
    previous = {"services": [{"name": "Шоколад", "stock": 7, "sku": "c1", "price": "10,000₮"}]}
    row = merge_catalog(previous, draft)["services"][0]
    assert row["stock"] == 7 and row["sku"] == "c1"
    assert row["price"] == "15,000₮" and "12,000₮" in row["description"]
