"""Interfejs Streamlit: baza przepisów, planer jadłospisu i lista zakupów.

Uruchomienie: streamlit run app.py
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import streamlit as st

from planner import (
    generate_meal_plan,
    generate_shopping_list,
    get_alternative_meals,
    load_recipes,
    meal_kcal_limit,
    replace_meal,
    scale_recipe,
    search_recipes,
)
from shopping import (
    format_number,
    format_quantity,
    group_by_category,
    purchase_quantity,
    to_csv,
    to_txt,
)

BASE_DIR = Path(__file__).parent
CARDS_PER_PAGE = 12
CARDS_PER_ROW = 3
ALL_CATEGORIES = "Wszystkie"
TIME_LIMITS: dict[str, int | None] = {
    "Dowolny": None, "Do 15 min": 15, "Do 30 min": 30, "Do 60 min": 60,
}

Recipe = dict[str, Any]


@st.cache_data
def get_recipes(modified_at: float) -> list[Recipe]:
    """`modified_at` odświeża pamięć podręczną po ponownej ekstrakcji danych."""
    return load_recipes()


def days_label(count: int) -> str:
    return "1 dzień" if count == 1 else f"{count} dni"


def show_image(recipe: Recipe) -> None:
    path = BASE_DIR / recipe["image"] if recipe["image"] else None
    if path and path.is_file():
        st.image(str(path), width="stretch")
    else:
        st.caption("Brak zdjęcia")


def show_nutrition(nutrition: dict[str, float | None]) -> None:
    labels = [
        ("Kalorie", "kcal", "kcal"),
        ("Białko", "protein_g", "g"),
        ("Tłuszcze", "fat_g", "g"),
        ("Węglowodany", "carbs_g", "g"),
    ]
    for column, (label, key, unit) in zip(st.columns(4), labels):
        value = nutrition.get(key)
        text = "–" if value is None else f"{format_number(value, 0)} {unit}"
        column.metric(label, text)


# --- Szczegóły przepisu ------------------------------------------------------


@st.dialog("Przepis", width="large")
def recipe_dialog(recipe: Recipe, portions: float) -> None:
    st.subheader(recipe["name"])
    photo, details = st.columns([2, 3])
    with photo:
        show_image(recipe)
    with details:
        st.write(
            f"**Przygotowanie:** {recipe['prep_time_min']} min  \n"
            f"**Całkowity czas:** {recipe['total_time_min']} min  \n"
            f"**Kategoria:** {recipe['category']}"
        )
        portions = st.slider(
            "Liczba porcji", 0.25, max(10.0, portions), portions, 0.25,
            key=f"portions_{recipe['id']}",
        )

    scaled = scale_recipe(recipe, portions)
    st.markdown(f"**Wartości odżywcze razem (porcje: {format_number(portions)})**")
    show_nutrition(scaled["nutrition_total"])
    st.caption(
        f"Jedna porcja: {format_number(recipe['nutrition_per_serving']['kcal'], 0)} kcal"
    )

    ingredients, steps = st.columns(2)
    with ingredients:
        st.markdown("#### Składniki")
        group = None
        for item in scaled["ingredients"]:
            if item["group"] != group:
                group = item["group"]
                st.markdown(f"**{group}**")
            quantity = format_quantity(item["amount"], item["unit"], item["grams"])
            st.markdown(f"- {item['name']} – {quantity}")
    with steps:
        st.markdown("#### Przygotowanie")
        st.markdown("\n".join(f"{n}. {step}" for n, step in enumerate(recipe["steps"], 1)))


# --- Zakładka 1: baza przepisów ----------------------------------------------


def reset_page() -> None:
    st.session_state.page = 1


def recipe_card(recipe: Recipe) -> None:
    with st.container(border=True, height="stretch"):
        show_image(recipe)
        st.markdown(f"**{recipe['name']}**")
        nutrition = recipe["nutrition_per_serving"]
        st.caption(
            f"{format_number(nutrition['kcal'], 0)} kcal · "
            f"B {format_number(nutrition['protein_g'], 0)} g · "
            f"T {format_number(nutrition['fat_g'], 0)} g · "
            f"W {format_number(nutrition['carbs_g'], 0)} g · "
            f"{recipe['total_time_min']} min"
        )
        if st.button("Zobacz przepis", key=f"open_{recipe['id']}", width="stretch"):
            recipe_dialog(recipe, float(recipe["servings"]))


def recipes_tab(recipes: list[Recipe]) -> None:
    search, category_box, time_box = st.columns([3, 2, 1])
    query = search.text_input(
        "Szukaj po nazwie lub składniku", placeholder="np. łosoś szpinak", on_change=reset_page
    )
    categories = list(dict.fromkeys(r["category"] for r in recipes))
    category = category_box.selectbox(
        "Kategoria", [ALL_CATEGORIES, *categories], on_change=reset_page
    )
    time_limit = time_box.selectbox("Czas całkowity", list(TIME_LIMITS), on_change=reset_page)

    found = search_recipes(
        recipes, query, None if category == ALL_CATEGORIES else category, TIME_LIMITS[time_limit]
    )
    if not found:
        st.info("Brak przepisów spełniających kryteria. Zmień wyszukiwanie lub filtry.")
        return

    pages = math.ceil(len(found) / CARDS_PER_PAGE)
    st.session_state.page = min(st.session_state.get("page", 1), pages)
    counter, page_box = st.columns([5, 1], vertical_alignment="bottom")
    counter.write(f"Liczba przepisów: **{len(found)}**")
    page = page_box.number_input(f"Strona (z {pages})", 1, pages, key="page")

    visible = found[(page - 1) * CARDS_PER_PAGE : page * CARDS_PER_PAGE]
    for start in range(0, len(visible), CARDS_PER_ROW):
        for column, recipe in zip(st.columns(CARDS_PER_ROW), visible[start:]):
            with column:
                recipe_card(recipe)


# --- Zakładka 2: planer ------------------------------------------------------


@st.dialog("Podmień potrawę", width="large")
def swap_dialog(day: dict[str, Any], slot: str, recipes: list[Recipe]) -> None:
    plan = st.session_state.plan
    current = next(m["recipe"] for m in day["meals"] if m["slot"] == slot)
    current_kcal = current["nutrition_total"]["kcal"]
    limit = meal_kcal_limit(day, slot)
    planned = {m["recipe"]["name"] for d in plan for m in d["meals"]}
    options = get_alternative_meals(current, limit, recipes=recipes, exclude_names=planned)

    st.write(f"**Dzień {day['day']}, {slot.lower()}:** {current['name']}")
    st.caption(
        f"Obecnie {format_number(current_kcal, 0)} kcal, limit dla tego posiłku: "
        f"{format_number(limit, 0)} kcal (porcja: {format_number(current['servings'])})."
    )
    if not options:
        st.info("Brak innych dań w tym limicie kalorii. Spróbuj podmienić inny posiłek tego dnia.")
        return

    chosen = st.selectbox(
        f"Propozycje ({len(options)}) – wpisz fragment nazwy, aby wyszukać",
        options,
        format_func=lambda r: f"{r['name']} – {format_number(r['nutrition_total']['kcal'], 0)} kcal",
    )
    photo, details = st.columns([2, 3])
    with photo:
        show_image(chosen)
    with details:
        show_nutrition(chosen["nutrition_total"])
        new_total = day["nutrition_total"]["kcal"] - current_kcal + chosen["nutrition_total"]["kcal"]
        st.write(
            f"Suma dnia po zmianie: **{format_number(new_total, 0)} kcal** "
            f"(cel: {day['target_kcal']} kcal)"
        )
        st.caption(f"Całkowity czas przygotowania: {chosen['total_time_min']} min")
        if st.button("Zatwierdź zmianę", type="primary"):
            st.session_state.plan = replace_meal(plan, day["day"], slot, chosen)
            st.rerun()


def show_day(day: dict[str, Any], recipes: list[Recipe]) -> None:
    with st.container(border=True):
        difference = day["nutrition_total"]["kcal"] - day["target_kcal"]
        sign = "+" if difference > 0 else ""
        st.subheader(f"Dzień {day['day']}")
        show_nutrition(day["nutrition_total"])
        st.caption(f"Różnica względem celu: {sign}{format_number(difference, 0)} kcal")
        for column, meal in zip(st.columns(len(day["meals"])), day["meals"]):
            recipe = meal["recipe"]
            with column:
                st.markdown(f"**{meal['slot']}**")
                show_image(recipe)
                st.write(recipe["name"])
                st.caption(
                    f"Porcja: {format_number(recipe['servings'])} · "
                    f"{format_number(recipe['nutrition_total']['kcal'], 0)} kcal"
                )
                if st.button("Zobacz przepis", key=f"plan_{day['day']}_{meal['slot']}"):
                    original = next(r for r in recipes if r["id"] == recipe["id"])
                    recipe_dialog(original, float(recipe["servings"]))
                if st.button("🔄 Podmień potrawę", key=f"swap_{day['day']}_{meal['slot']}"):
                    swap_dialog(day, meal["slot"], recipes)


def planner_tab(recipes: list[Recipe]) -> None:
    kcal_box, days_box = st.columns(2)
    target = kcal_box.slider("Dzienny cel kaloryczny (kcal)", 1500, 3500, 2000, 50)
    days = days_box.slider("Liczba dni", 1, 14, 7)

    if st.button("Generuj plan", type="primary"):
        st.session_state.plan = generate_meal_plan(target, days, recipes)
        # Nowy numer planu czyści odhaczone pozycje na liście zakupów.
        st.session_state.plan_number = st.session_state.get("plan_number", 0) + 1

    plan = st.session_state.get("plan")
    if not plan:
        st.info("Ustaw cel i liczbę dni, a potem wygeneruj plan.")
        return
    if (plan[0]["target_kcal"], len(plan)) != (target, days):
        st.warning(
            f"Poniżej jest plan na {days_label(len(plan))} po {plan[0]['target_kcal']} kcal. "
            "Wygeneruj go ponownie, aby użyć nowych ustawień."
        )

    average = {
        key: sum(day["nutrition_total"][key] for day in plan) / len(plan)
        for key in plan[0]["nutrition_total"]
    }
    st.markdown("#### Średnio dziennie")
    show_nutrition(average)
    for day in plan:
        show_day(day, recipes)


# --- Zakładka 3: lista zakupów -----------------------------------------------


def shopping_tab() -> None:
    plan = st.session_state.get("plan")
    if not plan:
        st.info("Najpierw wygeneruj plan w zakładce „Planer Jadłospisu”.")
        return

    items = generate_shopping_list(plan)
    title = f"Lista zakupów na {days_label(len(plan))} ({plan[0]['target_kcal']} kcal dziennie)"
    st.subheader(title)
    st.caption(
        f"Liczba produktów: {len(items)}. Sztuki i opakowania są zaokrąglone w górę, "
        "w nawiasie jest faktyczne zużycie."
    )
    txt_box, csv_box, _ = st.columns([1, 1, 2])
    txt_box.download_button(
        "Pobierz .txt", to_txt(items, title), "lista_zakupow.txt", "text/plain", width="stretch"
    )
    csv_box.download_button(
        "Pobierz .csv", to_csv(items), "lista_zakupow.csv", "text/csv", width="stretch"
    )

    number = st.session_state.plan_number
    columns = st.columns(2)
    heights = [0, 0]  # kolejny dział trafia do krótszej kolumny
    for category, group in group_by_category(items).items():
        index = heights.index(min(heights))
        heights[index] += len(group) + 2
        with columns[index].container(border=True):
            st.markdown(f"**{category}**")
            for item in group:
                # Ilość w kluczu: po podmianie dania odznacza się tylko to,
                # czego trzeba kupić inną ilość.
                label = f"{item['name']} – {purchase_quantity(item)}"
                st.checkbox(label, key=f"buy_{number}_{label}")


def main() -> None:
    st.set_page_config(page_title="FIT Przepisy", page_icon="🥗", layout="wide")
    st.title("FIT Przepisy")

    path = BASE_DIR / "recipes.json"
    if not path.is_file():
        st.error("Brak pliku recipes.json. Uruchom najpierw: python extract_recipes.py")
        st.stop()
    recipes = get_recipes(path.stat().st_mtime)

    base, planner, shopping = st.tabs(["Baza Przepisów", "Planer Jadłospisu", "Lista Zakupów"])
    with base:
        recipes_tab(recipes)
    with planner:
        planner_tab(recipes)
    with shopping:
        shopping_tab()


if __name__ == "__main__":
    main()
