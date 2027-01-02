"""Testy dziennika: python -m unittest"""

import unittest
from datetime import date, datetime

import diary as d
from planner import generate_meal_plan, get_alternative_meals, load_recipes, meal_kcal_limit

RECIPES = load_recipes()
BY_ID = {recipe["id"]: recipe for recipe in RECIPES}
SATURDAY = date(2027, 1, 2)
NOON = datetime(2027, 1, 2, 12, 0, tzinfo=d.TIMEZONE)


class CalendarTest(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(d.rest_of_week(SATURDAY), (SATURDAY, date(2027, 1, 3)))
        self.assertEqual(d.next_week(SATURDAY), (date(2027, 1, 4), date(2027, 1, 10)))
        sunday, monday = date(2027, 1, 3), date(2027, 1, 4)
        self.assertEqual(d.rest_of_week(sunday), (sunday, sunday))
        self.assertEqual(d.rest_of_week(monday), (monday, date(2027, 1, 10)))
        self.assertEqual(d.range_label(SATURDAY, sunday), "sob 2.01 – nd 3.01")

    def test_plan_gets_consecutive_dates(self):
        days = d.diary_from_plan(generate_meal_plan(2000, 9, RECIPES, seed=1), SATURDAY)
        self.assertEqual((min(days), max(days), len(days)), ("2027-01-02", "2027-01-10", 9))


class DayTest(unittest.TestCase):
    def setUp(self):
        plan = generate_meal_plan(2000, 1, RECIPES, seed=1)
        self.day = d.diary_from_plan(plan, SATURDAY)["2027-01-02"]

    def test_eat_and_undo(self):
        eaten = d.set_eaten(self.day, "Obiad", NOON)
        self.assertFalse(d.is_started(self.day))
        self.assertTrue(d.is_started(eaten))
        self.assertEqual(d.eaten_totals(eaten), self.day["meals"][1]["nutrition"])
        self.assertEqual(d.set_eaten(eaten, "Obiad", None), self.day)

    def test_swap_only_before_eating(self):
        plan_day = d.to_plan_day(self.day, BY_ID)
        new = get_alternative_meals(
            plan_day["meals"][1]["recipe"], meal_kcal_limit(plan_day, "Obiad"), recipes=RECIPES
        )[0]
        self.assertEqual(d.swap_meal(self.day, "Obiad", new)["meals"][1]["name"], new["name"])
        with self.assertRaises(ValueError):
            d.swap_meal(d.set_eaten(self.day, "Obiad", NOON), "Obiad", new)

    def test_extras_count_and_lower_swap_limit(self):
        nutrition = {"kcal": 300, "protein_g": 3, "fat_g": 15, "carbs_g": 35}
        day = d.add_extra(self.day, " Baton ", nutrition, NOON)
        self.assertEqual(d.eaten_totals(day)["kcal"], 300)
        self.assertGreater(
            d.to_plan_day(day, BY_ID)["nutrition_total"]["kcal"],
            d.to_plan_day(self.day, BY_ID)["nutrition_total"]["kcal"],
        )
        self.assertEqual(d.remove_extra(day, day["extras"][0]["added_at"], "Baton"), self.day)
        for name, kcal in (("", 100), ("Baton", 0)):
            with self.assertRaises(ValueError):
                d.add_extra(self.day, name, {**nutrition, "kcal": kcal}, NOON)

    def test_recipe_removed_from_database(self):
        self.assertEqual(d.to_plan_day(self.day, {})["meals"], [])


class BoughtTest(unittest.TestCase):
    def test_bought_amount(self):
        day = d.set_bought(d.empty_day(), "Ryż", 200)
        self.assertTrue(d.is_bought(day, "Ryż", 150))
        self.assertFalse(d.is_bought(day, "Ryż", 300))
        self.assertFalse(d.is_bought(None, "Ryż", 0))
        self.assertFalse(d.is_bought(d.set_bought(day, "Ryż", None), "Ryż", 150))


class FluidsTest(unittest.TestCase):
    def test_add_and_undo(self):
        one = d.add_drink(d.empty_day(), "Woda", 250, NOON)
        two = d.add_drink(one, "Kawa", 200, NOON)
        self.assertEqual((d.fluid_total(None), d.fluid_total(two)), (0, 450))
        self.assertEqual(d.undo_drink(two), one)
        self.assertEqual(d.fluid_total(d.undo_drink(d.empty_day())), 0)
        with self.assertRaises(ValueError):
            d.add_drink(one, "Woda", 0, NOON)

    def test_target_is_inherited_forward_only(self):
        diary = {"2027-01-01": d.set_fluid_target(d.empty_day(), 3000)}
        self.assertEqual(d.fluid_target(diary, date(2026, 12, 31)), 2500)
        self.assertEqual(d.fluid_target(diary, SATURDAY), 3000)

    def test_suggestion(self):
        self.assertEqual(d.suggested_fluids_ml(80), (1900, 2200))

    def test_average_skips_today_and_empty_days(self):
        def day(ml):
            return d.add_drink(d.empty_day(), "Woda", ml, NOON)

        diary = {"2026-12-30": day(2000), "2027-01-01": day(3000), "2027-01-02": day(250)}
        dates = d.dates_between(date(2026, 12, 29), SATURDAY)
        self.assertEqual(d.average_fluids(diary, dates, SATURDAY), 2500)
        self.assertIsNone(d.average_fluids({}, dates, SATURDAY))
        self.assertIsNone(d.period_stats(diary, dates, SATURDAY)["average"])

    def test_new_plan_keeps_drinks(self):
        new = d.diary_from_plan(generate_meal_plan(2000, 2, RECIPES, seed=1), SATURDAY)
        drunk = d.add_drink(d.empty_day(), "Woda", 250, NOON)
        merged = d.merge_plan(new, {"2027-01-02": drunk})
        self.assertEqual(merged["2027-01-02"]["drinks"], drunk["drinks"])
        self.assertEqual(merged["2027-01-02"]["meals"], new["2027-01-02"]["meals"])
        eaten = d.set_eaten(new["2027-01-02"], "Obiad", NOON)
        self.assertEqual(list(d.merge_plan(new, {"2027-01-02": eaten})), ["2027-01-03"])


class StatsTest(unittest.TestCase):
    def setUp(self):
        start = date(2026, 12, 30)
        self.dates = d.dates_between(start, SATURDAY)
        self.diary = d.diary_from_plan(generate_meal_plan(2000, 4, RECIPES, seed=1), start)

    def eat(self, day, *slots):
        for slot in slots:
            self.diary[day] = d.set_eaten(self.diary[day], slot, NOON)

    def test_period(self):
        self.eat("2026-12-31", "Śniadanie", "Obiad", "Kolacja")
        self.eat("2027-01-01", "Obiad")
        self.eat("2027-01-02", "Śniadanie")  # dzisiejszy dzień jeszcze trwa
        stats = d.period_stats(self.diary, self.dates, SATURDAY)
        self.assertEqual((stats["meals_eaten"], stats["meals_planned"]), (5, 12))
        self.assertEqual((stats["finished_days"], stats["days_on_target"]), (2, 1))
        expected = (
            d.planned_totals(self.diary["2026-12-31"])["kcal"]
            + self.diary["2027-01-01"]["meals"][1]["nutrition"]["kcal"]
        ) / 2
        self.assertAlmostEqual(stats["average"]["kcal"], expected, delta=0.1)
        self.assertEqual(len(d.history(self.diary, self.dates)), 5)

    def test_streak(self):
        self.assertEqual(d.streak(self.diary, SATURDAY), 0)
        self.eat("2026-12-31", "Obiad")
        self.eat("2027-01-01", "Obiad")
        self.assertEqual(d.streak(self.diary, SATURDAY), 2)
        self.eat("2027-01-02", "Obiad")
        self.assertEqual(d.streak(self.diary, SATURDAY), 3)

    def test_empty(self):
        stats = d.period_stats({}, self.dates, SATURDAY)
        self.assertIsNone(stats["average"])
        self.assertEqual(d.history({}, self.dates), [])


if __name__ == "__main__":
    unittest.main()
