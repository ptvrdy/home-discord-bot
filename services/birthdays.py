"""Birthdays from the calendar: a 🎂 line at the top of #this-week (only in
weeks that have one) and #nudges reminders a week ahead and on the day.

Any calendar event with "birthday" / "bday" / "b-day" in its name counts,
on any configured calendar. Pure - normalized events in, text out.
"""

import re
from datetime import date, timedelta

BIRTHDAY_PATTERN = re.compile(r"\b(birthday|bday|b-day)s?\b", re.IGNORECASE)
HEADS_UP_DAYS = 7


def is_birthday(event: dict) -> bool:
    return bool(BIRTHDAY_PATTERN.search(event["name"]))


def _day(event: dict) -> date:
    return event["start"] if event["all_day"] else event["start"].date()


def birthdays_between(events: list[dict], first: date, last: date) -> list[tuple[date, str]]:
    """[(day, event name)] for birthdays from first to last (inclusive), by date."""
    found: dict[tuple[date, str], str] = {}  # the same birthday on two calendars counts once
    for event in events:
        if is_birthday(event):
            name = event["name"].strip()
            found.setdefault((_day(event), name.lower()), name)
    return sorted((day, name) for (day, _), name in found.items() if first <= day <= last)


def this_week_line(events: list[dict], monday: date, today: date) -> str | None:
    """The #this-week description: one line per birthday this week, or None."""
    lines = []
    for day, name in birthdays_between(events, monday, monday + timedelta(days=6)):
        when = "today! 🎉" if day == today else day.strftime("%A")
        lines.append(f"🎂 **{name}** — {when}")
    return "\n".join(lines) or None


def due_nudges(events: list[dict], today: date) -> list[tuple[str, str]]:
    """[(state key, #nudges text)] for birthdays today and within the next
    HEADS_UP_DAYS. The key marks it sent, so each birthday gets at most one
    heads-up and one day-of message however often this runs."""
    nudges = []
    for day, name in birthdays_between(events, today, today + timedelta(days=HEADS_UP_DAYS)):
        days_until = (day - today).days
        base = f"birthday_nudge:{day.isoformat()}:{name.lower()}"
        if days_until == 0:
            nudges.append((f"{base}:today", f"🎂 Today is **{name}**! 🎉"))
        else:
            when = "tomorrow" if days_until == 1 else ("a week from today" if days_until == 7 else f"in {days_until} days")
            nudges.append((
                f"{base}:soon",
                f"🎁 **{name}** is {when} ({day.strftime('%A, %b %d')}). Time for a card or a gift?",
            ))
    return nudges
