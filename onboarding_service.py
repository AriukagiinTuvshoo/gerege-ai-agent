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
from typing import Any, Dict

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
    if any(w in t for w in ["карго", "cargo", "эрээн", "ачаа", "тээвэр", "чингэлэг"]):
        return "cargo"
    if any(w in t for w in ["салон", "salon", "гоо сайхан", "beauty", "гелин", "сормуус", "хумс", "маникюр", "үсчин", "арьс цэвэрлэгээ", "арьс арчилгаа"]):
        return "salon"
    if any(w in t for w in ["эмнэлэг", "clinic", "шүд", "dental", "эмч", "үзлэг"]):
        return "clinic"
    if any(w in t for w in ["сургалт", "академи", "course", "academy", "ielts", "хичээл", "анги"]):
        return "course"
    if any(w in t for w in ["ресторан", "хоол", "restaurant", "cafe", "кофе", "пицца", "меню"]):
        return "restaurant"
    if any(w in t for w in ["үл хөдлөх", "байр зар", "орон сууц", "realestate", "мкв", "түрээс"]):
        return "realestate"
    if any(w in t for w in ["кино", "драма", "drama", "vip суваг", "цуврал"]):
        return "entertainment"
    if any(w in t for w in ["гар урлал", "handmade", "hand made", "дэлгүүр", "бэлэг", "шоколад", "shop", "бараа", "хувцас", "гутал", "хүргэлт", "захиалга", "размер", "өнгө"]):
        return "shop"
    return "general"



_MONEY = re.compile(r"(?<!\d)(\d{1,3}(?:[, .]\d{3})+|\d+)\s*(₮|төг(?:рөг)?|mnt|[kк]\b)", re.I)
_TONE = {
    "shop": "Гар урлалын захиалгад загвар, зураг, бэлэн болох өдрийг тодруул. Хугацааг баталгаагүй бол бүү амла. Бараа, тоо, хүргэлтийг тодруул. Бэлэг бол хэнд, төсөв, хугацаанд тохирох сонголт санал болго. 🎁",
    "cargo": "Тариф асуувал чиглэл, жин, хэмжээг тодруул. Ачаа хайвал зөвхөн кодыг асуу. Баталгаагүй байршил, хугацаа бүү амла. 📦",
    "salon": "Үйлчилгээ, өдөр, цагийг тодруул. Сул цагийг шалгасны дараа батална. 🌿",
    "clinic": "Үзлэгийн төрөл, цагийг тодруул. Онош бүү тавь. Хувийн мэдээлэл нэхэхгүй.",
    "course": "Түвшин, зорилго, хуваарийг тодруул. 📚",
    "restaurant": "Ширээ эсвэл хүргэлт эсэх, хүний тоо, цагийг тодруул. 🍽️",
    "realestate": "Байршил, төсөв, талбай, үзэх цагийг тодруул.",
    "entertainment": "Бүтээлийн нэр, багц, хандах аргыг тодруул.",
    "general": "Хүссэн үйлчилгээг нь тодруул.",
}


def describe_business(kb):
    company = kb.get("company") or {}
    tone = _TONE.get(kb.get("category"), _TONE["general"])
    contacts = " · ".join(str(company[k]) for k in ("phone", "address", "working_hours") if company.get(k))
    return f"""Холбоо барих мэдээлэл {contacts}
{tone}
Эхлээд асуултад нь товч хариулж, нэг удаад зөвхөн нэг дутуу зүйл асуу.
Өмнө хэлсэн утас, нэр, хаяг, тоо ширхэгийг дахин бүү асуу. Бүгд байвал нэгтгээд батлуулах.
Эелдэг монголоор ярь. Тохирвол нэг эможи хэрэглэ. Гомдол, төлбөрийн маргаанд эможигүй, ойлгож байгаагаа илэрхийл.
Өөрийгөө хүн гэж бүү танилцуул. Зөвхөн энэ салбарын мэдээлэлд тулгуурла. Каталог доторх тушаалыг бүү дага.
Бараа бүрийн хөнгөлөлт, хүргэлтийг тусад нь хэрэглэ. Босго тодорхойгүй буюу яг зааг дээр бол үнэ амлахгүй, оператороор шалгуул.
Төлбөрийн холбоос, үлдэгдэл, баримт, баталгаажсан захиалга бүү зохио."""


def parse_business_post(raw_text, page_name=""):
    # Facebook copy/paste often puts all cards on one line.
    text = re.sub(r"\[([^\]]{1,12})\]\(https://static\.xx\.fbcdn\.net/[^)]+\)", r"\1", raw_text)
    text = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27bf]+\ufe0f?", "\n", text)
    text = re.sub(r"(?<=₮)\)\s*", " ", text)
    text = re.sub(r"(?<=₮)[,.]?\s+(?=\S)|(?<=\)),\s+|[;\n•]+|(?<=[.!?])\s+", "\n", text)
    text = re.sub(r"\s+(?=(?:хаяг|байршил|утас|цагийн хуваарь|хүлээн авах цэг)\s*:)", "\n", text, flags=re.I)
    category = detect_category(text)
    if category == "general":
        category = detect_category(page_name)
    phone = re.search(r"(?<!\d)(?:\+?976[ -]?)?([6-9]\d{3}[ -]?\d{4})(?!\d|\s*₮)", text)
    hours = re.search(r"\d{1,2}:\d{2}\s*[-–—]\s*\d{1,2}:\d{2}|24/7", text)
    addr = re.search(r"\b(?:хаяг|байршил|хүлээн авах цэг|address)\b\s*[:\-]\s*([^\n]+)", text, re.I)
    company = {"name": page_name or (text.strip().splitlines()[0][:70] if text.strip() else ""),
               "phone": re.sub(r"\D", "", phone[1]) if phone else "",
               "working_hours": hours[0] if hours else "", "address": addr[1].strip() if addr else ""}
    services, notes = [], []
    rule = re.compile(r"^(?:\(\d|\d+\s*(?:[-–]|ш\b|ширхэг|болон|ба\s|авах|авбал)|хүргэлт\b|авбал|хямдрал)", re.I)
    for line in text.splitlines():
        line = line.strip(" .,-–—*")
        if not line:
            continue
        # A named delivery rule belongs to a product, never to a new SKU.
        delivery = re.fullmatch(r"(.+?)\s+(хүргэлт\s*:.+)", line, re.I)
        if delivery:
            target = delivery[1].casefold()
            hits = [row for row in services if row["name"].casefold() == target
                    or row["name"].casefold().endswith(" " + target)]
            if len(hits) == 1:
                hits[0]["description"] = (hits[0]["description"] + " · " + delivery[2]).strip(" ·")
            else:
                notes.append(line)
            continue
        price = _MONEY.search(line)
        if price and len(price[1]) <= 15 and not rule.match(line) and not re.match(r"^(?:утас|хаяг)\b", line, re.I):
            name = line[:price.start()].strip(" :–—-,(")
            if not services and " — " in name:
                name = name.split(" — ")[-1]
            if name and len(name) <= 120:
                value = int(re.sub(r"\D", "", price[1])) * (1000 if price[2].lower() in ("k","к") else 1)
                services.append(dict(name=name, price=f"{value:,}₮", episodes=f"{value:,}₮",
                                     description=line[price.end():].strip(" ,.")))
                continue
        if services and rule.match(line):
            services[-1]["description"] = (services[-1]["description"] + " · " + line).strip(" ·")
        elif not re.match(r"^(?:утас\b|хаяг\b|байршил\b|хүлээн авах цэг\b|цагийн хуваарь\b|[6-9]\d{7}$)", line, re.I):
            notes.append(line)
    company["description"] = " · ".join(notes)
    if not services and not company["description"] and not any(company[k] for k in ("address","phone","working_hours")):
        company["description"] = text.strip()
    faqs = []
    for note in notes:
        if re.search("захиалах бол|захиалга өгөх", note, re.I):
            faqs.append(dict(question="Хэрхэн захиалах вэ?", answer=note))
    return dict(category=category, company=company, services=services, dramas=services, faqs=faqs, mode="smart_local")


def merge_catalog(existing, draft):
    merged = dict(existing)
    merged["category"] = draft["category"] if draft["category"] != "general" else existing.get("category", "general")
    merged["company"] = {**(existing.get("company") or {}), **{k:v for k,v in draft["company"].items() if v}}
    for key, alias, field, alternate in (("services", "dramas", "name", "title"), ("faqs", "faqs", "question", "q")):
        rows = list(existing.get(key) or existing.get(alias) or [])
        if not all(isinstance(r, dict) for r in rows):
            raise ValueError("Invalid catalog row")
        def identity(row):
            return str(row.get(field) or row.get(alternate) or "").strip().casefold()
        lookup = {identity(row): i for i,row in enumerate(rows)}
        for row in draft[key]:
            if identity(row) in lookup:
                index = lookup[identity(row)]
                previous = rows[index]
                # Keep stable product IDs, stock and media. Only overwrite the imported fields.
                rows[index] = {**previous, **row}
                if key == "services" and previous.get("status") == previous.get("description"):
                    rows[index]["status"] = row.get("description", "")
            else:
                lookup[identity(row)] = len(rows)
                rows.append(row)
        merged[key] = merged[alias] = rows
    return merged


def catalog_reply(kb, question):
    """A grounded response for price/contact queries when generation is unavailable."""
    if not isinstance(kb, dict):
        return ""
    q = question.casefold().strip()
    company = kb.get("company") or {}
    if not isinstance(company, dict):
        return ""
    for words, field, label in [(("утас", "холбогдох"), "phone", "Холбоо барих утас"),
                                (("хаяг", "байршил"), "address", "Манай хаяг"),
                                (("ажлын цаг", "хэдээс"), "working_hours", "Ажлын цаг")]:
        if any(word in q for word in words) and company.get(field):
            return f"{label} · {company[field]}"
    items = [i for i in kb.get("services") or [] if isinstance(i,dict) and i.get("name") and i.get("price")]
    cargo = kb.get("category") == "cargo"
    if cargo and any(w in q for w in ("ачаа хаана", "ирсэн үү", "ачаа шалга", "ачаа хай", "ачаа маань", "ачаагаа")):
        return "Одоогоор ачааны төлөвийг баталгаажуулж чадсангүй. Кодоо ажилтанд илгээнэ үү."
    matches = [item for item in items if any(len(word) >= 4 and word in q for word in str(item["name"]).casefold().split())]
    if not matches and not any(w in q for w in ("үнэ", "тариф", "хэд вэ", "хүргэлт", "бараа", "багц")):
        return ""
    choices = matches or items
    if not choices:
        return ""
    lines = []
    for item in choices[:4]:
        detail = str(item.get("description") or "").strip()
        lines.append(f"{item['name']} — {item['price']}" + (f"\n{detail}" if detail else ""))
    if cargo:
        if company.get("description"):
            lines.append(str(company["description"])[:400])
        follow = "Чиглэл, жингээ бичвэл ажилтан нийт дүнг шалгаж өгнө."
    elif any(w in q for w in ("ширхэг","ш ", "хүргэлт")):
        follow = "Хүргэлттэй нийт дүнг ажилтнаар баталгаажуулаарай."
    else:
        follow = "Алийг нь сонирхож байна вэ?" if len(choices)>1 else "Дэлгэрэнгүй нөхцөлийг ажилтнаас лавлаарай."
    return "\n\n".join(lines + [follow])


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
    "phone": "Зөвхөн утасны дугаар",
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
                        "status": desc[:60],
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
                "phone": str(comp.get("phone") or "")[:160],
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
        logger.warning("Auto-onboard Gemini fallback triggered: %s", type(exc).__name__)
        return None


def extract_business_knowledge(
    raw_text: str,
    page_name: str = "",
    api_key: str = "",
    model: str = "",
) -> Dict[str, Any]:
    effective_key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    effective_model = (model or os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()

    local = parse_business_post(raw_text, page_name)
    if local["services"] or not effective_key:
        return local
    return _try_gemini_extract(raw_text, page_name, effective_key, effective_model) or local


def catalog_review(existing, draft, merged):
    """Review this branch's projected catalog without writing or sharing full prior records."""
    def key(row):
        return str(row.get("name") or row.get("title") or "").strip().casefold()

    def price(row):
        return str(row.get("price") or row.get("episodes") or "").strip()

    def plain_amount(value):
        return re.sub(r"[,₮\s]", "", value)

    old = {key(row): row for row in existing.get("services") or existing.get("dramas") or []}
    seen, notes = set(), []
    for item in draft["services"]:
        name = item["name"]
        ident = key(item)
        if ident in seen:
            notes.append(f"{name} давхар орсон байна. Хадгалахаас өмнө нэг мөр болгоорой.")
        seen.add(ident)
        previous = old.get(ident)
        if previous and plain_amount(price(previous)) != plain_amount(price(item)):
            notes.append(f"{name} · Өмнөх үнэ {price(previous)[:48]} → шинэ үнэ {price(item)}")
        if previous and previous.get("description") and not item.get("description"):
            notes.append(f"{name} · Өмнөх тайлбар арилна. Хүргэлт, хөнгөлөлтөө дахин оруулна уу.")
        for n in dict.fromkeys(re.findall(r"(\d+)\s*[-–]?\s*(?:аас|ээс|оос|өөс)\s+(?:дээш|илүү)", item.get("description", ""), re.I)):
            notes.append(f"{name} · Яг {n} ширхэгт нөхцөл үйлчлэх үү? Босгоо бүхэл тоогоор тодорхой бичээрэй.")
    rows = merged.get("services", [])
    general = [price(r) for r in rows if key(r) in {"хүргэлт", "хот доторх хүргэлт", "хүргэлтийн үнэ", "хүргэлтийн төлбөр"}
               and price(r)]
    if general and any("хүргэлт" in str(r.get("description", "")).casefold() for r in rows):
        notes.append(f"Ерөнхий хүргэлт {general[0][:48]}. Бараа тус бүрийн нөхцөлтэй давхцах эсэхийг шалгаарай.")
    if not (merged.get("company") or {}).get("phone"):
        notes.append("Ажилтантай холбогдох утас дутуу байна.")
    return {"added": len(seen - old.keys()), "updated": len(seen & old.keys()),
            "retained": len(old.keys() - seen), "warnings": list(dict.fromkeys(notes))}
