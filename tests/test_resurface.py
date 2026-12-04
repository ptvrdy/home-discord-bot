import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from services.resurface import format_resurface, pick_resurface
from services.this_week_embed import build_this_week_embed

NY = ZoneInfo("America/New_York")
MONDAY = date(2026, 12, 7)


def made(thread, made_at, status="favorite", title=None, activity="Made"):
    return {"title": title or f"Recipe {thread}", "discord_thread_id": thread, "human_status": status,
            "made_at": made_at, "activity": activity}


class PickTests(unittest.TestCase):
    def test_picks_a_loved_recipe_not_made_in_two_months(self):
        cooking = [made(1, "2026-08-01T18:00:00-04:00", title="Chili")]
        pick = pick_resurface(cooking, MONDAY, NY)
        self.assertEqual((pick["title"], pick["discord_thread_id"]), ("Chili", 1))
        self.assertEqual(pick["days_ago"], (MONDAY - date(2026, 8, 1)).days)

    def test_recently_made_is_not_picked(self):
        cooking = [made(1, "2026-08-01T18:00:00-04:00"), made(1, "2026-11-20T18:00:00-05:00")]
        self.assertIsNone(pick_resurface(cooking, MONDAY, NY))  # the latest cook counts

    def test_only_favorite_or_make_again(self):
        for status, expected in [("favorite", True), ("make_again", True), ("made_before", False),
                                 ("needs_review", False)]:
            with self.subTest(status=status):
                pick = pick_resurface([made(1, "2026-08-01T18:00:00-04:00", status=status)], MONDAY, NY)
                self.assertEqual(pick is not None, expected)

    def test_a_review_without_cooking_is_not_a_cook(self):
        cooking = [made(1, "2026-08-01T18:00:00-04:00"),
                   made(1, "2026-11-30T18:00:00-05:00", activity="Reviewed")]
        self.assertIsNotNone(pick_resurface(cooking, MONDAY, NY))

    def test_skips_whats_already_on_the_meal_plan(self):
        cooking = [made(1, "2026-08-01T18:00:00-04:00", title="Chili")]
        self.assertIsNone(pick_resurface(cooking, MONDAY, NY, {"  chili "}))

    def test_same_pick_all_week_and_it_changes_between_weeks(self):
        cooking = [made(i, "2026-06-01T18:00:00-04:00") for i in range(1, 30)]
        this_week = pick_resurface(cooking, MONDAY, NY)["discord_thread_id"]
        self.assertEqual(pick_resurface(list(reversed(cooking)), MONDAY, NY)["discord_thread_id"], this_week)
        picks = {pick_resurface(cooking, MONDAY + timedelta(weeks=w), NY)["discord_thread_id"] for w in range(8)}
        self.assertGreater(len(picks), 1)

    def test_nothing_cooked_means_nothing_shown(self):
        self.assertIsNone(pick_resurface([], MONDAY, NY))


class FormatTests(unittest.TestCase):
    def test_line(self):
        line = format_resurface({"title": "Chili", "discord_thread_id": 7, "human_status": "favorite", "days_ago": 70})
        self.assertEqual(line, "⭐ **Chili**, last made 10 weeks ago. <#7>")

    def test_over_a_year(self):
        line = format_resurface({"title": "Chili", "discord_thread_id": 7, "human_status": "make_again", "days_ago": 400})
        self.assertIn("over a year ago", line)

    def test_shown_on_this_week_only_when_there_is_a_pick(self):
        now = datetime(2026, 12, 7, 6, tzinfo=NY)
        with_pick = build_this_week_embed(MONDAY, [], [], now, resurface="⭐ **Chili**")
        without = build_this_week_embed(MONDAY, [], [], now)
        name = "💭 Haven't Had This In A While"
        self.assertIn(name, [field.name for field in with_pick.fields])
        self.assertNotIn(name, [field.name for field in without.fields])


if __name__ == "__main__":
    unittest.main()
