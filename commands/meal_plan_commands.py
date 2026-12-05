import logging
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from commands.recipe_commands import (
    COMBINE_TITLE_DISPLAY_LIMIT,
    GroceryListView,
    build_combined_recipe_title,
    combine_recipe_ingredients,
    recipe_title_autocomplete,
)
from commands.schedule_commands import refresh_this_week
from services.database import add_meal_plan_item, clear_meal_plan, get_meal_plan_items, get_recipe_by_title
from services.google_calendar import HOUSEHOLD_TZ
from services.grocery_list import get_grocery_lists
from services.schedule import get_week_start

MEAL_CHOICES = [
    app_commands.Choice(name="🍳 Breakfast", value="breakfast"),
    app_commands.Choice(name="🥪 Lunch", value="lunch"),
    app_commands.Choice(name="🍽️ Dinner", value="dinner"),
]

logger = logging.getLogger(__name__)


async def reply_or_log(interaction: discord.Interaction, text: str) -> None:
    """Send the confirmation, but don't let a missed reply stop the command.
    Discord drops a slash command that isn't answered within 3 seconds
    (error 10062, "Unknown interaction") - usually a network delay. By then
    the change is already saved, so log it and carry on to the #this-week
    refresh instead of failing with the change invisible until 6am."""
    try:
        await interaction.response.send_message(text)
    except discord.NotFound:
        logger.warning(
            "Couldn't reply to /%s in time (Discord gave up after 3 seconds); "
            "the change was saved and #this-week is still being refreshed",
            interaction.command.name if interaction.command else "?",
        )


def plan_recipes(items: list[dict]) -> tuple[list[dict], list[str]]:
    """This week's plan as (saved recipes, titles that aren't saved recipes),
    each title once. Typed-in plans like "Takeout" land in the second list."""
    recipes, unknown, seen = [], [], set()
    for item in items:
        title = item["recipe_title"].strip()
        if title.lower() in seen:
            continue
        seen.add(title.lower())
        recipe = get_recipe_by_title(title)
        if recipe is None:
            unknown.append(title)
        else:
            recipes.append(recipe)
    return recipes, unknown


async def shop_meal_plan(interaction: discord.Interaction) -> None:
    """The #this-week "Shop for this week's food" button: every saved recipe
    on this week's plan, combined into one shopping list - the same flow as
    /shopping_list with several recipes (in-stock items start unchecked)."""
    week_start = get_week_start(datetime.now(HOUSEHOLD_TZ).date())
    recipes, unknown = plan_recipes(get_meal_plan_items(week_start))
    if not recipes:
        await interaction.response.send_message(
            "🛒 Nothing on this week's food plan is a saved recipe yet. Add some with `/meal_plan`.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        lists = await get_grocery_lists()
    except Exception as error:
        await interaction.followup.send(f"❌ I couldn't connect to OurGroceries: {error}", ephemeral=True)
        return
    if not lists:
        await interaction.followup.send("❌ No OurGroceries lists found on that account.", ephemeral=True)
        return

    ingredients = combine_recipe_ingredients(recipes)
    lines = [f"🛒 This week's food: {len(recipes)} recipe(s), {len(ingredients)} ingredient(s)."]
    lines += [f"• {recipe['title']}" for recipe in recipes]
    if unknown:
        lines.append(f"_(Skipped, not saved recipes: {', '.join(unknown)})_")
    lines.append("Which list should this go on?")
    await interaction.followup.send(
        "\n".join(lines),
        view=GroceryListView(
            build_combined_recipe_title(recipes, limit=COMBINE_TITLE_DISPLAY_LIMIT), ingredients, lists
        ),
        ephemeral=True,
    )


class MealPlan(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(
        name="meal_plan",
        description="Add a recipe to this week's breakfast/lunch/dinner list (not tied to a day)",
    )
    @app_commands.describe(
        meal="Which meal",
        recipe="Recipe name (autocomplete suggests saved recipes, but you can type anything)",
    )
    @app_commands.choices(meal=MEAL_CHOICES)
    @app_commands.autocomplete(recipe=recipe_title_autocomplete)
    async def meal_plan(
        self,
        interaction: discord.Interaction,
        meal: app_commands.Choice[str],
        recipe: str,
    ):
        now = datetime.now(HOUSEHOLD_TZ)
        week_start = get_week_start(now.date())

        add_meal_plan_item(week_start, meal.value, recipe, interaction.user.display_name, now)

        await reply_or_log(interaction, f"✅ Added **{recipe}** to this week's {meal.name}.")
        await refresh_this_week(self.bot)

    @app_commands.command(
        name="meal_plan_clear",
        description="Clear this week's breakfast/lunch/dinner list",
    )
    async def meal_plan_clear(self, interaction: discord.Interaction):
        now = datetime.now(HOUSEHOLD_TZ)
        week_start = get_week_start(now.date())

        removed = clear_meal_plan(week_start)

        if removed:
            await reply_or_log(interaction, f"🧹 Cleared {removed} item(s) from this week's food plan.")
        else:
            await reply_or_log(interaction, "🧹 Nothing to clear — this week's food plan is already empty.")
        await refresh_this_week(self.bot)


async def setup(bot):
    await bot.add_cog(MealPlan(bot))
