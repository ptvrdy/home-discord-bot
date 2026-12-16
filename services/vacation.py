"""Household vacation mode: which days don't count, what date someone typed,
and which calendar flights look like a trip. Pure - no Discord, no database.

A vacation is (leave date, back date). The nights in between are the "away"
days: leave <= day < back. Chore history is never edited - away days are just
left out of each chore's "days since done" when it's worked out."""

import re
from datetime import date, timedelta

from services.schedule import WEEKDAYS

Period = tuple[date, date]

# "Flight to Houston (WN 2567)" - the events Google Calendar makes from
# airline confirmation emails.
FLIGHT_PATTERN = re.compile(r"^\s*flight to (?P<to>.+?)\s*\([A-Z0-9]{2}\s*\d+\)\s*$", re.IGNORECASE)
MAX_TRIP_DAYS = 30
# Chores that go by the calendar, not by whether anyone is home. Only the
# starting guess - /vacation lets the household change it.
KEEPS_COUNTING_PATTERN = re.compile(r"\bfilters?\b|\blitter\b.*\b(full|clean)|\b(full|clean)\b.*\blitter\b", re.IGNORECASE)
# A week with this many away days doesn't break a chore streak.
AWAY_WEEK_DAYS = 4


def is_away(day: date, periods: list[Period]) -> bool:
    return any(start <= day < end for start, end in periods)


def current_or_next(today: date, periods: list[Period]) -> Period | None:
    """The vacation happening now, else the next one coming."""
    upcoming = sorted(period for period in periods if today < period[1])
    return upcoming[0] if upcoming else None


def away_days_between(first: date, until: date, periods: list[Period]) -> int:
    """How many away days there are in first <= day < until (overlapping
    vacations don't count a day twice)."""
    days: set[date] = set()
    for start, end in periods:
        day = max(start, first)
        while day < min(end, until):
            days.add(day)
            day += timedelta(days=1)
    return len(days)


def mostly_away_week(monday: date, periods: list[Period]) -> bool:
    return away_days_between(monday, monday + timedelta(days=7), periods) >= AWAY_WEEK_DAYS


def keeps_counting_by_default(chore_name: str) -> bool:
    return bool(KEEPS_COUNTING_PATTERN.search(chore_name))


MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def parse_date(text: str, today: date) -> date | None:
    """"12/18", "Dec 18", "2026-12-18", "friday", "today", "tomorrow" -> a
    date, or None if it isn't one. Without a year, it's the next time that date
    comes around - except that the last month also counts, so a trip can be
    entered after leaving."""
    text = text.strip().lower().replace(",", " ")
    if text == "today":
        return today
    if text == "tomorrow":
        return today + timedelta(days=1)
    if len(text) >= 3:
        for index, weekday in enumerate(WEEKDAYS):
            if weekday.startswith(text):
                return today + timedelta(days=(index - today.weekday()) % 7)

    year = month = day = None
    if match := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
        year, month, day = (int(part) for part in match.groups())
    elif match := re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{2}|\d{4}))?", text):
        month, day = int(match[1]), int(match[2])
        year = int(match[3]) if match[3] else None
    elif match := re.fullmatch(r"([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s+(\d{4}))?", text):
        if match[1][:3] not in MONTHS:
            return None
        month, day = MONTHS.index(match[1][:3]) + 1, int(match[2])
        year = int(match[3]) if match[3] else None
    else:
        return None

    try:
        if year is not None:
            return date(year + 2000 if year < 100 else year, month, day)
        candidates = [date(today.year + offset, month, day) for offset in (-1, 0, 1)]
    except ValueError:  # e.g. 2/30
        return None
    return min(candidate for candidate in candidates if candidate >= today - timedelta(days=31))


def find_flight_trips(events: list[dict], today: date) -> list[dict]:
    """Pair up flight events into trips that haven't ended:
    {"start", "end", "destination", "sources"}. Flights on one day (a
    connection) count once; a day with no return flight yet makes no trip."""
    flights: dict[date, list[dict]] = {}
    for event in events:
        if match := FLIGHT_PATTERN.match(event["name"]):
            day = event["start"] if event["all_day"] else event["start"].date()
            flights.setdefault(day, []).append({**event, "destination": match["to"]})

    days = sorted(flights)
    trips = []
    index = 0
    while index + 1 < len(days):
        start, end = days[index], days[index + 1]
        if (end - start).days > MAX_TRIP_DAYS:
            index += 1  # a one-way; the next flight may start a trip of its own
            continue
        index += 2
        if end < today:
            continue
        outbound = sorted(flights[start], key=lambda flight: str(flight["start"]))
        sources = sorted({source for day in (start, end) for flight in flights[day]
                          for source in flight.get("sources", [])})
        trips.append({"start": start, "end": end, "destination": outbound[-1]["destination"], "sources": sources})
    return trips
