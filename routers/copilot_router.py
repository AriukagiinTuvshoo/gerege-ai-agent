"""
1-Click Facebook Page Master Bot Wizard, Natural-Language AI Copilot Automation Builder,
Smart Inbox Triage (with Meta 24h Window Check), and Topic/Content Insights Router.

Surpasses manual flow builders with zero SSRF surface (fixed Graph v19.0 host),
strict multi-tenant RBAC isolation, redacted diagnostics, and deterministic MN fallbacks.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

import agent
import database
from core import signup_store
from core import ai_readiness, security as core_security

logger = logging.getLogger("routers.copilot")

router = APIRouter(tags=["AI Copilot & Facebook Page Wizard"])

_GRAPH_BASE = "https://graph.facebook.com/v19.0"

_INDUSTRY_PRESETS: Dict[str, Dict[str, Any]] = {
    "cargo": {
        "desc": "Хятад болон гадаад улсаас бараа ачаа тээвэрлэлт, баркод хяналт, УБ хүргэлтийн үйлчилгээ.",
        "services": [
            {"name": "Энгийн карго тээвэр", "price": "3,500₮ / кг", "description": "Эрээн → УБ 3–5 хоногт бууна"},
            {"name": "Эзэлхүүнт болон эмзэг ачаа", "price": "Тусгай тариф", "description": "Модон хайрцаг хамгаалалттай тээвэр"},
            {"name": "УБ хотын хүргэлт", "price": "6,000₮", "description": "УБ дотор хаягаар хүргэнэ"},
        ],
        "faqs": [
            {"question": "Ачаа ирсэн эсэхийг яаж шалгах вэ?", "answer": "Та барааны код эсвэл утасны дугаараа бичвэл манай AI систем агуулахын сангаас шууд шалгаж өгнө."},
            {"question": "Хаанаас очиж авах вэ?", "answer": "Ачаа УБ агуулахад бууснаас хойш QR / баркодоор хурдан олгоно."},
        ],
        "comment_rules": [
            ("Ачаа / Тариф лавлах", "үнэ, тариф, хэд, кг, cargo, карго", "Чат руу карго тээврийн тариф болон ачаа шалгах заавар илгээлээ! 📦", "Сайн байна уу? {brand}-ийн тээврийн тариф болон ачааны код шалгах зааврыг илгээлээ. Та ачааны кодоо эсвэл утасны дугаараа бичиж шууд шалгаарай!"),
            ("Захиалга ба Эрээн хаяг", "хаяг, эрээн, захиал, утас, бүртгүүл", "Эрээний хаяг болон холбогдох заавар чат руу очлоо ✅", "Манай {brand}-д тавтай морилно уу! Та нэр болон утасны дугаараа үлдээвэл Эрээний агуулахын хаяг, хүлээн авах зааврыг шууд өгье."),
            ("Төлбөр ба QPay", "төлбөр, qpay, данс, шилжүүл", "QPay төлбөрийн шуурхай заавар чатаар очлоо 💳", "Та 'QPay төлбөр төлье' гэж бичээд банкны аппаараа 1 секундэд баталгаажуулан төлөх боломжтой."),
        ],
    },
    "shop": {
        "desc": "Онлайн худалдаа, бэлэн бараа, захиалга болон УБ/орон нутгийн шуурхай хүргэлт.",
        "services": [
            {"name": "Бэлэн барааны захиалга", "price": "Каталогоос", "description": "Өдөртөө баталгаажиж гарна"},
            {"name": "Хот доторх хүргэлт", "price": "5,000₮", "description": "24 цагийн дотор хүргэлттэй"},
            {"name": "Орон нутгийн унаанд тавих", "price": "Тээврийн хөлсөөр", "description": "21 аймагт явуулна"},
        ],
        "faqs": [
            {"question": "Бэлэн байгаа юу, хэрхэн захиалах вэ?", "answer": "Та сонирхсон барааны нэр болон утасны дугаар, хаягаа үлдээвэл захиалгыг шууд баталгаажуулна."},
            {"question": "Төлбөр яаж төлөх вэ?", "answer": "QPay-ээр банкны апп шууд нээгдэж баталгаажна эсвэл дансаар шилжүүлнэ."},
        ],
        "comment_rules": [
            ("Үнэ ба Бэлэн бараа", "үнэ, хэд, бэлэн, price, размер, өнгө", "Чат руу үнэ болон бэлэн үлдэгдлийн мэдээлэл илгээлээ! ✨", "Сайн байна уу? {brand}-ийн барааны үнэ, хэмжээ болон бэлэн үлдэгдлийн мэдээллийг илгээлээ. Танд аль загвар сонирхолтой байна вэ?"),
            ("Шуурхай захиалга", "авъя, захиал, хүргэлт, авмаар, order", "Захиалгын бүртгэлийн мессеж чат руу илгээлээ 🛍️", "Баярлалаа! Захиалгаа баталгаажуулахын тулд хүргэлтийн хаяг болон утасны дугаараа бичээд илгээгээрэй."),
            ("Хүргэлт ба QPay", "хаяг, хүргэлт, qpay, данс", "Хүргэлт ба төлбөрийн заавар чатаар очлоо 🚚", "УБ хотод 24 цагийн дотор хүргэнэ. Төлбөрийг QPay холбоосоор 1 товшилтоор төлөх боломжтой."),
        ],
    },
    "salon": {
        "desc": "Гоо сайхан, үсчин, маникюр болон цаг захиалгын мэргэжлийн салон.",
        "services": [
            {"name": "Үндсэн үйлчилгээ", "price": "50,000₮-с", "description": "Мэргэжлийн зөвлөгөө орно"},
            {"name": "VIP багц үйлчилгээ", "price": "120,000₮", "description": "Урьдчилсан цаг захиалгатай"},
        ],
        "faqs": [
            {"question": "Хэрхэн цаг захиалах вэ?", "answer": "Та хүссэн өдөр, цаг болон утасны дугаараа бичвэл систем хуанли дээр давхцуулахгүй шууд баталгаажуулна."},
        ],
        "comment_rules": [
            ("Үнэ & Багц лавлах", "үнэ, хэд, багц, үйлчилгээ", "Үйлчилгээний үнийн мэдээллийг чат руу илгээлээ 💅", "Сайн байна уу? {brand}-ийн үйлчилгээний үнэ тарифыг илгээлээ. Та ямар үйлчилгээнд цаг захиалах вэ?"),
            ("Цаг захиалга авах", "цаг, захиал, сул, хэзээ, өнөөдөр, маргааш", "Цаг захиалгын сул хуваарь чат руу илгээлээ 📅", "Та хүссэн өдөр, цаг болон утасны дугаараа бичээд үлдээгээрэй — бид шууд цаг баталгаажуулъя!"),
            ("Салбарын хаяг", "хаяг, байршил, утас, цагийн хуваарь", "Салбарын байршил, цагийн хуваарь чат руу очлоо 📍", "Манай хаяг, байршлын мэдээллийг илгээлээ. Танд өөр тодруулах зүйл байвал дуртайяа хариулъя."),
        ],
    },
    "clinic": {
        "desc": "Эмнэлэг, оношилгоо, шүд болон эрүүл мэндийн зөвлөгөө, цаг захиалга.",
        "services": [
            {"name": "Эмчийн анхан шатны үзлэг", "price": "40,000₮", "description": "Нарийн мэргэжлийн эмчийн зөвлөгөө"},
            {"name": "Шинжилгээ ба оношилгоо", "price": "Багцаар", "description": "Урьдчилан цаг товлоно"},
        ],
        "faqs": [
            {"question": "Эмчийн үзлэгт яаж цаг авах вэ?", "answer": "Нэр, утасны дугаар болон үзүүлэх өдрөө бичээд илгээгээрэй."},
        ],
        "comment_rules": [
            ("Үзлэгийн үнэ тариф", "үнэ, төлбөр, үзлэг, хэд, даатгал", "Үзлэг, оношилгооны үнийн мэдээлэл чат руу очлоо 🩺", "Сайн байна уу? {brand}-ийн үзлэг оношилгооны мэдээллийг илгээлээ. Танд ямар чиглэлийн эмчийн зөвлөгөө хэрэгтэй вэ?"),
            ("Үзлэгийн цаг товлох", "цаг, үзлэг, захиал, эмч, сул", "Цаг товлох заавар чат руу илгээлээ 📅", "Эмчийн цаг товлохын тулд та нэр, утасны дугаар болон ирэх боломжтой өдрөө бичнэ үү."),
            ("Эмнэлгийн хаяг", "хаяг, байршил, ажиллах цаг", "Эмнэлгийн хаяг, ажиллах цагийн хуваарь очлоо 📍", "Манай салбарын байршил болон цагийн хуваарийг илгээлээ. Эрүүл энхийг хүсье!"),
        ],
    },
}


def _preset_for_category(category: str, name: str, brief: str) -> Dict[str, Any]:
    cat_key = (category or "general").strip().lower()
    base = _INDUSTRY_PRESETS.get(cat_key) or {
        "desc": brief or f"{name} — харилцагчийн шуурхай үйлчилгээ, бүртгэл ба төлбөрийн автомат туслах.",
        "services": [
            {"name": "Үндсэн багц / Үйлчилгээ", "price": "Үнийн саналаар", "description": brief or "Байгууллагын үндсэн үйлчилгээ"},
            {"name": "VIP / Багцын захиалга", "price": "Тусгай нөхцөлтэй", "description": "Онлайн захиалга & QPay баталгаажуулалт"},
        ],
        "faqs": [
            {"question": "Хэрхэн захиалга өгөх вэ?", "answer": "Нэр болон утасны дугаараа үлдээхэд манай AI зөвлөх шууд бүртгэж баталгаажуулна."},
            {"question": "Төлбөр төлөх боломжууд юу вэ?", "answer": "QPay 1-товшилтоор эсвэл шилжүүлгээр шууд төлөх боломжтой."},
        ],
        "comment_rules": [
            ("Үнэ & Мэдээлэл авах", "үнэ, хэд, тариф, мэдээлэл, price, info", "Танд дэлгэрэнгүй мэдээллийг чат руу илгээлээ! ✅", "Сайн байна уу? {brand}-д тавтай морилно уу! Сонирхсон үйлчилгээний дэлгэрэнгүйг илгээлээ. Танд өөр асуулт байна уу?"),
            ("Захиалга & Бүртгэл", "авъя, захиал, бүртгүүл, цаг, сонирхож", "Бүртгэлийн заавар чат руу илгээлээ 🚀", "Баярлалаа! Захиалга эсвэл бүртгэлээ баталгаажуулахын тулд нэр болон утасны дугаараа бичээд үлдээгээрэй."),
            ("Төлбөр & Холбогдох", "qpay, данс, төлбөр, хаяг, утас", "Төлбөр болон холбогдох мэдээлэл чатаар очлоо 💳", "Манай QPay шуурхай холбоос болон салбарын мэдээллийг илгээлээ. Хүсвэл 'QPay төлбөр төлье' гэж бичнэ үү."),
        ],
    }
    return base


def _safe_csv_cell(val: Any) -> str:
    """Neutralize CSV/Excel formula injection (=, +, -, @, tab, cr)."""
    s = str(val if val is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _validate_safe_url(url: str, *, required: bool = False) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        if required:
            raise HTTPException(status_code=400, detail="CTA холбоос (URL) шаардлагатай")
        return ""
    lowered = cleaned.lower()
    if lowered.startswith("//"):
        raise HTTPException(status_code=400, detail="Аюултай эсвэл буруу URL формат байна")
    if not (lowered.startswith("https://") or lowered.startswith("http://") or cleaned.startswith("/")):
        raise HTTPException(status_code=400, detail="URL нь https://, http:// эсвэл / -ээр эхлэх ёстой")
    return cleaned


def _parse_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def _generate_with_gemini_json(page_data: Optional[Dict[str, Any]], prompt_text: str) -> Optional[Dict[str, Any]]:
    """Use Gemini if available & configured; fail silently to deterministic fallback without raising."""
    try:
        client, _ = agent.agent.get_client_for_page(page_data)
        if not client:
            return None
        resp = client.models.generate_content(
            model=agent.agent.model_name,
            contents=prompt_text,
        )
        txt = getattr(resp, "text", None) or ""
        return _parse_json_object(txt)
    except Exception as exc:
        logger.info("Gemini structured generation fell back to deterministic builder: %s", ai_readiness.redacted(exc))
        return None


def _parse_utc_timestamp(ts_str: Any) -> Optional[datetime]:
    raw = str(ts_str or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return datetime.strptime(raw[:26], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def bootstrap_master_bot_for_page(
    *,
    page_id: str,
    business_name: str,
    category: str = "general",
    business_brief: str = "",
) -> Dict[str, Any]:
    """Populate rich Mongolian KB + 3 Comment-to-DM rules + Retention rule for a tenant page."""
    page_obj = database.get_page(page_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{page_id}' хуудас олдсонгүй")

    preset = _preset_for_category(category, business_name, business_brief)
    existing_kb: Dict[str, Any] = {}
    if page_obj.get("knowledge_json"):
        try:
            loaded = json.loads(page_obj["knowledge_json"])
            if isinstance(loaded, dict):
                existing_kb = loaded
        except Exception:
            existing_kb = {}

    kb_desc = (business_brief or "").strip() or preset["desc"]
    ai_kb = None
    if business_brief.strip():
        ai_kb = _generate_with_gemini_json(
            page_obj,
            f"""Чи бол Монгол бизнесийн AI чатботын зөвлөх. "{business_name}" ({category}) байгууллагын доорх товч танилцуулгад тулгуурлан 3-4 үйлчилгээ, 4-5 түгээмэл асуулттай зөвхөн JSON формат буцаа:
Танилцуулга: {business_brief}
JSON бүтэц:
{{"description":"1-2 өгүүлбэр цэвэр монгол танилцуулга","services":[{{"name":"...","price":"...","description":"..."}}],"faqs":[{{"question":"...","answer":"..."}}]}}""",
        )

    raw_services = ai_kb.get("services") if ai_kb and isinstance(ai_kb.get("services"), list) else []
    services = raw_services if len(raw_services) >= 2 else (raw_services + preset["services"])
    raw_faqs = ai_kb.get("faqs") if ai_kb and isinstance(ai_kb.get("faqs"), list) else []
    faqs = raw_faqs if len(raw_faqs) >= 2 else (raw_faqs + preset["faqs"])
    final_desc = (ai_kb.get("description") if ai_kb and isinstance(ai_kb.get("description"), str) and ai_kb.get("description").strip() else kb_desc)

    merged_kb = {
        **existing_kb,
        "company": {
            **(existing_kb.get("company") if isinstance(existing_kb.get("company"), dict) else {}),
            "name": business_name,
            "description": final_desc,
        },
        "services": services[:8],
        "faqs": faqs[:8],
        "bank": existing_kb.get("bank") if isinstance(existing_kb.get("bank"), dict) else {},
        "links": existing_kb.get("links") if isinstance(existing_kb.get("links"), dict) else {},
    }

    database.save_page(
        page_id=page_id,
        name=business_name or page_obj.get("name", "Салбар"),
        category=category or page_obj.get("category", "general"),
        page_access_token=page_obj.get("page_access_token") or "",
        verify_token=page_obj.get("verify_token") or "",
        knowledge_json=json.dumps(merged_kb, ensure_ascii=False, indent=2),
        gemini_api_key=page_obj.get("gemini_api_key") or "",
        monthly_token_limit=page_obj.get("monthly_token_limit") or 100000,
        is_active=0 if page_obj.get("is_active") in (0, False) else 1,
    )

    existing_rules = database.list_comment_automations(page_id=page_id, active_only=False)
    existing_names = {str(r.get("name") or "").strip().lower() for r in existing_rules}
    created_rules: List[Dict[str, Any]] = []

    for r_name, r_kw, r_pub, r_dm in preset["comment_rules"]:
        if r_name.lower() in existing_names:
            continue
        created = database.create_comment_automation(
            page_id=page_id,
            name=r_name,
            keyword_pattern=r_kw,
            post_id="*",
            public_reply_text=r_pub,
            dm_message_text=r_dm.format(brand=business_name),
            cta_button_text="",
            cta_url="",
            is_active=1,
        )
        created_rules.append(created)

    database.update_automated_rule(
        page_id=page_id,
        rule_type="abandoned_chat",
        delay_hours=2,
        message_template=f"Сайн байна уу? {business_name}-ээс танд тусламж хэрэгтэй юу? Сонирхсон үйлчилгээ, үнэ тарифаа бидэнд бичээрэй 😊",
        is_active=True,
    )

    agent.reset_sessions(page_id)
    return {
        "page_id": page_id,
        "services_count": len(merged_kb["services"]),
        "faqs_count": len(merged_kb["faqs"]),
        "comment_rules_created": len(created_rules),
        "total_comment_rules": len(existing_rules) + len(created_rules),
        "retention_rule_ready": True,
    }


# ==================== PYDANTIC SCHEMAS ====================
class TokenInspectRequest(BaseModel):
    access_token: str = Field(..., min_length=5, max_length=2048)


class ConnectFacebookPageRequest(BaseModel):
    access_token: str = ""
    page_id: Optional[str] = None
    name: Optional[str] = None
    category: str = "general"
    business_brief: str = ""
    subscribe_webhook: bool = True
    bootstrap_master_bot: bool = True
    offline_manual: bool = False


class VerifyConnectionRequest(BaseModel):
    page_id: Optional[str] = None
    check_graph: bool = True


class BootstrapMasterBotRequest(BaseModel):
    page_id: Optional[str] = None
    business_name: Optional[str] = None
    category: str = "general"
    business_brief: str = ""


class BuildAutomationRequest(BaseModel):
    page_id: Optional[str] = None
    prompt: str = Field(..., min_length=3, max_length=1500)
    auto_publish: bool = False


class DraftReplyRequest(BaseModel):
    page_id: Optional[str] = None
    sender_id: str = Field(..., min_length=1, max_length=200)
    instruction: str = ""


# ==================== 1. FACEBOOK PAGE WIZARD & DOCTOR ====================
def _resolve_public_origin(request: Request) -> str:
    """Resolve live public base URL dynamically (supports future custom domains with zero code changes)."""
    configured = (os.getenv("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if configured and configured.startswith(("https://", "http://")):
        return configured
    fwd_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    fwd_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    if fwd_host:
        return f"{fwd_proto}://{fwd_host}".rstrip("/")
    return str(request.base_url).rstrip("/")


@router.get("/api/meta/webhook-config")
async def get_meta_webhook_config(
    request: Request,
    _admin: Dict[str, Any] = Depends(core_security.require_admin),
):
    """Зөвхөн Супер Админд зориулсан Meta Webhook Callback URL (динамик домэйн) ба Verify Token хуулах хэсэг.
    Нууц түлхүүрүүд (EAA..., META_APP_SECRET, DATABASE_URL, GEMINI_API_KEY) хэзээ ч эндээс буцахгүй."""
    origin = _resolve_public_origin(request)
    raw_verify = (os.getenv("META_VERIFY_TOKEN") or "").strip()
    usable = core_security.meta_verify_token_is_usable(raw_verify)
    return {
        "callback_url": f"{origin}/webhook",
        "meta_verify_token": raw_verify if usable else "",
        "meta_verify_token_configured": usable,
        "meta_app_secret_configured": bool((os.getenv("META_APP_SECRET") or "").strip()),
        "domain_auto_detected": not bool((os.getenv("PUBLIC_BASE_URL") or "").strip()),
    }


@router.post("/api/meta/inspect-token")
async def inspect_facebook_token(
    payload: TokenInspectRequest,
    _admin: Dict[str, Any] = Depends(core_security.require_admin),
):
    """Facebook Access Token-оос Page ID болон удирддаг хуудсуудыг автоматаар таних (Token буцаахгүй)."""
    token = payload.access_token.strip()
    if not token:
        raise HTTPException(status_code=400, detail="Facebook Access Token оруулна уу.")

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            me_res = await client.get(
                f"{_GRAPH_BASE}/me",
                params={"fields": "id,name,category,about,fan_count", "access_token": token},
            )
            if me_res.status_code != 200:
                # Meta Messenger API Settings generates Messenger-scoped tokens (`pages_messaging` only)
                # that return 400 (#100) on /me without `pages_read_engagement`, but return 200 on /me/messenger_profile.
                mp_res = await client.get(
                    f"{_GRAPH_BASE}/me/messenger_profile",
                    params={"fields": "get_started", "access_token": token},
                )
                if mp_res.status_code == 200:
                    return {
                        "ok": True,
                        "token_type": "messenger_scoped_page",
                        "needs_manual_page_id": True,
                        "detail_mn": "Facebook Messenger токен 100% хүчинтэй! Meta-гийн Messenger-only токен нь Page ID-г нуудаг тул хуудасны ID болон нэрээ бичээд холбоно уу.",
                        "pages": [],
                    }
                err_msg = ""
                try:
                    err_msg = str((me_res.json().get("error") or {}).get("message") or "")
                except Exception:
                    pass
                return Response(
                    content=json.dumps({
                        "ok": False,
                        "detail": "Facebook токен хүчингүй эсвэл хугацаа дууссан байна. Meta Business Suite / Messenger API Settings-ээс шинэ Page Access Token авна уу.",
                        "graph_status": me_res.status_code,
                        "graph_hint": ai_readiness.redacted(err_msg) if err_msg else "",
                    }, ensure_ascii=False),
                    status_code=400,
                    media_type="application/json",
                )

            me_data = me_res.json()
            acc_res = await client.get(
                f"{_GRAPH_BASE}/me/accounts",
                params={"fields": "id,name,category,about,fan_count,tasks", "access_token": token},
            )
            managed_pages: List[Dict[str, Any]] = []
            if acc_res.status_code == 200:
                for p in (acc_res.json().get("data") or []):
                    if isinstance(p, dict) and p.get("id"):
                        managed_pages.append({
                            "page_id": str(p.get("id")),
                            "name": str(p.get("name") or "Facebook Page"),
                            "category": str(p.get("category") or ""),
                            "about": str(p.get("about") or "")[:160],
                            "fan_count": int(p.get("fan_count") or 0),
                        })

            if managed_pages:
                return {
                    "ok": True,
                    "token_type": "user",
                    "owner_name": str(me_data.get("name") or ""),
                    "pages": managed_pages,
                }

            return {
                "ok": True,
                "token_type": "page",
                "pages": [{
                    "page_id": str(me_data.get("id") or ""),
                    "name": str(me_data.get("name") or "Facebook Page"),
                    "category": str(me_data.get("category") or ""),
                    "about": str(me_data.get("about") or "")[:160],
                    "fan_count": int(me_data.get("fan_count") or 0),
                }],
            }
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Meta Graph API-тай холбогдож чадсангүй: {ai_readiness.redacted(exc)}",
        ) from None


@router.post("/api/meta/connect-page")
async def connect_facebook_page(
    request: Request,
    payload: ConnectFacebookPageRequest,
    _admin: Dict[str, Any] = Depends(core_security.require_admin),
):
    """1-товшилтоор FB Page бүртгэх + Page Token хадгалах + Webhook subscribe + Мастер Бот бэлдэх."""
    token_input = (payload.access_token or "").strip()
    resolved_page_id = database.sanitize_page_id(payload.page_id) if payload.page_id else ""
    resolved_name = (payload.name or "").strip()
    resolved_about = (payload.business_brief or "").strip()
    resolved_page_token = token_input
    webhook_subscribed = False
    webhook_note = "Токенгүй тул webhook subscribe алгаслаа."

    if not payload.offline_manual:
        if not token_input:
            raise HTTPException(status_code=400, detail="Facebook Access Token оруулна уу (эсвэл offline_manual сонгоно уу).")
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                me_res = await client.get(
                    f"{_GRAPH_BASE}/me",
                    params={"fields": "id,name,about,category", "access_token": token_input},
                )
                if me_res.status_code != 200:
                    raise HTTPException(
                        status_code=400,
                        detail="Facebook токен хүчингүй эсвэл хугацаа дууссан байна. Graph API Explorer дээрээс шалгана уу.",
                    )
                me_data = me_res.json()

                acc_res = await client.get(
                    f"{_GRAPH_BASE}/me/accounts",
                    params={"fields": "id,name,about,category,access_token", "access_token": token_input},
                )
                accounts = (acc_res.json().get("data") or []) if acc_res.status_code == 200 else []

                if accounts:
                    chosen = None
                    if resolved_page_id:
                        chosen = next((a for a in accounts if str(a.get("id")) == resolved_page_id), None)
                    if resolved_page_id and not chosen:
                        raise HTTPException(status_code=403, detail="Сонгосон хуудсыг удирдах эрх олдсонгүй.")
                    if not chosen:
                        chosen = accounts[0]
                    resolved_page_id = database.sanitize_page_id(str(chosen.get("id") or ""))
                    resolved_name = resolved_name or str(chosen.get("name") or "Facebook Page")
                    resolved_about = resolved_about or str(chosen.get("about") or "")
                    if chosen.get("access_token"):
                        resolved_page_token = str(chosen["access_token"])
                else:
                    if not me_data.get("id") or (resolved_page_id and resolved_page_id != str(me_data["id"])):
                        raise HTTPException(status_code=403, detail="Хуудасны дугаар тохирохгүй байна.")
                    resolved_page_id = database.sanitize_page_id(str(me_data["id"]))
                    resolved_name = resolved_name or str(me_data.get("name") or "Facebook Page")
                    resolved_about = resolved_about or str(me_data.get("about") or "")

                if resolved_page_id.startswith("org_") or signup_store.is_reserved(resolved_page_id):
                    raise HTTPException(status_code=409, detail="Хуудас байгууллагын холболттой байна.")
                if payload.subscribe_webhook and resolved_page_id and resolved_page_token:
                    sub_res = await client.post(
                        f"{_GRAPH_BASE}/{resolved_page_id}/subscribed_apps",
                        params={
                            "access_token": resolved_page_token,
                            "subscribed_fields": "messages,messaging_postbacks,feed",
                        },
                    )
                    if sub_res.status_code == 200 and sub_res.json().get("success"):
                        webhook_subscribed = True
                        webhook_note = "Facebook Page App webhook (messages, messaging_postbacks, feed) амжилттай идэвхжлээ!"
                    else:
                        webhook_note = "Page хадгалагдлаа. Meta App Dashboard → Messenger → Webhooks хэсэгт Callback URL-аа баталгаажуулна уу."
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Facebook Graph холболтын алдаа: {ai_readiness.redacted(exc)}",
            ) from None

    if not resolved_page_id:
        raise HTTPException(status_code=400, detail="Page ID тодорхойлогдсонгүй.")
    if resolved_page_id.startswith("org_") or signup_store.is_reserved(resolved_page_id):
        raise HTTPException(status_code=409, detail="Хуудас байгууллагын холболттой байна.")
    resolved_name = resolved_name or f"FB Хуудас ({resolved_page_id})"

    existing = database.get_page(resolved_page_id) or {}
    verify_token = (existing.get("verify_token") or "").strip()
    if not core_security.meta_verify_token_is_usable(verify_token):
        verify_token = secrets.token_hex(16)

    database.save_page(
        page_id=resolved_page_id,
        name=resolved_name,
        category=(payload.category or existing.get("category") or "general").strip(),
        page_access_token=resolved_page_token,
        verify_token=verify_token,
        knowledge_json=existing.get("knowledge_json") or "{}",
        gemini_api_key="",
        monthly_token_limit=existing.get("monthly_token_limit") or 100000,
        is_active=1,
    )

    bootstrap_summary: Dict[str, Any] = {}
    if payload.bootstrap_master_bot:
        bootstrap_summary = bootstrap_master_bot_for_page(
            page_id=resolved_page_id,
            business_name=resolved_name,
            category=payload.category or "general",
            business_brief=resolved_about,
        )

    database.record_audit_log(
        "page.meta_connected",
        page_id=resolved_page_id,
        actor_role="admin",
        resource_type="page",
        resource_id=resolved_page_id,
        details={
            "name": resolved_name,
            "category": payload.category,
            "webhook_subscribed": webhook_subscribed,
            "bootstrapped": payload.bootstrap_master_bot,
            "offline_manual": payload.offline_manual,
        },
    )

    base_url = str(request.base_url).rstrip("/")
    return {
        "status": "connected",
        "page_id": resolved_page_id,
        "name": resolved_name,
        "webhook_subscribed": webhook_subscribed,
        "webhook_note": webhook_note,
        "webhook_callback_url": f"{base_url}/webhook",
        "manychat_bridge_url": f"{base_url}/api/manychat?page_id={resolved_page_id}",
        "bootstrap": bootstrap_summary,
    }


@router.post("/api/meta/verify-connection")
async def verify_page_connection(
    request: Request,
    payload: Optional[VerifyConnectionRequest] = None,
):
    """7-цэгийн Бодит Master Bot & Facebook Холболтын Оношилгоо (Doctor)."""
    req_pid = (payload.page_id if payload else None) or request.query_params.get("page_id")
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=req_pid,
        require_auth=True,
        allow_admin_all=False,
        permission="pages:read",
    )
    page_obj = database.get_page(target_page_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{target_page_id}' хуудас олдсонгүй")

    checks: List[Dict[str, Any]] = []

    # 1. Tenant active
    is_active = page_obj.get("is_active") not in (0, False)
    checks.append({
        "key": "page_active",
        "label": "1. Салбарын бүртгэл идэвхтэй",
        "ok": is_active,
        "detail_mn": f"'{page_obj.get('name')}' ({target_page_id}) бүртгэлтэй ба идэвхтэй байна." if is_active else "Салбар түр идэвхгүй төлөвт байна.",
        "fix_action_mn": "" if is_active else "Салбарыг идэвхжүүлэх",
    })

    # 2. Page Access Token (+ optional live Graph check)
    stored_token = (page_obj.get("page_access_token") or "").strip()
    token_ok = bool(stored_token)
    token_detail = "Facebook Page Access Token шифрлэгдэн хадгалагдсан." if token_ok else "Facebook Page Access Token оруулаагүй байна."
    if token_ok and (payload is None or payload.check_graph):
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                g_res = await client.get(
                    f"{_GRAPH_BASE}/me",
                    params={"fields": "id,name", "access_token": stored_token},
                )
                if g_res.status_code == 200:
                    g_json = g_res.json()
                    token_detail = f"Live Graph API холболт амжилттай: '{g_json.get('name')}' (ID: {g_json.get('id')})."
                else:
                    mp_res = await client.get(
                        f"{_GRAPH_BASE}/me/messenger_profile",
                        params={"fields": "get_started", "access_token": stored_token},
                    )
                    if mp_res.status_code == 200:
                        token_detail = "Live Facebook Messenger API холболт 100% амжилттай баталгаажлаа! (Messenger-scoped Page Token)."
                    else:
                        token_ok = False
                        token_detail = f"Хадгалсан FB токен Graph API дээр {g_res.status_code} алдаа өглөө (хугацаа дууссан байж магадгүй)."
        except Exception as exc:
            token_ok = False
            token_detail = f"Graph API шалгалт амжилтгүй: {ai_readiness.redacted(exc)}"

    checks.append({
        "key": "fb_page_token",
        "label": "2. Facebook Page Token",
        "ok": token_ok,
        "detail_mn": token_detail,
        "fix_action_mn": "" if token_ok else "Дээрх 'FB Page Таних & Холбох' хэсгээс шинэ Page Token оруулах",
    })

    # 3. Server Meta Webhook Handshake + Signature Secret
    meta_verify_ok = core_security.meta_verify_token_is_usable(os.getenv("META_VERIFY_TOKEN", ""))
    meta_secret_ok = bool(os.getenv("META_APP_SECRET", "").strip())
    webhook_ok = meta_verify_ok and meta_secret_ok
    if webhook_ok:
        wh_detail = "META_VERIFY_TOKEN болон META_APP_SECRET тохируулагдсан — /webhook хүлээн авахад бэлэн."
    else:
        missing = []
        if not meta_verify_ok:
            missing.append("META_VERIFY_TOKEN")
        if not meta_secret_ok:
            missing.append("META_APP_SECRET")
        wh_detail = f"Сервер дээр {', '.join(missing)} дутуу тул шууд /webhook 403 буцаана (ManyChat bridge /api/manychat бол шууд ажиллана)."
    checks.append({
        "key": "meta_webhook_env",
        "label": "3. Meta Webhook Гарын үсэг & Нууц",
        "ok": webhook_ok,
        "detail_mn": wh_detail,
        "fix_action_mn": "" if webhook_ok else "Vercel Env-д META_VERIFY_TOKEN ба META_APP_SECRET нэмэх эсвэл ManyChat холбоос ашиглах",
    })

    # 4. AI Brain status
    gem = agent.gemini_status()
    ai_ok = bool(gem.get("gemini_configured")) or bool(page_obj.get("gemini_api_key"))
    checks.append({
        "key": "ai_brain",
        "label": "4. AI Тархи (Gemini)",
        "ok": ai_ok,
        "detail_mn": f"Загвар бэлэн ({agent.get_model_name()})." if ai_ok else "GEMINI_API_KEY тохируулаагүй байна.",
        "fix_action_mn": "" if ai_ok else "AI түлхүүр хэсэгт Gemini Key оруулах",
    })

    # 5. Knowledge Base richness
    kb_obj: Dict[str, Any] = {}
    try:
        kb_obj = json.loads(page_obj.get("knowledge_json") or "{}") if isinstance(page_obj.get("knowledge_json"), str) else (page_obj.get("knowledge_json") or {})
    except Exception:
        kb_obj = {}
    services_cnt = len(kb_obj.get("services") or kb_obj.get("dramas") or [])
    faqs_cnt = len(kb_obj.get("faqs") or [])
    kb_ok = services_cnt >= 1 and faqs_cnt >= 1
    checks.append({
        "key": "knowledge_base",
        "label": "5. Бизнесийн Мэдлэгийн Сан",
        "ok": kb_ok,
        "detail_mn": f"{services_cnt} үйлчилгээ/бараа, {faqs_cnt} FAQ бүртгэгдсэн." if kb_ok else "Үйлчилгээ эсвэл FAQ хоосон байна.",
        "fix_action_mn": "" if kb_ok else "'10 Секундэд Мастер Бот Бэлдэх' товчийг дарах",
    })

    # 6. Comment-to-DM Rules
    active_rules = database.list_comment_automations(page_id=target_page_id, active_only=True)
    rules_ok = len(active_rules) >= 1
    checks.append({
        "key": "comment_to_dm",
        "label": "6. Comment-to-DM Автоматжуулалт",
        "ok": rules_ok,
        "detail_mn": f"{len(active_rules)} идэвхтэй дүрэм ажиллаж байна." if rules_ok else "Одоогоор идэвхтэй Comment-to-DM дүрэм алга.",
        "fix_action_mn": "" if rules_ok else "AI Копилот ашиглан дүрэм нэмэх",
    })

    # 7. Dry-run Comment Simulation
    from main import _match_comment_automation
    matched_sample = _match_comment_automation(active_rules, "post_test", "Сайн байна уу? Үнэ хэд вэ?")
    sim_ok = matched_sample is not None
    checks.append({
        "key": "comment_dry_run",
        "label": "7. Сэтгэгдэл Хуурамч Туршилт",
        "ok": sim_ok,
        "detail_mn": f"'Үнэ хэд вэ?' туршилтад '{matched_sample.get('name')}' дүрэм амжилттай таарлаа." if sim_ok else "Жишээ 'Үнэ хэд вэ?' сэтгэгдэлд таарах дүрэм олдсонгүй.",
        "fix_action_mn": "" if sim_ok else "'үнэ' түлхүүр үгтэй Comment-to-DM дүрэм нэмэх",
    })

    passed = sum(1 for c in checks if c["ok"])
    ready_score = round((passed / len(checks)) * 100)
    return {
        "page_id": target_page_id,
        "page_name": page_obj.get("name"),
        "ready_score": ready_score,
        "passed_count": passed,
        "total_checks": len(checks),
        "checks": checks,
    }


# ==================== 2. 1-CLICK MASTER BOT BOOTSTRAPPER ====================
@router.post("/api/copilot/bootstrap-master-bot")
async def bootstrap_master_bot_endpoint(request: Request, payload: BootstrapMasterBotRequest):
    """Нэг товшилтоор Мэдлэгийн сан + 3 Comment-to-DM + Retention дүрмийг бэлдэх."""
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=payload.page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="knowledge:write",
    )
    page_obj = database.get_page(target_page_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{target_page_id}' хуудас олдсонгүй")

    result = bootstrap_master_bot_for_page(
        page_id=target_page_id,
        business_name=(payload.business_name or page_obj.get("name") or "Манай байгууллага").strip(),
        category=(payload.category or page_obj.get("category") or "general").strip(),
        business_brief=(payload.business_brief or "").strip(),
    )
    return {"status": "bootstrapped", **result}


# ==================== 3. NATURAL-LANGUAGE AUTOMATION BUILDER ====================
def _heuristic_build_automation(prompt: str, page_name: str) -> Dict[str, Any]:
    """Deterministic parser for Mongolian/English natural-language Comment-to-DM requests."""
    raw = prompt.strip()
    lowered = raw.lower()

    quoted = re.findall(r'["\'«»„“]([^"\'«»„”]{1,40})["\'«»„”]', raw)
    keywords: List[str] = [q.strip() for q in quoted if q.strip()]

    if not keywords:
        common = [
            ("үнэ", ["үнэ", "хэд", "тариф", "price"]),
            ("захиал", ["захиалах", "авъя", "авмаар", "order"]),
            ("хаяг", ["хаяг", "байршил", "хаана", "цагийн хуваарь"]),
            ("ачаа", ["ачаа", "карго", "код", "ирсэн үү"]),
            ("qpay", ["qpay", "төлбөр", "данс"]),
            ("мэдээлэл", ["мэдээлэл", "дэлгэрэнгүй", "info"]),
        ]
        for trigger, expansion in common:
            if trigger in lowered:
                keywords.extend(expansion)
                break

    if not keywords:
        keywords = ["үнэ", "мэдээлэл", "хэд вэ"]

    dedup_kw = []
    for k in keywords:
        kl = k.lower()
        if kl not in dedup_kw:
            dedup_kw.append(kl)

    urls = re.findall(r"https?://[^\s<>\"']+", raw)
    cta_url = urls[0] if urls else ""
    cta_button_text = "Захиалах / Дэлгэрэнгүй" if cta_url else ""

    asks_phone = any(w in lowered for w in ("утас", "дугаар", "холбогдох", "бүртг"))
    asks_qpay = any(w in lowered for w in ("qpay", "төлбөр", "данс", "нэхэмжлэх"))

    dm_parts = [f"Сайн байна уу? {page_name}-д хандсанд баярлалаа!"]
    if "үнэ" in lowered or "тариф" in lowered or "хэд" in lowered:
        dm_parts.append("Манай үйлчилгээний дэлгэрэнгүй үнэ тариф болон мэдээллийг илгээлээ.")
    elif "хаяг" in lowered or "байршил" in lowered:
        dm_parts.append("Манай салбарын байршил, ажиллах цагийн хуваарийн мэдээллийг хүргэж байна.")
    else:
        dm_parts.append("Таны сонирхсон сэдвийн дагуу дэлгэрэнгүй мэдээллийг чатаар илгээлээ.")

    if asks_qpay:
        dm_parts.append("Төлбөр төлөх бол 'QPay төлбөр төлье' гэж бичвэл банкны апп шууд нээгдэнэ 💳")
    if asks_phone:
        dm_parts.append("Танд хамгийн түрүүнд холбогдох утасны дугаараа үлдээгээрэй 📞")
    else:
        dm_parts.append("Асууж тодруулах зүйл байвал энд шууд бичээрэй 😊")

    title_hint = raw[:42].rstrip(".,!? ") + ("..." if len(raw) > 42 else "")
    return {
        "name": f"AI: {title_hint}",
        "keyword_pattern": ", ".join(dedup_kw[:6]),
        "post_id": "*",
        "public_reply_text": "Танд дэлгэрэнгүй мэдээллийг чат (DM) руу илгээлээ ✅",
        "dm_message_text": " ".join(dm_parts),
        "cta_button_text": cta_button_text,
        "cta_url": cta_url,
    }


@router.post("/api/copilot/build-automation")
async def build_automation_copilot(request: Request, payload: BuildAutomationRequest):
    """1 минутад энгийн Монгол өгүүлбэрээр Comment-to-DM урсгал бүтээж, худалдан авагчаар турших."""
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=payload.page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="retention:write",
    )
    page_obj = database.get_page(target_page_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{target_page_id}' хуудас олдсонгүй")

    page_name = str(page_obj.get("name") or "Манай байгууллага")
    draft = _heuristic_build_automation(payload.prompt, page_name)

    ai_draft = _generate_with_gemini_json(
        page_obj,
        f"""Чи бол "{page_name}" байгууллагын Facebook/Instagram Comment-to-DM автоматжуулалтын архитектор.
Хэрэглэгчийн хүсэлт: {payload.prompt}
Зөвхөн цэвэр JSON буцаа:
{{"name":"Товч нэр","keyword_pattern":"түлхүүр1, түлхүүр2","post_id":"*","public_reply_text":"Сэтгэгдлийн нийтийн хариу","dm_message_text":"Хэрэглэгчийн DM рүү илгээх монгол мессеж","cta_button_text":"","cta_url":""}}""",
    )
    if ai_draft:
        for k in ("name", "keyword_pattern", "post_id", "public_reply_text", "dm_message_text", "cta_button_text", "cta_url"):
            val = str(ai_draft.get(k) or "").strip()
            if val:
                draft[k] = val

    safe_cta_url = _validate_safe_url(draft.get("cta_url", ""), required=False)
    draft["cta_url"] = safe_cta_url
    draft["name"] = str(draft["name"])[:115]
    draft["dm_message_text"] = str(draft["dm_message_text"])[:1800]

    first_kw = [k.strip() for k in str(draft["keyword_pattern"]).split(",") if k.strip()]
    sample_comment = f"Сайн байна уу? {first_kw[0] if first_kw else 'үнэ'} мэдээлэл авъя"
    simulation = {
        "sample_buyer_comment": sample_comment,
        "public_reply_preview": draft["public_reply_text"],
        "dm_reply_preview": draft["dm_message_text"],
        "cta_button_preview": draft["cta_button_text"] if safe_cta_url else "",
    }

    if not payload.auto_publish:
        return {
            "status": "preview",
            "page_id": target_page_id,
            "draft": draft,
            "simulation": simulation,
        }

    tracked_link = None
    if safe_cta_url and safe_cta_url.startswith(("http://", "https://")):
        tracked_link = database.create_tracked_link(
            page_id=target_page_id,
            target_url=safe_cta_url,
            title=draft["name"],
        )

    created = database.create_comment_automation(
        page_id=target_page_id,
        name=draft["name"],
        dm_message_text=draft["dm_message_text"],
        post_id=draft.get("post_id") or "*",
        keyword_pattern=draft.get("keyword_pattern") or "*",
        public_reply_text=draft.get("public_reply_text") or "Танд чат руу мэдээлэл илгээлээ ✅",
        cta_button_text=draft.get("cta_button_text") or "",
        cta_url=safe_cta_url,
        is_active=1,
    )
    return {
        "status": "published",
        "page_id": target_page_id,
        "automation": created,
        "tracked_link": tracked_link,
        "simulation": simulation,
    }


# ==================== 4. SMART INBOX TRIAGE & 1-CLICK DRAFT REPLY ====================
@router.get("/api/copilot/triage-inbox")
async def triage_inbox_endpoint(request: Request, page_id: Optional[str] = None):
    """Хэдэн зуун чатаас менежер оролцох шаардлагатай Top 5 яаралтай чатыг + 24ц цонхтой шүүх."""
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="sessions:read",
    )
    page_obj = database.get_page(target_page_id) or {}
    page_name = str(page_obj.get("name") or "Манай байгууллага")
    sessions = database.get_active_sessions(page_id=target_page_id)
    now_utc = datetime.now(timezone.utc)

    triaged: List[Dict[str, Any]] = []
    open_24h_count = 0

    for s in sessions:
        last_msg = str(s.get("last_message") or "")
        last_lower = last_msg.lower()
        sender_type = str(s.get("last_sender_type") or "user")
        is_takeover = bool(s.get("is_human_takeover"))

        updated_dt = _parse_utc_timestamp(s.get("updated_at"))
        hours_since = round((now_utc - updated_dt).total_seconds() / 3600.0, 1) if updated_dt else 0.0
        meta_window_open = hours_since <= 24.0
        if meta_window_open:
            open_24h_count += 1

        score = 0
        reasons: List[str] = []

        if is_takeover:
            score += 55
            reasons.append("🔥 Хүн дуудсан / Takeover")
        if sender_type == "user":
            score += 30
            reasons.append("⏳ Хариу хүлээж буй")
        if any(k in last_lower for k in ("төлбөр", "qpay", "шилжүүл", "баримт", "захиал", "авъя")):
            score += 28
            reasons.append("💰 Төлбөр / Захиалга")
        elif any(k in last_lower for k in ("гомдол", "асуудал", "буруу", "алдаа")):
            score += 35
            reasons.append("⚠️ Анхаарал шаардлагатай")

        if meta_window_open and 18.0 <= hours_since <= 24.0:
            score += 12
            reasons.append("⏰ 24ц цонх хаагдах дөхсөн")

        if not reasons:
            reasons.append("💬 Ерөнхий харилцаа")

        cust_name = str(s.get("customer_name") or "").strip()
        prefix = f"Сайн байна уу{', ' + cust_name if cust_name else ''}! "
        if is_takeover:
            draft = f"{prefix}{page_name}-ийн менежер холбогдлоо. Таны асуудлыг яг одоо шийдвэрлээд өгье, дэлгэрэнгүй мэдээллээ бичнэ үү 👤"
        elif any(k in last_lower for k in ("төлбөр", "qpay", "шилжүүл", "баримт")):
            draft = f"{prefix}Таны төлбөр болон захиалгын мэдээллийг шалгаж баталгаажууллаа. Танд QPay линк эсвэл нэмэлт тусламж хэрэгтэй юу? 💳"
        else:
            draft = f"{prefix}{page_name}-д хандсанд баярлалаа. Танд ямар мэдээлэл эсвэл цаг захиалга бэлдэж өгөх вэ? ✅"

        triaged.append({
            "sender_id": s.get("sender_id"),
            "customer_name": cust_name or s.get("sender_id"),
            "channel": s.get("channel"),
            "last_message": last_msg,
            "last_sender_type": sender_type,
            "is_human_takeover": is_takeover,
            "priority_score": score,
            "priority_reasons": reasons,
            "hours_since_last_msg": hours_since,
            "meta_window_open": meta_window_open,
            "suggested_reply": draft,
        })

    triaged.sort(key=lambda item: item["priority_score"], reverse=True)
    return {
        "page_id": target_page_id,
        "total_sessions": len(sessions),
        "meta_window_open_count": open_24h_count,
        "urgent_count": sum(1 for t in triaged if t["priority_score"] >= 30),
        "top_priority": triaged[:5],
        "all_sessions_triage": {t["sender_id"]: t for t in triaged},
    }


@router.post("/api/copilot/draft-reply")
async def draft_inbox_reply_endpoint(request: Request, payload: DraftReplyRequest):
    """Сонгосон харилцагчийн түүх + мэдлэгийн санд тулгуурлан менежерт хариултын ноорог бэлдэх."""
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=payload.page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="sessions:read",
    )
    page_obj = database.get_page(target_page_id) or {}
    page_name = str(page_obj.get("name") or "Манай байгууллага")
    history = database.get_conversation_history(payload.sender_id, limit=10, page_id=target_page_id)

    recent_lines = "\n".join(
        f"- {m.get('sender_type')}: {str(m.get('content') or '')[:200]}"
        for m in history[-8:]
    )
    user_last = ""
    for m in reversed(history):
        if m.get("sender_type") == "user":
            user_last = str(m.get("content") or "")
            break

    ai_draft = _generate_with_gemini_json(
        page_obj,
        f"""Чи бол "{page_name}" байгууллагын ахлах менежерийн туслах.
Сүүлийн яриа:
{recent_lines}
Менежерийн нэмэлт заавар: {payload.instruction or "Найрсаг, тодорхой хариу ноорогло"}
Зөвхөн JSON буцаа: {{"draft_reply":"1-3 өгүүлбэр шууд илгээхэд бэлэн цэвэр монгол хариу"}}""",
    )
    if ai_draft and str(ai_draft.get("draft_reply") or "").strip():
        return {"page_id": target_page_id, "sender_id": payload.sender_id, "draft_reply": str(ai_draft["draft_reply"]).strip(), "source": "gemini"}

    lowered = user_last.lower()
    if any(k in lowered for k in ("үнэ", "хэд", "тариф")):
        reply = f"Сайн байна уу? {page_name}-ийн зүгээс танд үнийн мэдээллийг илгээлээ. Танд аль багц/үйлчилгээг тодруулж өгөх вэ?"
    elif any(k in lowered for k in ("төлбөр", "qpay", "данс", "баримт")):
        reply = "Таны төлбөрийн мэдээллийг шалгаж байна. Гүйлгээ баталгаажмагц бид шууд мэдэгдэх болно 💳"
    elif any(k in lowered for k in ("захиал", "цаг", "бүртг")):
        reply = "Таны хүсэлтийг бүртгэж авлаа! Баталгаажуулахын тулд өөрийн нэр болон утасны дугаараа үлдээнэ үү ✅"
    else:
        reply = f"Сайн байна уу? {page_name}-ийн менежер холбогдлоо. Танд өнөөдөр ямар мэдээлэл эсвэл тусламж хэрэгтэй байна вэ? 😊"

    return {"page_id": target_page_id, "sender_id": payload.sender_id, "draft_reply": reply, "source": "smart_fallback"}


# ==================== 5. QUESTION CLUSTERING, CONTENT IDEAS & CSV EXPORT ====================
_TOPIC_RULES: List[Tuple[str, Tuple[str, ...], str]] = [
    ("Үнэ ба Тариф", ("үнэ", "хэд", "тариф", "төлбөр хэд", "price", "cost"), "Үнэ & Багцын тайлбар + \"үнэ\" Comment-to-DM пост"),
    ("Захиалга ба Бүртгэл", ("захиал", "авъя", "авмаар", "бүртг", "order"), "Хэрхэн 30 секундэд захиалах вэ? богино Reel + CTA"),
    ("Төлбөр ба QPay", ("qpay", "данс", "шилжүүл", "баримт", "e-barimt", "и-баримт"), "QPay шуурхай төлбөр ба И-Баримт автоматжуулалтын танилцуулга"),
    ("Хүргэлт ба Карго", ("ачаа", "карго", "хүргэлт", "хаана", "ирсэн"), "Ирсэн ачаа & хүргэлтийн явцыг шууд шалгах заавар"),
    ("Цаг захиалга ба Хаяг", ("цаг", "хаяг", "байршил", "ажиллах", "сул"), "Салбарын байршил, цагийн хуваарь + \"хаяг\" автомат хариу"),
    ("Менежер холбогдох", ("хүн", "оператор", "менежер", "гомдол", "утас"), "Түгээмэл асуулт хариулт (FAQ) пост бэлдэж ачаалал бууруулах"),
]


@router.get("/api/copilot/insights")
async def copilot_insights_endpoint(
    request: Request,
    page_id: Optional[str] = None,
    format: str = "json",
):
    """Харилцагчдын асуулт/комментийг сэдвээр бүлэглэх, контентын санаа өгөх & Excel/CSV татах."""
    target_page_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="retention:read",
    )
    sessions = database.get_active_sessions(page_id=target_page_id)
    automations = database.list_comment_automations(page_id=target_page_id, active_only=False)

    topic_counts: Dict[str, int] = {name: 0 for name, _, _ in _TOPIC_RULES}
    topic_counts["Бусад асуулт"] = 0
    topic_samples: Dict[str, List[str]] = {name: [] for name, _, _ in _TOPIC_RULES}
    topic_samples["Бусад асуулт"] = []
    exported_rows: List[Dict[str, Any]] = []

    for s in sessions:
        sid = str(s.get("sender_id") or "")
        msgs = database.get_conversation_history(sid, limit=30, page_id=target_page_id)
        for m in msgs:
            if m.get("sender_type") != "user":
                continue
            txt = str(m.get("content") or "").strip()
            if not txt:
                continue
            low = txt.lower()
            matched_topic = "Бусад асуулт"
            for t_name, kws, _ in _TOPIC_RULES:
                if any(kw in low for kw in kws):
                    matched_topic = t_name
                    break
            topic_counts[matched_topic] += 1
            if len(topic_samples[matched_topic]) < 3:
                topic_samples[matched_topic].append(txt[:120])
            exported_rows.append({
                "topic": matched_topic,
                "sender_id": sid,
                "channel": s.get("channel") or "web",
                "message": txt[:300],
                "created_at": m.get("created_at") or s.get("updated_at") or "",
            })

    if (format or "").strip().lower() == "csv":
        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.writer(buf)
        writer.writerow(["Сэдэв", "Харилцагч ID", "Суваг", "Асуулт / Мессеж", "Огноо"])
        for row in exported_rows:
            writer.writerow([
                _safe_csv_cell(row["topic"]),
                _safe_csv_cell(row["sender_id"]),
                _safe_csv_cell(row["channel"]),
                _safe_csv_cell(row["message"]),
                _safe_csv_cell(row["created_at"]),
            ])
        return Response(
            content=buf.getvalue().encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="gerege_questions_{target_page_id}.csv"'},
        )

    idea_map = {name: idea for name, _, idea in _TOPIC_RULES}
    idea_map["Бусад асуулт"] = "Шилдэг хэрэглэгчийн сэтгэгдэл ба бүтээгдэхүүний танилцуулга"

    clusters = [
        {
            "topic": topic,
            "count": cnt,
            "sample_questions": topic_samples.get(topic, []),
            "content_idea": idea_map.get(topic, ""),
        }
        for topic, cnt in sorted(topic_counts.items(), key=lambda x: x[1], reverse=True)
        if cnt > 0
    ]

    total_triggers = sum(int(a.get("trigger_count") or 0) for a in automations)
    top_ideas = [c["content_idea"] for c in clusters[:3]] or [
        "1. Үнэ ба багцын харьцуулалт + 'үнэ' Comment-to-DM",
        "2. Харилцагчийн сэтгэгдэл ба бодит үр дүн (Case Study)",
        "3. Түгээмэл асуултуудын богино Reel тайлбар",
    ]

    return {
        "page_id": target_page_id,
        "total_questions_analyzed": len(exported_rows),
        "total_comment_triggers": total_triggers,
        "topic_clusters": clusters,
        "recommended_post_ideas": top_ideas,
    }


@router.get("/api/admin/webhook-diagnostics")
async def get_webhook_diagnostics(
    limit: int = 25,
    _admin: Dict[str, Any] = Depends(core_security.require_admin),
):
    """Admin-only persistent Meta webhook delivery & Graph API send diagnostics (zero secrets)."""
    safe_limit = max(1, min(int(limit or 25), 100))
    raw_logs = database.list_audit_logs(limit=max(safe_limit * 3, 60))
    events = []
    for row in raw_logs:
        act = str(row.get("action") or "")
        if not (act.startswith("meta_webhook_") or act.startswith("meta_send_")):
            continue
        details = {}
        try:
            details = json.loads(row.get("details_json") or "{}")
        except Exception:
            details = {}
        events.append({
            "id": row.get("id"),
            "created_at": row.get("created_at"),
            "page_id": row.get("page_id"),
            "action": act,
            "details": details,
        })
        if len(events) >= safe_limit:
            break
    app_secret = os.getenv("META_APP_SECRET", "").strip()
    verify_token = os.getenv("META_VERIFY_TOKEN", "").strip()
    return {
        "meta_app_secret_configured": bool(app_secret),
        "meta_app_secret_length": len(app_secret),
        "meta_verify_token_configured": core_security.meta_verify_token_is_usable(verify_token),
        "meta_graph_api_version": os.getenv("META_GRAPH_API_VERSION", "v22.0"),
        "recent_events": events,
    }
