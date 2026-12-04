import unittest
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import discord

from services.birthdays import due_nudges, is_birthday, this_week_line
from services.this_week_embed import build_this_week_embed

NY = ZoneInfo("America/New_York")
MONDAY = date(2026, 12, 7)


def event(name, day, all_day=True, sources=("Family",)):
    start = day if all_day else datetime.combine(day, datetime.min.time().replace(hour=18), tzinfo=NY)
    return {"name": name, "start": start, "end": start, "all_day": all_day, "sources": list(sources), "url": None}


class DetectTests(unittest.TestCase):
    def test_birthday_names(self):
        for name in ("Mom's Birthday", "BDAY: Sam", "Ali's b-day 🎂", "Twins' birthdays"):
            self.assertTrue(is_birthday(event(name, MONDAY)), name)
        for name in ("Birthdayparty planning", "Dentist", "Earthday"):
            self.assertFalse(is_birthday(event(name, MONDAY)), name)


class ThisWeekTests(unittest.TestCase):
    def test_line_lists_this_weeks_birthdays_by_date(self):
        events = [event("Sam's Birthday", MONDAY + timedelta(days=5)), event("Mom's Birthday", MONDAY + timedelta(days=1)),
                  event("Dad's Birthday", MONDAY + timedelta(days=8)), event("Dentist", MONDAY)]
        self.assertEqual(this_week_line(events, MONDAY, MONDAY),
                         "🎂 **Mom's Birthday** — Tuesday\n🎂 **Sam's Birthday** — Saturday")

    def test_today_is_called_out(self):
        self.assertEqual(this_week_line([event("Mom's Birthday", MONDAY)], MONDAY, MONDAY),
                         "🎂 **Mom's Birthday** — today! 🎉")

    def test_no_birthdays_no_line(self):
        self.assertIsNone(this_week_line([event("Dentist", MONDAY)], MONDAY, MONDAY))

    def test_embed_moves_birthdays_to_the_top(self):
        now = datetime.combine(MONDAY, datetime.min.time(), tzinfo=NY)
        events = [event("Mom's Birthday", MONDAY + timedelta(days=1)), event("Dentist", MONDAY + timedelta(days=1), all_day=False)]
        embed = build_this_week_embed(MONDAY, events, [], now)
        self.assertEqual(embed.description, "🎂 **Mom's Birthday** — Tuesday")
        tuesday = embed.fields[1].value
        self.assertIn("Dentist", tuesday)
        self.assertNotIn("Birthday", tuesday)  # not listed twice

    def test_embed_without_birthdays_has_no_description(self):
        now = datetime.combine(MONDAY, datetime.min.time(), tzinfo=NY)
        self.assertIsNone(build_this_week_embed(MONDAY, [event("Dentist", MONDAY)], [], now).description)


class NudgeTests(unittest.TestCase):
    def test_week_ahead_and_day_of(self):
        today = MONDAY
        events = [event("Mom's Birthday", today), event("Sam's Birthday", today + timedelta(days=7)),
                  event("Ali's Birthday", today + timedelta(days=1)), event("Dad's Birthday", today + timedelta(days=8))]
        nudges = dict(due_nudges(events, today))
        self.assertEqual(nudges["birthday_nudge:2026-12-07:mom's birthday:today"], "🎂 Today is **Mom's Birthday**! 🎉")
        self.assertIn("a week from today (Monday, Dec 14)", nudges["birthday_nudge:2026-12-14:sam's birthday:soon"])
        self.assertIn("is tomorrow", nudges["birthday_nudge:2026-12-08:ali's birthday:soon"])
        self.assertEqual(len(nudges), 3)  # Dad's is more than a week out

    def test_same_birthday_on_two_calendars_once(self):
        events = [event("Mom's Birthday", MONDAY), event("Mom's birthday", MONDAY, sources=("Personal",))]
        self.assertEqual(len(due_nudges(events, MONDAY)), 1)


class PostingTests(unittest.IsolatedAsyncioTestCase):
    async def test_each_nudge_is_posted_once(self):
        from commands import schedule_commands
        channel = MagicMock(spec=discord.TextChannel)
        channel.send = AsyncMock()
        bot = MagicMock()
        bot.get_channel.return_value = channel
        state = {}
        events = [event("Mom's Birthday", MONDAY + timedelta(days=3))]
        with patch.dict("os.environ", {"NUDGES_CHANNEL_ID": "1"}), \
                patch.object(schedule_commands, "get_configured_calendars", return_value={"Family": "x"}), \
                patch.object(schedule_commands, "get_events", return_value=events) as fetch, \
                patch.object(schedule_commands, "get_state", side_effect=state.get), \
                patch.object(schedule_commands, "set_state", side_effect=state.__setitem__):
            first = await schedule_commands.post_birthday_nudges(bot, MONDAY)
            again = await schedule_commands.post_birthday_nudges(bot, MONDAY)
        self.assertEqual((first, again), (1, 0))
        self.assertIn("in 3 days", channel.send.await_args.args[0])
        fetch.assert_called_with(MONDAY, 8)

    async def test_no_nudges_channel_does_nothing(self):
        from commands import schedule_commands
        with patch.dict("os.environ", {"NUDGES_CHANNEL_ID": ""}), \
                patch.object(schedule_commands, "get_events") as fetch:
            self.assertEqual(await schedule_commands.post_birthday_nudges(MagicMock(), MONDAY), 0)
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
