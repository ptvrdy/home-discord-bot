"""Rosie Wrapped: a year in review of the household's cooking, chores and tasks.

Pure: rows in (from services.database), a summary dict and an embed out. No
Discord API calls or database access, so every number here is unit-tested.

Timestamps in the database come in a few shapes - journal entries and chores
are ISO with a UTC offset (which shifts with daylight saving), recipes'
created_at is SQLite's naive UTC "YYYY-MM-DD HH:MM:SS" - so everything is
parsed and converted to household time before deciding which year it's in,
rather than compared as strings.
"""

from collections import Counter
from datetime import datetime, timezone, tzinfo

import discord

from config.discord_tags import DISCORD_TAGS
from services.embed import RECIPE_BOX_COLOR
from services.forum import HUMAN_TAGS

# Chores seeded at install are logged under this name; it shouldn't win anything.
SYSTEM_AUTHORS = {"System"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
FIELD_LIMIT = 1024


def to_local(timestamp: str | None, tz: tzinfo) -> datetime | None:
    """Any timestamp the database holds, in household time. Naive ones are UTC
    (SQLite's CURRENT_TIMESTAMP)."""
    if not timestamp:
        return None
    moment = datetime.fromisoformat(timestamp.replace(" ", "T"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(tz)


def _in_year(timestamp: str | None, year: int, tz: tzinfo) -> bool:
    moment = to_local(timestamp, tz)
    return moment is not None and moment.year == year


def _top(counter: Counter, n: int) -> list[tuple]:
    """Most common first; ties broken alphabetically so the result is stable."""
    return sorted(counter.items(), key=lambda item: (-item[1], str(item[0]).lower()))[:n]


def summarize_year(
    year: int,
    cooking: list[dict],
    recipes: list[dict],
    chores: list[dict],
    tasks: list[dict],
    tz: tzinfo,
) -> dict:
    """Everything Wrapped says about one year.

    cooking: get_cooking_history() rows; recipes: get_recipe_overview() rows;
    chores: get_chore_history() rows; tasks: get_all_completed_tasks() rows."""
    entries = [row for row in cooking if _in_year(row["made_at"], year, tz)]
    made = [row for row in entries if row["activity"] == "Made"]
    tags_by_thread = {row["discord_thread_id"]: row["tags"] for row in recipes}
    title_by_thread = {row["discord_thread_id"]: row["title"] for row in recipes}

    cooked = Counter(row["discord_thread_id"] for row in made)
    most_cooked = [(title_by_thread.get(thread, "?"), thread, count) for thread, count in _top(cooked, 3)]

    new_recipes = [row for row in recipes if _in_year(row["created_at"], year, tz)]
    new_threads = {row["discord_thread_id"] for row in new_recipes}

    ratings: dict[int, list[int]] = {}
    for row in cooking:  # a recipe saved this year may be rated into January; count every rating
        if row["discord_thread_id"] in new_threads and row["rating"] is not None:
            ratings.setdefault(row["discord_thread_id"], []).append(row["rating"])
    best_new = None
    if ratings:
        thread, scores = max(
            ratings.items(),
            key=lambda item: (sum(item[1]) / len(item[1]), len(item[1]), -item[0]),
        )
        best_new = (title_by_thread.get(thread, "?"), thread, sum(scores) / len(scores))

    ever_made = {row["discord_thread_id"] for row in cooking if row["activity"] == "Made"}
    never_made = [row for row in new_recipes if row["discord_thread_id"] not in ever_made]

    reviewers = Counter(row["author_name"] for row in entries if row["author_name"] not in SYSTEM_AUTHORS)
    months = Counter(to_local(row["made_at"], tz).month for row in made)
    favorites = {row["discord_thread_id"] for row in entries if row["status"] == "favorite"}

    tag_counts = Counter(
        tag for row in made for tag in tags_by_thread.get(row["discord_thread_id"], []) if tag not in HUMAN_TAGS
    )

    first_cook = None
    if made:
        first = min(made, key=lambda row: to_local(row["made_at"], tz))
        first_cook = (first["title"], first["discord_thread_id"], to_local(first["made_at"], tz).date())

    chores_done = [
        row for row in chores
        if _in_year(row["done_at"], year, tz) and row["done_by"] not in SYSTEM_AUTHORS
    ]
    chore_people = Counter(row["done_by"] for row in chores_done)
    chore_names = Counter(row["chore_name"] for row in chores_done)

    tasks_done = [row for row in tasks if _in_year(row["completed_at"], year, tz)]
    task_people = Counter(row["completed_by"] for row in tasks_done if row["completed_by"])

    return {
        "year": year,
        "times_cooked": len(made),
        "recipes_cooked": len(cooked),
        "journal_entries": len(entries),
        "most_cooked": most_cooked,
        "first_cook": first_cook,
        "new_recipes": len(new_recipes),
        "best_new": best_new,
        "never_made": [(row["title"], row["discord_thread_id"]) for row in never_made],
        "top_reviewers": _top(reviewers, 3),
        "busiest_month": _top(months, 1)[0] if months else None,
        "new_favorites": len(favorites),
        "top_tag": _top(tag_counts, 1)[0] if tag_counts else None,
        "chores_done": len(chores_done),
        "chore_champions": _top(chore_people, 3),
        "top_chore": _top(chore_names, 1)[0] if chore_names else None,
        "tasks_done": len(tasks_done),
        "task_champions": _top(task_people, 3),
    }


def _plural(count: int, word: str) -> str:
    if count == 1:
        return f"{count} {word}"
    if word.endswith("y") and word[-2:-1] not in "aeiou":
        return f"{count} {word[:-1]}ies"  # entry -> entries
    return f"{count} {word}s"


def _tag_label(tag: str) -> str:
    return DISCORD_TAGS.get(tag, {}).get("discord_name", tag)


def _fit(lines: list[str]) -> str:
    """Join lines into a field value, dropping lines from the end to stay under
    Discord's 1,024-character field limit."""
    kept = list(lines)
    while kept and len("\n".join(kept)) > FIELD_LIMIT:
        kept.pop()
    return "\n".join(kept) or "—"


def _podium(people: list[tuple[str, int]], noun: str) -> list[str]:
    medals = ["🥇", "🥈", "🥉"]
    return [f"{medals[index]} **{name}** — {_plural(count, noun)}" for index, (name, count) in enumerate(people)]


def build_wrapped_embed(summary: dict) -> discord.Embed:
    year = summary["year"]
    embed = discord.Embed(
        title=f"🎉 Rosie Wrapped {year}",
        description=f"Here's the household's {year}, from the recipe box, the chore chart and the calendar.",
        color=RECIPE_BOX_COLOR,
    )

    kitchen = []
    if summary["times_cooked"]:
        kitchen.append(
            f"You cooked **{_plural(summary['times_cooked'], 'time')}** this year, "
            f"across **{_plural(summary['recipes_cooked'], 'different recipe')}**."
        )
    else:
        kitchen.append("No cooking logged this year. Next year's the year! Use `/review` after you make something.")
    if summary["first_cook"]:
        title, thread, day = summary["first_cook"]
        kitchen.append(f"First thing you made: **{title}** on {MONTHS[day.month - 1]} {day.day} (<#{thread}>)")
    if summary["busiest_month"]:
        month, count = summary["busiest_month"]
        kitchen.append(f"Busiest kitchen month: **{MONTHS[month - 1]}** ({_plural(count, 'meal')})")
    if summary["top_tag"]:
        tag, count = summary["top_tag"]
        kitchen.append(f"Your year in one tag: **{_tag_label(tag)}** ({_plural(count, 'time')})")
    embed.add_field(name="🍳 In the kitchen", value=_fit(kitchen), inline=False)

    if summary["most_cooked"]:
        lines = [f"**{title}** — {_plural(count, 'time')} (<#{thread}>)" for title, thread, count in summary["most_cooked"]]
        embed.add_field(name="🔁 Most cooked", value=_fit(lines), inline=False)

    box = [f"**{_plural(summary['new_recipes'], 'new recipe')}** saved to the box."]
    if summary["best_new"]:
        title, thread, average = summary["best_new"]
        box.append(f"Best new discovery: **{title}**, rated {average:.1f}⭐ (<#{thread}>)")
    if summary["new_favorites"]:
        box.append(f"**{_plural(summary['new_favorites'], 'recipe')}** marked ⭐ Favorite.")
    if summary["never_made"]:
        count = len(summary["never_made"])
        title, thread = summary["never_made"][0]
        box.append(
            f"Saved but never made: **{count}**. Maybe start with **{title}**? (<#{thread}>)"
        )
    embed.add_field(name="📚 The recipe box", value=_fit(box), inline=False)

    if summary["top_reviewers"]:
        embed.add_field(
            name="✍️ Top reviewers", value=_fit(_podium(summary["top_reviewers"], "journal entry")), inline=True
        )

    house = [f"**{_plural(summary['chores_done'], 'chore')}** done"]
    if summary["top_chore"]:
        name, count = summary["top_chore"]
        house.append(f"Most done: **{name}** ({_plural(count, 'time')})")
    house += _podium(summary["chore_champions"], "chore")
    embed.add_field(name="🧹 Around the house", value=_fit(house), inline=True)

    if summary["tasks_done"]:
        tasks = [f"**{_plural(summary['tasks_done'], 'task')}** checked off ✅"]
        tasks += _podium(summary["task_champions"], "task")
        embed.add_field(name="📅 Tasks", value=_fit(tasks), inline=True)

    embed.set_footer(text=f"Happy New Year from Rosie 🍒  •  /wrapped any time for a peek")
    return embed
