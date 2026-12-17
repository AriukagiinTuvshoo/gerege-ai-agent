"""Native PDF Catalog/Price-List Extractor & Per-Branch Google Sheets Sync Engine.

Stores per-branch Google Sheets integration config inside
`pages.knowledge_json["_integrations"]["google_sheets"]` with optional secret
encrypted at rest via `core.field_crypto.encrypt_secret`. Zero DB schema drift.
"""

from __future__ import annotations

import io
import json
import logging
import re
from urllib.parse import quote
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx

import database
import n8n_bridge
from core.field_crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger("sheets_sync")

MAX_PDF_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_PDF_CHARS = 24000
_SPREADSHEET_ID_RE = re.compile(r"^https://docs\.google\.com/spreadsheets/d/([a-zA-Z0-9_-]{20,80})(?:[/?#]|$)")
_PLAIN_SHEET_ID_RE = re.compile(r"^[a-zA-Z0-9-_]{20,80}$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def extract_spreadsheet_id(raw_url_or_id: str) -> str:
    """Extract a clean Google Spreadsheet ID from either a full URL or raw ID."""
    val = (raw_url_or_id or "").strip()
    if not val:
        return ""
    m = _SPREADSHEET_ID_RE.search(val)
    if m:
        return m.group(1)
    if _PLAIN_SHEET_ID_RE.match(val):
        return val
    return ""


def extract_pdf_text(pdf_bytes: bytes, filename: str = "catalog.pdf") -> Dict[str, Any]:
    """Extract readable text from an uploaded PDF file (pure-Python `pypdf` with `fitz` fallback)."""
    if not pdf_bytes:
        raise ValueError("PDF файл хоосон байна.")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise ValueError("PDF файл хэт том байна (дээд хязгаар 8 MB).")
    if not pdf_bytes.lstrip()[:5].startswith(b"%PDF-"):
        raise ValueError("Хүчинтэй PDF файл биш байна (.pdf формат сонгоно уу).")

    pages_text = []
    pages_read = 0
    engine = "pypdf"

    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(pdf_bytes))
        pages_read = min(len(reader.pages), 60)
        for pg in reader.pages[:60]:
            try:
                txt = pg.extract_text() or ""
            except Exception:
                txt = ""
            if txt.strip():
                pages_text.append(txt.strip())
    except Exception as exc:
        logger.warning("pypdf extraction failed (%s), trying pymupdf fallback", type(exc).__name__)
        try:
            import fitz

            engine = "pymupdf"
            with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
                pages_read = min(len(doc), 60)
                for idx in range(min(pages_read, 60)):
                    txt = doc[idx].get_text("text") or ""
                    if txt.strip():
                        pages_text.append(txt.strip())
        except Exception as exc2:
            raise ValueError(f"PDF унших үед алдаа гарлаа: {type(exc2).__name__}")

    combined = "\n\n".join(pages_text).strip()
    # Normalize excessive whitespace while keeping line structure for price lists
    combined = re.sub(r"[ \t]{2,}", " ", combined)
    combined = re.sub(r"\n{3,}", "\n\n", combined)
    if len(combined) > MAX_PDF_CHARS:
        combined = combined[:MAX_PDF_CHARS]

    chars = len(combined)
    is_scanned = chars < 15
    return {
        "filename": filename,
        "engine": engine,
        "pages_read": pages_read,
        "chars_extracted": chars,
        "is_scanned": is_scanned,
        "text": combined,
        "preview_text": combined[:600],
    }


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


def get_branch_sheets_config(page_obj: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Read per-branch native Google Sheets sync configuration & health telemetry."""
    kb = _parse_kb(page_obj)
    integrations = kb.get("_integrations") if isinstance(kb.get("_integrations"), dict) else {}
    gs = integrations.get("google_sheets") if isinstance(integrations.get("google_sheets"), dict) else {}

    sheet_url_or_id = str(gs.get("sheet_url_or_id") or (page_obj or {}).get("google_sheets_url") or "").strip()
    tab_name = str(gs.get("tab_name") or "Orders").strip() or "Orders"
    webhook_url = str(gs.get("webhook_url") or "").strip()
    secret_enc = str(gs.get("webhook_secret_enc") or "").strip()
    secret_plain = decrypt_secret(secret_enc) if secret_enc else ""
    enabled = bool(gs.get("enabled", False))

    return {
        "enabled": enabled,
        "sheet_url_or_id": sheet_url_or_id,
        "spreadsheet_id": extract_spreadsheet_id(sheet_url_or_id),
        "tab_name": tab_name,
        "webhook_url": webhook_url,
        "webhook_secret": secret_plain,
        "has_secret": bool(secret_plain),
        "webhook_secret_masked": n8n_bridge._mask_secret(secret_plain),
        "health": {
            "pending_ids": [int(k) for k in (gs.get("pending_rows") or {}) if str(k).isdigit()],
            "last_sync_at": str(gs.get("last_sync_at") or ""),
            "last_sync_ok": gs.get("last_sync_ok"),
            "last_sync_status_code": int(gs.get("last_sync_status_code") or 0),
            "last_sync_error": n8n_bridge.safe_error(gs.get("last_sync_error")),
        },
    }


def valid_tab(name: str) -> bool:
    return bool(name and len(name) <= 100 and not re.search(r"[\x00-\x1f\[\]*?:/\\]", name))


def save_branch_sheets_config(
    page_id: str,
    *,
    enabled: Optional[bool] = None,
    sheet_url_or_id: Optional[str] = None,
    tab_name: Optional[str] = None,
    webhook_url: Optional[str] = None,
    webhook_secret: Optional[str] = None,
    clear_secret: bool = False,
) -> Dict[str, Any]:
    """Save per-branch Google Sheets config strictly inside this branch's tenant row."""
    page_obj = database.get_page(str(page_id))
    if not page_obj:
        raise KeyError(f"'{page_id}' салбар олдсонгүй")

    kb = _parse_kb(page_obj)
    integrations = dict(kb.get("_integrations") or {}) if isinstance(kb.get("_integrations"), dict) else {}
    prev_gs = dict(integrations.get("google_sheets") or {}) if isinstance(integrations.get("google_sheets"), dict) else {}

    clean_sheet = (
        str(sheet_url_or_id).strip()
        if sheet_url_or_id is not None
        else str(prev_gs.get("sheet_url_or_id") or "")
    )
    clean_tab = (
        (str(tab_name).strip() or "Orders")
        if tab_name is not None
        else (str(prev_gs.get("tab_name") or "Orders"))
    )
    clean_webhook = (
        n8n_bridge.validate_n8n_webhook_url(webhook_url)
        if webhook_url is not None
        else str(prev_gs.get("webhook_url") or "")
    )

    if clear_secret:
        secret_enc = ""
    elif webhook_secret is not None and webhook_secret.strip():
        secret_enc = encrypt_secret(webhook_secret.strip())
    else:
        secret_enc = str(prev_gs.get("webhook_secret_enc") or "")

    final_enabled = bool(prev_gs.get("enabled", False)) if enabled is None else bool(enabled)

    if (clean_sheet or final_enabled) and not extract_spreadsheet_id(clean_sheet):
        raise ValueError("Google Sheets URL эсвэл хүснэгтийн ID буруу байна.")
    if final_enabled and not clean_webhook:
        raise ValueError("Синк идэвхжүүлэхэд webhook URL шаардлагатай.")
    if not valid_tab(clean_tab):
        raise ValueError("Хүснэгтийн табын нэр буруу байна.")
    if (clean_sheet, clean_tab, clean_webhook) != tuple(prev_gs.get(k) for k in ("sheet_url_or_id", "tab_name", "webhook_url")):
        prev_gs = {k: v for k, v in prev_gs.items() if not k.startswith("last_")}
    integrations["google_sheets"] = {
        **prev_gs,
        "enabled": final_enabled,
        "sheet_url_or_id": clean_sheet,
        "spreadsheet_id": extract_spreadsheet_id(clean_sheet),
        "tab_name": clean_tab,
        "webhook_url": clean_webhook,
        "webhook_secret_enc": secret_enc,
        "updated_at": _utc_now_iso(),
    }
    kb["_integrations"] = integrations

    n8n_bridge.persist_knowledge(page_obj, kb)

    return get_branch_sheets_config(database.get_page(str(page_id)))


def _record_sheets_status(page_id: str, ok: bool, status_code: int, error: str = "", *,
                          row=None, attempts=3) -> None:
    try:
        page_obj = database.get_page(str(page_id))
        if not page_obj:
            return
        kb = _parse_kb(page_obj)
        integrations = dict(kb.get("_integrations") or {}) if isinstance(kb.get("_integrations"), dict) else {}
        prev_gs = dict(integrations.get("google_sheets") or {}) if isinstance(integrations.get("google_sheets"), dict) else {}
        if row and not row.get("is_test") and str(row.get("registration_id")).isdigit():
            key = str(row["registration_id"])
            pending = dict(prev_gs.get("pending_rows") or {})
            if ok:
                pending.pop(key, None)
            else:
                pending[key] = {"amount": row.get("amount", 0)}
            prev_gs["pending_rows"] = pending
        prev_gs.update({
            "last_sync_at": _utc_now_iso(),
            "last_sync_ok": bool(ok),
            "last_sync_status_code": int(status_code or 0),
            "last_sync_error": str(error or "")[:200],
        })
        integrations["google_sheets"] = prev_gs
        kb["_integrations"] = integrations
        n8n_bridge.persist_knowledge(page_obj, kb)
    except Exception as exc:
        if isinstance(exc, ValueError) and attempts > 1:
            return _record_sheets_status(page_id, ok, status_code, error, row=row, attempts=attempts-1)
        logger.warning("google_sheets health telemetry update skipped: %s", type(exc).__name__)


def build_sheet_row(
    branch_id: str,
    branch_name: str,
    reg_info: Dict[str, Any],
    channel: str = "web",
) -> Dict[str, Any]:
    """Construct the clean, standardized Google Sheets row for a branch order/lead."""
    info = reg_info or {}
    return {
        "timestamp": _utc_now_iso(),
        "branch_id": str(branch_id),
        "branch_name": str(branch_name or branch_id),
        "registration_id": info.get("id") or info.get("reg_id") or "",
        "customer_name": str(info.get("name") or info.get("customer_name") or "").strip(),
        "phone": str(info.get("phone") or "").strip(),
        "product_or_service": str(info.get("service_name") or info.get("product") or info.get("service") or "").strip(),
        "amount": info.get("amount") or info.get("total_amount") or 0,
        "address": str(info.get("address") or "").strip(),
        "status": str(info.get("status") or "NEW").strip(),
        "channel": str(channel or info.get("channel") or "web"),
    }


async def append_branch_sheet_row(
    branch_id: str,
    reg_info: Dict[str, Any],
    channel: str = "web",
    *,
    force_test: bool = False,
    override_webhook_url: Optional[str] = None,
    override_secret: Optional[str] = None,
    override_sheet_id: Optional[str] = None,
    override_tab_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Append an order/lead row to the branch's configured Google Sheets endpoint (Apps Script / Webhook)."""
    page_obj = database.get_page(str(branch_id))
    if not page_obj:
        return {"delivered": False, "skipped": True, "reason": "branch_not_found"}

    if str(page_obj["page_id"]) != str(branch_id) or not page_obj.get("is_active", True):
        return {"delivered": False, "skipped": True, "reason": "branch_unavailable"}
    if str(reg_info.get("page_id") or branch_id) != str(branch_id):
        return {"delivered": False, "skipped": True, "reason": "branch_mismatch"}
    cfg = get_branch_sheets_config(page_obj)
    if not force_test and not cfg["enabled"]:
        return {"delivered": False, "skipped": True, "reason": "sheets_sync_disabled"}

    spreadsheet_id = extract_spreadsheet_id(override_sheet_id) if override_sheet_id else cfg["spreadsheet_id"]
    tab_name = (override_tab_name or cfg["tab_name"] or "Orders").strip()
    webhook_url = (override_webhook_url if override_webhook_url is not None else cfg["webhook_url"]).strip()
    secret = (override_secret if override_secret is not None else cfg["webhook_secret"]).strip()

    row = build_sheet_row(
        branch_id=str(branch_id),
        branch_name=str(page_obj.get("name") or branch_id),
        reg_info=reg_info,
        channel=channel,
    )
    if force_test:
        row["is_test"] = True

    if not spreadsheet_id or not valid_tab(tab_name):
        _record_sheets_status(str(branch_id), False, 0, "Хүснэгтийн тохиргоог шалгана уу.", row=row)
        return {"delivered": False, "error": "Хүснэгтийн ID болон табын нэрийг шалгана уу."}

    if not webhook_url:
        err = "Google Apps Script / Webhook URL тохируулаагүй байна."
        _record_sheets_status(str(branch_id), False, 0, err, row=row)
        return {
            "delivered": False,
            "skipped": not force_test,
            "status_code": 0,
            "error": err,
            "spreadsheet_id": spreadsheet_id,
            "tab_name": tab_name,
            "row": row,
        }

    try:
        webhook_url = n8n_bridge.validate_n8n_webhook_url(webhook_url)
    except ValueError as exc:
        _record_sheets_status(str(branch_id), False, 0, "Webhook тохиргоо буруу байна.", row=row)
        return {
            "delivered": False,
            "skipped": False,
            "status_code": 0,
            "error": str(exc),
            "spreadsheet_id": spreadsheet_id,
            "tab_name": tab_name,
            "row": row,
        }

    envelope = {
        "spreadsheet_id": spreadsheet_id,
        "tab_name": tab_name,
        "branch_id": str(branch_id),
        "branch_name": str(page_obj.get("name") or branch_id),
        "row": row,
    }
    raw_body = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "Gerege-AI-Sheets-Sync/1.0",
        "X-Gerege-Branch-Id": str(branch_id),
        "X-Gerege-Tab": quote(tab_name, safe=""),
    }
    n8n_bridge.set_delivery_key(headers, branch_id, "sheets.append", row)
    if secret:
        headers["X-Gerege-Signature"] = n8n_bridge.sign_payload(raw_body, secret)

    try:
        async with httpx.AsyncClient(timeout=10.0, transport=n8n_bridge.AsyncWebhookTransport(), trust_env=False) as client:
            res = await client.post(webhook_url, content=raw_body, headers=headers)
            # Only retrieve Apps Script ContentService output, never forward the signed POST.
            if res.status_code in (302, 303) and httpx.URL(webhook_url).host == "script.google.com":
                location = res.headers.get("location", "")
                if location.startswith("https://script.googleusercontent.com/"):
                    res = await client.get(location)
        err_msg = n8n_bridge.delivery_error(res)
        ok = not err_msg
        _record_sheets_status(str(branch_id), ok, res.status_code, err_msg, row=row)
        return {
            "delivered": ok,
            "skipped": False,
            "status_code": res.status_code,
            "signed": bool(secret),
            "error": err_msg,
            "spreadsheet_id": spreadsheet_id,
            "tab_name": tab_name,
            "row": row,
        }
    except Exception as exc:
        err_msg = "Webhook илгээж чадсангүй. Холболтыг шалгана уу."
        _record_sheets_status(str(branch_id), False, 0, err_msg, row=row)
        logger.warning("Google Sheets sync failed for branch %s: %s", branch_id, type(exc).__name__)
        return {
            "delivered": False,
            "skipped": False,
            "status_code": 0,
            "signed": bool(secret),
            "error": err_msg,
            "spreadsheet_id": spreadsheet_id,
            "tab_name": tab_name,
            "row": row,
        }
