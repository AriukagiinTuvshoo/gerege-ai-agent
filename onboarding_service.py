"""
1-Click AI Onboarding Service — Хэрэглэгчийн үнийн жагсаалт / FB постын түүхий текстээс
байгууллагын мэдээлэл, салбарын төрөл, үйлчилгээний үнэ, FAQ-г автоматаар бүтэцжүүлэх.

- Gemini API түлхүүр байвал Gemini-ээр ухаалгаар задална.
- Түлхүүр байхгүй эсвэл гадаад сүлжээ тасарсан үед Монгол хэлний ухаалаг дүрмээр (fallback)
  найдвартай задалж, хэзээ ч хоосон алдаа гаргахгүй.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

VALID_CATEGORIES = {
    "salon",
    "shop",
    "cargo",
    "clinic",
    "course",
    "restaurant",
    "realestate",
    "entertainment",
    "general",
}


def detect_category(text: str) -> str:
    t = (text or "").lower()
    if any(w in t for w in ["карго", "cargo", "эрээн", "ачаа", "тээвэр", "кг", "чингэлэг"]):
        return "cargo"
    if any(w in t for w in ["салон", "salon", "гоо сайхан", "beauty", "гелин", "сормуус", "хумс", "маникюр", "үсчин", "арьс цэвэрлэгээ", "арьс арчилгаа"]):
        return "salon"
    if any(w in t for w in ["эмнэлэг", "clinic", "шүд", "dental", "эмч", "үзлэг"]):
        return "clinic"
    if any(w in t for w in ["сургалт", "академи", "course", "academy", "ielts", "хичээл", "анги"]):
        return "course"
    if any(w in t for w in ["ресторан", "хоол", "restaurant", "cafe", "кофе", "пицца", "меню"]):
        return "restaurant"
    if any(w in t for w in ["үл хөдлөх", "байр", "орон сууц", "realestate", "мкв", "түрээс"]):
        return "realestate"
    if any(w in t for w in ["кино", "драма", "drama", "vip суваг", "цуврал"]):
        return "entertainment"
    if any(w in t for w in ["дэлгүүр", "shop", "бараа", "хувцас", "гутал", "хүргэлт", "захиалга", "размер", "өнгө"]):
        return "shop"
    return "general"


def _extract_price_str(segment: str) -> str:
    m = re.search(r"(\d[\d,\.\s]{1,10})\s*(₮|төг|төгрөг|mnt|k|к)\b", segment, re.IGNORECASE)
    if not m:
        m = re.search(r"(\d{1,3}(?:,\d{3})+|\d{4,7})\s*(₮)?", segment)
    if not m:
        return ""
    raw_num = re.sub(r"[^\d]", "", m.group(1))
    if not raw_num:
        return ""
    val = int(raw_num)
    unit = (m.group(2) or "").lower() if m.lastindex and m.lastindex >= 2 else ""
    if unit in ("k", "к") and val < 10000:
        val *= 1000
    return f"{val:,}₮"


def _parse_deterministic(raw_text: str, page_name: str = "") -> Dict[str, Any]:
    text = (raw_text or "").strip()
    category = detect_category(f"{page_name} {text}")

    phone_match = re.search(r"\b([6-9]\d{7})\b", text)
    phone = phone_match.group(1) if phone_match else ""

    hours_match = re.search(
        r"(\d{1,2}:\d{2}\s*[-–—]\s*\d{1,2}:\d{2}|24/7|өдөр бүр[^\n,\.]*)",
        text,
        re.IGNORECASE,
    )
    working_hours = hours_match.group(1).strip() if hours_match else "10:00 - 20:00"

    addr_match = re.search(r"(?:хаяг|байршил|address)\s*[:\-]?\s*([^\n]+)", text, re.IGNORECASE)
    address = addr_match.group(1).strip().rstrip(".") if addr_match else ""

    # Үйлчилгээ болон үнэ задлах (мөрөөр эсвэл таслалаар)
    services: List[Dict[str, str]] = []
    candidates = re.split(r"[\n•▪◦]+|(?<=\d₮)\s*,\s*|(?<=төг)\s*,\s*", text)
    seen_names: set[str] = set()
    for line in candidates:
        chunk = line.strip(" -–—•*")
        if len(chunk) < 3:
            continue
        # Хаяг/утас/цагийн мөрийг алгасах
        if re.match(r"^(хаяг|утас|цагийн хуваарь|байршил|данс)\b", chunk, re.IGNORECASE):
            continue
        price_str = _extract_price_str(chunk)
        if not price_str:
            continue
        # Үнийн хэсгийг хасаад нэрийг нь авах
        name_part = re.sub(
            r"[-–—:]*\s*\d[\d,\.\s]{0,10}\s*(₮|төг|төгрөг|mnt|k|к)?\b.*",
            "",
            chunk,
            flags=re.IGNORECASE,
        ).strip(" -–—:.,|")
        if "—" in name_part:
            name_part = name_part.split("—")[-1].strip()
        if not name_part or len(name_part) < 2:
            continue
        key = name_part.lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        services.append(
            {
                "name": name_part[:80],
                "price": price_str,
                "episodes": price_str,
                "description": chunk[:160],
                "status": "Бэлэн",
            }
        )

    company_name = (page_name or "").strip()
    if not company_name:
        first_line = text.splitlines()[0].strip() if text else "Шинэ салбар"
        company_name = first_line.split("—")[0].split("-")[0].strip()[:60] or "Шинэ салбар"

    contact_line = " | ".join(part for part in [working_hours, f"Утас: {phone}" if phone else "", address] if part)

    # Автомат FAQ үүсгэх
    faqs: List[Dict[str, str]] = []
    if services:
        top_prices = ", ".join(f"{s['name']} ({s['price']})" for s in services[:5])
        faqs.append(
            {
                "question": "Үйлчилгээ болон үнэ тариф ямар байна вэ?",
                "answer": f"Манай гол үнэ тариф: {top_prices}. Дэлгэрэнгүй захиалга өгөх бол бичээрэй!",
                "q": "Үйлчилгээ болон үнэ тариф ямар байна вэ?",
                "a": f"Манай гол үнэ тариф: {top_prices}. Дэлгэрэнгүй захиалга өгөх бол бичээрэй!",
            }
        )
    if contact_line:
        faqs.append(
            {
                "question": "Цагийн хуваарь, хаяг болон холбогдох утас?",
                "answer": contact_line,
                "q": "Цагийн хуваарь, хаяг болон холбогдох утас?",
                "a": contact_line,
            }
        )
    action_answer = (
        "Та өөрийн нэр, утасны дугаар болон хүссэн өдөр, цагаа бичээд шууд захиалга өгөх боломжтой!"
        if category in ("salon", "clinic", "restaurant", "course")
        else "Та авах бараа/үйлчилгээний нэр, тоо ширхэг болон утасны дугаараа бичээрэй — бид шууд бүртгэж өгье!"
    )
    faqs.append(
        {
            "question": "Хэрхэн захиалга өгөх вэ?",
            "answer": action_answer,
            "q": "Хэрхэн захиалга өгөх вэ?",
            "a": action_answer,
        }
    )

    return {
        "category": category,
        "company": {
            "name": company_name,
            "phone": contact_line or phone or working_hours,
            "working_hours": working_hours,
            "address": address,
            "description": text[:400],
        },
        "services": services,
        "dramas": services,
        "faqs": faqs,
        "mode": "smart_local",
    }


def _try_gemini_extract(raw_text: str, page_name: str, api_key: str, model: str) -> Dict[str, Any] | None:
    if not api_key:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        prompt = f"""Доорх Монгол бизнесийн түүхий текстээс бүтэцлэгдсэн JSON гарга.
ЗӨВХӨН цэвэр JSON буцаа (markdown код блок хэрэггүй):
{{
  "category": "salon | shop | cargo | clinic | course | restaurant | realestate | entertainment | general",
  "company": {{
    "name": "Байгууллагын нэр",
    "phone": "Цагийн хуваарь, утас, хаяг нэгтгэсэн мөр",
    "working_hours": "Цагийн хуваарь",
    "address": "Хаяг",
    "description": "Товч цэгцтэй танилцуулга (2-3 өгүүлбэр)"
  }},
  "services": [
    {{"name": "Үйлчилгээ/барааны нэр", "price": "45,000₮", "description": "Товч тайлбар"}}
  ],
  "faqs": [
    {{"question": "Асуулт", "answer": "Тодорхой найрсаг хариулт"}}
  ]
}}

Одоогийн нэр: {page_name}
Түүхий мэдээлэл:
{raw_text[:3000]}"""

        resp = client.models.generate_content(
            model=model or "gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.2,
                response_mime_type="application/json",
            ),
        )
        raw_out = (resp.text or "").strip()
        raw_out = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_out, flags=re.S)
        data = json.loads(raw_out)
        if not isinstance(data, dict):
            return None

        cat = str(data.get("category") or "general").lower().strip()
        if cat not in VALID_CATEGORIES:
            cat = detect_category(raw_text)

        services = []
        for item in data.get("services") or []:
            if isinstance(item, dict) and item.get("name"):
                price = str(item.get("price") or "")
                desc = str(item.get("description") or "")
                services.append(
                    {
                        "name": str(item["name"])[:80],
                        "price": price,
                        "episodes": price,
                        "description": desc[:160],
                        "status": desc[:60] or "Бэлэн",
                    }
                )

        faqs = []
        for f in data.get("faqs") or []:
            if isinstance(f, dict) and f.get("question") and f.get("answer"):
                q = str(f["question"])[:200]
                a = str(f["answer"])[:400]
                faqs.append({"question": q, "answer": a, "q": q, "a": a})

        comp = data.get("company") if isinstance(data.get("company"), dict) else {}
        return {
            "category": cat,
            "company": {
                "name": str(comp.get("name") or page_name or "Шинэ салбар")[:80],
                "phone": str(comp.get("phone") or comp.get("working_hours") or "")[:160],
                "working_hours": str(comp.get("working_hours") or "")[:80],
                "address": str(comp.get("address") or "")[:160],
                "description": str(comp.get("description") or raw_text[:300])[:500],
            },
            "services": services,
            "dramas": services,
            "faqs": faqs,
            "mode": "gemini",
        }
    except Exception as exc:
        logger.warning("Auto-onboard Gemini fallback triggered: %s", exc)
        return None


def extract_business_knowledge(
    raw_text: str,
    page_name: str = "",
    api_key: str = "",
    model: str = "",
) -> Dict[str, Any]:
    effective_key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    effective_model = (model or os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()

    if effective_key:
        ai_result = _try_gemini_extract(raw_text, page_name, effective_key, effective_model)
        if ai_result:
            return ai_result

    return _parse_deterministic(raw_text, page_name=page_name)
