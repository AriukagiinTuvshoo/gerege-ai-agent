from onboarding_service import parse_business_post
from catalog_estimate import estimate_quote

POST = ("Зурагтай шоколад — 15,000₮\n5-аас дээш авбал 12,000₮\n"
        "Хүргэлт: 1-2ш 6,000₮ • 3-аас дээш ҮНЭГҮЙ\n"
        "Модтой багц — 25,000₮\n2-оос дээш авбал хүргэлт ҮНЭГҮЙ")


def test_quote_uses_only_explicit_terms():
    kb = parse_business_post(POST, "Дэлгүүр")
    assert "36,000₮" in estimate_quote(kb, "Шоколад 2ш хэд вэ?")
    assert "72,000₮" in estimate_quote(kb, "Шоколад 6 ширхэг хэд вэ?")
    for q in ["Шоколад 3ш", "Шоколад 5ш", "Шоколад 1.5ш", "Шоколад 1ш модтой багц 4ш", "Модтой багц 2ш"]:
        result = estimate_quote(kb, q + " хэд вэ?")
        assert result and "₮" not in result
    assert not estimate_quote(kb, "Шоколад 4ш авъя 99000000 үнэ хэд вэ?")
    assert not estimate_quote(kb, "Шоколад 2ш захиалъя")


def test_cargo_estimate_does_not_include_shop_or_infer_discounts():
    kb = parse_business_post("Гэрэгэ Карго — Эрээнээс УБ 1 кг 4,500₮", "Карго")
    assert "13,500₮" in estimate_quote(kb, "Эрээнээс УБ 3 кг хэд вэ?")
    assert "₮" not in estimate_quote(kb, "Оросоос 3 кг хэд вэ?")
    assert not estimate_quote(kb, "Шоколад 2ш хэд вэ?")


def test_handmade_post_named_delivery_and_short_rules():
    kb = parse_business_post("🌲 Модтой багц — 25,000₮ 🎉 2-оос дээш хүргэлт ҮНЭГҮЙ "
                             "🍫 Зурагтай шоколад — 15,000₮ 🔥 5-аас дээш 12,000₮ "
                             "🚚 Шоколад хүргэлт: 1-2ш 6,000₮ • 3-аас дээш ҮНЭГҮЙ "
                             "👑 VIP Монита багц — 38,000₮ 🎁 хүргэлт ҮНЭГҮЙ", "Гар урлал")
    assert len(kb["services"]) == 3 and kb["category"] == "shop"
    for query, total in [("shokolad 2sh hed", "36,000"), ("Шоколад 6ш хэд", "72,000"),
                         ("Модтой багц 3ш хэд", "75,000"), ("VIP Монита 1ш хэд", "38,000")]:
        assert total + "₮" in estimate_quote(kb, query)
