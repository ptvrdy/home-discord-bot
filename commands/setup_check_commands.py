"""/check_setup: one health check for everything that needs configuring.

Runs the three checks that used to be separate commands - the recipe forum's
tags (/check_setup), the Google calendars (/check_calendar_setup) and the
pantry (/pantry_status) - and reports them together. Each section is
independent: one failing (say, Google is down) still shows the others.
"""

import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from commands.schedule_commands import calendar_check_lines
from services.pantry_embed import chunk_lines

logger = logging.getLogger(__name__)


async def _section(title: str, build) -> list[str]:
    """One report section; an unexpected error becomes a line, not a crash."""
    try:
        lines = await build()
    except Exception as error:
        logger.exception("/check_setup section %r failed", title)
        lines = [f"❌ This check itself failed: {error}"]
    return [f"**{title}**", *lines, ""]


class SetupCheck(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(
        name="check_setup",
        description="Check everything is wired up: recipe forum tags, calendars and the pantry",
    )
    async def check_setup(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)

        lines = []
        recipe_cog = self.bot.get_cog("Recipe")
        if recipe_cog is not None:
            async def tags():
                return recipe_cog.tag_check_lines()
            lines += await _section("🏷️ Recipe forum tags", tags)

        async def calendars():
            return await asyncio.to_thread(calendar_check_lines)  # Google API calls block
        lines += await _section("📅 Calendars", calendars)

        for chunk in chunk_lines(lines):
            await interaction.followup.send(chunk, ephemeral=True)

        pantry_cog = self.bot.get_cog("Pantry")
        if pantry_cog is not None:
            try:
                embed = await pantry_cog.status_embed()
            except Exception as error:
                logger.exception("/check_setup pantry section failed")
                await interaction.followup.send(f"**🥫 Pantry**\n❌ This check itself failed: {error}", ephemeral=True)
            else:
                await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(SetupCheck(bot))
