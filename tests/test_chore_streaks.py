import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from services.chore_streaks import digest_highlights, milestones_reached, weekly_streaks
from services.weekly_digest_embed import build_weekly_digest_embed

NY = ZoneInfo("America/New_York")
WEEK = date(2026, 11, 30)  # a Monday: the week the digest covers


def done(chore, day, who="Joe", threshold=7):
    return {"chore_name": chore, "threshold_days": threshold,
            "done_at": datetime.combine(day, datetime.min.time().replace(hour=12), tzinfo=NY).isoformat(),
            "done_by": who}


def weekly(chore, weeks, who="Joe", threshold=7, weekday=2):
    """One completion in each of the last `weeks` weeks, ending with WEEK."""
    return [done(chore, WEEK - timedelta(weeks=w) + timedelta(days=weekday), who, threshold) for w in range(weeks)]


class StreakTests(unittest.TestCase):
    def test_counts_consecutive_weeks_ending_this_week(self):
        self.assertEqual(weekly_streaks(weekly("Dishes", 5), WEEK, NY), [("Dishes", 5)])

    def test_a_missed_week_ends_the_streak(self):
        history = weekly("Dishes", 2) + [done("Dishes", WEEK - timedelta(weeks=3))]
        self.assertEqual(weekly_streaks(history, WEEK, NY), [])  # only 2 in a row now

    def test_not_done_this_week_means_no_streak(self):
        history = [done("Dishes", WEEK - timedelta(weeks=w)) for w in range(1, 6)]
        self.assertEqual(weekly_streaks(history, WEEK, NY), [])

    def test_several_times_in_one_week_still_counts_once(self):
        history = weekly("Dishes", 3) + weekly("Dishes", 3, weekday=5)
        self.assertEqual(weekly_streaks(history, WEEK, NY), [("Dishes", 3)])

    def test_short_streaks_and_less_than_weekly_chores_are_left_out(self):
        history = weekly("Dishes", 2) + weekly("Clean fridge", 6, threshold=30)
        self.assertEqual(weekly_streaks(history, WEEK, NY), [])

    def test_sunday_night_and_monday_morning_are_different_weeks(self):
        sunday = WEEK - timedelta(days=1)
        history = [done("Trash", WEEK), done("Trash", sunday), done("Trash", sunday - timedelta(days=7))]
        self.assertEqual(weekly_streaks(history, WEEK, NY), [("Trash", 3)])

    def test_later_weeks_dont_count_toward_an_older_digest(self):
        history = weekly("Dishes", 3) + [done("Dishes", WEEK + timedelta(days=8))]
        self.assertEqual(weekly_streaks(history, WEEK, NY), [("Dishes", 3)])

    def test_system_seed_rows_dont_make_a_streak(self):
        self.assertEqual(weekly_streaks(weekly("Dishes", 5, who="System"), WEEK, NY), [])

    def test_longest_first(self):
        history = weekly("Trash", 3) + weekly("Dishes", 6)
        self.assertEqual(weekly_streaks(history, WEEK, NY), [("Dishes", 6), ("Trash", 3)])


class MilestoneTests(unittest.TestCase):
    def test_a_person_crossing_a_milestone_this_week(self):
        history = [done("Dishes", WEEK - timedelta(days=30)) for _ in range(24)] + [done("Dishes", WEEK)]
        self.assertEqual(milestones_reached(history, WEEK, NY), [
            "🏅 **Joe** hit **25 chores**!",
            "🎉 The household just passed **25 chores** all-time!",
        ])

    def test_already_past_it_says_nothing(self):
        history = [done("Dishes", WEEK - timedelta(days=30)) for _ in range(25)] + [done("Dishes", WEEK)]
        self.assertEqual(milestones_reached(history, WEEK, NY), [])

    def test_the_household_total_counts_everyone(self):
        history = ([done("Dishes", WEEK - timedelta(days=30), "Joe") for _ in range(20)]
                   + [done("Dishes", WEEK - timedelta(days=30), "Shaggy") for _ in range(4)]
                   + [done("Trash", WEEK, "Shaggy")])
        self.assertEqual(milestones_reached(history, WEEK, NY),
                         ["🎉 The household just passed **25 chores** all-time!"])

    def test_a_backfill_crossing_several_celebrates_the_biggest(self):
        history = [done("Dishes", WEEK) for _ in range(60)]
        self.assertIn("🏅 **Joe** hit **50 chores**!", milestones_reached(history, WEEK, NY))

    def test_system_rows_dont_count(self):
        history = [done("Dishes", WEEK, "System") for _ in range(30)]
        self.assertEqual(milestones_reached(history, WEEK, NY), [])


class DigestTests(unittest.TestCase):
    def test_highlights_field_only_when_there_is_something(self):
        now = datetime(2026, 12, 6, 20, tzinfo=NY)
        lines = digest_highlights(weekly("Dishes", 4), WEEK, NY)
        self.assertEqual(lines, ["🔥 **Dishes**: 4 weeks in a row"])
        with_lines = build_weekly_digest_embed(WEEK, [], [], now, highlights=lines)
        without = build_weekly_digest_embed(WEEK, [], [], now)
        name = "🔥 Streaks & Milestones"
        self.assertIn(name, [field.name for field in with_lines.fields])
        self.assertNotIn(name, [field.name for field in without.fields])


if __name__ == "__main__":
    unittest.main()
