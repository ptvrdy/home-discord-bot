import random
import unittest
from collections import Counter
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from services.resurface import pick_resurface
from services.seasons import in_season, season_for, seasonal_sample

DECEMBER = date(2026, 12, 3)
JULY = date(2026, 7, 3)


class SeasonTests(unittest.TestCase):
    def test_meteorological_seasons(self):
        self.assertEqual([season_for(date(2026, month, 1)) for month in (1, 3, 6, 9, 12)],
                         ["winter", "spring", "summer", "fall", "winter"])

    def test_title_keywords_by_season(self):
        self.assertTrue(in_season("Beef Stew", DECEMBER))
        self.assertTrue(in_season("Turkey Chili", DECEMBER))
        self.assertFalse(in_season("Grilled Peaches", DECEMBER))
        self.assertTrue(in_season("Grilled Peaches", JULY))
        self.assertTrue(in_season("Street Corn Salad", JULY))

    def test_whole_words_only(self):
        self.assertFalse(in_season("Cornbread", JULY))  # "corn" inside a longer word
        self.assertFalse(in_season("Peanut Noodles", date(2026, 4, 1)))  # not "pea"
        self.assertTrue(in_season("Peas and Pasta", date(2026, 4, 1)))  # plural is fine


class SampleTests(unittest.TestCase):
    RECIPES = [{"title": "Beef Stew"}, {"title": "Tacos"}, {"title": "Pancakes"}, {"title": "Fried Rice"}]

    def test_distinct_and_capped(self):
        picks = seasonal_sample(self.RECIPES, 3, DECEMBER, random.Random(1))
        self.assertEqual(len(picks), 3)
        self.assertEqual(len({p["title"] for p in picks}), 3)
        self.assertEqual(len(seasonal_sample(self.RECIPES, 10, DECEMBER)), 4)
        self.assertEqual(seasonal_sample([], 3, DECEMBER), [])

    def test_in_season_recipes_come_up_more_often(self):
        rng = random.Random(42)
        firsts = Counter(seasonal_sample(self.RECIPES, 1, DECEMBER, rng)[0]["title"] for _ in range(4000))
        # Weight 3 vs 1, 1, 1: the stew is picked about half the time, the rest a sixth each.
        self.assertGreater(firsts["Beef Stew"], 1700)
        self.assertLess(firsts["Tacos"], 900)
        self.assertGreater(firsts["Tacos"], 400)  # out-of-season recipes still come up

    def test_resurfacing_leans_seasonal_too(self):
        tz = ZoneInfo("UTC")
        rows = [
            {"title": title, "discord_thread_id": thread, "human_status": "favorite",
             "activity": "Made", "made_at": "2026-01-05T12:00:00+00:00"}
            for thread, title in enumerate(["Tacos", "Beef Stew", "Pancakes", "Fried Rice"])
        ]
        mondays = [date(2026, 12, 7) + timedelta(weeks=week) for week in range(12)]  # Dec-Feb: winter
        picks = Counter(pick_resurface(rows, monday, tz)["title"] for monday in mondays)
        self.assertEqual(picks.most_common(1)[0][0], "Beef Stew")  # winter Mondays favor the stew
        self.assertEqual(pick_resurface(rows, mondays[0], tz), pick_resurface(rows, mondays[0], tz))  # steady all week


if __name__ == "__main__":
    unittest.main()
