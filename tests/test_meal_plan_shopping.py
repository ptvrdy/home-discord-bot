import unittest
from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import discord

from commands import meal_plan_commands, schedule_commands

SAVED = {
    "chili": {"title": "Chili", "ingredients": ["beans", "1 onion"]},
    "tacos": {"title": "Tacos", "ingredients": ["tortillas", "1 Onion"]},
}
LISTS = [{"id": "a", "name": "Trader Joe's"}]


def plan(*titles):
    return [{"recipe_title": title, "meal_type": "dinner"} for title in titles]


def interaction():
    inter = MagicMock()
    inter.response.send_message = AsyncMock()
    inter.response.defer = AsyncMock()
    inter.followup.send = AsyncMock()
    return inter


class ShopTests(unittest.IsolatedAsyncioTestCase):
    async def run_shop(self, items):
        inter = interaction()
        with patch.object(meal_plan_commands, "get_meal_plan_items", return_value=items), \
                patch.object(meal_plan_commands, "get_recipe_by_title", side_effect=lambda t: SAVED.get(t.lower())), \
                patch.object(meal_plan_commands, "get_grocery_lists", AsyncMock(return_value=LISTS)), \
                patch.object(meal_plan_commands, "GroceryListView") as view:
            await meal_plan_commands.shop_meal_plan(inter)
        return inter, view

    async def test_combines_every_saved_recipe_once(self):
        inter, view = await self.run_shop(plan("Chili", "Tacos", "chili", "Takeout"))
        title, ingredients, lists = view.call_args.args
        self.assertEqual(title, "Chili, Tacos")
        self.assertEqual(ingredients, ["beans", "1 onion", "tortillas"])  # deduplicated
        text = inter.followup.send.await_args.args[0]
        self.assertIn("2 recipe(s), 3 ingredient(s)", text)
        self.assertIn("Skipped, not saved recipes: Takeout", text)
        self.assertTrue(inter.followup.send.await_args.kwargs["ephemeral"])

    async def test_nothing_saved_on_the_plan(self):
        inter, view = await self.run_shop(plan("Takeout"))
        view.assert_not_called()
        self.assertTrue(inter.response.send_message.await_args.kwargs["ephemeral"])

    async def test_ourgroceries_down(self):
        inter = interaction()
        with patch.object(meal_plan_commands, "get_meal_plan_items", return_value=plan("Chili")), \
                patch.object(meal_plan_commands, "get_recipe_by_title", side_effect=lambda t: SAVED.get(t.lower())), \
                patch.object(meal_plan_commands, "get_grocery_lists", AsyncMock(side_effect=RuntimeError("down"))):
            await meal_plan_commands.shop_meal_plan(inter)
        self.assertIn("couldn't connect", inter.followup.send.await_args.args[0])


class ThisWeekButtonTests(unittest.IsolatedAsyncioTestCase):
    async def test_button_is_persistent_and_calls_the_shop_flow(self):
        view = schedule_commands.ThisWeekView()
        self.assertTrue(view.is_persistent())
        inter = interaction()
        with patch.object(meal_plan_commands, "shop_meal_plan", AsyncMock()) as shop:
            await view.children[0].callback(inter)
        shop.assert_awaited_once_with(inter)

    async def refresh(self, meal_plan_items):
        channel = MagicMock(spec=discord.TextChannel)
        message = MagicMock()
        message.edit = AsyncMock()
        channel.fetch_message = AsyncMock(return_value=message)
        bot = MagicMock()
        bot.get_channel.return_value = channel
        with patch.dict("os.environ", {"THIS_WEEK_CHANNEL_ID": "1"}), \
                patch.object(schedule_commands, "export_if_configured"), \
                patch.object(schedule_commands, "get_week_events", return_value=[]), \
                patch.object(schedule_commands, "get_all_chores", return_value=[]), \
                patch.object(schedule_commands, "get_meal_plan_items", return_value=meal_plan_items), \
                patch.object(schedule_commands, "get_cooking_history", return_value=[]), \
                patch.object(schedule_commands, "grocy_configured", return_value=False), \
                patch.object(schedule_commands, "set_state"), \
                patch.object(schedule_commands, "get_state", return_value="42"):
            await schedule_commands.refresh_this_week(bot)
        return message.edit.await_args.kwargs["view"]

    async def test_button_only_when_something_is_planned(self):
        self.assertIsInstance(await self.refresh(plan("Chili")), schedule_commands.ThisWeekView)
        self.assertIsNone(await self.refresh([]))


if __name__ == "__main__":
    unittest.main()
