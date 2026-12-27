"""Prezentacja listy zakupów: kategorie sklepowe, ilości do kupienia i eksport."""

from __future__ import annotations

import csv
import io
import math
import re
from typing import Any

ShoppingItem = dict[str, Any]
OTHER = "Inne"

# Kolejność ma znaczenie: wygrywa pierwsza kategoria, której wzorzec pasuje do
# początku nazwy. Dlatego np. „Ser typu…” i „Papryka słodka” są przed warzywami.
CATEGORY_RULES: list[tuple[str, str]] = [
    ("Przyprawy i dodatki", (
        r"aromat|wanilia|sól|pieprz|papryka (słodka|ostra|wędzona)|płatki chilli|curry|cynamon"
        r"|czosnek granulowany|gałka|imbir mielony|kminek|kumin|kurkuma|majeranek|oregano"
        r"|liść|ziele|zioła|przyprawa|proszek do|\w+ (suszona|suszony|suszone)$(?<!morele suszone)"
        r"(?<!śliwki suszone)"
    )),
    ("Mięso i wędliny", (
        r"mięso|wołowina|wieprzowina|schab|polędwica|udo|wątróbka|boczek|chorizo|salami|szynka"
        r"|kabanosy|kiełbasa|parówki|frankfurterki|filet wędzony|wędlina"
    )),
    ("Ryby i owoce morza", r"łosoś|śledź|tuńczyk|makrela|pstrąg|dorsz|krewetki"),
    ("Mrożonki", r"mieszanka meksykańska|warzywa chińskie|zupa|groszek mrożony|fasolka|big milk"),
    ("Nabiał i jajka", (
        r"jajko|jogurt|skyr|ser |serek|twarożek|kefir|maślanka|mleko (1,5|wysoko)|masło extra"
        r"|śmietan|burrata|parmezan|pudding"
    )),
    ("Pieczywo i wypieki", (
        r"chleb|bułka (?!tarta)|bajgiel|półbagietka|focaccia|pita|pinsa|placek|tortilla|wafle|ciasto"
    )),
    ("Owoce", (
        r"ananas|banan|borówki|brzoskwinia|cytryna|granat|gruszka|jabłko|kiwi|limonka|maliny"
        r"|mandarynki|mango|pomarańcza|truskawki|winogrona|wiśnie|skórka z"
    )),
    ("Orzechy, nasiona i bakalie", (
        r"orzechy|mieszanka orzechów|migdały|płatki migdałów|nasiona|pestki|sezam|siemię|wiórki"
        r"|daktyle|morele|śliwki"
    )),
    ("Produkty sypkie i makarony", (
        r"mąka|kasza|ryż|makaron|płatki|komosa|bułka tarta|skrobia|soczewica|gnocchi|cukier"
        r"|ksylitol|erytrol|puder|budyń|kakao|drożdże|odżywka|świeże tortellini"
    )),
    ("Konserwy, sosy i oleje", (
        r"olej|oliwa|oliwki|ocet|sos|sok|ketchup|majonez|musztarda|koncentrat|passata|pesto|pasta"
        r"|żółta pasta|pomidory z puszki|pomidory? suszon|ciecierzyca|kukurydza|fasola|bulion"
        r"|kapary|chrzan|hummus|tahini|masło orzechowe|ogórek konserwowy|żurawina|mleczko"
    )),
    ("Roślinne zamienniki", r"mleko roślinne|tempeh|kotlety sojowe"),
    ("Słodycze i słodkie dodatki", r"czekolada|dżem|miód|syrop|kajmak|fruvita"),
    ("Warzywa i świeże zioła", (
        r"awokado|bakłażan|batat|bazylia|botwina|brokuł|buraki|cebula|cukinia|czosnek|dynia"
        r"|groszek|grzyby|imbir|jarmuż|kalafior|kapusta|kiełki|kolendra|koper|marchew|miks sałat"
        r"|mięta|natka|ogórek|papry|pieczarki|pieczone placki|pietruszka|pomidor|por$|roszponka"
        r"|rozmaryn|rukola|rzodkiewka|sałata|seler|szczypiorek|szparagi|szpinak|tymianek|ziemniaki"
    )),
]
_COMPILED = [(name, re.compile(pattern)) for name, pattern in CATEGORY_RULES]

# Kolejność działów na liście
CATEGORY_ORDER = [
    "Warzywa i świeże zioła", "Owoce", "Pieczywo i wypieki", "Mięso i wędliny",
    "Ryby i owoce morza", "Nabiał i jajka", "Roślinne zamienniki", "Mrożonki",
    "Produkty sypkie i makarony", "Konserwy, sosy i oleje", "Orzechy, nasiona i bakalie",
    "Słodycze i słodkie dodatki", "Przyprawy i dodatki", OTHER,
]

# Tych jednostek nie da się kupić po kawałku – zaokrąglamy w górę.
WHOLE_UNITS = {"sztuka": "szt.", "opakowanie": "opak."}
ROUNDING_SLACK = 0.05  # 2,02 szt. po przeliczeniu jednostek to nadal 2 szt.


def product_category(name: str) -> str:
    lowered = name.lower()
    return next((cat for cat, rule in _COMPILED if rule.match(lowered)), OTHER)


def format_number(value: float, digits: int = 2) -> str:
    """Zapis polski, bez zbędnych zer: 2.50 -> '2,5'."""
    text = f"{value:.{digits}f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text).replace(".", ",")


def format_quantity(amount: float | None, unit: str | None, grams: float | None) -> str:
    """Ilość składnika w przepisie, np. '0,5 × sztuka (40 g)'."""
    if amount is None:
        return unit or "do smaku"
    if unit == "g":
        return f"{format_number(amount, 1)} g"
    text = f"{format_number(amount)} × {unit}" if unit else format_number(amount)
    return text if grams is None else f"{text} ({format_number(grams, 1)} g)"


def purchase_quantity(item: ShoppingItem) -> str:
    """Ilość do kupienia: całe sztuki i opakowania, reszta wagowo."""
    amount, unit, grams = item["amount"], item["unit"], item["grams"]
    if amount is None or grams is None:
        return "wg uznania"
    weight = f"{format_number(grams, 0 if grams >= 10 else 1)} g"
    if unit in WHOLE_UNITS:
        count = max(1, math.ceil(amount - ROUNDING_SLACK))
        return f"{count} {WHOLE_UNITS[unit]} ({weight})"
    return weight if unit == "g" else f"{weight} ({format_number(amount, 1)} × {unit})"


def group_by_category(items: list[ShoppingItem]) -> dict[str, list[ShoppingItem]]:
    groups: dict[str, list[ShoppingItem]] = {name: [] for name in CATEGORY_ORDER}
    for item in items:
        groups[product_category(item["name"])].append(item)
    return {name: group for name, group in groups.items() if group}


def to_txt(items: list[ShoppingItem], title: str = "Lista zakupów") -> str:
    lines = [title]
    for category, group in group_by_category(items).items():
        lines += ["", category.upper()]
        lines += [f"[ ] {item['name']} – {purchase_quantity(item)}" for item in group]
    return "\n".join(lines) + "\n"


def to_csv(items: list[ShoppingItem]) -> bytes:
    """CSV dla polskiego Excela: średnik, przecinek dziesiętny, UTF-8 z BOM."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(["Kategoria", "Produkt", "Do kupienia", "Zużycie", "Jednostka", "Gramy"])
    for category, group in group_by_category(items).items():
        for item in group:
            writer.writerow([
                category,
                item["name"],
                purchase_quantity(item),
                "" if item["amount"] is None else format_number(item["amount"]),
                item["unit"] or "",
                "" if item["grams"] is None else format_number(item["grams"], 1),
            ])
    return buffer.getvalue().encode("utf-8-sig")
