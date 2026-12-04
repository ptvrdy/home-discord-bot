import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from commands import wrapped_commands
from config.discord_tags import DISCORD_TAGS
from commands.wrapped_commands import Wrapped, wrapped_state_key, year_to_post
from models.recipe_card import Recipe
from services.database import (
    add_cooking_log,
    get_all_completed_tasks,
    get_chore_history,
    get_cooking_history,
    get_recipe_overview,
    save_recipe,
)
from services.wrapped import _plural, build_wrapped_embed, summarize_year, to_local

NY = ZoneInfo("America/New_York")


def entry(thread, made_at, activity="Made", status="make_again", rating=5, author="Shaggy", title=None):
    return {"title": title or f"Recipe {thread}", "discord_thread_id": thread, "made_at": made_at,
            "activity": activity, "status": status, "rating": rating, "author_name": author}


def recipe(thread, created_at, tags=(), title=None):
    return {"title": title or f"Recipe {thread}", "discord_thread_id": thread, "human_status": "make_again",
            "created_at": created_at, "tags": list(tags)}


def summary(cooking=(), recipes=(), chores=(), tasks=(), year=2026):
    return summarize_year(year, list(cooking), list(recipes), list(chores), list(tasks), NY)


class TimestampTests(unittest.TestCase):
    def test_sqlite_naive_timestamps_are_utc(self):
        # 03:00 UTC on Jan 1 is still Dec 31 in New York.
        self.assertEqual(to_local("2027-01-01 03:00:00", NY).year, 2026)

    def test_offset_timestamps_keep_their_offset(self):
        self.assertEqual(to_local("2026-12-31T23:30:00-05:00", NY).date(), date(2026, 12, 31))

    def test_a_new_years_eve_dinner_counts_for_that_year(self):
        cooking = [entry(1, "2027-01-01T03:30:00+00:00")]  # 10:30pm Dec 31 in New York
        self.assertEqual(summary(cooking, [recipe(1, "2026-01-05 12:00:00")])["times_cooked"], 1)
        self.assertEqual(summary(cooking, [recipe(1, "2026-01-05 12:00:00")], year=2027)["times_cooked"], 0)


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.recipes = [
            recipe(1, "2026-02-01 12:00:00", tags=["chicken", "dinner", "favorite"], title="Teriyaki Chicken"),
            recipe(2, "2026-03-01 12:00:00", tags=["beef"], title="Chili"),
            recipe(3, "2025-06-01 12:00:00", tags=["chicken"], title="Old Faithful"),
            recipe(4, "2026-09-01 12:00:00", title="Saved Someday"),
        ]
        self.cooking = [
            entry(1, "2026-02-10T18:00:00-05:00", status="favorite", rating=5, title="Teriyaki Chicken"),
            entry(1, "2026-03-10T18:00:00-04:00", rating=4, author="Joe", title="Teriyaki Chicken"),
            entry(1, "2026-03-20T18:00:00-04:00", rating=5, title="Teriyaki Chicken"),
            entry(2, "2026-03-15T18:00:00-04:00", rating=3, author="Joe", title="Chili"),
            entry(3, "2026-01-03T18:00:00-05:00", rating=4, title="Old Faithful"),
            entry(3, "2025-12-01T18:00:00-05:00", rating=2, title="Old Faithful"),  # last year
            entry(2, "2026-04-01T18:00:00-04:00", activity="Reviewed", status="needs_review", rating=None,
                  author="Joe", title="Chili"),
        ]

    def test_cooking_numbers(self):
        result = summary(self.cooking, self.recipes)
        self.assertEqual(result["times_cooked"], 5)  # "Reviewed" and last year's don't count
        self.assertEqual(result["recipes_cooked"], 3)
        self.assertEqual(result["journal_entries"], 6)
        self.assertEqual(result["most_cooked"][0], ("Teriyaki Chicken", 1, 3))
        self.assertEqual(result["busiest_month"], (3, 3))
        self.assertEqual(result["first_cook"], ("Old Faithful", 3, date(2026, 1, 3)))

    def test_top_tag_ignores_status_tags(self):
        self.assertEqual(summary(self.cooking, self.recipes)["top_tag"], ("chicken", 4))

    def test_recipe_box(self):
        result = summary(self.cooking, self.recipes)
        self.assertEqual(result["new_recipes"], 3)
        self.assertEqual(result["best_new"][0:2], ("Teriyaki Chicken", 1))
        self.assertAlmostEqual(result["best_new"][2], 14 / 3)
        self.assertEqual(result["never_made"], [("Saved Someday", 4)])
        self.assertEqual(result["new_favorites"], 1)

    def test_reviewers(self):
        # A tie is broken alphabetically, so the order never flips between runs.
        self.assertEqual(summary(self.cooking, self.recipes)["top_reviewers"], [("Joe", 3), ("Shaggy", 3)])

    def test_system_chores_never_win(self):
        chores = [
            {"chore_name": "Dishes", "threshold_days": 2, "done_at": "2026-07-25T00:00:00+00:00", "done_by": "System"},
            {"chore_name": "Dishes", "threshold_days": 2, "done_at": "2026-08-01T10:00:00-04:00", "done_by": "Joe"},
            {"chore_name": "Trash", "threshold_days": 7, "done_at": "2026-08-02T10:00:00-04:00", "done_by": "Joe"},
            {"chore_name": "Dishes", "threshold_days": 2, "done_at": "2026-08-03T10:00:00-04:00", "done_by": "Shaggy"},
        ]
        result = summary(chores=chores)
        self.assertEqual(result["chores_done"], 3)
        self.assertEqual(result["chore_champions"], [("Joe", 2), ("Shaggy", 1)])
        self.assertEqual(result["top_chore"], ("Dishes", 2))

    def test_tasks(self):
        tasks = [
            {"task_name": "Call vet", "completed_at": "2026-05-01T10:00:00-04:00", "completed_by": "Joe"},
            {"task_name": "Old", "completed_at": "2025-05-01T10:00:00-04:00", "completed_by": "Joe"},
        ]
        result = summary(tasks=tasks)
        self.assertEqual((result["tasks_done"], result["task_champions"]), (1, [("Joe", 1)]))

    def test_an_empty_year_is_fine(self):
        result = summary()
        self.assertEqual(result["times_cooked"], 0)
        self.assertIsNone(result["best_new"])
        embed = build_wrapped_embed(result)
        self.assertIn("2026", embed.title)


class EmbedTests(unittest.TestCase):
    def test_a_full_year_renders_within_discords_limits(self):
        recipes = [recipe(i, "2026-02-01 12:00:00", tags=["chicken"], title="A Very Long Recipe Name " * 4)
                   for i in range(60)]
        cooking = [entry(i, "2026-03-01T18:00:00-05:00", title=recipes[i]["title"]) for i in range(60)]
        embed = build_wrapped_embed(summary(cooking, recipes))
        self.assertLessEqual(len(embed), 6000)
        for field in embed.fields:
            self.assertLessEqual(len(field.value), 1024)
        text = " ".join(field.value for field in embed.fields)
        self.assertIn("60 times", text)
        self.assertIn(DISCORD_TAGS["chicken"]["discord_name"], text)  # the tag's forum label, not "chicken"

    def test_plurals(self):
        self.assertEqual(_plural(1, "journal entry"), "1 journal entry")
        self.assertEqual(_plural(3, "journal entry"), "3 journal entries")
        self.assertEqual(_plural(2, "day"), "2 days")


class DatabaseReadTests(unittest.TestCase):
    def test_the_history_reads_return_what_wrapped_needs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rosie.db"
            save_recipe(Recipe(title="Chili", ingredients=["beans"], instructions="Cook.", source_url="",
                               tags=["needs_review", "beef", "dinner"]), 7, path)
            add_cooking_log(7, datetime(2026, 3, 1, 18, tzinfo=timezone.utc), "Made", "favorite", None, None, 5,
                            "Joe", path)
            cooking = get_cooking_history(path)
            overview = get_recipe_overview(path)
            self.assertEqual(cooking[0]["title"], "Chili")
            self.assertEqual(cooking[0]["rating"], 5)
            self.assertEqual(overview[0]["discord_thread_id"], 7)
            self.assertEqual(sorted(overview[0]["tags"]), ["beef", "dinner", "favorite"])
            self.assertEqual(get_chore_history(path), [])
            self.assertEqual(get_all_completed_tasks(path), [])


class PostingScheduleTests(unittest.IsolatedAsyncioTestCase):
    def test_which_year_is_due(self):
        self.assertEqual(year_to_post(date(2026, 12, 31)), 2026)
        self.assertEqual(year_to_post(date(2027, 1, 3)), 2026)  # missed New Year's Eve
        self.assertIsNone(year_to_post(date(2027, 1, 8)))
        self.assertIsNone(year_to_post(date(2026, 12, 30)))

    async def _post(self, today, already_posted=None):
        cog = object.__new__(Wrapped)
        channel = MagicMock(spec=wrapped_commands.discord.TextChannel)
        channel.send = AsyncMock(return_value=MagicMock(id=42))
        cog.bot = MagicMock()
        cog.bot.get_channel.return_value = channel
        with patch.dict(wrapped_commands.os.environ, {"THIS_WEEK_CHANNEL_ID": "1"}), \
             patch.object(wrapped_commands, "get_state", return_value=already_posted), \
             patch.object(wrapped_commands, "set_state") as remember, \
             patch.object(wrapped_commands, "build_wrapped", return_value="embed") as build:
            posted = await cog.post_if_due(today)
        return posted, channel, remember, build

    async def test_posts_on_new_years_eve_and_remembers(self):
        posted, channel, remember, build = await self._post(date(2026, 12, 31))
        self.assertTrue(posted)
        build.assert_called_once_with(2026)
        channel.send.assert_awaited_once_with(embed="embed")
        remember.assert_called_once_with(wrapped_state_key(2026), "42")

    async def test_never_posts_the_same_year_twice(self):
        posted, channel, _, _ = await self._post(date(2027, 1, 2), already_posted="42")
        self.assertFalse(posted)
        channel.send.assert_not_awaited()

    async def test_catches_up_in_early_january(self):
        posted, _, _, build = await self._post(date(2027, 1, 2))
        self.assertTrue(posted)
        build.assert_called_once_with(2026)

    async def test_an_ordinary_day_does_nothing(self):
        posted, channel, _, _ = await self._post(date(2026, 12, 5))
        self.assertFalse(posted)
        channel.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
