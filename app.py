"""Interfejs Streamlit: baza przepisów, planer jadłospisu i lista zakupów.

Uruchomienie: streamlit run app.py
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import requests
import streamlit as st
from streamlit_lottie import st_lottie

from pdf_generator import generate_shopping_list_pdf
from planner import (
    generate_meal_plan,
    generate_shopping_list,
    get_alternative_meals,
    list_saved_plans,
    load_plan,
    load_recipes,
    meal_kcal_limit,
    replace_meal,
    save_plan,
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
from styles import CSS, dish_html, nutrition_html, title_html

BASE_DIR = Path(__file__).parent
CARDS_PER_PAGE = 12
CARDS_PER_ROW = 2
ALL_CATEGORIES = "Wszystkie"
TIME_LIMITS: dict[str, int | None] = {
    "Dowolny": None, "Do 15 min": 15, "Do 30 min": 30, "Do 60 min": 60,
}
LOTTIE_HOME = "https://assets5.lottiefiles.com/packages/lf20_5e4mlcwz.json"
LOTTIE_SHOPPING = "https://assets5.lottiefiles.com/packages/lf20_tll0j4bb.json"
LOTTIE_TIMEOUT_S = 3
FULL_IMAGE_WIDTH = 640  # rzeczywista szerokość zdjęć w images/

Recipe = dict[str, Any]


@st.cache_data
def get_recipes(modified_at: float) -> list[Recipe]:
    """`modified_at` odświeża pamięć podręczną po ponownej ekstrakcji danych."""
    return load_recipes()


def days_label(count: int) -> str:
    return "1 dzień" if count == 1 else f"{count} dni"


def show_image(recipe: Recipe, width: int | str = "stretch") -> None:
    path = BASE_DIR / recipe["image"] if recipe["image"] else None
    if path and path.is_file():
        st.image(str(path), width=width)
    else:
        st.caption("Brak zdjęcia")


def show_nutrition(nutrition: dict[str, float | None], large: bool = False) -> None:
    st.markdown(nutrition_html(nutrition, large), unsafe_allow_html=True)


def portions_label(portions: float) -> str:
    return f"Porcje: {format_number(portions)}"


def time_label(recipe: Recipe) -> str:
    return f"⏱ {recipe['prep_time_min']} min (całkowity czas {recipe['total_time_min']} min)"


@st.cache_data(ttl=600, show_spinner=False)
def fetch_lottie(url: str) -> dict[str, Any] | None:
    """Animacja z LottieFiles albo None. Porażka też trafia do pamięci
    podręcznej, żeby brak sieci nie spowalniał każdego kliknięcia."""
    try:
        response = requests.get(url, timeout=LOTTIE_TIMEOUT_S)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError):
        return None
    return data if isinstance(data, dict) and "layers" in data else None


def show_with_animation(html: str, url: str, height: int, key: str) -> None:
    """Tekst z animacją po prawej; bez animacji, gdy nie da się jej pobrać."""
    animation = fetch_lottie(url)
    if animation is None:
        st.markdown(html, unsafe_allow_html=True)
        return
    text, picture = st.columns([3, 1], vertical_alignment="center")
    text.markdown(html, unsafe_allow_html=True)
    with picture:
        st_lottie(animation, height=height, key=key)


# --- Szczegóły przepisu ------------------------------------------------------


@st.dialog("Przepis", width="large")
def recipe_dialog(recipe: Recipe, portions: float) -> None:
    st.subheader(recipe["name"])
    st.write(f"{time_label(recipe)}  \n🍽 Kategoria: {recipe['category']}")
    with st.container(horizontal_alignment="center"):
        show_image(recipe, width=FULL_IMAGE_WIDTH)
    portions = st.slider(
        "Liczba porcji", 0.25, max(10.0, portions), portions, 0.25,
        key=f"portions_{recipe['id']}",
    )

    scaled = scale_recipe(recipe, portions)
    st.markdown(f"**Wartości odżywcze razem (porcje: {format_number(portions)})**")
    show_nutrition(scaled["nutrition_total"], large=True)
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
    if st.button("Zamknij", key="close_recipe", type="primary", width="stretch"):
        st.rerun()


# --- Zakładka 1: baza przepisów ----------------------------------------------


def reset_page() -> None:
    st.session_state.page = 1


def recipe_card(recipe: Recipe) -> None:
    with st.container(key=f"card_{recipe['id']}", height="stretch"):
        photo, details = st.columns([2, 3], vertical_alignment="center")
        with photo:
            show_image(recipe)
        with details:
            meta = [time_label(recipe), f"🍽 {portions_label(recipe['servings'])}"]
            st.markdown(dish_html(recipe["name"], meta), unsafe_allow_html=True)
            show_nutrition(recipe["nutrition_per_serving"])
        if st.button("🔍 Pełny przepis", key=f"open_{recipe['id']}", width="stretch"):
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
            changed = replace_meal(plan, day["day"], slot, chosen)
            name = st.session_state.get("active_plan")
            if name:
                try:
                    save_plan(name, changed, overwrite=True)
                except (OSError, ValueError) as error:
                    st.error(f"Nie udało się zapisać zmiany w planie „{name}”. {error}")
                    return
            st.session_state.plan = changed
            st.rerun()


def meal_card(day: dict[str, Any], meal: dict[str, Any], recipes: list[Recipe]) -> None:
    recipe, slot = meal["recipe"], meal["slot"]
    with st.container(key=f"card_day{day['day']}_{slot}"):
        photo, details, actions = st.columns([2, 6, 3], vertical_alignment="center")
        with photo:
            show_image(recipe)
        with details:
            meta = [time_label(recipe), f"🍽 {portions_label(recipe['servings'])}"]
            st.markdown(dish_html(recipe["name"], meta, slot), unsafe_allow_html=True)
            show_nutrition(recipe["nutrition_total"])
        with actions:
            if st.button("🔍 Pełny przepis", key=f"plan_{day['day']}_{slot}", width="stretch"):
                original = next(r for r in recipes if r["id"] == recipe["id"])
                recipe_dialog(original, float(recipe["servings"]))
            if st.button("🔄 Podmień potrawę", key=f"swap_{day['day']}_{slot}", width="stretch"):
                swap_dialog(day, slot, recipes)


def show_day(day: dict[str, Any], recipes: list[Recipe]) -> None:
    difference = day["nutrition_total"]["kcal"] - day["target_kcal"]
    sign = "+" if difference > 0 else ""
    st.space("small")
    st.subheader(f"Dzień {day['day']}")
    show_nutrition(day["nutrition_total"], large=True)
    st.caption(f"Różnica względem celu: {sign}{format_number(difference, 0)} kcal")
    for meal in day["meals"]:
        meal_card(day, meal, recipes)


def set_plan(plan: list[dict[str, Any]], name: str | None) -> None:
    """Ustawia bieżący plan; `name` to nazwa zapisu albo None dla nowego."""
    st.session_state.plan = plan
    st.session_state.active_plan = name
    # Nowy numer planu czyści odhaczone pozycje na liście zakupów.
    st.session_state.plan_number = st.session_state.get("plan_number", 0) + 1


def load_selected_plan(recipes: list[Recipe]) -> None:
    """Callback: działa przed rysowaniem suwaków, więc może je ustawić."""
    name = st.session_state.plan_to_load
    try:
        plan = load_plan(name, recipes)
    except (OSError, ValueError) as error:
        st.session_state.plan_error = str(error)
        return
    set_plan(plan, name)
    st.session_state.target_kcal = plan[0]["target_kcal"]
    st.session_state.days_count = len(plan)


@st.cache_data(ttl=60, show_spinner=False)
def saved_plan_names() -> list[str]:
    """Pamięć podręczna, żeby nie pytać bazy przy każdym kliknięciu."""
    return list_saved_plans()


def load_plan_box(recipes: list[Recipe]) -> None:
    try:
        names = saved_plan_names()
    except (OSError, ValueError) as error:
        st.error(str(error))
        return
    if names:
        select, button = st.columns([4, 1], vertical_alignment="bottom")
        select.selectbox("Wczytaj zapisany plan", names, key="plan_to_load")
        button.button("Wczytaj", on_click=load_selected_plan, args=(recipes,), width="stretch")
    if error_text := st.session_state.pop("plan_error", None):
        st.error(error_text)


def save_plan_box() -> None:
    active = st.session_state.get("active_plan")
    if active:
        st.success(f"Plan „{active}” jest zapisany. Każda podmiana dania zapisuje się od razu.")
        return
    with st.form("save_plan", border=False):
        text, button = st.columns([4, 1], vertical_alignment="bottom")
        name = text.text_input("Nazwa planu", placeholder="np. Tydzień 1", max_chars=60)
        submitted = button.form_submit_button("Zapisz obecny plan", width="stretch")
    if submitted:
        try:
            st.session_state.active_plan = save_plan(name, st.session_state.plan)
        except (OSError, ValueError) as error:
            st.error(str(error))
            return
        saved_plan_names.clear()
        st.rerun()


def planner_tab(recipes: list[Recipe]) -> None:
    load_plan_box(recipes)
    st.session_state.setdefault("target_kcal", 2000)
    st.session_state.setdefault("days_count", 7)
    kcal_box, days_box = st.columns(2)
    target = kcal_box.slider("Dzienny cel kaloryczny (kcal)", 1500, 3500, step=50, key="target_kcal")
    days = days_box.slider("Liczba dni", 1, 14, key="days_count")

    if st.button("Generuj plan", type="primary"):
        set_plan(generate_meal_plan(target, days, recipes), name=None)

    plan = st.session_state.get("plan")
    if not plan:
        st.info("Ustaw cel i liczbę dni, a potem wygeneruj plan.")
        return
    if (plan[0]["target_kcal"], len(plan)) != (target, days):
        st.warning(
            f"Poniżej jest plan na {days_label(len(plan))} po {plan[0]['target_kcal']} kcal. "
            "Wygeneruj go ponownie, aby użyć nowych ustawień."
        )

    save_plan_box()
    average = {
        key: sum(day["nutrition_total"][key] for day in plan) / len(plan)
        for key in plan[0]["nutrition_total"]
    }
    st.markdown("#### Średnio dziennie")
    show_nutrition(average, large=True)
    for day in plan:
        show_day(day, recipes)


# --- Zakładka 3: lista zakupów -----------------------------------------------


@st.cache_data(max_entries=20, show_spinner=False)
def shopping_pdf(items: list[dict[str, Any]], title: str) -> bytes:
    return generate_shopping_list_pdf(items, title)


def shopping_tab() -> None:
    plan = st.session_state.get("plan")
    if not plan:
        st.info("Najpierw wygeneruj plan w zakładce „Planer Jadłospisu”.")
        return

    items = generate_shopping_list(plan)
    title = f"Lista zakupów na {days_label(len(plan))} ({plan[0]['target_kcal']} kcal dziennie)"
    lead = (
        f"Liczba produktów: {len(items)}. Sztuki i opakowania są zaokrąglone w górę, "
        "w nawiasie jest faktyczne zużycie."
    )
    show_with_animation(
        title_html(title, lead, level=2), LOTTIE_SHOPPING, height=150, key="lottie_shopping"
    )
    pdf_box, txt_box, csv_box = st.columns(3)
    pdf_box.download_button(
        "Pobierz .pdf", shopping_pdf(items, title), "lista_zakupow.pdf", "application/pdf",
        type="primary", width="stretch",
    )
    txt_box.download_button(
        "Pobierz .txt", to_txt(items, title), "lista_zakupow.txt", "text/plain", width="stretch"
    )
    csv_box.download_button(
        "Pobierz .csv", to_csv(items), "lista_zakupow.csv", "text/csv", width="stretch"
    )

    number = st.session_state.plan_number
    columns = st.columns(2)
    heights = [0, 0]  # kolejny dział trafia do krótszej kolumny
    for position, (category, group) in enumerate(group_by_category(items).items()):
        index = heights.index(min(heights))
        heights[index] += len(group) + 2
        with columns[index].container(key=f"panel_{position}"):
            st.markdown(f"**{category}**")
            for item in group:
                # Ilość w kluczu: po podmianie dania odznacza się tylko to,
                # czego trzeba kupić inną ilość.
                label = f"{item['name']} – {purchase_quantity(item)}"
                st.checkbox(label, key=f"buy_{number}_{label}")


def main() -> None:
    st.set_page_config(page_title="FIT Przepisy", page_icon="🥗", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    show_with_animation(
        title_html("FIT Przepisy", "Przepisy, jadłospis pod Twój cel kalorii i gotowa lista zakupów."),
        LOTTIE_HOME, height=170, key="lottie_home",
    )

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
