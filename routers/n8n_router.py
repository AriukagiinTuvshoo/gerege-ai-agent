"""n8n Automation Bridge Router — Per-Branch Config, Test Emitter & Secure Inbound /api/n8n/action."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import database
from core.channel_settings import channel_env
from core import signup_store
import n8n_bridge
from core import security as core_security

logger = logging.getLogger("n8n_router")
router = APIRouter(tags=["n8n-bridge"])


class N8nConfigUpdate(BaseModel):
    page_id: Optional[str] = None
    enabled: Optional[bool] = None
    n8n_webhook_url: Optional[str] = Field(default=None, max_length=500)
    n8n_webhook_secret: Optional[str] = Field(default=None, max_length=256)
    clear_secret: bool = False
    events: Optional[List[str]] = None
    features: Optional[Dict[str, bool]] = None


class N8nTestRequest(BaseModel):
    page_id: Optional[str] = None
    n8n_webhook_url: Optional[str] = Field(default=None, max_length=500)
    n8n_webhook_secret: Optional[str] = Field(default=None, max_length=256)
    event: str = Field(default="order.created", max_length=64)
    run_all: bool = False


class N8nActionRequest(BaseModel):
    branch_id: Optional[str] = Field(default=None, max_length=128)
    page_id: Optional[str] = Field(default=None, max_length=128)
    action: str = Field(..., min_length=2, max_length=64)
    registration_id: Optional[int] = None
    status: Optional[str] = Field(default=None, max_length=64)
    notes: Optional[str] = Field(default=None, max_length=1000)
    message: Optional[str] = Field(default=None, max_length=2000)
    recipient_id: Optional[str] = Field(default=None, max_length=128)
    chat_id: Optional[str] = Field(default=None, max_length=128)
    date_str: Optional[str] = Field(default=None, max_length=32)
    dispatch: bool = False


def _resolve_public_origin(request: Request) -> str:
    explicit = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if explicit.startswith(("http://", "https://")):
        return explicit
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc or "").split(",")[0].strip()
    return f"{proto}://{host}".rstrip("/") if host else ""


def _extract_inbound_secret(request: Request) -> str:
    for hdr in ("x-gerege-secret", "x-webhook-secret"):
        val = (request.headers.get(hdr) or "").strip()
        if val:
            return val
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


@router.get("/api/n8n/config")
async def get_n8n_config(request: Request, page_id: Optional[str] = None):
    """Per-branch n8n Bridge тохиргоог унших (нууц түлхүүр хэзээ ч ил гарахгүй)."""
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="knowledge:read",
    )
    page_obj = database.get_page(target_page_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{target_page_id}' салбар олдсонгүй.")

    cfg = n8n_bridge.get_branch_n8n_config(page_obj)
    origin = _resolve_public_origin(request)
    return {
        "branch_id": target_page_id,
        "branch_name": page_obj.get("name", target_page_id),
        "enabled": cfg["enabled"],
        "n8n_webhook_url": cfg["webhook_url"],
        "has_n8n_secret": cfg["has_secret"],
        "n8n_webhook_secret_masked": cfg["webhook_secret_masked"],
        "events": cfg["events"],
        "features": cfg["features"],
        "health": cfg["health"],
        "supported_events": list(n8n_bridge.SUPPORTED_EVENTS),
        "inbound_action_url": f"{origin}/api/n8n/action" if origin else "/api/n8n/action",
        "global_secret_configured": bool(os.getenv("GEREGE_WEBHOOK_SECRET", "").strip()),
    }


@router.post("/api/n8n/config")
async def save_n8n_config(payload: N8nConfigUpdate, request: Request):
    """Per-branch n8n Webhook URL, feature toggles болон шифрлэгдсэн нууц түлхүүр хадгалах."""
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=payload.page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="knowledge:write",
    )
    try:
        cfg = n8n_bridge.save_branch_n8n_config(
            page_id=target_page_id,
            webhook_url=payload.n8n_webhook_url,
            webhook_secret=payload.n8n_webhook_secret,
            clear_secret=payload.clear_secret,
            events=payload.events,
            enabled=payload.enabled,
            features=payload.features,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    try:
        database.record_audit_log(
            page_id=target_page_id,
            actor_role="operator",
            actor_id="n8n_config",
            action="n8n.config.updated",
            resource_type="page",
            resource_id=target_page_id,
            details={"enabled": cfg["enabled"], "has_url": bool(cfg["webhook_url"]), "has_secret": cfg["has_secret"], "events": cfg["events"]},
        )
    except Exception as exc:
        logger.warning("n8n config audit skipped: %s", type(exc).__name__)

    return {
        "status": "success",
        "message": "n8n Webhook тохиргоо амжилттай хадгалагдлаа!",
        "branch_id": target_page_id,
        "enabled": cfg["enabled"],
        "n8n_webhook_url": cfg["webhook_url"],
        "has_n8n_secret": cfg["has_secret"],
        "n8n_webhook_secret_masked": cfg["webhook_secret_masked"],
        "events": cfg["events"],
        "features": cfg["features"],
        "health": cfg["health"],
    }


@router.post("/api/n8n/test")
async def test_n8n_webhook(payload: N8nTestRequest, request: Request):
    """Тухайн салбарын n8n Webhook руу гарын үсэгтэй жишээ JSON тест илгээх (single эсвэл run_all)."""
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=payload.page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="knowledge:write",
    )
    page_obj = database.get_page(target_page_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{target_page_id}' салбар олдсонгүй.")

    page_name = str(page_obj.get("name") or target_page_id)

    if payload.run_all:
        suite = [
            (
                "order.created",
                {
                    "is_test": True,
                    "registration_id": 9901,
                    "customer_name": "VIP Тест Харилцагч",
                    "phone": "99001122",
                    "service_or_product": f"{page_name} — VIP Бэлгийн Багц",
                    "amount": 75000,
                    "address": "БЗД 13-р хороолол",
                    "status": "NEW",
                    "channel": "facebook/instagram",
                },
            ),
            (
                "chat.escalated",
                {
                    "is_test": True,
                    "sender_id": "meta_test_escalation",
                    "channel": "facebook/instagram",
                    "last_message": "Оператортой шууд холбогдоё (Live Test)",
                    "reason": "live_test_check",
                },
            ),
            (
                "daily.summary",
                {
                    "is_test": True,
                    **database.get_daily_executive_metrics(page_id=target_page_id),
                },
            ),
        ]
        results = []
        for ev_name, ev_data in suite:
            r = await n8n_bridge.emit_branch_event(
                branch_id=target_page_id,
                event=ev_name,
                data=ev_data,
                force_url=payload.n8n_webhook_url if payload.n8n_webhook_url else None,
                force_secret=payload.n8n_webhook_secret if payload.n8n_webhook_secret else None,
                ignore_event_filter=True,
            )
            results.append({
                "event": ev_name,
                "ok": bool(r.get("delivered")),
                "status_code": r.get("status_code", 0),
                "signed": bool(r.get("signed")),
                "error": r.get("error") or (r.get("reason") if r.get("skipped") else ""),
                "response_excerpt": r.get("response_excerpt", ""),
            })
        refreshed = n8n_bridge.get_branch_n8n_config(database.get_page(target_page_id))
        all_ok = all(item["ok"] for item in results)
        return {
            "ok": all_ok,
            "run_all": True,
            "passed": sum(1 for item in results if item["ok"]),
            "total": len(results),
            "results": results,
            "health": refreshed["health"],
            "payload_sent": results,
        }

    event_name = payload.event if payload.event in n8n_bridge.SUPPORTED_EVENTS else "order.created"
    sample_data = {
        "is_test": True,
        "registration_id": 9999,
        "customer_name": "Тест Харилцагч",
        "phone": "99001122",
        "service_or_product": f"{page_name} — Жишээ Захиалга",
        "amount": 75000,
        "status": "NEW",
        "channel": "facebook/instagram",
    }
    res = await n8n_bridge.emit_branch_event(
        branch_id=target_page_id,
        event=event_name,
        data=sample_data,
        force_url=payload.n8n_webhook_url if payload.n8n_webhook_url else None,
        force_secret=payload.n8n_webhook_secret if payload.n8n_webhook_secret else None,
        ignore_event_filter=True,
    )
    refreshed = n8n_bridge.get_branch_n8n_config(database.get_page(target_page_id))
    return {
        "ok": bool(res.get("delivered")),
        "status_code": res.get("status_code", 0),
        "signed": bool(res.get("signed")),
        "error": res.get("error") or (res.get("reason") if res.get("skipped") else ""),
        "response_excerpt": res.get("response_excerpt", ""),
        "health": refreshed["health"],
        "payload_sent": res.get("payload")
        or n8n_bridge.build_event_payload(
            branch_id=target_page_id,
            branch_name=page_name,
            event=event_name,
            data=sample_data,
        ),
    }


@router.post("/api/n8n/action")
async def inbound_n8n_action(payload: N8nActionRequest, request: Request):
    """Secure inbound action endpoint for n8n workflows (strictly scoped by branch_id)."""
    branch_id = str(payload.branch_id or payload.page_id or "").strip()
    if not branch_id:
        raise HTTPException(status_code=400, detail="branch_id шаардлагатай (салбар тусгаарлалт).")

    page_obj = database.get_page(branch_id)
    if not page_obj or page_obj.get("is_active") in (0, False):
        raise HTTPException(status_code=404, detail=f"'{branch_id}' идэвхтэй салбар олдсонгүй.")

    provided_secret = _extract_inbound_secret(request)
    global_secret = os.getenv("GEREGE_WEBHOOK_SECRET", "").strip()
    branch_cfg = n8n_bridge.get_branch_n8n_config(page_obj)
    branch_secret = branch_cfg["webhook_secret"]

    authorized = False
    if provided_secret and global_secret and core_security.constant_time_equal(provided_secret, global_secret):
        authorized = True
    elif provided_secret and branch_secret and core_security.constant_time_equal(provided_secret, branch_secret):
        authorized = True

    if not authorized:
        raise HTTPException(
            status_code=403,
            detail="GEREGE_WEBHOOK_SECRET буруу эсвэл тохируулагдаагүй байна.",
        )

    action = payload.action.strip().lower()

    if action == "ping":
        return {
            "ok": True,
            "action": "ping",
            "branch_id": branch_id,
            "branch_name": page_obj.get("name", branch_id),
        }

    if action in ("update_order_status", "update_lead_status"):
        if not payload.registration_id or not (payload.status or "").strip():
            raise HTTPException(status_code=400, detail="registration_id болон status шаардлагатай.")
        # Strict branch ownership check — never allow updating another branch's registration!
        lead = database.get_lead_by_id(payload.registration_id)
        if not lead or str(lead.get("page_id")) != branch_id:
            raise HTTPException(
                status_code=404,
                detail=f"#{payload.registration_id} захиалга '{branch_id}' салбарт олдсонгүй.",
            )
        database.update_lead_status(int(payload.registration_id), payload.status.strip(), payload.notes)
        return {
            "ok": True,
            "action": action,
            "branch_id": branch_id,
            "registration_id": int(payload.registration_id),
            "status": payload.status.strip(),
        }

    if action in ("notify_branch", "send_telegram"):
        msg = (payload.message or "").strip()
        if not msg:
            raise HTTPException(status_code=400, detail="message шаардлагатай.")
        bot_token = (page_obj.get("telegram_bot_token") or channel_env(branch_id, "TELEGRAM_BOT_TOKEN")).strip()
        chat_id = (page_obj.get("telegram_manager_chat_id") or channel_env(branch_id, "TELEGRAM_MANAGER_CHAT_ID")).strip()
        if payload.chat_id and payload.chat_id.strip() != chat_id:
            raise HTTPException(status_code=403, detail="Салбарын менежерийн чат зөрж байна.")
        if not bot_token or not chat_id:
            raise HTTPException(status_code=400, detail="Салбарын Telegram бот эсвэл менежерийн chat_id тохируулагдаагүй байна.")
        async with httpx.AsyncClient(timeout=10.0) as client:
            tg_res = await client.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                json={"chat_id": chat_id, "text": msg},
            )
        return {
            "ok": tg_res.status_code == 200,
            "action": action,
            "branch_id": branch_id,
            "status_code": tg_res.status_code,
        }

    if action == "send_messenger":
        msg = (payload.message or "").strip()
        recipient_id = (payload.recipient_id or "").strip()
        if not msg or not recipient_id:
            raise HTTPException(status_code=400, detail="recipient_id болон message шаардлагатай.")
        page_token = (page_obj.get("page_access_token") or "").strip()
        if not database.session_belongs_to_page(f"meta_{recipient_id}", page_id=branch_id):
            raise HTTPException(status_code=404, detail="Энэ салбарын чат олдсонгүй.")
        if not page_token:
            raise HTTPException(status_code=400, detail="Энэ салбарт Facebook Page Token холбогдоогүй байна.")
        destination = signup_store.resolve_outbound(branch_id)
        if not destination:
            raise HTTPException(status_code=409, detail="Facebook холболт идэвхгүй байна.")
        endpoint = destination if destination != branch_id else "me"
        graph_ver = os.getenv("META_GRAPH_API_VERSION", "v22.0")
        async with httpx.AsyncClient(timeout=10.0) as client:
            fb_res = await client.post(
                f"https://graph.facebook.com/{graph_ver}/{endpoint}/messages",
                headers={"Authorization": f"Bearer {page_token}"},
                json={
                    "recipient": {"id": recipient_id},
                    "messaging_type": "RESPONSE",
                    "message": {"text": msg},
                },
            )
        return {
            "ok": fb_res.status_code == 200,
            "action": action,
            "branch_id": branch_id,
            "status_code": fb_res.status_code,
        }

    if action == "emit_daily_summary":
        metrics = database.get_daily_executive_metrics(page_id=branch_id, date_str=payload.date_str)
        delivery = None
        if payload.dispatch:
            delivery = await n8n_bridge.emit_branch_event(
                branch_id=branch_id,
                event="daily.summary",
                data=metrics,
            )
        return {
            "ok": True,
            "action": action,
            "branch_id": branch_id,
            "branch_name": page_obj.get("name", branch_id),
            "metrics": metrics,
            "dispatched": bool(delivery and delivery.get("delivered")),
        }

    raise HTTPException(
        status_code=400,
        detail=f"Дэмжигдээгүй action: '{action}'. Боломжит: ping, update_order_status, update_lead_status, notify_branch, send_messenger, emit_daily_summary",
    )
