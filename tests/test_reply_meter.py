import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

import database
from core import reply_meter as meter


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "meter.db"))
    monkeypatch.setenv("REPLY_PLANS_JSON", '{"A":"free","B":"plus"}')
    database.init_db()
    for page in ("A", "B"):
        database.save_page(page, page)
    return dict(page_id="A", sender_id="tg_demo", channel="telegram", text="test")


def test_acceptance_and_handoff(setup, monkeypatch):
    monkeypatch.setitem(meter.LIMITS, "free", 1)

    def generate(**kwargs):
        return {"reply": "ok", "tokens_spent": 10}

    async def send(sent):
        return sent

    for accepted in (False, True):
        result = meter.process(generate, "evt", **setup)
        assert meter.status("A")["used"] == 0
        asyncio.run(meter.deliver(result["_reply_ticket"], send, accepted))
    assert meter.status("A")["warning"] == 100
    assert meter.process(generate, "evt", **setup) == {}
    assert meter.process(generate, "new", **setup)["human_takeover"]
    assert database.is_session_human_takeover("tg_demo", page_id="A")
    assert meter.status("B")["used"] == 0
    assert isinstance(meter.reserve("B", "telegram", "evt", 1), tuple)
    monkeypatch.setattr(meter, "period", lambda: "2100-01")
    assert meter.status("A")["used"] == 0


def test_warning_and_non_ai(setup):
    meter.process(lambda **kw: {"reply": "static"}, "evt", **setup)
    fallback = meter.process(lambda **kw: {"reply": "static", "model": "fallback", "is_custom_key": False},
                             "evt2", **setup)
    assert "_reply_ticket" not in fallback
    with meter.transaction() as cur:
        for i in range(80):
            cur.execute("INSERT INTO reply_meter(page_id,event_hash,period,expires) VALUES (?,?,?,0)",
                        ("A", str(i), meter.period()))
    assert meter.status("A")["warning"] == 80
    for i in range(80, 95):
        meter.finish(meter.reserve("A", "telegram", i, 100), True)
    assert meter.status("A")["warning"] == 95
    assert meter.status("C")["limit"] is None


def test_concurrent_reservation(setup):
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: meter.reserve("A", "telegram", i, 1), range(4)))
    assert results.count("full") == 3
