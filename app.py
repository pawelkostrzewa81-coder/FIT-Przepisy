"""Interfejs Streamlit: dziennik, baza przepisów, planer jadłospisu i lista zakupów.

Uruchomienie: streamlit run app.py
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

import altair as alt
import requests
import streamlit as st
from streamlit_lottie import st_lottie

from diary import (
    Diary,
    DiaryDay,
    add_drink,
    add_extra,
    average_fluids,
    date_label,
    dates_between,
    diary_from_plan,
    eaten_totals,
    empty_day,
    fluid_target,
    fluid_total,
    history,
    is_bought,
    is_complete,
    is_started,
    merge_plan,
    next_week,
    now,
    period_stats,
    planned_totals,
    range_label,
    remove_extra,
    rest_of_week,
    set_bought,
    set_eaten,
    set_fluid_target,
    streak,
    suggested_fluids_ml,
    swap_meal,
    to_plan_day,
    undo_drink,
    week_start,
)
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
from storage import diary_storage
from styles import APP_ICON_HTML, CSS, day_progress_html, dish_html, fluid_progress_html, nutrition_html, title_html

BASE_DIR = Path(__file__).parent
STREAK_DAYS = 120  # tak daleko wstecz liczymy serię dni
QUICK_DRINKS = (  # nazwa, ml, ikona
    ("Woda", 250, "💧"), ("Kawa", 200, "☕"), ("Herbata", 250, "🍵"), ("Butelka wody", 500, "🚰"),
)
OTHER_DRINKS = ("Woda", "Kawa", "Herbata", "Mleko lub kefir", "Sok", "Inny napój")
SYNC_SECONDS = 20  # co tyle otwarta aplikacja sprawdza zmiany z innych urządzeń
NO_REPEAT_DAYS = 14  # nowy plan unika dań z kalendarza w tym zakresie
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
    with picture, st.container(key=f"{key}_box"):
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


# --- Kalendarz: odczyt i zapis ------------------------------------------------


@st.cache_data(ttl=30, show_spinner=False)
def load_diary(start: date, end: date) -> Diary:
    return diary_storage().get(start, end)


def save_diary(days: Diary) -> None:
    diary_storage().put(days)
    load_diary.clear()


def update_day(
    when: date, change: Callable[[DiaryDay], DiaryDay], create: bool = False
) -> None:
    """Zmienia dzień na podstawie świeżych danych, a nie pamięci podręcznej."""
    day = diary_storage().get(when, when).get(when.isoformat())
    if day is None and create:
        day = empty_day()
    if day is None:
        raise ValueError("Tego dnia nie ma już w kalendarzu.")
    save_diary({when.isoformat(): change(day)})


def sync_range(today: date) -> tuple[date, date]:
    """Bieżący i następny tydzień, czyli to, co zmienia się na co dzień."""
    return week_start(today), next_week(today)[1]


@st.fragment(run_every=SYNC_SECONDS)
def sync_devices(today: date, shown: Diary) -> None:
    """Odświeża widok po zmianie na innym urządzeniu i po północy."""
    if st.session_state.pop("just_drawn", False):
        return  # pełne odświeżenie właśnie pokazało aktualne dane
    if now().date() == today:
        try:
            if diary_storage().get(*sync_range(today)) == shown:
                return
        except (OSError, ValueError):
            return  # chwilowy brak połączenia; następna próba za moment
    load_diary.clear()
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
def swap_dialog(
    day: dict[str, Any],
    day_name: str,
    slot: str,
    recipes: list[Recipe],
    planned: set[str],
    on_confirm: Callable[[Recipe], None],
) -> None:
    """Wybór innego dania. `on_confirm` zapisuje zmianę albo zgłasza wyjątek."""
    current = next(m["recipe"] for m in day["meals"] if m["slot"] == slot)
    current_kcal = current["nutrition_total"]["kcal"]
    limit = meal_kcal_limit(day, slot)
    options = get_alternative_meals(current, limit, recipes=recipes, exclude_names=planned)

    st.write(f"**{day_name}, {slot.lower()}:** {current['name']}")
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
            try:
                on_confirm(chosen)
            except (OSError, ValueError) as error:
                st.error(f"Nie udało się podmienić dania. {error}")
                return
            st.rerun()


def swap_in_plan(day_number: int, slot: str, recipe: Recipe) -> None:
    changed = replace_meal(st.session_state.plan, day_number, slot, recipe)
    if name := st.session_state.get("active_plan"):
        save_plan(name, changed, overwrite=True)
    st.session_state.plan = changed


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
                planned = {m["recipe"]["name"] for d in st.session_state.plan for m in d["meals"]}
                swap_dialog(
                    day, f"Dzień {day['day']}", slot, recipes, planned,
                    lambda chosen: swap_in_plan(day["day"], slot, chosen),
                )


def show_day(day: dict[str, Any], recipes: list[Recipe], when: date | None) -> None:
    difference = day["nutrition_total"]["kcal"] - day["target_kcal"]
    sign = "+" if difference > 0 else ""
    st.space("small")
    st.subheader(f"Dzień {day['day']}" + (f" · {date_label(when)}" if when else ""))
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


def planner_defaults() -> dict[str, Any]:
    """Wartości startowe ustawień planera.

    Trafiają do kontrolek przez `value`, a nie przez klucz w session_state:
    ten drugi sposób gubi wartość, gdy kolejne kliknięcie przerwie odświeżanie.
    Nowa `version` zmienia klucze kontrolek, czyli ustawia je od nowa.
    """
    return st.session_state.get(
        "planner_defaults", {"version": 0, "target": 2000, "scope": "this_week", "days": 7}
    )


def load_selected_plan(recipes: list[Recipe]) -> None:
    name = st.session_state.plan_to_load
    try:
        plan = load_plan(name, recipes)
    except (OSError, ValueError) as error:
        st.session_state.plan_error = str(error)
        return
    set_plan(plan, name)
    st.session_state.planner_defaults = {
        "version": planner_defaults()["version"] + 1,
        "target": plan[0]["target_kcal"],
        "scope": "custom",
        "days": len(plan),
    }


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


def plan_range_box() -> tuple[date, int]:
    """Zakres dat planu: reszta tygodnia, pełny następny tydzień lub własny."""
    today = now().date()
    ranges = {"this_week": rest_of_week(today), "next_week": next_week(today)}
    labels = {
        "this_week": f"Ten tydzień ({range_label(*ranges['this_week'])})",
        "next_week": f"Przyszły tydzień ({range_label(*ranges['next_week'])})",
        "custom": "Własny zakres",
    }
    defaults = planner_defaults()
    scope = st.radio(
        "Zakres planu", list(labels), list(labels).index(defaults["scope"]),
        format_func=labels.get, horizontal=True, key=f"plan_scope_{defaults['version']}",
    )
    if scope != "custom":
        start, end = ranges[scope]
        return start, (end - start).days + 1
    start_box, days_box = st.columns(2)
    start = start_box.date_input("Pierwszy dzień", today, min_value=today, format="DD.MM.YYYY")
    return start, days_box.slider(
        "Liczba dni", 1, 14, defaults["days"], key=f"days_count_{defaults['version']}"
    )


def fresh_recipes(recipes: list[Recipe], start: date) -> list[Recipe]:
    """Przepisy bez dań, które są w kalendarzu w pobliżu nowego planu."""
    margin = timedelta(days=NO_REPEAT_DAYS)
    try:
        nearby = load_diary(start - margin, start + margin)
    except (OSError, ValueError):
        return recipes  # bez kalendarza plan i tak może powstać
    names = {meal["name"] for day in nearby.values() for meal in day["meals"]}
    return [recipe for recipe in recipes if recipe["name"] not in names]


def add_to_calendar_box(plan: list[dict[str, Any]], start: date) -> None:
    new_days = diary_from_plan(plan, start)
    end = start + timedelta(days=len(plan) - 1)
    try:
        existing = load_diary(start, end)
    except (OSError, ValueError) as error:
        st.error(f"Kalendarz jest niedostępny. {error}")
        return
    existing = {iso: day for iso, day in existing.items() if day["meals"]}
    if existing == merge_plan(new_days, existing):
        st.success("Ten plan jest w kalendarzu. Posiłki odhaczasz i zmieniasz w zakładce Dziennik.")
        return
    locked = [day for day in new_days if day in existing and is_started(existing[day])]
    replaced = [day for day in new_days if day in existing and day not in locked]

    def names(days: list[str]) -> str:
        return ", ".join(date_label(date.fromisoformat(day)) for day in days)

    if locked:
        st.info(f"Bez zmian zostaną dni, w których już coś zjedzono: {names(locked)}.")
    if replaced:
        st.warning(f"W kalendarzu jest już plan na: {names(replaced)}. Zostanie zastąpiony.")
    label = "Zastąp plan w kalendarzu" if replaced else "Dodaj do kalendarza"
    if st.button(label, icon="📅", disabled=len(locked) == len(new_days)):
        try:
            save_diary(merge_plan(new_days, diary_storage().get(start, end)))
        except (OSError, ValueError) as error:
            st.error(str(error))
            return
        st.toast("Plan jest w kalendarzu. Otwórz zakładkę Dziennik.")
        st.rerun()


def planner_tab(recipes: list[Recipe]) -> None:
    load_plan_box(recipes)
    defaults = planner_defaults()
    target = st.slider(
        "Dzienny cel kaloryczny (kcal)", 1500, 3500, defaults["target"], 50,
        key=f"target_kcal_{defaults['version']}",
    )
    start, days = plan_range_box()

    if st.button("Generuj plan", type="primary"):
        set_plan(generate_meal_plan(target, days, fresh_recipes(recipes, start)), name=None)

    plan = st.session_state.get("plan")
    if not plan:
        st.info("Ustaw cel i zakres dat, a potem wygeneruj plan.")
        return
    matches = (plan[0]["target_kcal"], len(plan)) == (target, days)
    if not matches:
        st.warning(
            f"Poniżej jest plan na {days_label(len(plan))} po {plan[0]['target_kcal']} kcal. "
            "Wygeneruj go ponownie, aby użyć nowych ustawień."
        )
    else:
        add_to_calendar_box(plan, start)

    save_plan_box()
    average = {
        key: sum(day["nutrition_total"][key] for day in plan) / len(plan)
        for key in plan[0]["nutrition_total"]
    }
    st.markdown("#### Średnio dziennie")
    show_nutrition(average, large=True)
    for offset, day in enumerate(plan):
        show_day(day, recipes, start + timedelta(days=offset) if matches else None)


# --- Zakładka: dziennik ------------------------------------------------------


def diary_action(
    when: date, change: Callable[[DiaryDay], DiaryDay], create: bool = False
) -> None:
    """Callback przycisków; błąd pokazuje się po odświeżeniu widoku."""
    try:
        update_day(when, change, create)
    except (OSError, ValueError) as error:
        st.session_state.diary_error = str(error)


def shift_week(days: int) -> None:
    st.session_state.diary_date += timedelta(days=days)


def show_today() -> None:
    st.session_state.diary_date = now().date()


def pick_day() -> None:
    if st.session_state.diary_pick:
        st.session_state.diary_date = date.fromisoformat(st.session_state.diary_pick)


def week_picker(diary: Diary, dates: list[date], today: date) -> None:
    def label(iso: str) -> str:
        day, entry = date.fromisoformat(iso), diary.get(iso)
        name = f"**Dziś** {day.day}.{day.month:02d}" if day == today else date_label(day)
        if entry is None or not entry["meals"]:
            return name
        return f"{name} ✅" if is_complete(entry) else f"{name} 🍽"

    st.session_state.diary_pick = st.session_state.diary_date.isoformat()
    with st.container(key="week_nav", horizontal=True, vertical_alignment="center"):
        st.button("‹", key="week_back", help="Poprzedni tydzień", on_click=shift_week, args=(-7,))
        st.segmented_control(
            "Dzień", [d.isoformat() for d in dates], format_func=label, key="diary_pick",
            on_change=pick_day, label_visibility="collapsed",
        )
        st.button("›", key="week_next", help="Następny tydzień", on_click=shift_week, args=(7,))
        if st.session_state.diary_date != today:
            st.button("Wróć do dziś", key="week_today", on_click=show_today)


def diary_meal_card(
    when: date, today: date, day: DiaryDay, meal: dict[str, Any], by_id: dict[str, Recipe],
    planned: set[str],
) -> None:
    slot, recipe, eaten_at = meal["slot"], by_id.get(meal["recipe_id"]), meal["eaten_at"]
    state = "eaten" if eaten_at else "open"
    suffix = f"{when}_{slot}"
    with st.container(key=f"card_{state}_{suffix}"):
        photo, details, actions = st.columns([2, 6, 3], vertical_alignment="center")
        with photo:
            if recipe:
                show_image(recipe)
        with details:
            meta = [time_label(recipe)] if recipe else []
            meta.append(f"🍽 {portions_label(meal['portions'])}")
            if eaten_at:
                same_day = eaten_at[:10] == when.isoformat()
                meta.append(f"✅ Zjedzone o {eaten_at[11:16]}" if same_day else "✅ Zjedzone")
            st.markdown(dish_html(meal["name"], meta, slot), unsafe_allow_html=True)
            show_nutrition(meal["nutrition"])
        with actions:
            if eaten_at:
                st.button(
                    "Cofnij zjedzenie", key=f"undo_{suffix}", width="stretch",
                    on_click=diary_action, args=(when, lambda d: set_eaten(d, slot, None)),
                )
            else:
                st.button(
                    "Zjedzone", icon="✅", key=f"eat_{suffix}", type="primary", width="stretch",
                    disabled=when > today,
                    help="Posiłek odhaczysz w dniu, na który jest zaplanowany." if when > today else None,
                    on_click=diary_action, args=(when, lambda d: set_eaten(d, slot, now())),
                )
                if st.button(
                    "🔄 Podmień potrawę", key=f"swap_diary_{suffix}", width="stretch",
                    disabled=recipe is None,
                ):
                    swap_dialog(
                        to_plan_day(day, by_id), date_label(when), slot, list(by_id.values()),
                        planned,
                        lambda chosen: update_day(when, lambda d: swap_meal(d, slot, chosen)),
                    )
            if recipe and st.button("🔍 Pełny przepis", key=f"recipe_{suffix}", width="stretch"):
                recipe_dialog(recipe, float(meal["portions"]))


def extras_box(when: date, day: DiaryDay) -> None:
    for index, extra in enumerate(day["extras"]):
        text, button = st.columns([8, 3], vertical_alignment="center")
        with text:
            st.markdown(dish_html(extra["name"], [], "Poza planem"), unsafe_allow_html=True)
            show_nutrition(extra["nutrition"])
        button.button(
            "Usuń", key=f"extra_{when}_{index}", width="stretch", on_click=diary_action,
            args=(when, lambda d, e=extra: remove_extra(d, e["added_at"], e["name"])),
        )
    with st.expander("➕ Dodaj coś spoza planu"):
        with st.form(f"extra_form_{when}", clear_on_submit=True, border=False):
            name = st.text_input("Co zjedzono?", placeholder="np. baton, kawa z mlekiem")
            boxes = st.columns(4)
            nutrition = {
                key: box.number_input(label, min_value=0, step=step)
                for box, (label, key, step) in zip(boxes, [
                    ("Kalorie (kcal)", "kcal", 10), ("Białko (g)", "protein_g", 1),
                    ("Tłuszcze (g)", "fat_g", 1), ("Węglowodany (g)", "carbs_g", 1),
                ])
            }
            if st.form_submit_button("Dodaj"):
                try:
                    update_day(when, lambda d: add_extra(d, name, nutrition, now()))
                except (OSError, ValueError) as error:
                    st.error(str(error))
                    return
                st.rerun()


def drink(when: date, name: str, ml: int) -> None:
    diary_action(when, lambda d: add_drink(d, name, ml, now()), create=True)


def add_other_drink(when: date) -> None:
    drink(when, st.session_state[f"drink_name_{when}"], st.session_state[f"drink_ml_{when}"])


def save_fluid_target(when: date) -> None:
    target = st.session_state[f"fluid_target_{when}"]
    diary_action(when, lambda d: set_fluid_target(d, target), create=True)


def fluids_box(when: date, today: date, day: DiaryDay | None) -> None:
    """Płyny: jedno dotknięcie dodaje typową porcję."""
    target = fluid_target(load_diary(today - timedelta(days=STREAK_DAYS), today), when)
    drinks = (day or {}).get("drinks", [])
    with st.container(key="panel_fluids"):
        st.markdown("**Płyny**")
        st.markdown(fluid_progress_html(fluid_total(day), target), unsafe_allow_html=True)
        with st.container(horizontal=True):
            for name, ml, icon in QUICK_DRINKS:
                st.button(
                    f"{name} {ml} ml", icon=icon, key=f"drink_{name}_{when}",
                    on_click=drink, args=(when, name, ml),
                )
            with st.popover("Inna ilość", icon="➕"):
                st.selectbox("Napój", OTHER_DRINKS, key=f"drink_name_{when}")
                st.number_input("Ilość (ml)", 10, 3000, 300, 50, key=f"drink_ml_{when}")
                st.caption("Kalorie słodkich napojów dopisz w „Dodaj coś spoza planu”.")
                st.button(
                    "Dodaj napój", key=f"drink_other_{when}", type="primary",
                    on_click=add_other_drink, args=(when,),
                )
            if when == today:
                with st.popover("Zmień cel", icon="🎯"):
                    st.slider(
                        "Dzienny cel napojów (ml)", 1000, 5000, target, 100,
                        key=f"fluid_target_{when}", on_change=save_fluid_target, args=(when,),
                    )
                    weight = st.number_input(
                        "Podpowiedź dla masy ciała (kg)", 30.0, 250.0, None, 1.0,
                        help="Masa służy tylko do obliczenia i nie jest zapisywana.",
                    )
                    if weight:
                        low, high = suggested_fluids_ml(weight)
                        st.write(f"Orientacyjnie: **{low}–{high} ml** napojów dziennie.")
                    st.caption(
                        "W upał i przy wysiłku pij więcej. Przy chorobach serca lub nerek "
                        "ilość płynów ustal z lekarzem."
                    )
        if drinks:
            listed = ", ".join(
                f"{d['added_at'][11:16]} {d['name'].lower()} {d['ml']} ml"
                if d["added_at"][:10] == when.isoformat() else f"{d['name'].lower()} {d['ml']} ml"
                for d in drinks
            )
            st.caption(f"Wypite: {listed}")
            st.button(
                f"Cofnij ostatni ({drinks[-1]['name'].lower()} {drinks[-1]['ml']} ml)",
                key=f"drink_undo_{when}", on_click=diary_action, args=(when, undo_drink),
            )


def fluid_chart(diary: Diary, dates: list[date], targets: Diary) -> alt.LayerChart:
    rows = [
        {
            "Dzień": date_label(day),
            "Wypite (ml)": fluid_total(diary.get(day.isoformat())),
            "Cel (ml)": fluid_target(targets, day),
        }
        for day in dates
    ]
    return goal_chart(rows, "Wypite (ml)", "Cel (ml)", "#0284c7")


def kcal_chart(diary: Diary, dates: list[date]) -> alt.LayerChart:
    """Zjedzone kalorie dzień po dniu; kreska oznacza cel."""
    rows = []
    for day in dates:
        entry = diary.get(day.isoformat())
        rows.append({
            "Dzień": date_label(day),
            "Zjedzone (kcal)": eaten_totals(entry)["kcal"] if entry else 0,
            "Cel (kcal)": entry["target_kcal"] if entry else None,
        })
    return goal_chart(rows, "Zjedzone (kcal)", "Cel (kcal)", "#15803d")


def goal_chart(rows: list[dict[str, Any]], value: str, goal: str, color: str) -> alt.LayerChart:
    """Słupki dzień po dniu z kreską celu."""
    size = 28 if len(rows) <= 7 else 12
    base = alt.Chart(alt.Data(values=rows)).encode(
        x=alt.X("Dzień:N", sort=None, title=None, axis=alt.Axis(
            labelAngle=0, labelOverlap=True, ticks=False, domainColor="#cfd8d1",
        )),
        tooltip=["Dzień:N", f"{value}:Q", f"{goal}:Q"],
    )
    bars = base.mark_bar(
        color=color, size=size, cornerRadiusTopLeft=4, cornerRadiusTopRight=4
    ).encode(y=alt.Y(f"{value}:Q", title=None, axis=alt.Axis(
        tickCount=4, format="d", domain=False, ticks=False, gridColor="#e9eee7",
    )))
    marks = base.mark_tick(color="#1f2a22", thickness=2, size=size + 10).encode(y=f"{goal}:Q")
    return (bars + marks).properties(height=240, background="transparent")


def stats_box(selected_week: list[date], today: date) -> None:
    st.space("small")
    st.subheader("Statystyki")
    options = {
        "week": f"Tydzień {range_label(selected_week[0], selected_week[-1])}",
        "month": "Ostatnie 30 dni",
    }
    period = st.radio(
        "Okres", list(options), format_func=options.get, horizontal=True,
        label_visibility="collapsed", key="stats_period",
    )
    dates = selected_week if period == "week" else dates_between(today - timedelta(days=29), today)
    diary = load_diary(dates[0], dates[-1])
    stats = period_stats(diary, dates, today)
    recent = load_diary(today - timedelta(days=STREAK_DAYS), today)
    days_in_row = streak(recent, today)

    average = stats["average"]
    boxes = st.columns(5)
    boxes[0].metric(
        "Średnio dziennie", f"{format_number(average['kcal'], 0)} kcal" if average else "–",
        help="Liczone z zakończonych dni, w których jest jakiś wpis.",
    )
    boxes[1].metric("Zjedzone posiłki", f"{stats['meals_eaten']} z {stats['meals_planned']}",
                    help="Z zaplanowanych do dziś włącznie.")
    boxes[2].metric("Dni w celu", f"{stats['days_on_target']} z {stats['finished_days']}",
                    help="Zakończone dni, które różnią się od celu o najwyżej 10%.")
    boxes[3].metric("Dni z rzędu z wpisem", f"🔥 {days_in_row}" if days_in_row else "0")
    fluids = average_fluids(diary, dates, today)
    boxes[4].metric("Średnio płynów", f"{fluids} ml" if fluids else "–",
                    help="Liczone z zakończonych dni, w których zapisano napoje.")
    if any(fluid_total(diary.get(day.isoformat())) for day in dates):
        with st.container(key="panel_fluid_chart"):
            st.markdown("**Wypite płyny w ml** (czarna kreska to cel dnia)")
            st.altair_chart(fluid_chart(diary, dates, recent), width="stretch")

    rows = history(diary, dates)
    if not rows:
        st.info("Tu pojawią się wykres i historia, gdy oznaczysz pierwszy posiłek jako zjedzony.")
        return
    if average:
        st.markdown("**Średnie makroskładniki**")
        show_nutrition(average)
    with st.container(key="panel_chart"):
        st.markdown("**Zjedzone kalorie** (czarna kreska to cel dnia)")
        st.altair_chart(kcal_chart(diary, dates), width="stretch")
    with st.expander(f"Co zjedzono ({len(rows)})", expanded=True):
        st.dataframe(
            [{
                "Data": date_label(row["date"]), "Posiłek": row["slot"], "Danie": row["name"],
                "Kalorie (kcal)": row["kcal"], "Białko (g)": row["protein_g"],
                "Tłuszcze (g)": row["fat_g"], "Węglowodany (g)": row["carbs_g"],
            } for row in rows],
            hide_index=True, width="stretch",
        )


def diary_tab(recipes: list[Recipe]) -> None:
    today = now().date()
    previous = st.session_state.get("diary_today")
    if st.session_state.get("diary_date") == previous:  # start albo nowa doba
        st.session_state.diary_date = today
    st.session_state.diary_today = today
    selected = st.session_state.diary_date
    monday = week_start(selected)
    week = dates_between(monday, monday + timedelta(days=6))
    if error_text := st.session_state.pop("diary_error", None):
        st.error(error_text)
    try:
        diary = load_diary(week[0], week[-1])
        week_picker(diary, week, today)
        day = diary.get(selected.isoformat())
        if day is None or not day["meals"]:
            if selected <= today:
                fluids_box(selected, today, day)
            st.info(
                f"Na {date_label(selected)} nie ma planu. Wygeneruj go w zakładce "
                "„Planer Jadłospisu” i kliknij „Dodaj do kalendarza”."
            )
        else:
            with st.container(key="panel_day"):
                st.markdown(
                    day_progress_html(eaten_totals(day), planned_totals(day), day["target_kcal"]),
                    unsafe_allow_html=True,
                )
            if selected <= today:
                fluids_box(selected, today, day)
            by_id = {recipe["id"]: recipe for recipe in recipes}
            planned = {meal["name"] for entry in diary.values() for meal in entry["meals"]}
            for meal in day["meals"]:
                diary_meal_card(selected, today, day, meal, by_id, planned)
            if selected <= today:
                extras_box(selected, day)
        stats_box(week, today)
    except (OSError, ValueError) as error:
        st.error(f"Dziennik jest niedostępny. {error}")


# --- Zakładka 3: lista zakupów -----------------------------------------------


@st.cache_data(max_entries=20, show_spinner=False)
def shopping_pdf(items: list[dict[str, Any]], title: str) -> bytes:
    return generate_shopping_list_pdf(items, title)


def shopping_sources(
    recipes: list[Recipe],
) -> dict[str, tuple[list[dict[str, Any]], date | None]]:
    """Dostępne listy: nazwa -> (plan, poniedziałek tygodnia z kalendarza).

    Z kalendarza liczą się dni od dziś. Przy jego poniedziałku zapisują się
    odhaczone produkty; plan z planera nie ma daty, więc ich nie zapisuje.
    """
    today = now().date()
    by_id = {recipe["id"]: recipe for recipe in recipes}
    sources: dict[str, tuple[list[dict[str, Any]], date | None]] = {}
    for start, end in (rest_of_week(today), next_week(today)):
        days = [day for day in load_diary(start, end).values() if day["meals"]]
        if days:
            plan_days = [to_plan_day(day, by_id, number) for number, day in enumerate(days, 1)]
            sources[f"Kalendarz: {range_label(start, end)}"] = (plan_days, week_start(start))
    if plan := st.session_state.get("plan"):
        name = f"Plan z planera: {days_label(len(plan))} ({plan[0]['target_kcal']} kcal)"
        sources[name] = (plan, None)
    return sources


def save_bought(monday: date, key: str, name: str, grams: float) -> None:
    amount = grams if st.session_state[key] else None
    diary_action(monday, lambda day: set_bought(day, name, amount), create=True)


def shopping_tab(recipes: list[Recipe]) -> None:
    try:
        sources = shopping_sources(recipes)
    except (OSError, ValueError) as error:
        st.error(f"Kalendarz jest niedostępny. {error}")
        return
    if not sources:
        st.info("Najpierw wygeneruj plan w zakładce „Planer Jadłospisu”.")
        return

    source = st.radio("Zakupy na", list(sources), horizontal=True)
    plan, monday = sources[source]
    week = load_diary(monday, monday).get(monday.isoformat()) if monday else None
    items = generate_shopping_list(plan)
    title = f"Lista zakupów – {source.split(': ', 1)[1]}"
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

    number = f"{source}_{st.session_state.get('plan_number', 0)}"
    columns = st.columns(2)
    heights = [0, 0]  # kolejny dział trafia do krótszej kolumny
    for position, (category, group) in enumerate(group_by_category(items).items()):
        index = heights.index(min(heights))
        heights[index] += len(group) + 2
        with columns[index].container(key=f"panel_{position}"):
            st.markdown(f"**{category}**")
            for item in group:
                name, grams = item["name"], item["grams"] or 0
                label = f"{name} – {purchase_quantity(item)}"
                if monday is None:
                    # Ilość w kluczu: po podmianie dania odznacza się tylko to,
                    # czego trzeba kupić inną ilość.
                    st.checkbox(label, key=f"buy_{number}_{label}")
                    continue
                key = f"bought_{monday}_{name}"
                st.session_state[key] = is_bought(week, name, grams)
                st.checkbox(
                    label, key=key, on_change=save_bought, args=(monday, key, name, grams)
                )


def main() -> None:
    st.set_page_config(
        page_title="FIT Przepisy", page_icon=str(BASE_DIR / "static" / "icon.png"), layout="wide"
    )
    st.markdown(CSS, unsafe_allow_html=True)
    st.html(APP_ICON_HTML, unsafe_allow_javascript=True)
    show_with_animation(
        title_html("FIT Przepisy", "Przepisy, jadłospis pod Twój cel kalorii i gotowa lista zakupów."),
        LOTTIE_HOME, height=170, key="lottie_home",
    )

    path = BASE_DIR / "recipes.json"
    if not path.is_file():
        st.error("Brak pliku recipes.json. Uruchom najpierw: python extract_recipes.py")
        st.stop()
    recipes = get_recipes(path.stat().st_mtime)

    today = now().date()
    try:
        shown = load_diary(*sync_range(today))
    except (OSError, ValueError):
        shown = None  # zakładki same pokażą błąd połączenia

    diary, base, planner, shopping = st.tabs(
        ["Dziennik", "Baza Przepisów", "Planer Jadłospisu", "Lista Zakupów"]
    )
    with diary:
        diary_tab(recipes)
    with base:
        recipes_tab(recipes)
    with planner:
        planner_tab(recipes)
    with shopping:
        shopping_tab(recipes)
    if shown is not None:
        st.session_state.just_drawn = True
        sync_devices(today, shown)


if __name__ == "__main__":
    main()
