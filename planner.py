"""Logika biznesowa: skalowanie porcji, plan posiłków i lista zakupów.

Moduł nie zależy od interfejsu. Przepisy to słowniki w formacie recipes.json:
ilości składników dotyczą `servings` porcji, a `nutrition_per_serving` jednej.
"""

from __future__ import annotations

import copy
import json
import random
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

Recipe = dict[str, Any]
DayPlan = dict[str, Any]
ShoppingItem = dict[str, Any]

RECIPES_PATH = Path(__file__).parent / "recipes.json"

BREAKFAST_SUPPER = "Śniadania i kolacje"
LUNCH = "Obiady"
# (posiłek, kategoria przepisów, udział w dziennych kaloriach)
MEAL_SLOTS: list[tuple[str, str, float]] = [
    ("Śniadanie", BREAKFAST_SUPPER, 0.3),
    ("Obiad", LUNCH, 0.4),
    ("Kolacja", BREAKFAST_SUPPER, 0.3),
]
PORTION_STEP = 0.25
KCAL_TOLERANCE = 0.02  # dopuszczalne odchylenie dnia od celu
MAX_DAY_ATTEMPTS = 50  # ile razy losować dzień, który nie mieści się w tolerancji

NOT_PURCHASED = {"Woda"}
POLISH_ALPHABET = "aąbcćdeęfghijklłmnńoópqrsśtuvwxyzźż"


def load_recipes(path: Path = RECIPES_PATH) -> list[Recipe]:
    return json.loads(path.read_text(encoding="utf-8"))


def _normalize(text: str) -> str:
    """Małe litery bez polskich znaków, żeby „losos” znajdowało „Łosoś”."""
    text = unicodedata.normalize("NFKD", text.lower().replace("ł", "l"))
    return "".join(char for char in text if not unicodedata.combining(char))


def search_recipes(
    recipes: list[Recipe],
    query: str = "",
    category: str | None = None,
    max_time_min: int | None = None,
) -> list[Recipe]:
    """Przepisy, w których każde słowo zapytania jest w nazwie lub składnikach."""
    words = _normalize(query).split()
    found: list[Recipe] = []
    for recipe in recipes:
        if category and recipe["category"] != category:
            continue
        if max_time_min and (recipe["total_time_min"] or 0) > max_time_min:
            continue
        names = [recipe["name"], *(item["name"] for item in recipe["ingredients"])]
        text = _normalize(" | ".join(names))
        if all(word in text for word in words):
            found.append(recipe)
    return found


def _scaled(value: float | None, factor: float) -> float | None:
    return None if value is None else round(value * factor, 3)


def scale_recipe(recipe: Recipe, target_portions: float) -> Recipe:
    """Zwraca kopię przepisu przeliczoną na `target_portions` porcji.

    Składniki są skalowane względem bazowej liczby porcji, a `nutrition_total`
    zawiera wartości odżywcze całości. `nutrition_per_serving` się nie zmienia.
    """
    if target_portions <= 0:
        raise ValueError("Liczba porcji musi być większa od zera.")

    result = copy.deepcopy(recipe)
    factor = target_portions / recipe["servings"]
    for item in result["ingredients"]:
        item["amount"] = _scaled(item["amount"], factor)
        item["grams"] = _scaled(item["grams"], factor)
    result["servings"] = target_portions
    result["nutrition_total"] = {
        name: _scaled(value, target_portions)
        for name, value in recipe["nutrition_per_serving"].items()
    }
    return result


def _kcal(recipe: Recipe) -> float:
    return recipe["nutrition_per_serving"]["kcal"]


def _nearest_portion(kcal: float, recipe: Recipe) -> float:
    """Wielkość porcji (wielokrotność PORTION_STEP) najbliższa zadanym kcal."""
    steps = round(kcal / _kcal(recipe) / PORTION_STEP)
    return max(1, steps) * PORTION_STEP


def _available(
    recipes: list[Recipe], category: str, used: set[str], today: set[str]
) -> list[Recipe]:
    """Przepisy z kategorii, których jeszcze nie było w planie.

    Po wyczerpaniu puli wracają wszystkie poza daniami z bieżącego dnia.
    Porównujemy nazwy, bo kilka potraw występuje w bazie dwukrotnie.
    """
    pool = [r for r in recipes if r["category"] == category and _kcal(r)]
    fresh = [r for r in pool if r["name"] not in used]
    if not fresh:
        used.difference_update(r["name"] for r in pool)
        fresh = [r for r in pool if r["name"] not in today]
    if not fresh:
        raise ValueError(f"Za mało przepisów w kategorii „{category}”.")
    return fresh


def _draw_day(
    target_kcal: float, recipes: list[Recipe], used: set[str], rng: random.Random
) -> tuple[float, list[dict[str, Any]], set[str]]:
    """Losuje posiłki, a ostatnim domyka dzienny bilans kalorii.

    Zwraca (odchylenie od celu, posiłki, zaktualizowany zbiór użytych nazw).
    """
    used = set(used)
    meals: list[dict[str, Any]] = []
    today: set[str] = set()
    remaining = target_kcal

    for index, (slot, category, share) in enumerate(MEAL_SLOTS):
        pool = _available(recipes, category, used, today)
        if index < len(MEAL_SLOTS) - 1:
            recipe = rng.choice(pool)
            portions = _nearest_portion(target_kcal * share, recipe)
        else:
            options = [(r, _nearest_portion(remaining, r)) for r in pool]
            errors = [abs(remaining - _kcal(r) * p) for r, p in options]
            limit = max(min(errors), target_kcal * KCAL_TOLERANCE)
            recipe, portions = rng.choice(
                [option for option, error in zip(options, errors) if error <= limit]
            )
        remaining -= _kcal(recipe) * portions
        used.add(recipe["name"])
        today.add(recipe["name"])
        meals.append({"slot": slot, "recipe": scale_recipe(recipe, portions)})
    return abs(remaining), meals, used


def _plan_day(
    target_kcal: float, recipes: list[Recipe], used: set[str], rng: random.Random
) -> tuple[list[dict[str, Any]], set[str]]:
    """Ponawia losowanie, aż dzień zmieści się w tolerancji; inaczej najlepszy."""
    best = _draw_day(target_kcal, recipes, used, rng)
    for _ in range(MAX_DAY_ATTEMPTS - 1):
        if best[0] <= target_kcal * KCAL_TOLERANCE:
            break
        attempt = _draw_day(target_kcal, recipes, used, rng)
        best = min(best, attempt, key=lambda result: result[0])
    return best[1], best[2]


def generate_meal_plan(
    target_daily_kcal: float,
    days_count: int,
    recipes: list[Recipe] | None = None,
    seed: int | None = None,
) -> list[DayPlan]:
    """Układa plan (śniadanie, obiad, kolacja) dla jednej osoby.

    Suma kcal każdego dnia mieści się w KCAL_TOLERANCE od celu, a jeśli to
    niemożliwe – jest najbliższa z wylosowanych. Potrawy nie powtarzają się, dopóki
    starcza przepisów. `seed` pozwala odtworzyć ten sam plan.
    """
    if target_daily_kcal <= 0:
        raise ValueError("Docelowa liczba kalorii musi być większa od zera.")
    if days_count < 1:
        raise ValueError("Plan musi obejmować co najmniej jeden dzień.")

    recipes = load_recipes() if recipes is None else recipes
    rng = random.Random(seed)
    used: set[str] = set()
    plan: list[DayPlan] = []
    for day in range(1, days_count + 1):
        meals, used = _plan_day(target_daily_kcal, recipes, used, rng)
        totals: dict[str, float] = defaultdict(float)
        for meal in meals:
            for name, value in meal["recipe"]["nutrition_total"].items():
                totals[name] += value or 0
        plan.append({
            "day": day,
            "target_kcal": target_daily_kcal,
            "nutrition_total": {name: round(value, 1) for name, value in totals.items()},
            "meals": meals,
        })
    return plan


def _merge_ingredient(name: str, items: list[dict[str, Any]]) -> ShoppingItem:
    """Sumuje wystąpienia składnika, także podane w różnych jednostkach.

    Wynik jest w jednostce, na którą przypada najwięcej gramów; pozostałe są
    na nią przeliczane przez gramaturę. Czego nie da się przeliczyć lub nie ma
    podanej ilości, trafia do `unconverted`.
    """
    amounts: dict[str | None, float] = defaultdict(float)
    grams: dict[str | None, float] = defaultdict(float)
    unconverted: list[dict[str, Any]] = []
    for item in items:
        if item["amount"] is None or item["grams"] is None:
            unconverted.append({"amount": item["amount"], "unit": item["unit"]})
            continue
        amounts[item["unit"]] += item["amount"]
        grams[item["unit"]] += item["grams"]

    unit = amount = total_grams = None
    if grams:
        total_grams = sum(grams.values())
        unit = max(grams, key=lambda u: grams[u])
        # Jednostka główna sumuje się wprost, reszta wg średniej wagi jednostki.
        other_grams = total_grams - grams[unit]
        amount = amounts[unit]
        if other_grams and grams[unit]:
            amount += other_grams * amounts[unit] / grams[unit]
    return {
        "name": name,
        "amount": None if amount is None else round(amount, 2),
        "unit": unit,
        "grams": None if total_grams is None else round(total_grams, 1),
        "unconverted": unconverted,
    }


def _polish_sort_key(text: str) -> list[int]:
    return [
        POLISH_ALPHABET.find(char) if char in POLISH_ALPHABET else -1
        for char in text.lower()
    ]


def generate_shopping_list(meal_plan: list[DayPlan]) -> list[ShoppingItem]:
    """Łączy składniki z całego planu w jedną, alfabetyczną listę zakupów."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for day in meal_plan:
        for meal in day["meals"]:
            for item in meal["recipe"]["ingredients"]:
                if item["name"] not in NOT_PURCHASED:
                    grouped[item["name"]].append(item)
    return [
        _merge_ingredient(name, grouped[name])
        for name in sorted(grouped, key=_polish_sort_key)
    ]
