"""Native PDF Catalog/Price-List Importer & Per-Branch Google Sheets Sync Router."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

import agent
import database
import sheets_sync
from core import security as core_security

logger = logging.getLogger("integrations_router")
router = APIRouter(tags=["native-integrations"])


class SheetsConfigUpdate(BaseModel):
    page_id: Optional[str] = None
    enabled: Optional[bool] = None
    sheet_url_or_id: Optional[str] = Field(default=None, max_length=500)
    tab_name: Optional[str] = Field(default=None, max_length=120)
    webhook_url: Optional[str] = Field(default=None, max_length=500)
    webhook_secret: Optional[str] = Field(default=None, max_length=256)
    clear_secret: bool = False


class SheetsTestRequest(BaseModel):
    page_id: Optional[str] = None
    sheet_url_or_id: Optional[str] = Field(default=None, max_length=500)
    tab_name: Optional[str] = Field(default=None, max_length=120)
    webhook_url: Optional[str] = Field(default=None, max_length=500)
    webhook_secret: Optional[str] = Field(default=None, max_length=256)


@router.post("/api/knowledge/import-pdf")
async def import_pdf_catalog(
    request: Request,
    file: UploadFile = File(...),
    page_id: Optional[str] = Form(None),
    auto_train: bool = Form(True),
):
    """Upload a .pdf catalog/price list, extract text, and merge cleanly into ONLY the active branch's KB."""
    target_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=page_id or request.query_params.get("page_id"),
        require_auth=True,
        allow_admin_all=False,
        permission="knowledge:write",
    )

    page_obj = database.get_page(target_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{target_id}' салбар олдсонгүй.")

    fname = (file.filename or "catalog.pdf").strip()
    if not fname.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Зөвхөн .pdf өргөтгөлтэй файл оруулна уу.")

    pdf_bytes = await file.read(sheets_sync.MAX_PDF_BYTES + 1)
    if len(pdf_bytes) > sheets_sync.MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF файл 8 MB-аас хэтэрсэн байна.")
    try:
        pdf_res = sheets_sync.extract_pdf_text(pdf_bytes, filename=fname)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if pdf_res["is_scanned"]:
        raise HTTPException(
            status_code=422,
            detail=(
                f"'{fname}' PDF файлаас уншигдах текст олдсонгүй ({pdf_res['pages_read']} хуудас). "
                "Зөвхөн зураг/сканнердсан PDF байж болзошгүй — тексттэй PDF эсвэл үнийн жагсаалтаа хуулж оруулна уу."
            ),
        )

    existing_kb = sheets_sync._parse_kb(page_obj)
    services_added = 0
    faqs_added = 0
    category = str(page_obj.get("category") or "general")

    if auto_train:
        import onboarding_service

        extracted = onboarding_service.extract_business_knowledge(
            raw_text=pdf_res["text"],
            page_name=page_obj.get("name", ""),
            api_key=page_obj.get("gemini_api_key", ""),
        )
        new_services = extracted.get("services") or []
        new_faqs = extracted.get("faqs") or []
        category = str(extracted.get("category") or category)

        # Preserve `_integrations`, `bank`, `links` while merging extracted services/FAQs/company info
        prev_services = existing_kb.get("services") if isinstance(existing_kb.get("services"), list) else []
        prev_faqs = existing_kb.get("faqs") if isinstance(existing_kb.get("faqs"), list) else []
        def merge_unique(previous, incoming, key):
            merged = list(previous)
            seen = {str(item.get(key) or "").strip().casefold() for item in previous if isinstance(item, dict)}
            for item in incoming:
                name = str(item.get(key) or "").strip().casefold() if isinstance(item, dict) else ""
                if name and name not in seen:
                    merged.append(item)
                    seen.add(name)
            return merged, len(merged) - len(previous)

        merged_services, services_added = merge_unique(prev_services, new_services, "name")
        merged_faqs, faqs_added = merge_unique(prev_faqs, new_faqs, "question")

        prev_company = existing_kb.get("company") if isinstance(existing_kb.get("company"), dict) else {}
        ext_company = extracted.get("company") if isinstance(extracted.get("company"), dict) else {}
        merged_kb = {
            **existing_kb,
            "category": category,
            "company": {
                **prev_company,
                **{k: v for k, v in ext_company.items() if v},
            },
            "services": merged_services,
            "faqs": merged_faqs,
            "catalog_source_pdf": {
                "filename": fname,
                "pages_read": pdf_res["pages_read"],
                "chars_extracted": pdf_res["chars_extracted"],
                "excerpt": pdf_res["text"][:4000],
            },
        }
    else:
        prev_company = existing_kb.get("company") if isinstance(existing_kb.get("company"), dict) else {}
        description = str(prev_company.get("description") or "").strip()
        excerpt = pdf_res["text"][:3000].strip()
        if excerpt not in description:
            description = (description + "\n\n" + excerpt).strip()
        merged_kb = {
            **existing_kb,
            "company": {
                **prev_company,
                "description": description,
            },
            "catalog_source_pdf": {
                "filename": fname,
                "pages_read": pdf_res["pages_read"],
                "chars_extracted": pdf_res["chars_extracted"],
                "excerpt": pdf_res["text"][:4000],
            },
        }

    database.save_page(
        page_id=target_id,
        name=page_obj.get("name", "Page"),
        category=category,
        page_access_token=page_obj.get("page_access_token", ""),
        verify_token=page_obj.get("verify_token") or "",
        knowledge_json=json.dumps(merged_kb, ensure_ascii=False, indent=2),
        gemini_api_key=page_obj.get("gemini_api_key", ""),
        monthly_token_limit=page_obj.get("monthly_token_limit", 100000),
        is_active=(0 if page_obj.get("is_active") in (0, False) else 1),
    )
    agent.reset_sessions(target_id)

    try:
        database.record_audit_log(
            page_id=target_id,
            actor_role="operator",
            actor_id="pdf_import",
            action="knowledge.pdf.imported",
            resource_type="page",
            resource_id=target_id,
            details={
                "filename": fname[:120],
                "pages_read": pdf_res["pages_read"],
                "chars_extracted": pdf_res["chars_extracted"],
                "services_added": services_added,
                "faqs_added": faqs_added,
            },
        )
    except Exception as exc:
        logger.warning("PDF import audit skipped: %s", type(exc).__name__)

    return {
        "status": "success",
        "branch_id": target_id,
        "filename": fname,
        "pages_read": pdf_res["pages_read"],
        "chars_extracted": pdf_res["chars_extracted"],
        "services_extracted": services_added,
        "faqs_extracted": faqs_added,
        "preview_text": pdf_res["preview_text"],
        "message": (
            f"'{fname}' ({pdf_res['pages_read']} хуудас, {pdf_res['chars_extracted']} тэмдэгт) "
            f"амжилттай уншигдаж {services_added} үйлчилгээ/бараа, {faqs_added} FAQ салбарын мэдлэгт нэгтгэгдлээ!"
        ),
    }


@router.get("/api/sheets-sync/config")
async def get_sheets_sync_config(request: Request, page_id: Optional[str] = None):
    """Per-branch native Google Sheets Sync тохиргоо унших (нууц түлхүүр хэзээ ч ил гарахгүй)."""
    target_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="knowledge:read",
    )
    page_obj = database.get_page(target_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{target_id}' салбар олдсонгүй.")

    cfg = sheets_sync.get_branch_sheets_config(page_obj)
    return {
        "branch_id": target_id,
        "branch_name": page_obj.get("name", target_id),
        "enabled": cfg["enabled"],
        "sheet_url_or_id": cfg["sheet_url_or_id"],
        "spreadsheet_id": cfg["spreadsheet_id"],
        "tab_name": cfg["tab_name"],
        "webhook_url": cfg["webhook_url"],
        "has_secret": cfg["has_secret"],
        "webhook_secret_masked": cfg["webhook_secret_masked"],
        "health": cfg["health"],
    }


@router.post("/api/sheets-sync/config")
async def save_sheets_sync_config(payload: SheetsConfigUpdate, request: Request):
    """Per-branch Google Sheets URL/ID, Tab нэр, Webhook/Apps Script болон ON/OFF хадгалах."""
    target_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=payload.page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="knowledge:write",
    )
    try:
        cfg = sheets_sync.save_branch_sheets_config(
            page_id=target_id,
            enabled=payload.enabled,
            sheet_url_or_id=payload.sheet_url_or_id,
            tab_name=payload.tab_name,
            webhook_url=payload.webhook_url,
            webhook_secret=payload.webhook_secret,
            clear_secret=payload.clear_secret,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    try:
        database.record_audit_log(
            page_id=target_id,
            actor_role="operator",
            actor_id="sheets_sync_config",
            action="sheets_sync.config.updated",
            resource_type="page",
            resource_id=target_id,
            details={
                "enabled": cfg["enabled"],
                "has_sheet": bool(cfg["spreadsheet_id"]),
                "has_webhook": bool(cfg["webhook_url"]),
                "tab_name": cfg["tab_name"],
            },
        )
    except Exception as exc:
        logger.warning("sheets_sync config audit skipped: %s", type(exc).__name__)

    return {
        "status": "success",
        "message": "Google Sheets холболт амжилттай хадгалагдлаа!",
        "branch_id": target_id,
        "enabled": cfg["enabled"],
        "sheet_url_or_id": cfg["sheet_url_or_id"],
        "spreadsheet_id": cfg["spreadsheet_id"],
        "tab_name": cfg["tab_name"],
        "webhook_url": cfg["webhook_url"],
        "has_secret": cfg["has_secret"],
        "webhook_secret_masked": cfg["webhook_secret_masked"],
        "health": cfg["health"],
    }


@router.post("/api/sheets-sync/test")
async def test_sheets_sync(payload: SheetsTestRequest, request: Request):
    """Тухайн салбарын Google Sheets рүү тест мөр илгээж шалгах."""
    target_id = await core_security.enforce_tenant_scope(
        request,
        requested_page_id=payload.page_id,
        require_auth=True,
        allow_admin_all=False,
        permission="knowledge:write",
    )
    page_obj = database.get_page(target_id)
    if not page_obj:
        raise HTTPException(status_code=404, detail=f"'{target_id}' салбар олдсонгүй.")

    sample_reg = {
        "id": 9999,
        "name": "Тест Харилцагч",
        "phone": "99001122",
        "service_name": f"{page_obj.get('name', 'Салбар')} — Тест Захиалга",
        "amount": 55000,
        "address": "Улаанбаатар (Тест)",
        "status": "NEW",
    }
    res = await sheets_sync.append_branch_sheet_row(
        branch_id=target_id,
        reg_info=sample_reg,
        channel="facebook/instagram",
        force_test=True,
        override_webhook_url=payload.webhook_url if payload.webhook_url else None,
        override_secret=payload.webhook_secret if payload.webhook_secret else None,
        override_sheet_id=payload.sheet_url_or_id if payload.sheet_url_or_id else None,
        override_tab_name=payload.tab_name if payload.tab_name else None,
    )
    refreshed = sheets_sync.get_branch_sheets_config(database.get_page(target_id))
    return {
        "ok": bool(res.get("delivered")),
        "status_code": res.get("status_code", 0),
        "signed": bool(res.get("signed")),
        "error": res.get("error", ""),
        "spreadsheet_id": res.get("spreadsheet_id", ""),
        "tab_name": res.get("tab_name", "Orders"),
        "row_sent": res.get("row", {}),
        "health": refreshed["health"],
    }


@router.post("/api/sheets-sync/retry/{lead_id}")
async def retry_sheet_row(lead_id: int, request: Request, page_id: str):
    """Retry just the failed sheet write. Never replay payment, n8n or chat."""
    pid = await core_security.enforce_tenant_scope(
        request, requested_page_id=page_id, require_auth=True, allow_admin_all=False,
        permission="knowledge:write",
    )
    page = database.get_page(pid)
    cfg = sheets_sync.get_branch_sheets_config(page)
    if not page or not page.get("is_active") or not cfg["enabled"]:
        raise HTTPException(409, "Салбар болон хүснэгтийн холболтоо шалгана уу.")
    pending = sheets_sync._parse_kb(page)["_integrations"]["google_sheets"].get("pending_rows", {})
    lead = database.get_lead_by_id(lead_id)
    if not lead or str(lead["page_id"]) != str(pid) or str(lead_id) not in pending:
        raise HTTPException(404, "Дахин илгээх бүртгэл олдсонгүй.")
    if not database.claim_notification_lock(f"sheet_retry:{pid}:{lead_id}", channel="sheets", ttl_seconds=30):
        raise HTTPException(409, "30 секунд хүлээгээд дахин шалгана уу.")
    lead["amount"] = pending[str(lead_id)].get("amount", 0)
    result = await sheets_sync.append_branch_sheet_row(pid, lead, channel=lead.get("channel") or "web")
    if not result.get("delivered"):
        raise HTTPException(502, "Мөр илгээгдсэнгүй. Холболтоо шалгана уу.")
    return {"ok": True, "registration_id": lead_id}
