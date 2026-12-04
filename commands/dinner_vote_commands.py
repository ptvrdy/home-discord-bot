"""/dinner_vote: Rosie suggests a few recipes, everyone taps one, and Lock it in
puts the winner on this week's dinners (the same list /meal_plan adds to).

Votes live on the message's buttons, so they last until someone locks it in
or a day passes. A bot restart ends any vote in progress (its buttons stop
answering); just run /dinner_vote again.
"""

import logging
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from commands.recipe_commands import RECIPE_TAG_CHOICES
from commands.schedule_commands import refresh_this_week
from services.database import add_meal_plan_item, get_random_recipes
from services.dinner_vote import MEDAL, pick_winner, result_text, vote_text
from services.google_calendar import HOUSEHOLD_TZ
from services.schedule import get_week_start

logger = logging.getLogger(__name__)

VOTE_TIMEOUT_SECONDS = 24 * 60 * 60


class VoteButton(discord.ui.Button):
    def __init__(self, index: int):
        super().__init__(label=MEDAL[index], style=discord.ButtonStyle.secondary, row=0)
        self.index = index

    async def callback(self, interaction: discord.Interaction):
        view: DinnerVoteView = self.view
        view.votes[interaction.user.id] = (interaction.user.display_name, self.index)
        await interaction.response.edit_message(content=vote_text(view.recipes, view.votes), view=view)


class LockInButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="🍽️ Lock it in", style=discord.ButtonStyle.success, row=1)

    async def callback(self, interaction: discord.Interaction):
        view: DinnerVoteView = self.view
        if view.locked:
            await interaction.response.send_message("✅ Already locked in.", ephemeral=True)
            return
        outcome = pick_winner(view.votes, len(view.recipes))
        if outcome is None:
            await interaction.response.send_message("🗳️ Nobody's voted yet. Tap a number first!", ephemeral=True)
            return
        view.locked = True  # before any await, so a double-click can't add it twice
        winner, tie = outcome

        now = datetime.now(HOUSEHOLD_TZ)
        try:
            add_meal_plan_item(
                get_week_start(now.date()), "dinner", view.recipes[winner]["title"], interaction.user.display_name, now
            )
        except Exception:
            logger.exception("Couldn't add the dinner vote winner to the meal plan")
            view.locked = False  # nothing was added, so let them try again
            await interaction.response.send_message(
                "❌ I couldn't add it to the meal plan. Try Lock it in again in a moment.", ephemeral=True
            )
            return
        view.stop()
        await interaction.response.edit_message(
            content=result_text(view.recipes, view.votes, winner, tie, interaction.user.display_name), view=None
        )
        try:
            await refresh_this_week(interaction.client)
        except Exception:
            logger.exception("Couldn't refresh #this-week after a dinner vote")


class DinnerVoteView(discord.ui.View):
    def __init__(self, recipes: list[dict]):
        super().__init__(timeout=VOTE_TIMEOUT_SECONDS)
        self.recipes = recipes
        self.votes: dict[int, tuple[str, int]] = {}  # user id -> (display name, option index)
        self.locked = False
        for index in range(len(recipes)):
            self.add_item(VoteButton(index))
        self.add_item(LockInButton())


class DinnerVote(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(
        name="dinner_vote",
        description="Rosie suggests 3 recipes, everyone votes, and the winner goes on this week's dinners",
    )
    @app_commands.describe(tag="Optional: only suggest recipes with this tag")
    @app_commands.choices(tag=RECIPE_TAG_CHOICES)
    async def dinner_vote(self, interaction: discord.Interaction, tag: app_commands.Choice[str] | None = None):
        recipes = get_random_recipes(3, tag.value if tag else None)
        if len(recipes) < 2:
            message = f"🗳️ I need at least 2 recipes tagged {tag.name} for a vote." if tag else \
                "🗳️ I need at least 2 saved recipes for a vote. Add some with /recipe!"
            await interaction.response.send_message(message, ephemeral=True)
            return
        await interaction.response.send_message(vote_text(recipes, {}), view=DinnerVoteView(recipes))


async def setup(bot):
    await bot.add_cog(DinnerVote(bot))
