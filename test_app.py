"""Testy interfejsu, wyszukiwania i eksportu: python -m unittest"""

import csv
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pymupdf
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from pdf_generator import generate_shopping_list_pdf
from planner import (
    generate_meal_plan,
    generate_shopping_list,
    list_saved_plans,
    load_plan,
    load_recipes,
    replace_meal,
    save_plan,
    scale_recipe,
    search_recipes,
)
from shopping import OTHER, product_category, purchase_quantity, to_csv, to_txt
from storage import PlanExistsError, SupabaseStorage
from styles import dish_html, nutrition_html

RECIPES = load_recipes()


class SearchTest(unittest.TestCase):
    def test_ignores_diacritics_and_matches_ingredients(self):
        found = search_recipes(RECIPES, "losos SZPINAK")
        self.assertTrue(found)
        self.assertEqual(found, search_recipes(RECIPES, "łosoś szpinak"))

    def test_filters(self):
        found = search_recipes(RECIPES, category="Obiady", max_time_min=30)
        self.assertTrue(found)
        self.assertTrue(all(r["category"] == "Obiady" and r["total_time_min"] <= 30 for r in found))


class ShoppingTest(unittest.TestCase):
    def test_every_ingredient_has_category(self):
        names = {i["name"] for r in RECIPES for i in r["ingredients"]} - {"Woda"}
        self.assertEqual([n for n in names if product_category(n) == OTHER], [])

    def test_purchase_quantity(self):
        def quantity(amount, unit, grams):
            return purchase_quantity({"amount": amount, "unit": unit, "grams": grams})

        self.assertEqual(quantity(0.86, "sztuka", 120), "1 szt. (120 g)")
        self.assertEqual(quantity(2.02, "opakowanie", 404), "2 opak. (404 g)")
        self.assertEqual(quantity(28, "kromka", 840), "840 g (28 × kromka)")
        self.assertEqual(quantity(None, None, None), "wg uznania")

    def test_exports_contain_all_items(self):
        items = generate_shopping_list(generate_meal_plan(2000, 7, RECIPES, seed=1))
        rows = list(csv.reader(io.StringIO(to_csv(items).decode("utf-8-sig")), delimiter=";"))
        self.assertEqual({r[1] for r in rows[1:]}, {i["name"] for i in items})
        self.assertEqual(to_txt(items).count("[ ]"), len(items))


class PdfTest(unittest.TestCase):
    def test_contains_every_item_with_polish_letters(self):
        items = generate_shopping_list(generate_meal_plan(2000, 14, RECIPES, seed=1))
        data = generate_shopping_list_pdf(items, "Lista zakupów <żółć & jaźń>")
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            text = "".join("".join(page.get_text() for page in doc).split())
        for expected in ["Listazakupów<żółć&jaźń>", *(i["name"] for i in items)]:
            self.assertIn("".join(expected.split()), text)

    def test_empty_list(self):
        self.assertTrue(generate_shopping_list_pdf([]).startswith(b"%PDF"))


class TemporaryPlansTest(unittest.TestCase):
    """Testy nie dotykają prawdziwego saved_plans.json."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "saved_plans.json"
        for patcher in (
            mock.patch("planner.SAVED_PLANS_PATH", self.path),
            # Testy nie mogą pisać do prawdziwej bazy, nawet gdy są Secrets.
            mock.patch("storage.read_supabase_settings", return_value=None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        st.cache_data.clear()


class SavedPlansTest(TemporaryPlansTest):
    def test_round_trip_and_overwrite(self):
        plan = generate_meal_plan(2350, 7, RECIPES, seed=4)
        self.assertEqual(list_saved_plans(), [])
        self.assertEqual(save_plan("  Tydzień  1 ", plan), "Tydzień 1")
        self.assertEqual(load_plan("Tydzień 1", RECIPES), plan)
        with self.assertRaises(ValueError):
            save_plan("Tydzień 1", plan)

        lunch = next(r for r in RECIPES if r["category"] == "Obiady")
        changed = replace_meal(plan, 3, "Obiad", scale_recipe(lunch, 1.25))
        save_plan("Drugi", plan)
        save_plan("Tydzień 1", changed, overwrite=True)
        self.assertEqual(load_plan("Tydzień 1", RECIPES), changed)
        self.assertEqual(load_plan("Drugi", RECIPES), plan)

    def test_errors_do_not_destroy_data(self):
        plan = generate_meal_plan(2000, 1, RECIPES, seed=1)
        with self.assertRaises(ValueError):
            save_plan("   ", plan)
        with self.assertRaises(ValueError):
            load_plan("brak", RECIPES)
        save_plan("A", plan)
        with self.assertRaises(ValueError):
            load_plan("A", [])
        self.path.write_text("{uszkodzony", encoding="utf-8")
        with self.assertRaises(ValueError):
            save_plan("B", plan)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{uszkodzony")


class FakeSupabase(BaseHTTPRequestHandler):
    """Minimalna imitacja REST API Supabase dla tabeli saved_plans."""

    rows: dict = {}

    def reply(self, code, body=None):
        self.send_response(code)
        self.end_headers()
        if body is not None:
            self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        if self.headers["apikey"] != "sb_secret_test":
            return self.reply(401)
        query = parse_qs(urlparse(self.path).query)
        if "name" in query:
            name = query["name"][0].removeprefix("eq.")
            return self.reply(200, [{"days": self.rows[name]}] if name in self.rows else [])
        return self.reply(200, [{"name": n} for n in reversed(self.rows)])

    def do_POST(self):
        row = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if row["name"] in self.rows and "merge-duplicates" not in self.headers["Prefer"]:
            return self.reply(409, {"code": "23505"})
        self.rows[row["name"]] = row["days"]
        return self.reply(201)

    def log_message(self, *_):
        pass


class SupabaseStorageTest(unittest.TestCase):
    def setUp(self):
        FakeSupabase.rows = {}
        server = HTTPServer(("127.0.0.1", 0), FakeSupabase)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"

    def test_plan_round_trip(self):
        settings = {"url": self.url + "/rest/v1/", "key": "sb_secret_test"}
        plan = generate_meal_plan(2000, 3, RECIPES, seed=1)
        other = generate_meal_plan(1800, 2, RECIPES, seed=2)
        with mock.patch("storage.read_supabase_settings", return_value=settings):
            self.assertEqual(list_saved_plans(), [])
            save_plan("Żółty & tydzień, 1", plan)
            self.assertEqual(load_plan("Żółty & tydzień, 1", RECIPES), plan)
            with self.assertRaises(PlanExistsError):
                save_plan("Żółty & tydzień, 1", other)
            save_plan("Żółty & tydzień, 1", other, overwrite=True)
            self.assertEqual(load_plan("Żółty & tydzień, 1", RECIPES), other)
            self.assertEqual(list_saved_plans(), ["Żółty & tydzień, 1"])

    def test_readable_errors(self):
        with self.assertRaisesRegex(ValueError, "klucz"):
            SupabaseStorage(self.url, "zly").names()
        with self.assertRaisesRegex(ValueError, "połączenia"):
            SupabaseStorage("http://127.0.0.1:1", "x").names()


class StylesTest(unittest.TestCase):
    def test_badges_and_escaping(self):
        html = nutrition_html({"kcal": 602.0, "protein_g": None, "fat_g": 16, "carbs_g": 67})
        self.assertIn("<b>602 kcal</b>", html)
        self.assertIn("<b>–</b>", html)
        self.assertIn("&lt;b&gt;", dish_html("<b>", []))


class AppSmokeTest(TemporaryPlansTest):
    def setUp(self):
        super().setUp()
        # Testy nie zależą od sieci; brak animacji nie może zepsuć aplikacji.
        patcher = mock.patch("requests.get", side_effect=requests.ConnectionError)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = AppTest.from_file("app.py", default_timeout=30).run()

    def button(self, label):
        return next(b for b in self.app.button if b.label == label)

    def test_plan_fills_shopping_list(self):
        self.assertEqual(len(self.app.checkbox), 0)
        self.button("Generuj plan").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(sum(s.value.startswith("Dzień") for s in self.app.subheader), 7)
        self.assertGreater(len(self.app.checkbox), 20)

    def test_save_and_load_plan(self):
        self.app.slider(key="target_kcal").set_value(1800)
        self.button("Generuj plan").click().run()
        name = next(t for t in self.app.text_input if t.label == "Nazwa planu")
        name.set_value("Mój tydzień")
        self.button("Zapisz obecny plan").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(list(json.loads(self.path.read_text(encoding="utf-8"))), ["Mój tydzień"])

        fresh = AppTest.from_file("app.py", default_timeout=30).run()
        next(b for b in fresh.button if b.label == "Wczytaj").click().run()
        self.assertFalse(fresh.exception)
        self.assertEqual(fresh.slider(key="target_kcal").value, 1800)
        self.assertEqual(fresh.session_state["plan"], self.app.session_state["plan"])

    def test_search_resets_page(self):
        self.app.number_input(key="page").set_value(20).run()
        self.app.text_input[0].set_value("racuchy").run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.number_input(key="page").value, 1)
        self.app.text_input[0].set_value("nieistniejące danie").run()
        self.assertFalse(self.app.exception)


if __name__ == "__main__":
    unittest.main()
