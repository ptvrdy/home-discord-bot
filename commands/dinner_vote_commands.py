"""/dinner_vote: Rosie suggests a few recipes, everyone taps one, and Lock it in
puts the winner on this week's dinners (the same list /meal_plan adds to).

Each vote's options and ballots are saved in the database (dinner_votes),
and the buttons have fixed IDs registered at startup, so a vote keeps
working across restarts - every click looks its vote up by message ID.
"""

import logging
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from commands.recipe_commands import RECIPE_TAG_CHOICES
from commands.schedule_commands import refresh_this_week
from services.database import (
    add_meal_plan_item,
    create_dinner_vote,
    get_dinner_vote,
    get_random_recipes,
    save_dinner_votes,
    set_dinner_vote_locked,
)
from services.dinner_vote import MEDAL, pick_winner, result_text, vote_text
from services.google_calendar import HOUSEHOLD_TZ
from services.schedule import get_week_start
from services.seasons import SEASONAL_POOL, seasonal_sample

logger = logging.getLogger(__name__)

OPTION_COUNT = 3
UNKNOWN_VOTE = "🗳️ I can't find this vote anymore. Run /dinner_vote for a new one."


class VoteButton(discord.ui.Button):
    def __init__(self, index: int):
        super().__init__(
            label=MEDAL[index], style=discord.ButtonStyle.secondary, row=0, custom_id=f"dinner_vote:option:{index}"
        )
        self.index = index

    async def callback(self, interaction: discord.Interaction):
        vote = get_dinner_vote(interaction.message.id)
        if vote is None:
            await interaction.response.send_message(UNKNOWN_VOTE, ephemeral=True)
            return
        if vote["locked"]:
            await interaction.response.send_message("✅ This vote's already locked in.", ephemeral=True)
            return
        vote["votes"][interaction.user.id] = (interaction.user.display_name, self.index)
        save_dinner_votes(interaction.message.id, vote["votes"])
        await interaction.response.edit_message(content=vote_text(vote["recipes"], vote["votes"]))


class LockInButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="🍽️ Lock it in", style=discord.ButtonStyle.success, row=1, custom_id="dinner_vote:lock"
        )

    async def callback(self, interaction: discord.Interaction):
        message_id = interaction.message.id
        vote = get_dinner_vote(message_id)
        if vote is None:
            await interaction.response.send_message(UNKNOWN_VOTE, ephemeral=True)
            return
        if vote["locked"]:
            await interaction.response.send_message("✅ Already locked in.", ephemeral=True)
            return
        recipes, votes = vote["recipes"], vote["votes"]
        outcome = pick_winner(votes, len(recipes))
        if outcome is None:
            await interaction.response.send_message("🗳️ Nobody's voted yet. Tap a number first!", ephemeral=True)
            return
        # Claimed before any await, so a double-click can't add it twice.
        set_dinner_vote_locked(message_id, True)
        winner, tie = outcome

        now = datetime.now(HOUSEHOLD_TZ)
        try:
            add_meal_plan_item(
                get_week_start(now.date()), "dinner", recipes[winner]["title"], interaction.user.display_name, now
            )
        except Exception:
            logger.exception("Couldn't add the dinner vote winner to the meal plan")
            set_dinner_vote_locked(message_id, False)  # nothing was added, so let them try again
            await interaction.response.send_message(
                "❌ I couldn't add it to the meal plan. Try Lock it in again in a moment.", ephemeral=True
            )
            return
        await interaction.response.edit_message(
            content=result_text(recipes, votes, winner, tie, interaction.user.display_name), view=None
        )
        try:
            await refresh_this_week(interaction.client)
        except Exception:
            logger.exception("Couldn't refresh #this-week after a dinner vote")


class DinnerVoteView(discord.ui.View):
    """Stateless: everything lives in the database, keyed by message ID. One
    instance with all OPTION_COUNT buttons is registered at startup and
    answers clicks on every vote message."""

    def __init__(self, option_count: int = OPTION_COUNT):
        super().__init__(timeout=None)
        for index in range(option_count):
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
        now = datetime.now(HOUSEHOLD_TZ)
        pool = get_random_recipes(SEASONAL_POOL, tag.value if tag else None)
        recipes = seasonal_sample(pool, OPTION_COUNT, now.date())
        if len(recipes) < 2:
            message = f"🗳️ I need at least 2 recipes tagged {tag.name} for a vote." if tag else \
                "🗳️ I need at least 2 saved recipes for a vote. Add some with /recipe!"
            await interaction.response.send_message(message, ephemeral=True)
            return
        await interaction.response.send_message(vote_text(recipes, {}), view=DinnerVoteView(len(recipes)))
        message = await interaction.original_response()
        create_dinner_vote(message.id, recipes, now)


async def setup(bot):
    bot.add_view(DinnerVoteView())
    await bot.add_cog(DinnerVote(bot))
