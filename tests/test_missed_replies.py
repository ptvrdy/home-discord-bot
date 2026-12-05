import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from commands import meal_plan_commands, schedule_commands
from commands.meal_plan_commands import MealPlan


def unknown_interaction_error():
    response = MagicMock(status=404, reason="Not Found")
    return discord.NotFound(response, {"code": 10062, "message": "Unknown interaction"})


def interaction(reply_error=None):
    inter = MagicMock()
    inter.user.display_name = "Joe"
    inter.command.name = "meal_plan"
    inter.response.send_message = AsyncMock(side_effect=reply_error)
    return inter


class MissedReplyTests(unittest.IsolatedAsyncioTestCase):
    """Discord drops a command not answered within 3 seconds. The change is
    saved by then, so #this-week must still be refreshed."""

    async def run_command(self, command, *args, reply_error=None, **patches):
        cog = object.__new__(MealPlan)
        cog.bot = MagicMock()
        inter = interaction(reply_error)
        with patch.object(meal_plan_commands, "refresh_this_week", AsyncMock()) as refresh, \
                patch.object(meal_plan_commands, "add_meal_plan_item") as add, \
                patch.object(meal_plan_commands, "clear_meal_plan", return_value=2):
            await command.callback(cog, inter, *args)
        return inter, refresh, add

    async def test_meal_plan_still_refreshes_after_a_missed_reply(self):
        meal = MagicMock(value="dinner", name="🍽️ Dinner")
        with self.assertLogs("commands.meal_plan_commands", "WARNING") as logs:
            _, refresh, add = await self.run_command(
                MealPlan.meal_plan, meal, "Chili", reply_error=unknown_interaction_error()
            )
        add.assert_called_once()
        refresh.assert_awaited_once()
        self.assertIn("Couldn't reply to /meal_plan in time", logs.output[0])

    async def test_meal_plan_clear_still_refreshes_after_a_missed_reply(self):
        with self.assertLogs("commands.meal_plan_commands", "WARNING"):
            _, refresh, _ = await self.run_command(MealPlan.meal_plan_clear, reply_error=unknown_interaction_error())
        refresh.assert_awaited_once()

    async def test_normal_reply(self):
        meal = MagicMock(value="dinner")
        meal.name = "🍽️ Dinner"
        inter, refresh, _ = await self.run_command(MealPlan.meal_plan, meal, "Chili")
        self.assertEqual(inter.response.send_message.await_args.args[0], "✅ Added **Chili** to this week's 🍽️ Dinner.")
        refresh.assert_awaited_once()

    async def test_other_errors_still_surface(self):
        meal = MagicMock(value="dinner")
        with self.assertRaises(RuntimeError):
            await self.run_command(MealPlan.meal_plan, meal, "Chili", reply_error=RuntimeError("boom"))


class UndoDoubleClickTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_double_click_deletes_once(self):
        button = schedule_commands.UndoTaskButton("call vet", "event-1", "cal")
        started = asyncio.Event()
        release = asyncio.Event()

        def slow_delete(*args, **kwargs):
            asyncio.run_coroutine_threadsafe(_set(started), loop)
            asyncio.run_coroutine_threadsafe(release.wait(), loop).result()

        async def _set(event):
            event.set()

        loop = asyncio.get_running_loop()
        clicks = [MagicMock() for _ in range(2)]
        for click in clicks:
            click.response.defer = AsyncMock()
            click.edit_original_response = AsyncMock()
        with patch.object(schedule_commands, "delete_event", side_effect=slow_delete) as delete, \
                patch.object(schedule_commands, "delete_booked_task"), \
                patch.object(schedule_commands, "refresh_this_week", AsyncMock()):
            first = asyncio.create_task(button.callback(clicks[0]))
            try:
                await asyncio.wait_for(started.wait(), 5)  # the first click is mid-delete (in its thread)
                # Rosie isn't frozen, and the second click returns right away
                # instead of starting a second delete.
                await asyncio.wait_for(button.callback(clicks[1]), 2)
            finally:
                release.set()  # always let the slow delete(s) finish
            await first
        delete.assert_called_once()
        clicks[1].edit_original_response.assert_not_awaited()
        self.assertIn("Removed", clicks[0].edit_original_response.await_args.kwargs["content"])


if __name__ == "__main__":
    unittest.main()
