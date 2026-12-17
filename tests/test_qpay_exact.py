import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

import database
import fintech_service as service


@pytest.mark.parametrize("change,total,accepted", [
    ({}, "6000.00", True),
    ({"payment_currency": "USD"}, 6000, False),
    ({"payment_currency": None}, 6000, False),
    ({"payment_status": "FAILED"}, 6000, False),
    ({"payment_id": ""}, 6000, False),
    ({"object_id": "another-invoice"}, 6000, False),
    ({"payment_amount": "5999"}, 6000, False),
    ({"payment_amount": "6000.5"}, 6000, False),
    ({"payment_amount": "6100"}, 6100, False),
    ({"payment_amount": "NaN"}, 6000, False),
    ({}, 5999, False),
])
def test_provider_requires_one_exact_paid_transaction(monkeypatch, change, total, accepted):
    row = {"payment_currency": "MNT", "payment_amount": "6000.00",
           "payment_status": "PAID", "payment_id": " P1 ", **change}
    response = Mock(status_code=200)
    response.json.return_value = {"rows": [row], "paid_amount": total}
    monkeypatch.setattr(service.httpx.AsyncClient, "post", AsyncMock(return_value=response))
    result = asyncio.run(service.check_qpay_payment_live_detailed("test", "provider", 6000))
    assert result["verified"] is accepted
    assert result["provider_payment_id"] == ("P1" if accepted else None)


def test_payment_replay_across_branches_does_not_block_legitimate_retry(tmp_path, monkeypatch):
    import main
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "payment.db"))
    monkeypatch.setattr(database, "sync_to_csv", Mock())
    monkeypatch.setattr(main, "notify_manager_telegram", AsyncMock())
    monkeypatch.setattr(service, "is_production_mode", lambda: True)
    database.init_db()
    for page in ("gift", "cargo"):
        database.save_page(page, page)
        database.create_invoice(page, 6000, invoice_id=page, qpay_invoice_id="provider-" + page)

    def settle(invoice, transaction, verified=1):
        return asyncio.run(service.process_successful_payment(
            invoice, provider_payment_id=transaction, callback_verified=verified))["success"]

    assert not settle("gift", "SIMULATED_1", 0)
    assert not settle("gift", " ")
    assert settle("gift", " P1 ")
    assert settle("gift", "P1")
    assert not settle("cargo", "P1")
    assert database.get_invoice("cargo")["status"] == "PENDING"
    assert settle("cargo", "P2")
    assert main.notify_manager_telegram.await_count == 2


def test_qr_remains_available_across_serverless_instances(tmp_path, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(service, "STATIC_QR_DIR", str(tmp_path / "no-cache"))
    image, url = service.generate_qr_image("test", "invoice")
    assert image.startswith("data:image/png;base64,")
    assert not url and not (tmp_path / "no-cache").exists()


@pytest.mark.parametrize("token,release", [(None, True), ("test", False)])
def test_reservation_release_only_before_provider_request(monkeypatch, token, release):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(service, "is_production_mode", lambda: False)
    monkeypatch.setattr(database, "get_page", lambda page: {
        "qpay_username": "test", "qpay_password": "test", "qpay_invoice_code": "test"})
    monkeypatch.setattr(database, "create_invoice", Mock(side_effect=AssertionError))
    monkeypatch.setattr(service, "get_qpay_token", AsyncMock(return_value=token))
    monkeypatch.setattr(service, "create_qpay_invoice_live", AsyncMock(return_value=None))
    result = asyncio.run(service.create_payment_order("gift", 6000, reserved_invoice_id="reserved"))
    assert not result["success"] and result["safe_to_release"] is release
    assert service.create_qpay_invoice_live.await_count == int(not release)
