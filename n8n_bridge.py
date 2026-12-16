"""Per-branch n8n Automation Bridge (outbound signed webhooks, toggles, and live health telemetry).

Stores per-branch n8n settings inside `pages.knowledge_json["_integrations"]["n8n"]`
with `webhook_secret` encrypted at rest via `core.field_crypto.encrypt_secret` so
PostgreSQL & SQLite deployments stay zero-drift and tenant-isolated.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

import database
from core.field_crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger("n8n_bridge")

SUPPORTED_EVENTS = (
    "order.created",
    "lead.captured",
    "chat.escalated",
    "daily.summary",
)

DEFAULT_FEATURES = {
    "vip_and_cart": True,
    "urgent_escalation": True,
    "daily_summary": True,
}

EVENT_TO_FEATURE = {
    "order.created": "vip_and_cart",
    "lead.captured": "vip_and_cart",
    "chat.escalated": "urgent_escalation",
    "daily.summary": "daily_summary",
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mask_secret(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if len(s) <= 6:
        return "•" * len(s)
    return f"{s[:3]}••••{s[-3:]}"


def validate_n8n_webhook_url(url: str) -> str:
    """Validate an outbound webhook URL (blocks non-HTTP schemes and cloud metadata IPs)."""
    clean = (url or "").strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Webhook URL нь http:// эсвэл https:// эхлэлтэй хүчинтэй хаяг байх ёстой.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Webhook URL-ийн хост нэр буруу байна.")

    if host in ("169.254.169.254", "metadata.google.internal", "metadata"):
        raise ValueError("Дотоод metadata хаяг руу webhook илгээх хориотой.")
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_link_local or ip_obj.is_multicast:
            raise ValueError("Зөвшөөрөгдөөгүй дотоод IP хаяг байна.")
    except ValueError as exc:
        if "Зөвшөөрөгдөөгүй" in str(exc):
            raise
    return clean


def _parse_kb(page_obj: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not page_obj:
        return {}
    raw = page_obj.get("knowledge_json")
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


def get_branch_n8n_config(page_obj: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Read per-branch n8n config including feature toggles and live health telemetry."""
    kb = _parse_kb(page_obj)
    integrations = kb.get("_integrations") if isinstance(kb.get("_integrations"), dict) else {}
    n8n_cfg = integrations.get("n8n") if isinstance(integrations.get("n8n"), dict) else {}

    webhook_url = str(n8n_cfg.get("webhook_url") or "").strip()
    secret_enc = str(n8n_cfg.get("webhook_secret_enc") or "").strip()
    secret_plain = decrypt_secret(secret_enc) if secret_enc else ""
    events_raw = n8n_cfg.get("events")
    if isinstance(events_raw, list) and events_raw:
        events = [str(e) for e in events_raw if str(e) in SUPPORTED_EVENTS]
    else:
        events = list(SUPPORTED_EVENTS)

    raw_features = n8n_cfg.get("features") if isinstance(n8n_cfg.get("features"), dict) else {}
    features = {
        k: bool(raw_features.get(k, default_val))
        for k, default_val in DEFAULT_FEATURES.items()
    }
    enabled = bool(n8n_cfg.get("enabled", bool(webhook_url)))

    return {
        "enabled": enabled,
        "webhook_url": webhook_url,
        "webhook_secret": secret_plain,
        "has_secret": bool(secret_plain),
        "webhook_secret_masked": _mask_secret(secret_plain),
        "events": events or list(SUPPORTED_EVENTS),
        "features": features,
        "health": {
            "last_triggered_at": str(n8n_cfg.get("last_triggered_at") or ""),
            "last_event": str(n8n_cfg.get("last_event") or ""),
            "last_status_code": int(n8n_cfg.get("last_status_code") or 0),
            "last_ok": n8n_cfg.get("last_ok"),
            "last_error": str(n8n_cfg.get("last_error") or ""),
        },
    }


def save_branch_n8n_config(
    page_id: str,
    webhook_url: Optional[str] = None,
    webhook_secret: Optional[str] = None,
    clear_secret: bool = False,
    events: Optional[List[str]] = None,
    enabled: Optional[bool] = None,
    features: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Persist per-branch n8n webhook URL, toggles, and encrypted secret safely."""
    page_obj = database.get_page(str(page_id))
    if not page_obj:
        raise KeyError(f"'{page_id}' салбар олдсонгүй")

    kb = _parse_kb(page_obj)
    integrations = dict(kb.get("_integrations") or {}) if isinstance(kb.get("_integrations"), dict) else {}
    prev_n8n = dict(integrations.get("n8n") or {}) if isinstance(integrations.get("n8n"), dict) else {}

    clean_url = (
        validate_n8n_webhook_url(webhook_url)
        if webhook_url is not None
        else str(prev_n8n.get("webhook_url") or "")
    )

    if clear_secret:
        secret_enc = ""
    elif webhook_secret is not None and webhook_secret.strip():
        secret_enc = encrypt_secret(webhook_secret.strip())
    else:
        secret_enc = str(prev_n8n.get("webhook_secret_enc") or "")

    prev_features = prev_n8n.get("features") if isinstance(prev_n8n.get("features"), dict) else {}
    merged_features = {
        k: bool((features or {}).get(k, prev_features.get(k, default_val)))
        for k, default_val in DEFAULT_FEATURES.items()
    }

    if isinstance(events, list) and events:
        clean_events = [e for e in events if e in SUPPORTED_EVENTS]
    else:
        # Derive active event list cleanly from feature toggles when events not explicitly passed
        clean_events = [
            ev for ev in SUPPORTED_EVENTS
            if merged_features.get(EVENT_TO_FEATURE.get(ev, ""), True)
        ]

    final_enabled = bool(prev_n8n.get("enabled", bool(clean_url))) if enabled is None else bool(enabled)

    integrations["n8n"] = {
        **prev_n8n,
        "enabled": final_enabled,
        "webhook_url": clean_url,
        "webhook_secret_enc": secret_enc,
        "events": clean_events,
        "features": merged_features,
        "updated_at": _utc_now_iso(),
    }
    kb["_integrations"] = integrations

    database.save_page(
        page_id=str(page_id),
        name=page_obj.get("name", "Page"),
        category=page_obj.get("category", "general"),
        page_access_token=page_obj.get("page_access_token", ""),
        verify_token=page_obj.get("verify_token") or "",
        knowledge_json=json.dumps(kb, ensure_ascii=False, indent=2),
        gemini_api_key=page_obj.get("gemini_api_key", ""),
        monthly_token_limit=page_obj.get("monthly_token_limit", 100000),
        is_active=(0 if page_obj.get("is_active") in (0, False) else 1),
    )

    updated_page = database.get_page(str(page_id))
    return get_branch_n8n_config(updated_page)


def _record_delivery_status(
    page_id: str,
    event: str,
    ok: bool,
    status_code: int,
    error: str = "",
) -> None:
    """Persist last n8n delivery telemetry into the branch's `_integrations.n8n` metadata."""
    try:
        page_obj = database.get_page(str(page_id))
        if not page_obj:
            return
        kb = _parse_kb(page_obj)
        integrations = dict(kb.get("_integrations") or {}) if isinstance(kb.get("_integrations"), dict) else {}
        prev_n8n = dict(integrations.get("n8n") or {}) if isinstance(integrations.get("n8n"), dict) else {}
        prev_n8n.update({
            "last_triggered_at": _utc_now_iso(),
            "last_event": str(event),
            "last_status_code": int(status_code or 0),
            "last_ok": bool(ok),
            "last_error": str(error or "")[:200],
        })
        integrations["n8n"] = prev_n8n
        kb["_integrations"] = integrations
        database.save_page(
            page_id=str(page_id),
            name=page_obj.get("name", "Page"),
            category=page_obj.get("category", "general"),
            page_access_token=page_obj.get("page_access_token", ""),
            verify_token=page_obj.get("verify_token") or "",
            knowledge_json=json.dumps(kb, ensure_ascii=False, indent=2),
            gemini_api_key=page_obj.get("gemini_api_key", ""),
            monthly_token_limit=page_obj.get("monthly_token_limit", 100000),
            is_active=(0 if page_obj.get("is_active") in (0, False) else 1),
        )
    except Exception as exc:
        logger.warning("n8n health telemetry update skipped: %s", type(exc).__name__)


def build_event_payload(
    branch_id: str,
    branch_name: str,
    event: str,
    data: Dict[str, Any],
) -> Dict[str, Any]:
    """Construct the canonical Gerege -> n8n JSON payload."""
    return {
        "event": str(event),
        "branch_id": str(branch_id),
        "branch_name": str(branch_name or branch_id),
        "timestamp": _utc_now_iso(),
        "data": data or {},
    }


def sign_payload(raw_body: bytes, secret: str) -> str:
    """Compute HMAC-SHA256 signature header value for n8n verification."""
    if not secret:
        return ""
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


async def emit_branch_event(
    branch_id: str,
    event: str,
    data: Dict[str, Any],
    *,
    force_url: Optional[str] = None,
    force_secret: Optional[str] = None,
    ignore_event_filter: bool = False,
) -> Dict[str, Any]:
    """Emit a signed JSON webhook event to the target branch's configured n8n webhook URL."""
    page_obj = database.get_page(str(branch_id))
    if not page_obj:
        return {"delivered": False, "skipped": True, "reason": "branch_not_found"}

    cfg = get_branch_n8n_config(page_obj)
    target_url = (force_url if force_url is not None else cfg["webhook_url"]).strip()
    if not target_url:
        return {"delivered": False, "skipped": True, "reason": "no_webhook_url"}

    if not ignore_event_filter:
        if not cfg["enabled"]:
            return {"delivered": False, "skipped": True, "reason": "bridge_disabled"}
        feat_key = EVENT_TO_FEATURE.get(event)
        if feat_key and not cfg["features"].get(feat_key, True):
            return {"delivered": False, "skipped": True, "reason": f"feature_disabled:{feat_key}"}
        if event not in cfg["events"]:
            return {"delivered": False, "skipped": True, "reason": "event_disabled"}

    try:
        target_url = validate_n8n_webhook_url(target_url)
    except ValueError as exc:
        _record_delivery_status(str(branch_id), event, False, 0, str(exc))
        return {"delivered": False, "skipped": False, "error": str(exc)}

    secret = (force_secret if force_secret is not None else cfg["webhook_secret"]).strip()
    payload = build_event_payload(
        branch_id=str(branch_id),
        branch_name=str(page_obj.get("name") or branch_id),
        event=event,
        data=data,
    )
    raw_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "Gerege-AI-n8n-Bridge/1.0",
        "X-Gerege-Event": str(event),
        "X-Gerege-Branch-Id": str(branch_id),
        "X-Gerege-Timestamp": payload["timestamp"],
    }
    if secret:
        headers["X-Gerege-Signature"] = sign_payload(raw_body, secret)

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            res = await client.post(target_url, content=raw_body, headers=headers)
        ok = 200 <= res.status_code < 300
        err_msg = "" if ok else f"HTTP {res.status_code}: {(res.text or '')[:140]}"
        _record_delivery_status(str(branch_id), event, ok, res.status_code, err_msg)
        if not ok:
            logger.warning("n8n webhook %s for branch %s returned HTTP %s", event, branch_id, res.status_code)
        return {
            "delivered": ok,
            "skipped": False,
            "status_code": res.status_code,
            "response_excerpt": (res.text or "")[:240],
            "payload": payload,
            "signed": bool(secret),
        }
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {str(exc)[:180]}"
        _record_delivery_status(str(branch_id), event, False, 0, err_msg)
        logger.warning("n8n webhook %s for branch %s failed: %s", event, branch_id, type(exc).__name__)
        return {
            "delivered": False,
            "skipped": False,
            "status_code": 0,
            "error": err_msg,
            "payload": payload,
            "signed": bool(secret),
        }


def emit_branch_event_sync(branch_id: str, event: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Synchronous best-effort emitter for thread-pool contexts (e.g. agent.py escalation)."""
    page_obj = database.get_page(str(branch_id))
    if not page_obj:
        return {"delivered": False, "skipped": True, "reason": "branch_not_found"}
    cfg = get_branch_n8n_config(page_obj)
    target_url = cfg["webhook_url"]
    feat_key = EVENT_TO_FEATURE.get(event)
    if (
        not target_url
        or not cfg["enabled"]
        or (feat_key and not cfg["features"].get(feat_key, True))
        or event not in cfg["events"]
    ):
        return {"delivered": False, "skipped": True, "reason": "not_configured"}
    try:
        target_url = validate_n8n_webhook_url(target_url)
    except ValueError as exc:
        return {"delivered": False, "skipped": False, "error": str(exc)}

    secret = cfg["webhook_secret"]
    payload = build_event_payload(
        branch_id=str(branch_id),
        branch_name=str(page_obj.get("name") or branch_id),
        event=event,
        data=data,
    )
    raw_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "Gerege-AI-n8n-Bridge/1.0",
        "X-Gerege-Event": str(event),
        "X-Gerege-Branch-Id": str(branch_id),
        "X-Gerege-Timestamp": payload["timestamp"],
    }
    if secret:
        headers["X-Gerege-Signature"] = sign_payload(raw_body, secret)

    try:
        with httpx.Client(timeout=6.0) as client:
            res = client.post(target_url, content=raw_body, headers=headers)
        ok = 200 <= res.status_code < 300
        _record_delivery_status(str(branch_id), event, ok, res.status_code, "" if ok else f"HTTP {res.status_code}")
        return {"delivered": ok, "status_code": res.status_code}
    except Exception as exc:
        _record_delivery_status(str(branch_id), event, False, 0, type(exc).__name__)
        logger.warning("n8n sync webhook %s for branch %s failed: %s", event, branch_id, type(exc).__name__)
        return {"delivered": False, "status_code": 0, "error": type(exc).__name__}


def build_registration_event_data(reg_info: Dict[str, Any], channel: str = "web") -> tuple[str, Dict[str, Any]]:
    """Classify a captured registration as `order.created` or `lead.captured` and sanitize its payload."""
    info = reg_info or {}
    amount = info.get("amount") or info.get("total_amount") or 0
    service_name = str(info.get("service_name") or info.get("product") or info.get("service") or "").strip()
    status = str(info.get("status") or "NEW").strip()
    is_order = bool(amount) or bool(service_name) or status.upper() in ("PAID", "CONFIRMED", "ORDER")
    event_name = "order.created" if is_order else "lead.captured"
    return event_name, {
        "registration_id": info.get("id") or info.get("reg_id"),
        "customer_name": str(info.get("name") or info.get("customer_name") or "").strip(),
        "phone": str(info.get("phone") or "").strip(),
        "service_or_product": service_name,
        "amount": amount,
        "address": str(info.get("address") or "").strip(),
        "notes": str(info.get("notes") or info.get("details") or "").strip(),
        "status": status,
        "channel": str(channel or "web"),
    }
