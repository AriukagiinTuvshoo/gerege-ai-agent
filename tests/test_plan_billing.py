from unittest.mock import AsyncMock
import pytest
from fastapi.testclient import TestClient
import main
import database
from core import subscriptions as sub, signup_store as store, reply_meter
from routers import signup
from fastapi import Response

BASE = "https://billing.example"
URL = "/api/signup/billing"


@pytest.fixture()
def owner(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "test.db"))
    for key, value in dict(PUBLIC_BASE_URL=BASE, SELF_SERVICE_ENABLED="1", SIGNUP_ENCRYPTION_KEY="test"*10,
                           BILLING_ENABLED="1", BILLING_QPAY_USERNAME="test", BILLING_QPAY_PASSWORD="test",
                           BILLING_QPAY_INVOICE_CODE="code", CRON_SECRET="testing").items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sub.qpay, "QPAY_BASE_URL", "https://merchant.qpay.mn/v2")
    monkeypatch.setattr(sub.qpay, "get_qpay_token", AsyncMock(return_value="token"))
    async def provider(token, code, ref, amount, desc, callback):
        assert code == "code" and callback == BASE + URL + "/callback?ref=" + ref
        return dict(invoice_id="qp"+ref, qr_text="synthetic", urls=[dict(link="javascript:bad")])
    monkeypatch.setattr(sub.qpay, "create_qpay_invoice_live", provider)
    monkeypatch.setattr(sub.qpay, "check_qpay_payment_live_detailed", AsyncMock(return_value={}))
    database.init_db()

    def login(name):
        pid = store.create_workspace(name, name, "shop")
        client = TestClient(main.app, base_url=BASE, headers={"Origin": BASE})
        response = Response()
        signup.sign_in(response, pid)
        from http.cookies import SimpleCookie
        cookie = SimpleCookie(response.headers["set-cookie"])
        client.cookies.set("session_token", cookie["session_token"].value)
        return client, pid
    return login


def paid(key="p1", amount=59000):
    sub.qpay.check_qpay_payment_live_detailed.return_value = dict(
        verified=True, provider_payment_id=key, paid_amount=amount, currency="MNT")


def test_owner_verification_duplicate_and_isolation(owner, monkeypatch):
    a, pid = owner("A")
    b, other = owner("B")
    assert TestClient(main.app).get(URL).status_code == 401
    assert a.get("/billing").status_code == 200
    assert a.post(URL+"/issue", json={"plan":"plus","amount":1}).status_code == 422
    assert a.post(URL+"/issue", json={"plan":"plus"}, headers={"Origin":"https://other.example"}).status_code == 403
    invoice = a.post(URL+"/issue", json={"plan":"plus"}).json()["pending"]
    assert invoice["amount"] == 59000 and invoice["qr"].startswith("data:image/png") and not invoice["links"]
    assert a.post(URL+"/issue", json={"plan":"pro"}).status_code == 409
    assert not b.get(URL).json()["pending"]
    callback = URL+"/callback?ref="+invoice["reference"]
    paid(amount=1)
    assert a.post(callback,json={"paid":True}).status_code == 503
    assert reply_meter.plan_for(pid) == "free"
    paid()
    assert a.get(callback).text == "SUCCESS"
    last = a.get(URL).json()["last"]
    assert last["ends"] - last["starts"] == sub.TERM
    assert a.post(callback).text == "SUCCESS" and a.get(URL).json()["last"] == last
    assert a.get(URL).json()["usage"]["limit"] == 1500
    assert b.post(URL+"/refund-request?ref="+last["reference"]).status_code == 404
    assert b.post(URL+"/issue",json={"plan":"plus"}).status_code == 200
    assert b.post(URL+"/check").json()["pending"] and reply_meter.plan_for(other) == "free"
    assert database.get_fintech_summary(pid)["paid_count"] == 0
    assert not database.get_all_registrations(pid)
    monkeypatch.setenv("BILLING_ENABLED","0")
    assert a.get(URL).json()["usage"]["plan"] == "plus"
    assert a.post(URL+"/issue",json={"plan":"plus"}).status_code == 503


def test_auto_invoice_expiry_and_refund(owner, monkeypatch):
    a, pid = owner("test")
    assert a.get(URL+"/renew").status_code == 403
    headers = {"Authorization":"Bearer testing"}
    assert a.post(URL+"/issue",json={"plan":"plus"}).status_code == 200
    paid()
    last = a.post(URL+"/check").json()["last"]
    assert a.post(URL+"/automatic",json={"enabled":True}).json()["last"]["auto_invoice"]
    assert a.get(URL+"/renew",headers=headers).json()["issued"] == 0
    monkeypatch.setattr(sub,"now",lambda:last["ends"]-100)
    assert a.get(URL+"/renew",headers=headers).json()["issued"] == 1
    assert a.get(URL+"/renew",headers=headers).json()["issued"] == 0
    assert a.post(URL+"/automatic",json={"enabled":False}).json()["pending"]["auto_invoice"] == 0
    paid("p2")
    new = a.post(URL+"/check").json()["last"]
    assert new["ends"] == last["ends"]+sub.TERM and not new["auto_invoice"]
    assert a.post(URL+"/refund-request?ref="+new["reference"]).json()["last"]["refund_requested"]
    monkeypatch.setattr(sub,"now",lambda:new["ends"]+1)
    assert reply_meter.plan_for(pid) == "free"


def test_no_merchant_no_checkout(owner, monkeypatch):
    a, pid = owner("test")
    monkeypatch.delenv("BILLING_QPAY_PASSWORD")
    assert not a.get(URL).json()["enabled"]
    assert a.post(URL+"/issue",json={"plan":"plus"}).status_code == 503
    sub.qpay.get_qpay_token.assert_not_awaited()
