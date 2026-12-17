import httpx
import pytest

import n8n_bridge as bridge
import sheets_sync


def test_reject_private_destinations(monkeypatch):
    for url in ("https://localhost", "https://127.0.0.1", "http://example.com", "https://a:b@example.com"):
        with pytest.raises(ValueError):
            bridge.validate_n8n_webhook_url(url)
    request = httpx.Request("POST", "https://example.com/hook")
    addresses = [(2, "8.8.8.8"), (2, "10.0.0.1")]
    monkeypatch.setattr(bridge.outbound_http, "resolve_host", lambda *_: addresses)
    with pytest.raises(ValueError):
        bridge._pin_request(request)
    addresses.pop()
    bridge._pin_request(request)
    assert request.url.host == "8.8.8.8"
    assert request.headers["Host"] == request.extensions["sni_hostname"] == "example.com"


def test_delivery_signals():
    for code in (200, 403):
        result = bridge.delivery_error(httpx.Response(code, json={"ok": False, "error": "sensitive"}))
        assert result and "sensitive" not in result
    assert "sensitive" not in bridge.safe_error("HTTP 400: sensitive")
    assert not bridge.get_branch_n8n_config({"knowledge_json": {"_integrations": {"n8n": {"events": []}}}})["events"]


def test_idempotency_scope():
    def key(branch, event):
        headers = {}
        bridge.set_delivery_key(headers, branch, event, {"registration_id": 123})
        return headers["Idempotency-Key"]

    assert key("A", "order.created") == key("A", "order.created")
    assert key("A", "order.created") != key("B", "order.created")
    assert key("A", "order.created") != key("A", "sheets.append")


def test_sheet_identity():
    assert sheets_sync.valid_tab("Захиалга")
    assert not sheets_sync.valid_tab("Sheet\nName")
    assert not sheets_sync.extract_spreadsheet_id("https://example.com/spreadsheets/d/" + "a" * 30)
    assert sheets_sync.extract_spreadsheet_id("a" * 30) == "a" * 30
