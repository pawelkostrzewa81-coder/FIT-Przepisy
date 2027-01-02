"""Dziennik: plan przypisany do dat, zjedzone posiłki i statystyki.

Dzień dziennika to słownik (klucz w zapisie: data ISO):
    {"target_kcal": 2000,
     "meals": [{"slot", "recipe_id", "name", "portions", "nutrition", "eaten_at"}],
     "extras": [{"name", "nutrition", "added_at"}],
     "drinks": [{"name", "ml", "added_at"}], "fluid_target_ml": 2500}
W poniedziałkowym dniu jest też "bought": kupione produkty tego tygodnia
(nazwa -> gramy). Pola od "drinks" są opcjonalne. Dzień z samymi płynami ma puste `meals`.
Nazwa i wartości odżywcze są zapisane przy posiłku, więc historia nie zmienia
się po aktualizacji bazy przepisów. `eaten_at` to None albo czas zjedzenia.
"""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from planner import DayPlan, Recipe, scale_recipe

DiaryDay = dict[str, Any]
Diary = dict[str, DiaryDay]

# Serwer w chmurze działa w UTC, a dzień ma się zmieniać o północy w Polsce.
TIMEZONE = ZoneInfo("Europe/Warsaw")
NUTRIENTS = ("kcal", "protein_g", "fat_g", "carbs_g")
ON_TARGET = 0.10  # dzień „w celu”: do 10% różnicy
DEFAULT_FLUID_TARGET_ML = 2500
# Zalecenie 30–35 ml wody na kg masy ciała, z czego około 20% daje jedzenie.
FLUID_ML_PER_KG = (30, 35)
FLUID_SHARE_FROM_DRINKS = 0.8
WEEKDAYS = ("pn", "wt", "śr", "czw", "pt", "sob", "nd")


def now() -> datetime:
    return datetime.now(TIMEZONE)


def date_label(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]} {day.day}.{day.month:02d}"


def range_label(start: date, end: date) -> str:
    return date_label(start) if start == end else f"{date_label(start)} – {date_label(end)}"


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def dates_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def rest_of_week(today: date) -> tuple[date, date]:
    return today, week_start(today) + timedelta(days=6)


def next_week(today: date) -> tuple[date, date]:
    monday = week_start(today) + timedelta(days=7)
    return monday, monday + timedelta(days=6)


# --- Zmiany w dniu (funkcje zwracają nowy dzień) -----------------------------


def _meal_entry(slot: str, recipe: Recipe) -> dict[str, Any]:
    return {
        "slot": slot,
        "recipe_id": recipe["id"],
        "name": recipe["name"],
        "portions": recipe["servings"],
        "nutrition": dict(recipe["nutrition_total"]),
        "eaten_at": None,
    }


def diary_from_plan(plan: list[DayPlan], start: date) -> Diary:
    """Przypisuje kolejne dni planu do kolejnych dat."""
    return {
        (start + timedelta(days=offset)).isoformat(): {
            "target_kcal": day["target_kcal"],
            "meals": [_meal_entry(meal["slot"], meal["recipe"]) for meal in day["meals"]],
            "extras": [],
        }
        for offset, day in enumerate(plan)
    }


def empty_day() -> DiaryDay:
    return {"target_kcal": None, "meals": [], "extras": []}


def merge_plan(new_days: Diary, existing: Diary) -> Diary:
    """Nowe dni do zapisania: bez dni już rozpoczętych, z zachowaniem płynów."""
    kept = ("drinks", "fluid_target_ml", "bought")
    return {
        iso: {**day, **{key: old[key] for key in kept if key in old}}
        for iso, day in new_days.items()
        if not is_started(old := existing.get(iso, empty_day()))
    }


def is_started(day: DiaryDay) -> bool:
    """Czy coś już zjedzono; takiego dnia nowy plan nie nadpisuje."""
    return bool(day["extras"]) or any(meal["eaten_at"] for meal in day["meals"])


def _change_meal(day: DiaryDay, slot: str) -> tuple[DiaryDay, int]:
    changed = copy.deepcopy(day)
    for index, meal in enumerate(changed["meals"]):
        if meal["slot"] == slot:
            return changed, index
    raise ValueError(f"W tym dniu nie ma posiłku „{slot}”.")


def set_eaten(day: DiaryDay, slot: str, eaten_at: datetime | None) -> DiaryDay:
    changed, index = _change_meal(day, slot)
    changed["meals"][index]["eaten_at"] = (
        eaten_at.isoformat(timespec="minutes") if eaten_at else None
    )
    return changed


def swap_meal(day: DiaryDay, slot: str, recipe: Recipe) -> DiaryDay:
    """Podmienia danie; `recipe` musi być przeliczony na porcje."""
    changed, index = _change_meal(day, slot)
    if changed["meals"][index]["eaten_at"]:
        raise ValueError("Ten posiłek jest już oznaczony jako zjedzony. Najpierw to cofnij.")
    changed["meals"][index] = _meal_entry(slot, recipe)
    return changed


def add_extra(
    day: DiaryDay, name: str, nutrition: dict[str, float], added_at: datetime
) -> DiaryDay:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Podaj, co zjedzono.")
    if nutrition["kcal"] <= 0:
        raise ValueError("Podaj liczbę kalorii większą od zera.")
    changed = copy.deepcopy(day)
    changed["extras"].append({
        "name": name,
        "nutrition": dict(nutrition),
        "added_at": added_at.isoformat(timespec="minutes"),
    })
    return changed


def remove_extra(day: DiaryDay, added_at: str, name: str) -> DiaryDay:
    changed = copy.deepcopy(day)
    for index, extra in enumerate(changed["extras"]):
        if (extra["added_at"], extra["name"]) == (added_at, name):
            del changed["extras"][index]
            break
    return changed


# --- Zakupy ------------------------------------------------------------------


def set_bought(day: DiaryDay, name: str, grams: float | None) -> DiaryDay:
    """Zapamiętuje kupioną ilość produktu; None usuwa odhaczenie."""
    bought = {key: value for key, value in day.get("bought", {}).items() if key != name}
    if grams is not None:
        bought[name] = grams
    return {**day, "bought": bought}


def is_bought(day: DiaryDay | None, name: str, grams: float) -> bool:
    """Czy kupiono dość. Po podmianie dania na większą ilość trzeba dokupić."""
    amount = (day or {}).get("bought", {}).get(name)
    return amount is not None and amount >= grams - 0.5


# --- Płyny -------------------------------------------------------------------


def add_drink(day: DiaryDay, name: str, ml: int, added_at: datetime) -> DiaryDay:
    if ml <= 0:
        raise ValueError("Podaj ilość większą od zera.")
    changed = copy.deepcopy(day)
    changed.setdefault("drinks", []).append({
        "name": name, "ml": ml, "added_at": added_at.isoformat(timespec="seconds"),
    })
    return changed


def undo_drink(day: DiaryDay) -> DiaryDay:
    """Usuwa ostatnio dodany napój."""
    return {**day, "drinks": day.get("drinks", [])[:-1]}


def set_fluid_target(day: DiaryDay, ml: int) -> DiaryDay:
    return {**day, "fluid_target_ml": ml}


def fluid_total(day: DiaryDay | None) -> int:
    return sum(drink["ml"] for drink in (day or {}).get("drinks", []))


def fluid_target(diary: Diary, when: date) -> int:
    """Cel ustawiony danego dnia albo ostatnio przed nim."""
    last = when.isoformat()
    targets = {iso: day["fluid_target_ml"] for iso, day in diary.items()
               if iso <= last and "fluid_target_ml" in day}
    return targets[max(targets)] if targets else DEFAULT_FLUID_TARGET_ML


def suggested_fluids_ml(weight_kg: float) -> tuple[int, int]:
    """Orientacyjny zakres samych napojów, zaokrąglony do 100 ml."""
    low, high = (
        round(weight_kg * ml * FLUID_SHARE_FROM_DRINKS / 100) * 100 for ml in FLUID_ML_PER_KG
    )
    return low, high


def average_fluids(diary: Diary, dates: list[date], today: date) -> int | None:
    """Średnia z zakończonych dni, w których zapisano płyny."""
    totals = [fluid_total(diary.get(day.isoformat())) for day in dates if day < today]
    logged = [total for total in totals if total]
    return round(sum(logged) / len(logged)) if logged else None


# --- Sumy i statystyki -------------------------------------------------------


def _sum_nutrition(items: Iterable[dict[str, Any]]) -> dict[str, float]:
    totals = dict.fromkeys(NUTRIENTS, 0.0)
    for item in items:
        for key in NUTRIENTS:
            totals[key] += item["nutrition"].get(key) or 0
    return {key: round(value, 1) for key, value in totals.items()}


def eaten_totals(day: DiaryDay) -> dict[str, float]:
    return _sum_nutrition([m for m in day["meals"] if m["eaten_at"]] + day["extras"])


def planned_totals(day: DiaryDay) -> dict[str, float]:
    return _sum_nutrition(day["meals"])


def is_complete(day: DiaryDay) -> bool:
    return bool(day["meals"]) and all(meal["eaten_at"] for meal in day["meals"])


def streak(diary: Diary, today: date) -> int:
    """Dni z rzędu z jakimkolwiek wpisem. Dzisiejszy brak jeszcze nie przerywa serii."""
    def logged(day: date) -> bool:
        entry = diary.get(day.isoformat())
        return entry is not None and is_started(entry)

    current = today if logged(today) else today - timedelta(days=1)
    count = 0
    while logged(current):
        count += 1
        current -= timedelta(days=1)
    return count


def period_stats(diary: Diary, dates: list[date], today: date) -> dict[str, Any]:
    """Statystyki okresu; średnie liczą tylko zakończone dni z wpisami."""
    past = [(d, diary[d.isoformat()]) for d in dates if d <= today and d.isoformat() in diary]
    finished = [
        day for d, day in past if is_started(day) and (d < today or is_complete(day))
    ]
    totals = [eaten_totals(day) for day in finished]
    return {
        "meals_eaten": sum(bool(m["eaten_at"]) for _, day in past for m in day["meals"]),
        "meals_planned": sum(len(day["meals"]) for _, day in past),
        "finished_days": len(finished),
        "days_on_target": sum(
            abs(total["kcal"] - day["target_kcal"]) <= ON_TARGET * day["target_kcal"]
            for day, total in zip(finished, totals)
        ),
        "average": {
            key: round(sum(total[key] for total in totals) / len(totals), 1)
            for key in NUTRIENTS
        } if totals else None,
    }


def history(diary: Diary, dates: list[date]) -> list[dict[str, Any]]:
    """Wszystko, co zjedzono w okresie, od najnowszych."""
    rows = []
    for current in dates:
        day = diary.get(current.isoformat())
        if day is None:
            continue
        eaten = [(m["slot"], m) for m in day["meals"] if m["eaten_at"]]
        eaten += [("Poza planem", extra) for extra in day["extras"]]
        rows += [
            {"date": current, "slot": slot, "name": item["name"], **{
                key: item["nutrition"].get(key) for key in NUTRIENTS
            }}
            for slot, item in eaten
        ]
    return sorted(rows, key=lambda row: row["date"], reverse=True)


# --- Powiązanie z planerem ---------------------------------------------------


def to_plan_day(day: DiaryDay, by_id: dict[str, Recipe], number: int = 1) -> DayPlan:
    """Dzień w formacie planera (podmiana dań, lista zakupów).

    Suma uwzględnia zjedzone poza planem, więc zmniejsza ono limit przy
    podmianie. Przepisy usunięte z bazy są pomijane.
    """
    return {
        "day": number,
        "target_kcal": day["target_kcal"],
        "nutrition_total": _sum_nutrition(day["meals"] + day["extras"]),
        "meals": [
            {"slot": m["slot"], "recipe": scale_recipe(by_id[m["recipe_id"]], m["portions"])}
            for m in day["meals"] if m["recipe_id"] in by_id
        ],
    }
