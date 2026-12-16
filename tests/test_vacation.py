import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from commands import vacation_commands
from services import database
from services.chore_streaks import weekly_streaks
from services.chores import chore_days, is_overdue
from services.this_week_embed import build_this_week_embed
from services.vacation import (
    current_or_next,
    find_flight_trips,
    is_away,
    keeps_counting_by_default,
    parse_date,
)

TODAY = date(2026, 12, 15)  # a Tuesday
TRIP = (date(2026, 12, 18), date(2026, 12, 25))


def at(day, hour=12):
    return datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)


def chore(done, away=(TRIP,), threshold=7, **extra):
    return {"name": "Mop", "threshold_days": threshold, "last_done_at": at(done).isoformat(),
            "last_done_by": "Alex", "nudge_sent_at": None, "away": list(away), **extra}


def flight(day, to="Houston", number="WN 2567"):
    return {"name": f"Flight to {to} ({number})", "start": at(day), "all_day": False, "sources": ["Family"]}


class DayCountingTests(unittest.TestCase):
    def test_mopped_the_day_before_leaving_is_one_day_old_on_return(self):
        mop = chore(date(2026, 12, 17))
        self.assertEqual(chore_days(mop, at(date(2026, 12, 25))), 1)
        self.assertFalse(is_overdue(mop, at(date(2026, 12, 25))))

    def test_days_before_and_after_the_trip_still_count(self):
        self.assertEqual(chore_days(chore(date(2026, 12, 15)), at(date(2026, 12, 27))), 5)

    def test_the_count_holds_still_while_away(self):
        mop = chore(date(2026, 12, 17))
        self.assertEqual({chore_days(mop, at(date(2026, 12, day))) for day in range(19, 26)}, {1})

    def test_done_during_the_trip(self):
        self.assertEqual(chore_days(chore(date(2026, 12, 20)), at(date(2026, 12, 26))), 1)

    def test_a_chore_that_keeps_counting_has_no_away_days(self):
        self.assertEqual(chore_days(chore(date(2026, 12, 17), away=()), at(date(2026, 12, 25))), 8)

    def test_away_is_from_leaving_up_to_the_day_back(self):
        self.assertEqual(
            [is_away(date(2026, 12, day), [TRIP]) for day in (17, 18, 24, 25)], [False, True, True, False]
        )
        self.assertEqual(current_or_next(TODAY, [TRIP]), TRIP)
        self.assertIsNone(current_or_next(date(2026, 12, 25), [TRIP]))


class ParseDateTests(unittest.TestCase):
    def test_formats(self):
        for text in ("12/18", "Dec 18", "december 18th", "2026-12-18", "12/18/26", "friday", "fri"):
            with self.subTest(text=text):
                self.assertEqual(parse_date(text, TODAY), date(2026, 12, 18))

    def test_year_is_the_next_one_or_the_recent_past(self):
        self.assertEqual(parse_date("1/2", TODAY), date(2027, 1, 2))
        self.assertEqual(parse_date("12/10", TODAY), date(2026, 12, 10))
        self.assertEqual(parse_date("12/30", date(2027, 1, 3)), date(2026, 12, 30))

    def test_nonsense(self):
        for text in ("soon", "2/30", "13/1", "", "xyz 4"):
            with self.subTest(text=text):
                self.assertIsNone(parse_date(text, TODAY))


class FlightTests(unittest.TestCase):
    def test_out_and_back_is_a_trip(self):
        events = [flight(TRIP[0]), flight(TRIP[1], "Baltimore", "WN 11")]
        self.assertEqual(
            find_flight_trips(events, TODAY),
            [{"start": TRIP[0], "end": TRIP[1], "destination": "Houston", "sources": ["Family"]}],
        )

    def test_a_connection_counts_as_one_leg(self):
        events = [flight(TRIP[0], "Nashville"), {**flight(TRIP[0]), "start": at(TRIP[0], 18)}, flight(TRIP[1], "Home")]
        self.assertEqual(find_flight_trips(events, TODAY)[0]["destination"], "Houston")

    def test_no_return_flight_or_a_finished_trip_is_nothing(self):
        self.assertEqual(find_flight_trips([flight(TRIP[0])], TODAY), [])
        self.assertEqual(find_flight_trips([flight(TRIP[0]), flight(TRIP[1], "Home")], date(2027, 1, 1)), [])
        self.assertEqual(find_flight_trips([{**flight(TRIP[0]), "name": "Flight lesson"}], TODAY), [])

    def test_default_keeps_counting(self):
        for name in ("Litter box full clean", "Change air filter", "Clean the filters", "Full clean litter box"):
            with self.subTest(name=name):
                self.assertTrue(keeps_counting_by_default(name))
        for name in ("Mop floors", "Scoop litter", "Clean bathroom"):
            with self.subTest(name=name):
                self.assertFalse(keeps_counting_by_default(name))


class StreakTests(unittest.TestCase):
    def history(self, *days):
        return [{"chore_name": "Mop", "threshold_days": 7, "done_at": at(day).isoformat(), "done_by": "Alex"}
                for day in days]

    def test_a_week_away_neither_breaks_nor_extends_a_streak(self):
        away = [(date(2026, 12, 14), date(2026, 12, 21))]
        history = self.history(date(2026, 11, 30), date(2026, 12, 7), date(2026, 12, 22))
        monday = date(2026, 12, 21)
        self.assertEqual(weekly_streaks(history, monday, timezone.utc), [])
        self.assertEqual(weekly_streaks(history, monday, timezone.utc, away), [("Mop", 3)])
        self.assertEqual(weekly_streaks(history, monday, timezone.utc, away, {"Mop"}), [])


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "rosie.db"

    def test_new_dates_replace_an_overlapping_trip(self):
        database.save_vacation(*TRIP, "Alex", self.path)
        database.save_vacation(TRIP[0], date(2026, 12, 28), "Alex", self.path)
        self.assertEqual(database.get_vacations(self.path), [(TRIP[0], date(2026, 12, 28))])

    def test_cancel_before_leaving_removes_it_and_during_ends_it_today(self):
        database.save_vacation(*TRIP, "Alex", self.path)
        self.assertEqual(database.cancel_vacation(TODAY, self.path), "removed")
        database.save_vacation(*TRIP, "Alex", self.path)
        self.assertEqual(database.cancel_vacation(date(2026, 12, 21), self.path), "ended")
        self.assertEqual(database.get_vacations(self.path), [(TRIP[0], date(2026, 12, 21))])
        self.assertIsNone(database.cancel_vacation(date(2026, 12, 22), self.path))

    def test_chores_carry_away_days_unless_they_keep_counting(self):
        database.save_vacation(*TRIP, "Alex", self.path)
        first, second = [c["name"] for c in database.get_all_chores(self.path)][:2]
        database.set_keeps_counting({first: True}, self.path)
        chores = {c["name"]: c for c in database.get_all_chores(self.path)}
        self.assertEqual(chores[first]["away"], [])
        self.assertEqual(chores[second]["away"], [TRIP])


class ThisWeekTests(unittest.TestCase):
    def test_vacation_banner_and_no_food_or_paused_chores(self):
        chores = [chore(date(2026, 11, 1)), chore(date(2026, 11, 1), away=(), name="Filter", keeps_counting_away=1)]
        chores[1]["name"] = "Filter"
        embed = build_this_week_embed(
            date(2026, 12, 21), [], chores, at(date(2026, 12, 21)), meal_plan_items=[],
            use_soon="milk", resurface="chili", vacation_back=TRIP[1],
        )
        text = " ".join(f"{field.name} {field.value}" for field in embed.fields)
        self.assertIn("On vacation", embed.description)
        self.assertIn("Filter", text)
        for hidden in ("Mop", "Food", "Use Soon", "chili"):
            self.assertNotIn(hidden, text)


class CheckVacationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = {}
        self.channel = MagicMock(send=AsyncMock())
        self.bot = MagicMock(change_presence=AsyncMock())
        self.bot.get_channel.return_value = self.channel
        self.bot.user.edit = AsyncMock()
        self.bot.user.avatar.read = AsyncMock(return_value=b"home")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        (folder / "vacation.png").write_bytes(b"sunhat")
        for target, value in (
            ("VACATION_AVATAR", folder / "vacation.png"),
            ("HOME_AVATAR", folder / "home.png"),
            ("get_vacations", lambda: [TRIP]),
            ("get_all_chores", lambda: []),
            ("get_state", self.state.get),
            ("set_state", self.state.__setitem__),
            ("grocy_configured", lambda: False),
        ):
            patcher = patch.object(vacation_commands, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = patch.dict("os.environ", {"NUDGES_CHANNEL_ID": "1"})
        env.start()
        self.addCleanup(env.stop)

    async def run_on(self, day, hour=12):
        await vacation_commands.check_vacation(self.bot, at(day, hour))

    async def test_a_whole_trip_sends_each_message_once_and_swaps_the_picture_back(self):
        for offset in range(0, 14):
            day = date(2026, 12, 15) + timedelta(days=offset)
            await self.run_on(day)
            await self.run_on(day, 15)
        messages = [call.args[0] for call in self.channel.send.await_args_list]
        self.assertEqual(len(messages), 2)
        self.assertIn("Before you go", messages[0])
        self.assertIn("Welcome home", messages[1])
        self.assertEqual(
            [call.kwargs["avatar"] for call in self.bot.user.edit.await_args_list], [b"sunhat", b"home"]
        )

    async def test_nothing_is_posted_overnight(self):
        await self.run_on(date(2026, 12, 17), 3)
        self.channel.send.assert_not_awaited()

    async def test_a_trip_on_the_calendar_is_asked_about_once(self):
        events = [flight(date(2027, 1, 5)), flight(date(2027, 1, 9), "Home")]
        self.channel.send.return_value = MagicMock(id=55)
        with patch.object(vacation_commands, "get_events", return_value=events):
            for _ in range(2):
                await vacation_commands.ask_about_flights(self.bot, at(TODAY))
        self.channel.send.assert_awaited_once()
        self.assertEqual(self.state["flight_message:55"], "2027-01-05|2027-01-09")


if __name__ == "__main__":
    unittest.main()
