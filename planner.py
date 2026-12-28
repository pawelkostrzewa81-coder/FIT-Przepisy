"""Logika biznesowa: skalowanie porcji, plan posiłków i lista zakupów.

Moduł nie zależy od interfejsu. Przepisy to słowniki w formacie recipes.json:
ilości składników dotyczą `servings` porcji, a `nutrition_per_serving` jednej.
"""

from __future__ import annotations

import copy
import json
import os
import random
import threading
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

Recipe = dict[str, Any]
DayPlan = dict[str, Any]
ShoppingItem = dict[str, Any]

RECIPES_PATH = Path(__file__).parent / "recipes.json"
SAVED_PLANS_PATH = Path(__file__).parent / "saved_plans.json"
_SAVE_LOCK = threading.Lock()  # Streamlit obsługuje sesje w osobnych wątkach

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


def _day_totals(meals: list[dict[str, Any]]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for meal in meals:
        for name, value in meal["recipe"]["nutrition_total"].items():
            totals[name] += value or 0
    return {name: round(value, 1) for name, value in totals.items()}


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
        plan.append({
            "day": day,
            "target_kcal": target_daily_kcal,
            "nutrition_total": _day_totals(meals),
            "meals": meals,
        })
    return plan


def get_alternative_meals(
    current_recipe: Recipe,
    max_allowed_kcal: float,
    tolerance: float = 150,
    recipes: list[Recipe] | None = None,
    exclude_names: Iterable[str] = (),
) -> list[Recipe]:
    """Dania, którymi można zastąpić `current_recipe`.

    Zwraca przepisy z tej samej kategorii, przeliczone na tyle samo porcji co
    `current_recipe`. Ich kalorie mieszczą się w przedziale od
    `max_allowed_kcal - tolerance` do `max_allowed_kcal`: limit jest twardy,
    a tolerancja odsiewa dania wyraźnie za małe. Najbliższe limitowi są pierwsze.
    """
    recipes = load_recipes() if recipes is None else recipes
    portions = current_recipe["servings"]
    # Porównujemy nazwy, bo kilka potraw występuje w bazie dwukrotnie.
    seen = {current_recipe["name"], *exclude_names}
    matching: list[Recipe] = []
    for recipe in recipes:
        if recipe["category"] != current_recipe["category"] or recipe["name"] in seen:
            continue
        kcal = _kcal(recipe)
        if kcal and max_allowed_kcal - tolerance <= kcal * portions <= max_allowed_kcal:
            seen.add(recipe["name"])
            matching.append(recipe)
    matching.sort(key=_kcal, reverse=True)
    return [scale_recipe(recipe, portions) for recipe in matching]


def meal_kcal_limit(day: DayPlan, slot: str) -> float:
    """Ile kcal może mieć posiłek, żeby dzień nie przekroczył celu.

    Jeśli dzień już lekko przekracza cel, limitem są kalorie obecnego dania,
    więc podmiana nigdy nie powiększa nadwyżki.
    """
    current = next(m for m in day["meals"] if m["slot"] == slot)
    current_kcal = current["recipe"]["nutrition_total"]["kcal"]
    others = day["nutrition_total"]["kcal"] - current_kcal
    return max(day["target_kcal"] - others, current_kcal)


def replace_meal(
    meal_plan: list[DayPlan], day_number: int, slot: str, new_recipe: Recipe
) -> list[DayPlan]:
    """Nowy plan z podmienionym daniem i przeliczoną sumą dnia.

    `new_recipe` musi być przeliczony na porcje (`scale_recipe`). Pozostałe dni
    i przekazany plan się nie zmieniają.
    """
    if not any(
        day["day"] == day_number and any(m["slot"] == slot for m in day["meals"])
        for day in meal_plan
    ):
        raise ValueError(f"W planie nie ma posiłku „{slot}” w dniu {day_number}.")

    result: list[DayPlan] = []
    for day in meal_plan:
        if day["day"] == day_number:
            meals = [
                {**meal, "recipe": new_recipe} if meal["slot"] == slot else meal
                for meal in day["meals"]
            ]
            day = {**day, "meals": meals, "nutrition_total": _day_totals(meals)}
        result.append(day)
    return result


def _read_saved_plans() -> dict[str, Any]:
    if not SAVED_PLANS_PATH.is_file():
        return {}
    try:
        data = json.loads(SAVED_PLANS_PATH.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"Plik {SAVED_PLANS_PATH.name} jest uszkodzony.") from error
    if not isinstance(data, dict):
        raise ValueError(f"Plik {SAVED_PLANS_PATH.name} ma nieprawidłowy format.")
    return data


def list_saved_plans() -> list[str]:
    """Nazwy zapisanych planów, od ostatnio dodanego."""
    return list(reversed(_read_saved_plans()))


def save_plan(name: str, meal_plan: list[DayPlan], overwrite: bool = False) -> str:
    """Zapisuje plan w saved_plans.json i zwraca jego oczyszczoną nazwę.

    Zapisujemy tylko identyfikatory przepisów i liczbę porcji. Istniejący plan
    jest nadpisywany wyłącznie przy `overwrite=True`.
    """
    name = " ".join(name.split())
    if not name:
        raise ValueError("Podaj nazwę planu.")
    days = [
        {
            "day": day["day"],
            "target_kcal": day["target_kcal"],
            "meals": [
                {
                    "slot": meal["slot"],
                    "recipe_id": meal["recipe"]["id"],
                    "portions": meal["recipe"]["servings"],
                }
                for meal in day["meals"]
            ],
        }
        for day in meal_plan
    ]
    with _SAVE_LOCK:
        plans = _read_saved_plans()
        if name in plans and not overwrite:
            raise ValueError(f"Plan „{name}” już istnieje. Podaj inną nazwę.")
        plans[name] = days
        # Zapis przez plik tymczasowy: przerwany nie uszkodzi istniejących planów.
        temporary = SAVED_PLANS_PATH.with_name(SAVED_PLANS_PATH.name + ".tmp")
        temporary.write_text(json.dumps(plans, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, SAVED_PLANS_PATH)
    return name


def load_plan(name: str, recipes: list[Recipe] | None = None) -> list[DayPlan]:
    """Odtwarza zapisany plan na podstawie aktualnej bazy przepisów."""
    recipes = load_recipes() if recipes is None else recipes
    plans = _read_saved_plans()
    if name not in plans:
        raise ValueError(f"Nie ma zapisanego planu „{name}”.")
    by_id = {recipe["id"]: recipe for recipe in recipes}
    result: list[DayPlan] = []
    try:
        for day in plans[name]:
            meals = [
                {
                    "slot": meal["slot"],
                    "recipe": scale_recipe(by_id[meal["recipe_id"]], meal["portions"]),
                }
                for meal in day["meals"]
            ]
            result.append({
                "day": day["day"],
                "target_kcal": day["target_kcal"],
                "nutrition_total": _day_totals(meals),
                "meals": meals,
            })
    except (KeyError, TypeError) as error:
        raise ValueError(
            f"Nie można odtworzyć planu „{name}”: brakuje w nim danych lub przepisu {error}."
        ) from error
    return result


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
