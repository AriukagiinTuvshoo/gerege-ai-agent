"""Read-only Company OS event feed and optional signed outbound delivery."""

import hmac
import json
import os
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import APIRouter, Header, HTTPException, Query

import database

router = APIRouter()
KINDS = {"status", "escalation", "error"}
STATES = {"ok", "degraded", "offline"}


def office_token():
    value = os.getenv("GEREGE_SYNC_TOKEN", "")
    if os.getenv("VERCEL") and not os.getenv("DATABASE_URL"):
        return ""
    return value if len(value) >= 24 and value.isascii() else ""


def publish_office_event(kind, title, summary="", status=""):
    """Persist a redacted event once and optionally relay it after commit."""
    if kind not in KINDS or not isinstance(title, str) or not 0 < len(title) <= 140:
        raise ValueError("invalid Office event")
    if not isinstance(summary, str) or len(summary) > 1200:
        raise ValueError("invalid Office summary")
    if (kind == "status" and status not in STATES) or (kind != "status" and status):
        raise ValueError("invalid Office status")
    event = {"id": "office-" + uuid4().hex, "kind": kind, "title": title, "summary": summary}
    if kind == "status":
        event["status"] = status
    database.record_audit_log("office.event", details=event,
                              resource_type="office_event", resource_id=event["id"])
    relay_office_event(event)
    return event


def relay_office_event(event):
    """Best-effort delivery. The durable feed remains the recovery path."""
    secret = os.getenv("GEREGE_WEBHOOK_SECRET", "")
    destination = os.getenv("GEREGE_OFFICE_RELAY_URL", "")
    parsed = urlsplit(destination)
    if (len(secret) < 24 or parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        return False
    body = json.dumps({"events": [event]}, ensure_ascii=False, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    signature = "sha256=" + hmac.digest(secret.encode(), stamp.encode() + b"\n" + body, "sha256").hex()
    try:
        with httpx.Client(timeout=4, follow_redirects=False, trust_env=False) as client:
            response = client.post(destination, content=body, headers={
                "Content-Type": "application/json", "X-Gerege-Timestamp": stamp,
                "X-Gerege-Signature": signature,
            })
            return response.status_code == 200
    except httpx.HTTPError:
        return False


@router.get("/api/office/events")
def office_events(cursor: str = Query(default=""), authorization: str = Header(default="")):
    secret = office_token()
    supplied = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
    if not secret or not supplied.isascii() or not hmac.compare_digest(supplied, secret):
        raise HTTPException(status_code=401, detail="Office feed unavailable")
    if cursor and (not cursor.isascii() or not cursor.isdecimal() or len(cursor) > 18):
        raise HTTPException(status_code=400, detail="Invalid cursor")
    conn = database.get_connection()
    try:
        rows = conn.execute("""SELECT id,details_json FROM audit_logs
            WHERE action='office.event' AND id>? ORDER BY id LIMIT 50""", (int(cursor or 0),)).fetchall()
        events = []
        for row in rows:
            event = json.loads(row[1])
            events.append(event)
        return {"events": events, "next_cursor": str(rows[-1][0]) if rows else cursor}
    finally:
        conn.close()
