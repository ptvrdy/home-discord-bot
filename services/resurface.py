""""Haven't had this in a while": one recipe you loved but haven't cooked in a
couple of months, shown on #this-week.

Pure. The pick is seeded by the week, so the daily #this-week rebuild shows
the same recipe all week and a new one the next. In-season recipes (soups in
winter, grilling in summer: services/seasons.py) are likelier picks.
"""

import random
from datetime import date, tzinfo

from services.seasons import seasonal_sample
from services.wrapped import to_local

RESURFACE_AFTER_DAYS = 60
RESURFACE_STATUSES = {"favorite", "make_again"}
STATUS_EMOJI = {"favorite": "⭐", "make_again": "🔁"}


def pick_resurface(
    cooking: list[dict],
    monday: date,
    tz: tzinfo,
    planned_titles: set[str] | None = None,
) -> dict | None:
    """cooking: get_cooking_history() rows. Returns {title, discord_thread_id,
    human_status, days_ago} for this week's pick, or None when nothing
    qualifies: the recipe's current status is Favorite or Make Again, it was
    last made 60+ days before this Monday, and it isn't already on this
    week's meal plan."""
    planned = {title.strip().lower() for title in planned_titles or set()}
    last_made: dict[int, date] = {}
    latest: dict[int, dict] = {}
    for row in cooking:
        thread = row["discord_thread_id"]
        latest[thread] = row
        if row["activity"] == "Made":
            made_on = to_local(row["made_at"], tz).date()
            last_made[thread] = max(made_on, last_made.get(thread, made_on))

    candidates = []
    for thread, made_on in last_made.items():
        row = latest[thread]
        days_ago = (monday - made_on).days
        if (
            row["human_status"] in RESURFACE_STATUSES
            and days_ago >= RESURFACE_AFTER_DAYS
            and row["title"].strip().lower() not in planned
        ):
            candidates.append({
                "title": row["title"],
                "discord_thread_id": thread,
                "human_status": row["human_status"],
                "days_ago": days_ago,
            })
    if not candidates:
        return None
    candidates.sort(key=lambda candidate: candidate["discord_thread_id"])  # stable order before the seeded pick
    return seasonal_sample(candidates, 1, monday, random.Random(monday.toordinal()))[0]


def format_resurface(pick: dict) -> str:
    weeks = pick["days_ago"] // 7
    when = f"{weeks} weeks ago" if weeks < 52 else "over a year ago"
    emoji = STATUS_EMOJI.get(pick["human_status"], "🍽️")
    return f"{emoji} **{pick['title']}**, last made {when}. <#{pick['discord_thread_id']}>"
