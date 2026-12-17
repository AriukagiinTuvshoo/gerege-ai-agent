"""Conservative, branch-local estimates. Never authorize an invoice here."""
import re

_MONEY = r"(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{0,8})₮"
_LIMIT = r"(\d{1,4})-(?:аас|ээс|оос|өөс) дээш"
_CHECK = "Нийт дүнг ажилтнаар баталгаажуулаарай."


def _amount(value):
    return int(value[:-1].replace(",", ""))


def _shipping(detail, count):
    if re.fullmatch(r"хүргэлт үнэгүй(?:, \d+ төрлийн бэлэг нэг дор!)?", detail):
        return 0
    free = re.fullmatch(_LIMIT + r"(?: авбал)? хүргэлт үнэгүй", detail)
    if free and count > int(free[1]):
        return 0
    tier = re.fullmatch(r"хүргэлт: 1[-–](\d+)ш (" + _MONEY + r") · " + _LIMIT + " үнэгүй", detail)
    if tier and int(tier[1]) < int(tier[3]):
        if count <= int(tier[1]):
            return _amount(tier[2])
        if count > int(tier[3]):
            return 0
    return None


def estimate_quote(kb, text):
    if not isinstance(kb, dict) or not isinstance(kb.get("services"), list):
        return ""
    q = text.casefold().strip()
    q = re.sub(r"\bshokolad\b", "шоколад", q)
    q = re.sub(r"\bmodtoi\b", "модтой", q)
    q = re.sub(r"\bmonita\b", "монита", q)
    if not re.search(r"\b(?:үнэ|хэд|тариф|нийт|hed|une|niit)\b", q) or re.search(r"\d{7}", q):
        return ""
    weight = kb.get("category") == "cargo"
    if not weight and kb.get("category") != "shop":
        return ""
    units = r"(?:кг|kg|килограмм)" if weight else r"(?:ш|ширхэг|sh|shirheg)"
    if not re.search(r"\d\s*" + units + r"\b", q):
        return ""
    qty = re.search(r"(?<![\d.,+\-])([1-9]\d{0,3})\s*" + units + r"\b", q)
    if not qty or len(re.findall(r"\d+", q)) != 1:
        return "Нэг удаад нэг бараа эсвэл нэг чиглэлийн бүхэл тоо хэмжээг бичээрэй. " + _CHECK
    n = int(qty[1])
    matches = []
    for item in kb["services"]:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        words = re.findall(r"[а-яөүa-z]{3,}", str(item["name"]).casefold())
        if any(w not in {"багц", "хүргэлт", "зурагтай", "карго"} and
               re.search(r"\b" + re.escape(w) + r"(?:ны|ний|ын|ийн|ыг|ийг)?\b", q) for w in words):
            matches.append(item)
    if len(matches) != 1:
        return "Чиглэлээ тодруулж бичнэ үү." if weight else "Барааны нэр, тоо ширхгийг тус тусад нь бичнэ үү."
    item = matches[0]
    name, price = str(item["name"]), str(item.get("price", "")).strip()
    if not re.fullmatch(_MONEY, price):
        return _CHECK
    unit = _amount(price)
    detail = " ".join(str(item.get("description") or "").casefold().split())
    if weight:
        if not re.search(r"\b1\s*кг$", name.casefold()) or detail:
            return f"{name} — {price}. " + _CHECK
        return (f"{name} — {price}. {n} кг суурь тарифаар {unit*n:,}₮. "
                "Хөнгөлөлт, овор болон нэмэлт үйлчилгээг оруулаагүй. " + _CHECK)
    discount = re.match(_LIMIT + r"(?: авбал)? (" + _MONEY + r") · ", detail)
    if discount:
        threshold = int(discount[1])
        if n == threshold or _amount(discount[2]) >= unit:
            return f"{name} · {n} ширхэгт хөнгөлөлт үйлчлэх эсэхийг тодруулах шаардлагатай. " + _CHECK
        if n > threshold:
            unit = _amount(discount[2])
        detail = detail[discount.end():]
    fee = _shipping(detail, n)
    if fee is None:
        return f"{name} · {n} ширхэгийн хүргэлт, үнийн нөхцөлийг тодруулах шаардлагатай. " + _CHECK
    delivery = f"{fee:,}₮" if fee else "үнэгүй"
    return (f"{name} · {n} × {unit:,}₮ = {unit*n:,}₮. "
            f"Хүргэлт {delivery}. Нийт {unit*n+fee:,}₮. " + _CHECK)
