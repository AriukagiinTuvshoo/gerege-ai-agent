import json
from types import SimpleNamespace

import pytest

import agent
import database


@pytest.mark.parametrize("raw", [None, "", "broken", "[]", {"_integrations": {"n8n": "private"}}])
def test_branch_catalog_never_inherits_main(monkeypatch, raw):
    monkeypatch.setattr(agent.knowledge_base, "get_knowledge_prompt_text", lambda: "main-only")
    page = {"page_id": "1450070161532129", "name": "Аясгалант бэлэг", "knowledge_json": raw}
    prompt = agent.build_system_instruction_for_page(page)
    assert "main-only" not in prompt and "private" not in prompt
    assert page["name"] in prompt


def test_masked_catalog_hides_integration_settings():
    raw = {"company": {"name": "shop"}, "_integrations": {"n8n": {"secret": "private"}}}
    page = database._sanitize_page_secrets({"knowledge_json": json.dumps(raw)})
    assert json.loads(page["knowledge_json"]) == {"company": {"name": "shop"}}
    assert database.public_knowledge('{"_integrations": "private"') == {}


@pytest.fixture
def branch(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "state.db"))
    monkeypatch.setattr(database, "CSV_PATH", str(tmp_path / "state.csv"))
    monkeypatch.setattr(agent.agent, "get_client_for_page", lambda page: (None, False))
    monkeypatch.setattr(agent.sheets_service, "get_page_sheets_lookup_context", lambda *args: "")
    database.init_db()
    page = "1450070161532129"
    database.save_page(page_id=page, name="Аясгалант бэлэг")
    return page


def test_replay_preserves_first_payment_and_unbound_photo_is_pending(monkeypatch, branch):
    inv = database.create_invoice(branch, 9000, sender_id="buyer")
    database.mark_invoice_paid(inv["invoice_id"], provider_payment_id="first", callback_verified=1)
    replay = database.mark_invoice_paid(inv["invoice_id"], provider_payment_id="second")
    assert replay["provider_payment_id"] == "first"
    monkeypatch.setattr(agent.agent, "analyze_receipt_image", lambda *a, **k: {"is_receipt": True, "amount": 9000})
    result = agent.process_message(text="", image_bytes=b"photo", sender_id="buyer", page_id=branch)
    assert result["pending_verification"] and not result["verified_receipt"]


def test_each_turn_binds_tools_to_current_request(monkeypatch, branch):
    def create(model, config):
        def send(payload):
            register = config.tools[0]
            register("Name", "99112233")
            register("Name", "99112233")
            return SimpleNamespace(text="ok")
        return SimpleNamespace(send_message=send)

    fake = SimpleNamespace(chats=SimpleNamespace(create=create))
    monkeypatch.setattr(agent.agent, "get_client_for_page", lambda page: (fake, False))
    monkeypatch.setattr(agent.ai_router, "execute_with_retry", lambda f, **kwargs: f())
    monkeypatch.setattr(agent.ai_router, "call_openai_compatible_fallback", lambda *a: "")
    monkeypatch.setattr(agent.ai_router, "call_anthropic_fallback", lambda *a: "")
    for msg in ("first", "second"):
        result = agent.process_message(text=msg, sender_id="buyer", page_id=branch)
        assert result["registered"]
    assert sorted(r["notes"] for r in database.get_all_registrations(branch)) == ["first", "second"]
