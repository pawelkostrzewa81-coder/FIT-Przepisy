"""Ekstrakcja przepisów z PDF do recipes.json oraz zdjęć do images/.

Przepisy w PDF są ciągłym strumieniem (nowy może zacząć się w środku strony),
więc nie dzielimy dokumentu na strony. Rolę każdej linii rozpoznajemy po stylu
czcionki, a granicą przepisu jest jego tytuł.

Użycie:
    python extract_recipes.py [plik.pdf] [--output recipes.json] [--images images]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

import pymupdf

DEFAULT_PDF = Path(__file__).parent / "Centrum Respo - przepisy_compressed.pdf"
STEP_NUMBER_COLOR = 0x7F7F7F
IMAGE_SCALE = 640 / 465  # typowe zdjęcie: 640 px na 465 pt szerokości

NUTRITION_LABELS = {
    "Kalorie": "kcal",
    "Białko": "protein_g",
    "Tłuszcze": "fat_g",
    "Węglowodany": "carbs_g",
}
TIME_LABELS = {
    "Czas przygotowania:": "prep_time_min",
    "Całkowity czas przygotowania:": "total_time_min",
}
STEPS_HEADER = "Jak to zrobić?"

NUMBER = r"\d+(?:[.,]\d+)?"
# "0,5 x sztuka (40 g)" – miara domowa z przeliczeniem na gramy (opcjonalnym)
HOUSEHOLD_RE = re.compile(
    rf"^({NUMBER})\s*x\s*(.+?)(?:\s*\(({NUMBER})\s*(?:g|ml)\))?$"
)
# "150 g", "200 ml"
SIMPLE_RE = re.compile(rf"^({NUMBER})\s*(\S.*)?$")


@dataclass
class Line:
    page: int  # numer strony liczony od 1
    text: str
    font: str
    size: float
    color: int


@dataclass
class Image:
    page: int
    data: bytes  # JPEG


@dataclass
class Ingredient:
    name: str
    amount: float | None = None
    unit: str | None = None
    grams: float | None = None
    group: str | None = None  # np. "Sos", "Do podania"


@dataclass
class Recipe:
    id: str
    name: str
    category: str | None
    page: int
    prep_time_min: int | None = None
    total_time_min: int | None = None
    # Ilości składników dotyczą `servings` porcji, wartości odżywcze – jednej.
    servings: int = 1
    nutrition_per_serving: dict[str, float | None] = field(
        default_factory=lambda: dict.fromkeys(NUTRITION_LABELS.values())
    )
    ingredients: list[Ingredient] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    image: str | None = None


def to_number(text: str) -> float:
    return float(text.replace(",", "."))


def first_number(text: str) -> float | None:
    match = re.search(NUMBER, text)
    return to_number(match.group()) if match else None


def parse_quantity(text: str) -> tuple[float | None, str | None, float | None]:
    """Zwraca (ilość, jednostka, gramy); nierozpoznany zapis trafia do jednostki."""
    text = text.strip()
    if match := HOUSEHOLD_RE.match(text):
        amount, unit, grams = match.groups()
        return to_number(amount), unit.strip(), to_number(grams) if grams else None
    if match := SIMPLE_RE.match(text):
        amount, unit = to_number(match.group(1)), match.group(2)
        return amount, unit, amount if unit == "g" else None
    return None, text or None, None


def slugify(text: str) -> str:
    text = text.lower().replace("ł", "l")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def render_image(page: pymupdf.Page, bbox: tuple[float, ...]) -> bytes:
    """Wycina zdjęcie z wyrenderowanej strony.

    Surowy obraz z PDF nie zawiera maski przezroczystości i miałby czarne tło.
    """
    matrix = pymupdf.Matrix(IMAGE_SCALE, IMAGE_SCALE)
    return page.get_pixmap(matrix=matrix, clip=bbox, alpha=False).tobytes("jpeg", jpg_quality=88)


def iter_elements(doc: pymupdf.Document) -> Iterator[Line | Image]:
    """Linie tekstu i zdjęcia w kolejności czytania (z góry na dół)."""
    for page_no, page in enumerate(doc, start=1):
        elements: list[tuple[float, Line | Image]] = []
        for block in page.get_text("dict")["blocks"]:
            if block["type"] == 1:
                image = Image(page_no, render_image(page, block["bbox"]))
                elements.append((block["bbox"][1], image))
                continue
            for line in block["lines"]:
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                text = " ".join("".join(s["text"] for s in spans).split())
                style = spans[0]
                elements.append((
                    line["bbox"][1],
                    Line(page_no, text, style["font"], style["size"], style["color"]),
                ))
        elements.sort(key=lambda element: element[0])
        yield from (element for _, element in elements)


def is_step_number(line: Line) -> bool:
    return line.color == STEP_NUMBER_COLOR and bool(re.fullmatch(r"\d+\.", line.text))


def is_category(line: Line) -> bool:
    return line.size > 17 and "Bold" in line.font


def is_title(line: Line) -> bool:
    return line.size > 17 and "Bold" not in line.font and not is_step_number(line)


def is_group_header(line: Line) -> bool:
    return 13 < line.size < 14


def is_ingredient_name(line: Line) -> bool:
    return "Bold" in line.font and line.size < 13


def is_quantity(line: Line) -> bool:
    return line.size < 11


def add_ingredient_line(recipe: Recipe, line: Line, group: str | None) -> None:
    if not is_quantity(line):
        recipe.ingredients.append(Ingredient(name=line.text, group=group))
    elif recipe.ingredients:
        item = recipe.ingredients[-1]
        item.amount, item.unit, item.grams = parse_quantity(line.text)


def parse_recipes(
    elements: Iterable[Line | Image],
) -> list[tuple[Recipe, Image | None]]:
    """Automat stanów: title -> meta -> ingredients -> steps."""
    elements = list(elements)
    known_ingredients = {
        e.text for e in elements if isinstance(e, Line) and is_ingredient_name(e)
    }
    results: list[tuple[Recipe, Image | None]] = []
    recipe: Recipe | None = None
    pending_image: Image | None = None  # zdjęcie poprzedza tytuł przepisu
    category: str | None = None
    state = ""
    previous = ""
    group: str | None = None

    for element in elements:
        if isinstance(element, Image):
            pending_image = element
            continue
        line, text = element, element.text

        if is_category(line):
            category = text.capitalize()
        elif is_title(line):
            if recipe and state == "title":  # tytuł złamany na kilka linii
                recipe.name += f" {text}"
                continue
            recipe = Recipe(id="", name=text, category=category, page=line.page)
            results.append((recipe, pending_image))
            pending_image = None
            state, group = "title", None
        elif recipe is None:
            continue
        elif text == STEPS_HEADER:
            state = "steps"
        elif (
            state == "steps"
            and (is_ingredient_name(line) or is_quantity(line))
            and len(results) > 1
            and not results[-2][0].steps
        ):
            # Błąd składu PDF: reszta poprzedniego, urwanego przepisu
            # została wydrukowana dopiero za bieżącym – wracamy do niego.
            recipe, state = results[-2][0], "ingredients"
            add_ingredient_line(recipe, line, group=None)
        elif state == "steps":
            if is_step_number(line):
                recipe.steps.append("")
            elif recipe.steps:
                recipe.steps[-1] = f"{recipe.steps[-1]} {text}".strip()
            else:
                recipe.steps.append(text)
        elif text.startswith("Ile porcji"):
            recipe.servings = int(first_number(text) or 1)
            state = "ingredients"
        elif state == "ingredients":
            # Zwykły składnik bywa omyłkowo złożony czcionką nagłówka grupy.
            if is_group_header(line) and text not in known_ingredients:
                group = text[0].upper() + text[1:].rstrip(": ")
            else:
                add_ingredient_line(recipe, line, group)
        else:
            state = "meta"
            if previous in TIME_LABELS:  # etykieta nad wartością
                minutes = first_number(text)
                setattr(recipe, TIME_LABELS[previous], int(minutes) if minutes is not None else None)
            elif text in NUTRITION_LABELS:  # wartość nad etykietą
                recipe.nutrition_per_serving[NUTRITION_LABELS[text]] = first_number(previous)
        previous = text

    return results


def find_problems(recipe: Recipe) -> list[str]:
    """Braki w danych, które warto sprawdzić ręcznie."""
    problems = [
        f"brak: {name}"
        for name in ("prep_time_min", "total_time_min", "ingredients", "steps", "image")
        if getattr(recipe, name) in (None, [])
    ]
    problems += [f"brak: {k}" for k, v in recipe.nutrition_per_serving.items() if v is None]
    problems += [f"składnik bez ilości: {i.name}" for i in recipe.ingredients if i.amount is None]
    problems += [f"pusty krok {n}" for n, step in enumerate(recipe.steps, 1) if not step]
    return problems


def extract(pdf_path: Path, output: Path, images_dir: Path) -> list[Recipe]:
    images_dir.mkdir(parents=True, exist_ok=True)
    recipes: list[Recipe] = []
    with pymupdf.open(pdf_path) as doc:
        for number, (recipe, image) in enumerate(parse_recipes(iter_elements(doc)), 1):
            recipe.id = f"{number:03d}-{slugify(recipe.name)[:60].rstrip('-')}"
            if image:
                path = images_dir / f"{recipe.id}.jpg"
                path.write_bytes(image.data)
                recipe.image = f"{images_dir.name}/{path.name}"
            recipes.append(recipe)

    data: list[dict[str, Any]] = [asdict(recipe) for recipe in recipes]
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return recipes


def main() -> int:
    parser = argparse.ArgumentParser(description="Ekstrakcja przepisów z PDF do JSON.")
    parser.add_argument("pdf", nargs="?", type=Path, default=DEFAULT_PDF)
    parser.add_argument("--output", type=Path, default=Path("recipes.json"))
    parser.add_argument("--images", type=Path, default=Path("images"))
    args = parser.parse_args()

    if not args.pdf.is_file():
        print(f"Nie znaleziono pliku PDF: {args.pdf}", file=sys.stderr)
        return 1

    recipes = extract(args.pdf, args.output, args.images)
    print(f"Zapisano {len(recipes)} przepisów do {args.output}, zdjęcia w {args.images}/")
    for recipe in recipes:
        for problem in find_problems(recipe):
            print(f"  UWAGA [str. {recipe.page}] {recipe.name}: {problem}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
