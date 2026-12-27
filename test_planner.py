"""Testy logiki: python -m unittest"""

import copy
import unittest

from planner import (
    generate_meal_plan,
    generate_shopping_list,
    get_alternative_meals,
    load_recipes,
    meal_kcal_limit,
    replace_meal,
    scale_recipe,
)

RECIPES = load_recipes()


def ingredient(name, amount, unit, grams):
    return {"name": name, "amount": amount, "unit": unit, "grams": grams, "group": None}


def plan_of(*ingredients):
    return [{"day": 1, "meals": [{"slot": "Obiad", "recipe": {"ingredients": list(ingredients)}}]}]


class ScaleRecipeTest(unittest.TestCase):
    def test_scales_from_base_servings(self):
        original = next(r for r in RECIPES if r["servings"] == 2)
        before = copy.deepcopy(original)
        scaled = scale_recipe(original, 3)
        self.assertEqual(original, before)
        self.assertEqual(scaled["servings"], 3)
        self.assertAlmostEqual(
            scaled["ingredients"][0]["grams"], before["ingredients"][0]["grams"] * 1.5
        )
        self.assertEqual(
            scaled["nutrition_total"]["kcal"], before["nutrition_per_serving"]["kcal"] * 3
        )

    def test_missing_amount_and_invalid_portions(self):
        recipe = next(
            r for r in RECIPES if any(i["amount"] is None for i in r["ingredients"])
        )
        self.assertTrue(any(i["amount"] is None for i in scale_recipe(recipe, 2)["ingredients"]))
        for portions in (0, -1):
            with self.assertRaises(ValueError):
                scale_recipe(recipe, portions)


class MealPlanTest(unittest.TestCase):
    def test_daily_kcal_close_to_target(self):
        for target in (1200, 1500, 1800, 2000, 2350, 2800, 3500):
            for seed in range(20):
                for day in generate_meal_plan(target, 7, RECIPES, seed):
                    kcal = sum(m["recipe"]["nutrition_total"]["kcal"] for m in day["meals"])
                    self.assertAlmostEqual(kcal, day["nutrition_total"]["kcal"], delta=0.051)
                    self.assertLessEqual(abs(kcal - target), target * 0.02)

    def test_no_repeats_and_reproducible(self):
        plan = generate_meal_plan(2000, 30, RECIPES, seed=1)
        names = [m["recipe"]["name"] for d in plan for m in d["meals"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(plan, generate_meal_plan(2000, 30, RECIPES, seed=1))

    def test_pool_exhaustion(self):
        plan = generate_meal_plan(2000, 200, RECIPES, seed=1)
        self.assertEqual(len(plan), 200)
        for day in plan:
            self.assertEqual(len({m["recipe"]["name"] for m in day["meals"]}), 3)

    def test_invalid_arguments(self):
        for args in ((0, 7), (2000, 0)):
            with self.assertRaises(ValueError):
                generate_meal_plan(*args, RECIPES)


class SwapMealTest(unittest.TestCase):
    def test_alternatives_respect_limit_category_and_portions(self):
        base = next(r for r in RECIPES if r["category"] == "Obiady")
        current = scale_recipe(base, 1.5)
        options = get_alternative_meals(current, 1200, recipes=RECIPES)
        self.assertTrue(options)
        for option in options:
            self.assertEqual(option["category"], "Obiady")
            self.assertEqual(option["servings"], 1.5)
            self.assertNotEqual(option["name"], current["name"])
            self.assertTrue(1050 <= option["nutrition_total"]["kcal"] <= 1200)
        names = [o["name"] for o in options]
        self.assertEqual(len(names), len(set(names)))
        excluded = get_alternative_meals(current, 1200, recipes=RECIPES, exclude_names=names[:1])
        self.assertEqual([o["name"] for o in excluded], names[1:])
        self.assertEqual(get_alternative_meals(current, 100, recipes=RECIPES), [])

    def test_replace_updates_only_that_day_and_shopping_list(self):
        plan = generate_meal_plan(2000, 3, RECIPES, seed=5)
        before = copy.deepcopy(plan)
        day = plan[1]
        old = day["meals"][1]["recipe"]
        new = get_alternative_meals(old, meal_kcal_limit(day, "Obiad"), recipes=RECIPES)[0]
        changed = replace_meal(plan, 2, "Obiad", new)

        self.assertEqual(plan, before)
        self.assertEqual((changed[0], changed[2]), (plan[0], plan[2]))
        self.assertEqual(changed[1]["meals"][1]["recipe"]["name"], new["name"])
        self.assertAlmostEqual(
            changed[1]["nutrition_total"]["kcal"],
            day["nutrition_total"]["kcal"]
            - old["nutrition_total"]["kcal"] + new["nutrition_total"]["kcal"],
            delta=0.11,
        )

        def grams(p):
            return sum(i["grams"] or 0 for i in generate_shopping_list(p))

        def recipe_grams(r):
            return sum(i["grams"] or 0 for i in r["ingredients"] if i["name"] != "Woda")

        self.assertAlmostEqual(
            grams(changed) - grams(plan), recipe_grams(new) - recipe_grams(old), delta=5
        )
        with self.assertRaises(ValueError):
            replace_meal(plan, 9, "Obiad", new)

    def test_swap_never_exceeds_target_or_current_total(self):
        for target in (1500, 2000, 3500):
            for day in generate_meal_plan(target, 14, RECIPES, seed=2):
                total = day["nutrition_total"]["kcal"]
                for meal in day["meals"]:
                    limit = meal_kcal_limit(day, meal["slot"])
                    kcal = meal["recipe"]["nutrition_total"]["kcal"]
                    self.assertLessEqual(total - kcal + limit, max(target, total) + 0.11)


class ShoppingListTest(unittest.TestCase):
    def test_merges_units_through_grams(self):
        [item] = generate_shopping_list(plan_of(
            ingredient("Cebula", 2, "sztuka", 160),
            ingredient("Cebula", 40, "g", 40),
        ))
        self.assertEqual((item["amount"], item["unit"], item["grams"]), (2.5, "sztuka", 200))

    def test_missing_quantity_and_water(self):
        [item] = generate_shopping_list(plan_of(
            ingredient("Pieprz czarny", None, None, None),
            ingredient("Woda", 1, "szklanka", 250),
        ))
        self.assertIsNone(item["amount"])
        self.assertEqual(len(item["unconverted"]), 1)

    def test_grams_match_whole_plan(self):
        plan = generate_meal_plan(2100, 7, RECIPES, seed=3)
        expected = sum(
            i["grams"] or 0
            for d in plan for m in d["meals"] for i in m["recipe"]["ingredients"]
            if i["name"] != "Woda"
        )
        actual = sum(i["grams"] or 0 for i in generate_shopping_list(plan))
        self.assertAlmostEqual(actual, expected, delta=5)


if __name__ == "__main__":
    unittest.main()
