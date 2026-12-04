"""Rosie Wrapped: the household's year in review.

- /wrapped [year]: a private sneak peek, any time (this year so far by default).
- Posted for everyone in #this-week on New Year's Eve at 7pm. If Rosie was
  down then, it goes out at 7pm on one of the first days of January instead,
  and never twice for the same year.
"""

import asyncio
import logging
import os
from datetime import date, datetime, time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from services.database import (
    get_all_completed_tasks,
    get_chore_history,
    get_cooking_history,
    get_recipe_overview,
    get_state,
    set_state,
)
from services.timezone import household_timezone
from services.wrapped import build_wrapped_embed, summarize_year

logger = logging.getLogger(__name__)

HOUSEHOLD_TZ = household_timezone()
WRAPPED_TIME = time(19, 0, tzinfo=HOUSEHOLD_TZ)  # checked daily
LATE_POST_DAYS = 7  # if New Year's Eve was missed, still post during Jan 1-7


def wrapped_state_key(year: int) -> str:
    return f"wrapped_posted_{year}"


def year_to_post(today: date) -> int | None:
    """Which year's Wrapped is due today, if any: this year's on December 31,
    or last year's early in January (when the New Year's Eve post was missed -
    the caller checks whether it already went out)."""
    if today.month == 12 and today.day == 31:
        return today.year
    if today.month == 1 and today.day <= LATE_POST_DAYS:
        return today.year - 1
    return None


def build_wrapped(year: int) -> discord.Embed:
    """Blocking (database reads) - run in a thread."""
    summary = summarize_year(
        year,
        get_cooking_history(),
        get_recipe_overview(),
        get_chore_history(),
        get_all_completed_tasks(),
        HOUSEHOLD_TZ,
    )
    return build_wrapped_embed(summary)


class Wrapped(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.wrapped_task.start()

    def cog_unload(self):
        self.wrapped_task.cancel()

    @tasks.loop(time=WRAPPED_TIME)
    async def wrapped_task(self):
        try:
            await self.post_if_due(datetime.now(HOUSEHOLD_TZ).date())
        except Exception:  # a failure here must not stop the loop for good
            logger.exception("Rosie Wrapped post failed")

    @wrapped_task.before_loop
    async def before_wrapped(self):
        await self.bot.wait_until_ready()

    async def post_if_due(self, today: date) -> bool:
        """Post Wrapped to #this-week if one is due today and hasn't gone out.
        Returns whether it posted."""
        year = year_to_post(today)
        if year is None or get_state(wrapped_state_key(year)):
            return False
        channel_id = os.getenv("THIS_WEEK_CHANNEL_ID")
        channel = self.bot.get_channel(int(channel_id)) if channel_id else None
        if not isinstance(channel, discord.abc.Messageable):
            logger.warning("Rosie Wrapped %s is due but THIS_WEEK_CHANNEL_ID isn't a usable channel", year)
            return False

        embed = await asyncio.to_thread(build_wrapped, year)
        message = await channel.send(embed=embed)
        set_state(wrapped_state_key(year), str(message.id))
        logger.info("Posted Rosie Wrapped %s", year)
        return True

    @app_commands.command(
        name="wrapped",
        description="Rosie Wrapped: a private peek at the household's year in review",
    )
    @app_commands.describe(year="Optional: which year (default: this year so far)")
    async def wrapped(self, interaction: discord.Interaction, year: app_commands.Range[int, 2020, 2100] | None = None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        year = year or datetime.now(HOUSEHOLD_TZ).year
        embed = await asyncio.to_thread(build_wrapped, year)
        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Wrapped(bot))
