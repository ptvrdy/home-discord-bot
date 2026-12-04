"""The December command merges: /wishlist (was /want), /pantry (was /in_stock),
/recipe (was /manual_recipe) and /check_setup (was three separate checks)."""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from commands import pantry_commands, recipe_commands, setup_check_commands, wishlist_commands
from commands.pantry_commands import Pantry
from commands.recipe_commands import NoLinkRecipeModal, Recipe
from commands.setup_check_commands import SetupCheck
from commands.wishlist_commands import Wishlist


def _interaction():
    interaction = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    return interaction


def _names(cog_class):
    return {command.name for command in cog_class.__cog_app_commands__}


class WishlistTests(unittest.IsolatedAsyncioTestCase):
    def _cog(self):
        cog = object.__new__(Wishlist)
        cog.bot = MagicMock()
        cog.add_to_wishlist = AsyncMock()
        return cog

    async def test_a_link_adds_it(self):
        cog, interaction = self._cog(), _interaction()
        await Wishlist.wishlist.callback(cog, interaction, " https://example.com/lamp ")
        cog.add_to_wishlist.assert_awaited_once_with(interaction, "https://example.com/lamp")

    async def test_no_link_shows_the_list(self):
        cog, interaction = self._cog(), _interaction()
        with patch.object(wishlist_commands, "get_open_wishlist_items", return_value=[]):
            await Wishlist.wishlist.callback(cog, interaction, None)
        cog.add_to_wishlist.assert_not_awaited()
        self.assertIn("/wishlist", interaction.response.send_message.await_args.args[0])

    def test_want_is_gone(self):
        self.assertEqual(_names(Wishlist), {"wishlist"})


class PantryTests(unittest.IsolatedAsyncioTestCase):
    def _cog(self):
        cog = object.__new__(Pantry)
        cog.bot = MagicMock()
        cog.show_stock = AsyncMock()
        return cog

    async def test_nothing_typed_shows_whats_in_stock(self):
        cog, interaction = self._cog(), _interaction()
        with patch.object(pantry_commands, "grocy_configured", return_value=True), \
             patch.object(pantry_commands, "handle_pantry_text", AsyncMock()) as update:
            await Pantry.pantry_command.callback(cog, interaction, None)
            await Pantry.pantry_command.callback(cog, interaction, "   ")
        self.assertEqual(cog.show_stock.await_count, 2)
        update.assert_not_awaited()

    async def test_typed_text_updates_the_pantry(self):
        cog, interaction = self._cog(), _interaction()
        with patch.object(pantry_commands, "grocy_configured", return_value=True), \
             patch.object(pantry_commands, "handle_pantry_text", AsyncMock(return_value=[])) as update, \
             patch.object(pantry_commands, "refresh_this_week_if_stale", AsyncMock()):
            await Pantry.pantry_command.callback(cog, interaction, "used 4 eggs")
        update.assert_awaited_once()
        cog.show_stock.assert_not_awaited()

    async def test_without_grocy_it_explains_either_way(self):
        cog, interaction = self._cog(), _interaction()
        with patch.object(pantry_commands, "grocy_configured", return_value=False):
            await Pantry.pantry_command.callback(cog, interaction, None)
        cog.show_stock.assert_not_awaited()
        self.assertEqual(interaction.response.send_message.await_args.args[0], pantry_commands.NOT_CONFIGURED_MESSAGE)

    def test_in_stock_and_pantry_status_are_gone(self):
        names = _names(Pantry)
        self.assertIn("pantry", names)
        self.assertFalse(names & {"in_stock", "pantry_status"})


class RecipeTests(unittest.IsolatedAsyncioTestCase):
    def _cog(self):
        cog = object.__new__(Recipe)
        cog.bot = MagicMock()
        cog.recipe_forum_id = 100
        return cog

    async def test_no_link_opens_the_hand_entry_form(self):
        for url in (None, "", "   "):
            with self.subTest(url=url):
                interaction = _interaction()
                with patch.object(recipe_commands, "get_recipe_by_url") as lookup:
                    await Recipe.recipe.callback(self._cog(), interaction, url)
                self.assertIsInstance(interaction.response.send_modal.await_args.args[0], NoLinkRecipeModal)
                lookup.assert_not_called()

    async def test_a_link_still_imports(self):
        interaction = _interaction()
        existing = {"title": "Tomato Pasta", "discord_thread_id": 7}
        with patch.object(recipe_commands, "get_recipe_by_url", return_value=existing) as lookup:
            await Recipe.recipe.callback(self._cog(), interaction, " https://example.com/pasta ")
        lookup.assert_called_once_with("https://example.com/pasta")
        interaction.response.send_modal.assert_not_awaited()

    def test_manual_recipe_and_the_old_check_setup_are_gone(self):
        self.assertFalse(_names(Recipe) & {"manual_recipe", "check_setup"})


class CheckSetupTests(unittest.IsolatedAsyncioTestCase):
    def _cog(self, recipe_lines=None, pantry_embed=None, pantry_error=None):
        bot = MagicMock()
        recipe_cog = MagicMock()
        recipe_cog.tag_check_lines.return_value = recipe_lines or ["✅ 20 tag(s) match exactly."]
        pantry_cog = MagicMock()
        pantry_cog.status_embed = AsyncMock(return_value=pantry_embed, side_effect=pantry_error)
        bot.get_cog.side_effect = {"Recipe": recipe_cog, "Pantry": pantry_cog}.get
        cog = object.__new__(SetupCheck)
        cog.bot = bot
        return cog

    async def _run(self, cog, calendar=lambda: ["✅ Family: **Family**"]):
        interaction = _interaction()
        with patch.object(setup_check_commands, "calendar_check_lines", side_effect=calendar):
            await SetupCheck.check_setup.callback(cog, interaction)
        texts = [c.args[0] for c in interaction.followup.send.await_args_list if c.args]
        embeds = [c.kwargs["embed"] for c in interaction.followup.send.await_args_list if "embed" in c.kwargs]
        return " ".join(texts), embeds

    async def test_reports_all_three_areas(self):
        embed = discord.Embed(title="Pantry")
        text, embeds = await self._run(self._cog(pantry_embed=embed))
        self.assertIn("Recipe forum tags", text)
        self.assertIn("20 tag(s) match", text)
        self.assertIn("Calendars", text)
        self.assertIn("Family", text)
        self.assertEqual(embeds, [embed])

    async def test_one_broken_check_does_not_hide_the_others(self):
        def calendar_down():
            raise RuntimeError("Google is down")
        text, embeds = await self._run(self._cog(pantry_error=RuntimeError("Grocy is down")), calendar_down)
        self.assertIn("20 tag(s) match", text)
        self.assertIn("Google is down", text)
        self.assertIn("Grocy is down", text)

    def test_one_command_replaces_three(self):
        self.assertEqual(_names(SetupCheck), {"check_setup"})


if __name__ == "__main__":
    unittest.main()
