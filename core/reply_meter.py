"""Opt-in AI reply metering. expires=0 means accepted by the channel."""
import asyncio
import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import database
from core.db_engine import is_postgres
from core.signup_store import transaction

LIMITS = {"free": 100, "plus": 1500, "pro": 6000, "ultra": 15000}


def allocation(page_id):
    from core.subscriptions import entitlement
    active = entitlement(page_id)
    if active:
        return active[0], active[1] or period()
    configured = json.loads(os.getenv("REPLY_PLANS_JSON") or "{}")
    return configured.get(str(page_id), "unmetered"), period()


def plan_for(page_id):
    return allocation(page_id)[0]


def period():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m")


def status(page_id):
    plan, month = allocation(page_id)
    limit = LIMITS.get(plan)
    used = 0
    if limit:
        with transaction() as cur:
            cur.execute("SELECT COUNT(*) FROM reply_meter WHERE page_id=? AND period=? AND expires=0",
                        (page_id, month))
            used = cur.fetchone()[0]
    warning = next((w for w in (100, 95, 80) if limit and used * 100 >= w * limit), 0)
    return dict(plan=plan, month=month if '-' in month else '30 хоног', used=used, limit=limit, warning=warning)


def reserve(page_id, channel, event, limit, cycle=None):
    key = hashlib.sha256(f"{channel}:{event}".encode()).hexdigest()
    month, now = cycle or period(), int(time.time())
    with transaction() as cur:
        # PostgreSQL serializes by page. SQLite takes a write lock at DELETE.
        if is_postgres():
            cur.execute("SELECT page_id FROM pages WHERE page_id=? FOR UPDATE", (page_id,))
            cur.fetchone()
        cur.execute("DELETE FROM reply_meter WHERE page_id=? AND expires>0 AND expires<?", (page_id, now))
        cur.execute("SELECT 1 FROM reply_meter WHERE page_id=? AND event_hash=?", (page_id, key))
        if cur.fetchone():
            return "duplicate"
        cur.execute("SELECT COUNT(*) FROM reply_meter WHERE page_id=? AND period=?", (page_id, month))
        if cur.fetchone()[0] >= limit:
            return "full"
        cur.execute("INSERT INTO reply_meter (page_id,event_hash,period,expires) VALUES (?,?,?,?)",
                    (page_id, key, month, now + 900))
    return page_id, key


def finish(ticket, sent):
    with transaction() as cur:
        sql = "UPDATE reply_meter SET expires=0" if sent else "DELETE FROM reply_meter"
        cur.execute(sql + " WHERE page_id=? AND event_hash=? AND expires>0", ticket)


def process(handler, event, **kwargs):
    page_id = kwargs["page_id"]
    plan, cycle = allocation(page_id)
    limit = LIMITS.get(plan)
    if not limit:
        return handler(**kwargs)
    ticket = reserve(page_id, kwargs["channel"], event if event is not None else uuid.uuid4(), limit, cycle)
    if ticket == "duplicate":
        return {}
    if ticket == "full":
        sender = kwargs["sender_id"]
        database.log_message(sender, kwargs["channel"], "user", kwargs.get("text") or "[Хавсралт]", page_id)
        database.set_human_takeover(sender, True, page_id=page_id)
        return {"human_takeover": True}
    try:
        result = handler(**kwargs)
        ai_response = result.get("tokens_spent") or result.get("is_custom_key") is not None
        if result.get("reply") and result.get("model") != "fallback" and ai_response:
            result["_reply_ticket"] = ticket
            return result
    except Exception:
        finish(ticket, False)
        raise
    finish(ticket, False)
    return result


async def deliver(ticket, send, *args):
    sent = False
    try:
        sent = await send(*args)
        return sent
    finally:
        if ticket:
            await asyncio.to_thread(finish, ticket, sent)
