"""Builds the single, daily-refreshed #this-week embed: the week's calendar
events grouped by day, plus chore status. No Discord API calls or database
access here - just data in, a discord.Embed out, so the layout is easy to
unit test."""

from datetime import date, datetime, time, timedelta

import discord

from config.waste_schedule import WASTE_SCHEDULE
from services.birthdays import is_birthday, this_week_line
from services.chores import chores_due_soon, is_overdue
from services.schedule import format_event_sources, format_time, is_office_day, office_event_name

SCHEDULE_COLOR = 0x2E6F40
DAY_FIELD_LIMIT = 1024
CHORE_FIELD_LIMIT = 1024
FOOD_FIELD_LIMIT = 1024
OFFICE_EMOJI = "🏢"
HOME_EMOJI = "🏠"
MEAL_TYPES = (("breakfast", "🍳 Breakfast"), ("lunch", "🥪 Lunch"), ("dinner", "🍽️ Dinner"))
# Separates the seven days from the food/pantry/chore sections below them.
DAYS_DIVIDER = ". ⋅ ˚̣- : ✧ : – ⭒ ⊹ ⭒ – : ✧ : -˚̣⋅ ."
BLANK_FIELD_NAME = "​"  # zero-width space: Discord requires a field name


def _truncate(text: str, limit: int) -> str:
    """Trim text to fit within limit, dropping whole trailing lines rather
    than cutting mid-line. A day's events are each one markdown-link line
    (`[name ↗︎](url)`); slicing mid-character can chop a link in half,
    leaving unclosed `[`/`(` syntax that Discord then renders as literal
    text instead of a hyperlink."""
    if len(text) <= limit:
        return text

    lines = text.split("\n")
    kept: list[str] = []
    length = 0
    for line in lines:
        addition = len(line) + (1 if kept else 0)  # +1 for the joining "\n"
        if length + addition > limit - 1:  # -1 reserves room for the "…"
            break
        kept.append(line)
        length += addition

    return "\n".join(kept) + "…"


def _event_day(event: dict) -> date:
    return event["start"] if event["all_day"] else event["start"].date()


def _event_sort_key(event: dict):
    if event["all_day"]:
        return (0, time.min)
    return (1, event["start"].time())


def _format_event_line(event: dict) -> str:
    label = "All day" if event["all_day"] else format_time(event["start"])
    # ↗ (U+2197) has both a plain-text and an emoji-colored glyph; Discord
    # defaults to the emoji form unless the text-presentation variation
    # selector (U+FE0E) follows it.
    name = f"[{event['name']} ↗︎]({event['url']})" if event.get("url") else event["name"]
    return f"{label} — **{name}** {format_event_sources(event['sources'])}"


def _office_status_line(events: list[dict], day: date, personal_name: str, partner_name: str) -> str:
    personal_office = is_office_day(events, day, personal_name)
    partner_office = is_office_day(events, day, partner_name)

    if personal_office and partner_office:
        return f"{OFFICE_EMOJI} {personal_name} & {partner_name}"
    if not personal_office and not partner_office:
        return f"{HOME_EMOJI} {personal_name} & {partner_name}"

    parts = [
        f"{OFFICE_EMOJI if personal_office else HOME_EMOJI} {personal_name}",
        f"{OFFICE_EMOJI if partner_office else HOME_EMOJI} {partner_name}",
    ]
    return "  ".join(parts)


def _waste_line(day: date) -> str | None:
    return WASTE_SCHEDULE.get(day.weekday())


def _fairness_suffix(chore: dict, chore_fairness: dict[str, str]) -> str:
    next_person = chore_fairness.get(chore["name"])
    return f" — {next_person}'s turn?" if next_person else ""


def _meal_plan_field_value(meal_plan_items: list[dict]) -> str:
    """Group this week's Breakfast/Lunch/Dinner picks by meal - deliberately
    not tied to a specific day, since the whole point is a flexible "here's
    what we're thinking" list rather than a rigid schedule."""
    grouped: dict[str, list[str]] = {}
    for item in meal_plan_items:
        grouped.setdefault(item["meal_type"], []).append(item["recipe_title"])

    sections = []
    for meal_type, label in MEAL_TYPES:
        recipes = grouped.get(meal_type, [])
        if recipes:
            lines = "\n".join(f"• {title}" for title in recipes)
            sections.append(f"**{label}**\n{lines}")

    if not sections:
        # Not italicized: the underscore in /meal_plan would end the italics
        # early, leaving a stray "_" on screen and "/mealplan" for the command.
        return "Nothing planned yet — `/meal_plan` to add one"
    return "\n\n".join(sections)


def build_this_week_embed(
    monday: date,
    events: list[dict],
    chores: list[dict],
    now: datetime,
    calendar_error: str | None = None,
    personal_name: str | None = None,
    partner_name: str | None = None,
    chore_fairness: dict[str, str] | None = None,
    meal_plan_items: list[dict] | None = None,
    use_soon: str | None = None,
    cook_this_week: str | None = None,
    resurface: str | None = None,
    vacation_back: date | None = None,
) -> discord.Embed:
    sunday = monday + timedelta(days=6)
    # Birthdays go up top (and only in weeks that have one), not in the day list.
    header = [this_week_line(events, monday, now.date())]
    if vacation_back:  # set only while the household is away
        header.insert(0, f"🏖️ **On vacation** until {vacation_back.strftime('%A, %b %d')}")
        chores = [chore for chore in chores if chore.get("keeps_counting_away")]
    embed = discord.Embed(
        title=f"🗓️ This Week ({monday.strftime('%b %d')} – {sunday.strftime('%b %d')})",
        description="\n".join(line for line in header if line) or None,
        color=SCHEDULE_COLOR,
    )

    show_office_status = bool(personal_name and partner_name)
    office_event_names = (
        {office_event_name(personal_name).lower(), office_event_name(partner_name).lower()}
        if show_office_status
        else set()
    )

    events_by_day: dict[date, list[dict]] = {monday + timedelta(days=i): [] for i in range(7)}
    for event in events:
        if event["name"].strip().lower() in office_event_names:
            continue  # shown via the office/home status line instead
        if is_birthday(event):
            continue  # shown in the 🎂 line at the top instead
        day = _event_day(event)
        if day in events_by_day:
            events_by_day[day].append(event)

    for day, day_events in events_by_day.items():
        # Office status and the waste line stay tightly stacked together
        # as one compact header block (no blank line between them), but a
        # blank line separates that block from the event list below - the
        # header rows read as cramped when *everything* has a blank line
        # between it, but the header-to-events gap still needs breathing
        # room.
        header_lines = []
        if show_office_status:
            header_lines.append(_office_status_line(events, day, personal_name, partner_name))

        waste_line = _waste_line(day)
        if waste_line:
            header_lines.append(waste_line)

        if day_events:
            events_block = "\n".join(
                _format_event_line(event) for event in sorted(day_events, key=_event_sort_key)
            )
        else:
            events_block = "_Nothing scheduled_"

        parts = []
        if header_lines:
            parts.append("\n".join(header_lines))
        parts.append(events_block)

        value = _truncate("\n\n".join(parts), DAY_FIELD_LIMIT)
        embed.add_field(name=day.strftime("%A, %b %d"), value=value, inline=False)

    embed.add_field(name=BLANK_FIELD_NAME, value=DAYS_DIVIDER, inline=False)

    if vacation_back:  # no cooking to plan, nothing to use up from here
        use_soon = cook_this_week = resurface = None
    else:
        embed.add_field(
            name="🍽️ This Week's Food",
            value=_truncate(_meal_plan_field_value(meal_plan_items or []), FOOD_FIELD_LIMIT),
            inline=False,
        )

    # Pre-formatted by services/pantry_embed.py - only meat (and produce, if
    # enabled) has a shelf life in the pantry, so this stays short.
    if use_soon:
        embed.add_field(name="⏰ Use Soon", value=_truncate(use_soon, FOOD_FIELD_LIMIT), inline=False)
    if cook_this_week:
        embed.add_field(name="👩‍🍳 Cook This Week", value=_truncate(cook_this_week, FOOD_FIELD_LIMIT), inline=False)
    # Pre-formatted by services/resurface.py: a loved recipe not cooked lately.
    if resurface:
        embed.add_field(name="💭 Haven't Had This In A While", value=_truncate(resurface, FOOD_FIELD_LIMIT), inline=False)

    chore_fairness = chore_fairness or {}
    overdue_chores = [chore for chore in chores if is_overdue(chore, now)]
    upcoming_chores = chores_due_soon(chores, now)

    if overdue_chores:
        lines = [f"🔴 **{chore['name']}**{_fairness_suffix(chore, chore_fairness)}" for chore in overdue_chores]
        embed.add_field(
            name="🧹 Chores Overdue",
            value=_truncate("\n".join(lines), CHORE_FIELD_LIMIT),
            inline=False,
        )
    if upcoming_chores:
        lines = [f"🟡 **{chore['name']}**{_fairness_suffix(chore, chore_fairness)}" for chore in upcoming_chores]
        embed.add_field(
            name="🧹 Coming Up",
            value=_truncate("\n".join(lines), CHORE_FIELD_LIMIT),
            inline=False,
        )
    if not overdue_chores and not upcoming_chores and chores:
        embed.add_field(name="🧹 Chores", value="✅ All caught up!", inline=False)

    if calendar_error:
        embed.add_field(
            name="⚠️ Calendar Error",
            value=_truncate(calendar_error, CHORE_FIELD_LIMIT),
            inline=False,
        )

    embed.set_footer(text="🏠 Household Hub · refreshed daily")
    return embed
