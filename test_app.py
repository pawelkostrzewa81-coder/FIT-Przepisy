"""Testy interfejsu, wyszukiwania i eksportu: python -m unittest"""

import csv
import io
import unittest
from unittest import mock

import requests
from streamlit.testing.v1 import AppTest

from planner import generate_meal_plan, generate_shopping_list, load_recipes, search_recipes
from shopping import OTHER, product_category, purchase_quantity, to_csv, to_txt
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


class StylesTest(unittest.TestCase):
    def test_badges_and_escaping(self):
        html = nutrition_html({"kcal": 602.0, "protein_g": None, "fat_g": 16, "carbs_g": 67})
        self.assertIn("<b>602 kcal</b>", html)
        self.assertIn("<b>–</b>", html)
        self.assertIn("&lt;b&gt;", dish_html("<b>", []))


class AppSmokeTest(unittest.TestCase):
    def setUp(self):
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

    def test_search_resets_page(self):
        self.app.number_input(key="page").set_value(20).run()
        self.app.text_input[0].set_value("racuchy").run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.number_input(key="page").value, 1)
        self.app.text_input[0].set_value("nieistniejące danie").run()
        self.assertFalse(self.app.exception)


if __name__ == "__main__":
    unittest.main()
