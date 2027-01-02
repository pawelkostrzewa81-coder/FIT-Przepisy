"""Wygląd aplikacji: arkusz CSS i fragmenty HTML (badge'e, nagłówek)."""

from __future__ import annotations

from html import escape

from shopping import format_number

# Kontenery Streamlit z `key="card_…"` dostają klasę `st-key-card_…`.
CSS = """
<style>
h1, h2, h3, h4 { letter-spacing: -0.02em; }
[data-testid="stMainBlockContainer"] { padding-top: 3rem; }

.stMarkdown .fit-title {
    margin: 0;
    font-size: 2.8rem;
    font-weight: 800;
    line-height: 1.15;
    letter-spacing: -0.03em;
    color: #14532d;
}
.stMarkdown h2.fit-title { font-size: 1.8rem; }
.stMarkdown .fit-lead { margin: 0.4rem 0 1rem; font-size: 1.05rem; color: #4b5a50; }

/* Karty */
[class*="st-key-card_"], [class*="st-key-panel_"] {
    background: #ffffff;
    border: 1px solid #e3e9e0;
    border-radius: 18px;
    padding: 1.1rem 1.25rem;
    box-shadow: 0 2px 10px rgba(20, 83, 45, 0.06);
}
[class*="st-key-card_"] {
    transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
}
[class*="st-key-card_"]:hover {
    transform: translateY(-3px);
    border-color: #a7d3b4;
    box-shadow: 0 12px 28px rgba(20, 83, 45, 0.13);
}
/* Pełny ekran otwierał się wewnątrz karty i zasłaniał jej treść. */
button[title="View fullscreen"],
button[aria-label="Fullscreen"],
[data-testid="stFullScreenFrame"] [data-testid="stElementToolbar"] { display: none !important; }

[class*="st-key-card_"] [data-testid="stImageContainer"] { overflow: hidden; border-radius: 14px; }
[class*="st-key-card_"] img { border-radius: 14px; transition: transform 0.25s ease; }
[class*="st-key-card_"]:hover img { transform: scale(1.03); }

.stMarkdown .fit-name { margin: 0; font-size: 1.12rem; font-weight: 700; line-height: 1.3; }
.stMarkdown .fit-slot {
    margin: 0 0 0.2rem;
    font-size: 0.85rem;
    font-weight: 700;
    color: #15803d;
}
.stMarkdown .fit-meta { margin: 0.35rem 0 0; font-size: 0.9rem; color: #56645a; }

/* Wartości odżywcze */
.fit-badges { display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 0.6rem 0 0.8rem; }
.fit-badge {
    padding: 0.22rem 0.7rem;
    border-radius: 999px;
    font-size: 0.85rem;
    font-weight: 500;
    white-space: nowrap;
}
.fit-badge b { font-weight: 700; }
.fit-badges.large .fit-badge { padding: 0.4rem 1rem; font-size: 1.05rem; }
.fit-kcal { background: #ffe8d6; color: #9a3412; }
.fit-protein { background: #dbeafe; color: #1e40af; }
.fit-fat { background: #fdf3bf; color: #7a4b06; }
.fit-carbs { background: #dcfce7; color: #166534; }

/* Dziennik */
.fit-day {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 1.5rem 2.5rem;
    margin-bottom: 1rem;
}
.fit-ring {
    display: grid;
    place-items: center;
    width: 168px;
    height: 168px;
    border-radius: 50%;
    background: conic-gradient(#15803d var(--share), #e3e9e0 0);
}
.fit-ring > div {
    display: grid;
    place-content: center;
    width: 136px;
    height: 136px;
    border-radius: 50%;
    background: #ffffff;
    text-align: center;
}
.fit-ring b { font-size: 1.9rem; line-height: 1.1; color: #1f2a22; }
.fit-ring span { font-size: 0.85rem; color: #56645a; }
.fit-bars { flex: 1 1 260px; display: grid; gap: 0.8rem; }
.fit-bar-label { display: flex; justify-content: space-between; font-size: 0.95rem; }
.fit-track { height: 9px; margin-top: 0.25rem; border-radius: 999px; background: #e9eee7; }
.fit-track div { height: 100%; border-radius: 999px; }
.fit-fluid { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.2rem 0.6rem; }
.fit-fluid b { font-size: 1.6rem; color: #1f2a22; }
.fit-fluid span { color: #56645a; }
.fit-fluid-track { height: 16px; margin: 0.5rem 0 1rem; border-radius: 999px; background: #e0eef7; }
.fit-fluid-track div { height: 100%; border-radius: 999px; background: #0284c7; }
[class*="st-key-card_eaten_"] { background: #f1f9f3; border-color: #b9dcc4; }

/* Przyciski */
[data-testid="stButton"] button, [data-testid="stDownloadButton"] button {
    border-radius: 999px;
    font-weight: 600;
    transition: transform 0.15s ease, box-shadow 0.15s ease, background-color 0.15s ease;
}
[data-testid="stButton"] button:hover, [data-testid="stDownloadButton"] button:hover {
    transform: translateY(-1px);
    box-shadow: 0 5px 14px rgba(21, 128, 61, 0.2);
}
[class*="st-key-swap_"] button { background: #eef7f0; border-color: #b9dcc4; color: #166534; }
[class*="st-key-swap_"] button:hover {
    background: #15803d;
    border-color: #15803d;
    color: #ffffff;
}

@media (prefers-reduced-motion: reduce) {
    [class*="st-key-card_"], [class*="st-key-card_"] img, button { transition: none !important; }
    [class*="st-key-card_"]:hover, [class*="st-key-card_"]:hover img, button:hover {
        transform: none !important;
    }
}
/* Telefon: mniej nagłówka, od razu widać dziennik */
@media (max-width: 640px) {
    [class*="st-key-lottie_"][class*="_box"] { display: none; }
    .stMainBlockContainer { padding-top: 3.5rem; }
    .st-key-week_nav { flex-wrap: wrap; }
    .st-key-week_nav > div:has([data-testid="stButtonGroup"]) { order: 3; flex: 1 1 100%; }
}
</style>
"""

# Ikona i nazwa po dodaniu do ekranu początkowego iPhone'a lub Docka na Macu.
# W Streamlit Cloud aplikacja jest w ramce, a Safari czyta nagłówek strony
# głównej, stąd window.top.
APP_ICON_HTML = """
<script>
(() => {
    let page = document;
    try { page = window.top.document; } catch (error) { /* obca ramka */ }
    const icon = new URL("app/static/icon.png", document.baseURI).href;
    page.querySelectorAll('link[rel^="apple-touch-icon"]').forEach((link) => link.remove());
    const add = (tag, attributes) => {
        page.head.appendChild(Object.assign(page.createElement(tag), attributes));
    };
    add("link", { rel: "apple-touch-icon", href: icon });
    for (const [name, content] of [
        ["apple-mobile-web-app-title", "FIT Przepisy"],
        ["apple-mobile-web-app-capable", "yes"],
    ]) {
        page.querySelector(`meta[name="${name}"]`)?.remove();
        add("meta", { name, content });
    }
})();
</script>
"""

NUTRITION_BADGES = [
    ("Kalorie", "kcal", "kcal", "fit-kcal"),
    ("Białko", "protein_g", "g", "fit-protein"),
    ("Tłuszcze", "fat_g", "g", "fit-fat"),
    ("Węglowodany", "carbs_g", "g", "fit-carbs"),
]


def title_html(title: str, lead: str, level: int = 1) -> str:
    return f'<h{level} class="fit-title">{escape(title)}</h{level}><p class="fit-lead">{escape(lead)}</p>'


def nutrition_html(nutrition: dict[str, float | None], large: bool = False) -> str:
    badges = []
    for label, key, unit, css_class in NUTRITION_BADGES:
        value = nutrition.get(key)
        text = "–" if value is None else f"{format_number(value, 0)} {unit}"
        badges.append(f'<span class="fit-badge {css_class}">{label} <b>{text}</b></span>')
    size = " large" if large else ""
    return f'<div class="fit-badges{size}">{"".join(badges)}</div>'


def day_progress_html(
    eaten: dict[str, float], planned: dict[str, float], target_kcal: float
) -> str:
    """Pierścień kalorii oraz paski makroskładników względem planu dnia."""
    share = min(eaten["kcal"] / target_kcal, 1) if target_kcal else 0
    left = target_kcal - eaten["kcal"]
    note = f"zostało {format_number(left, 0)}" if left >= 0 else f"ponad cel {format_number(-left, 0)}"
    colors = {"protein_g": "#2563eb", "fat_g": "#ca8a04", "carbs_g": "#16a34a"}
    bars = []
    for label, key, unit, _ in NUTRITION_BADGES[1:]:
        width = min(eaten[key] / planned[key], 1) * 100 if planned[key] else 0
        bars.append(
            f'<div><div class="fit-bar-label"><span>{label}</span><span>'
            f"<b>{format_number(eaten[key], 0)}</b> z {format_number(planned[key], 0)} {unit}"
            f'</span></div><div class="fit-track">'
            f'<div style="width:{width:.0f}%;background:{colors[key]}"></div></div></div>'
        )
    return (
        f'<div class="fit-day"><div class="fit-ring" style="--share:{share * 100:.0f}%"><div>'
        f'<b>{format_number(eaten["kcal"], 0)}</b><span>z {format_number(target_kcal, 0)} kcal</span>'
        f'<span>{note}</span></div></div><div class="fit-bars">{"".join(bars)}</div></div>'
    )


def fluid_progress_html(total_ml: int, target_ml: int) -> str:
    left = target_ml - total_ml
    note = f"zostało {left} ml" if left > 0 else "cel osiągnięty ✅"
    return (
        f'<div class="fit-fluid"><b>{total_ml} ml</b><span>z {target_ml} ml, {note}</span></div>'
        f'<div class="fit-fluid-track"><div style="width:{min(total_ml / target_ml, 1):.0%}">'
        "</div></div>"
    )


def dish_html(name: str, meta: list[str], slot: str | None = None) -> str:
    """Nagłówek karty: opcjonalna pora posiłku, nazwa i wiersze informacji."""
    slot_html = f'<p class="fit-slot">{escape(slot)}</p>' if slot else ""
    lines = "<br>".join(escape(line) for line in meta)
    return f'{slot_html}<p class="fit-name">{escape(name)}</p><p class="fit-meta">{lines}</p>'
