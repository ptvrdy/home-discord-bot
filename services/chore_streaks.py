"""Streaks and milestones for the weekly digest: "Dishes: 6 weeks in a row",
"Joe hit 100 chores!". Pure - rows in (get_chore_history()), lines out.

A streak is consecutive Monday-Sunday weeks, ending with the week the digest
covers, in which a chore was done at least once. Only chores meant to happen
at least weekly (a nudge threshold of 7 days or less) have streaks; a monthly
chore would break its streak every week by design.
"""

from datetime import date, timedelta, tzinfo

from services.vacation import mostly_away_week
from services.wrapped import SYSTEM_AUTHORS, to_local

MIN_STREAK_WEEKS = 3
STREAK_MAX_THRESHOLD_DAYS = 7
MILESTONES = [25, 50, 100, 250, 500, 1000, 2500]


def _real(history: list[dict]) -> list[dict]:
    """Completions by people - not the 'System' rows seeded at install."""
    return [row for row in history if row["done_by"] not in SYSTEM_AUTHORS]


def weekly_streaks(
    history: list[dict], week_start: date, tz: tzinfo, away: list | tuple = (), keeps_counting: set | tuple = ()
) -> list[tuple[str, int]]:
    """[(chore name, weeks in a row)] for every weekly-or-more-often chore on a
    streak of MIN_STREAK_WEEKS or more that includes the week starting
    week_start. Longest first. A vacation week with nothing logged neither
    breaks a streak nor adds to it (except for chores in keeps_counting).
    """
    weeks_done: dict[str, set[int]] = {}
    for row in _real(history):
        if row["threshold_days"] > STREAK_MAX_THRESHOLD_DAYS:
            continue
        day = to_local(row["done_at"], tz).date()
        its_monday = day - timedelta(days=day.weekday())
        weeks_back = (week_start - its_monday).days // 7  # 0 = the digest's week, 1 = the week before, ...
        if weeks_back >= 0:  # later weeks don't count toward this digest
            weeks_done.setdefault(row["chore_name"], set()).add(weeks_back)

    streaks = []
    for name, weeks in weeks_done.items():
        length = back = 0
        skippable = away if name not in keeps_counting else ()
        while True:
            if back in weeks:
                length += 1
            elif not mostly_away_week(week_start - timedelta(weeks=back), skippable):
                break
            back += 1
        if length >= MIN_STREAK_WEEKS:
            streaks.append((name, length))
    return sorted(streaks, key=lambda item: (-item[1], item[0].lower()))


def milestones_reached(history: list[dict], week_start: date, tz: tzinfo) -> list[str]:
    """Milestones crossed during the week starting week_start - each person's
    running chore total, and the household's."""
    week_end = week_start + timedelta(days=7)
    before: dict[str, int] = {}
    after: dict[str, int] = {}
    for row in _real(history):
        day = to_local(row["done_at"], tz).date()
        if day >= week_end:
            continue
        for who in (row["done_by"], None):  # None = the household as a whole
            after[who] = after.get(who, 0) + 1
            if day < week_start:
                before[who] = before.get(who, 0) + 1

    lines = []
    people = sorted((who for who in after if who is not None), key=str.lower)
    for who in [*people, None]:
        crossed = [mark for mark in MILESTONES if before.get(who, 0) < mark <= after.get(who, 0)]
        if crossed:
            mark = crossed[-1]  # if a big backfill crossed several, celebrate the biggest
            lines.append(
                f"🎉 The household just passed **{mark} chores** all-time!" if who is None
                else f"🏅 **{who}** hit **{mark} chores**!"
            )
    return lines


def digest_highlights(
    history: list[dict], week_start: date, tz: tzinfo, away: list | tuple = (), keeps_counting: set | tuple = ()
) -> list[str]:
    """Lines for the digest's streaks-and-milestones field (empty when there's
    nothing to celebrate)."""
    lines = milestones_reached(history, week_start, tz)
    lines += [f"🔥 **{name}**: {weeks} weeks in a row" for name, weeks in weekly_streaks(history, week_start, tz, away, keeps_counting)]
    return lines
