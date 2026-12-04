# #this-week and scheduling 📅

## #this-week

A single message in a channel of your choice (set via `THIS_WEEK_CHANNEL_ID`) that
gets rebuilt every morning at 6am household time — never a new message, always the
same one edited in place. It shows:

- The current week (Monday–Sunday), one field per day, with every event from every
  configured Google Calendar — deduplicated across calendars and tagged with which
  calendar(s) it came from (e.g. `📅 Personal · Family`).
- If `PERSONAL_NAME` and `PARTNER_NAME` are both set, an office/home status line at
  the top of each day: 🏢 for whoever's in the office that day, 🏠 for whoever's
  home, combined onto one line when you're both in the same state (e.g.
  `🏠 YourName & PartnerName`) or split onto two lines when you're not. Driven
  entirely by all-day calendar events named `"<name> office day"`
  (case-insensitive, matched against whatever `PERSONAL_NAME`/`PARTNER_NAME` are
  set to) — put them on whichever calendar you like, they're matched by name only,
  and don't show up in the regular event list since the status line
  already covers them. With neither name set, this line doesn't appear at all.
- A trash/recycling/compost line, same visual idea but driven by a fixed weekly
  schedule in [`config/waste_schedule.py`](../config/waste_schedule.py) instead of
  calendar events — edit that file to match your own pickup days.
- Chore status — anything overdue, and anything coming due within the next few days.
- **💭 Haven't Had This In A While** — one ⭐ Favorite or 🔁 Make Again recipe
  last made 2+ months ago and not already on this week's food plan, linked to its
  thread. It's picked fresh each Monday (in-season recipes are likelier) and stays
  the same all week; with no such recipe, the line doesn't appear.
- **🎂 Birthdays** — at the very top, only in weeks that have one: any event with
  "birthday", "bday" or "b-day" in its name, on any calendar. They're left out of
  the day list so they don't show twice. Rosie also posts in `#nudges` a week ahead
  and on the day (9am, with a 5pm retry in case she was down), each only once.
- A **🛒 Shop for this week's food** button, whenever the food plan has something on
  it: every saved recipe on the plan, combined into one shopping list. The button
  keeps working across restarts.

Run **`/refresh_this_week`** any time to rebuild it immediately instead of waiting
for the next morning — handy right after setup, or after adding/removing a calendar.
If a calendar can't be reached (not shared yet, bad ID), the embed still posts with
an error field instead of failing silently — pair it with `/check_setup`
to pin down which calendar needs attention. Confirming a `/task` or `/week` proposal
also triggers an immediate refresh, so newly-booked events show up right away.

## Scheduling one-off tasks: /task and /week

Recurring chores live in SQLite (see [chores.md](chores.md)); one-off action items live on the
calendar instead, via **`/task`** and **`/week`**. Both only ever propose times
inside a 9am–8pm window, and only the person who ran the command needs to confirm
— no partner sign-off required. If `SCHEDULE_BUILDER_CHANNEL_ID` is set, both
commands are confined to that channel; otherwise they work anywhere.

- **`/task <request>`** — the exact text becomes the task name, with an optional
  trailing day and time:
  - `/task call vet` — finds a free 30-minute slot anywhere this week and proposes it.
  - `/task call vet thursday` — finds a free slot specifically on Thursday.
  - `/task call vet thursday at 5pm` — skips the proposal entirely and adds it
    straight to the calendar at that exact time, still checking for a conflict
    first — if something's already booked then, nothing gets added (and no
    ✅ reaction gets left behind implying it worked).
  - `/task call vet today at 5pm` — the `today` keyword works the same as omitting
    a day; if that time has already passed today, the booking is rejected instead
    of silently landing in the past.
  - `/task call vet next monday at 5pm` — a bare day name (`monday`) always means
    its *upcoming* occurrence — this week's if it hasn't happened yet, otherwise
    automatically rolled forward to next week (never a day that's already passed).
    `next monday` goes one step further: it always skips today, even if today
    itself is Monday — the disambiguator for "not this instance, the one after."
  - A proposal shows **Confirm** and **Pick Different Time** buttons. Confirm adds
    it to the calendar and refreshes `#this-week`; Pick Different Time replaces the
    message with up to 3 alternative time buttons — clicking one books it directly.
- **`/week`** — schedules up to 5 tasks at once via 5 separate text fields
  (`task_1`...`task_5`, only the first is required). Each field autocompletes
  against your real chore names as you type, but nothing stops you from typing
  something else entirely — it's a convenience, not a restriction. `/week` (like
  `/task`) doesn't touch the chores table at all: confirming a proposal only adds
  a calendar event, it never marks a chore as done via `/done`. Each task gets its
  own free-slot proposal and its own Confirm / Pick Different Time buttons, and
  tasks within the same `/week` call won't be proposed the same slot as each
  other even before any of them are confirmed.
- New events go on the shared **Family** calendar by default (or whichever calendar
  is configured if Family isn't set), overridable via `TASK_CALENDAR_ID` in `.env`.
- Task duration defaults to 30 minutes, adjustable via the `duration_minutes` option
  (5–480 minutes) — one value per `/task` call, or one shared value applied to the
  whole batch for `/week`.
- Slot proposals never land in the past — "somewhere this week" only considers the
  current moment onward, never earlier today or an already-past day. If the current
  Monday–Sunday week has no room left at all (genuinely full, or simply out of time
  — e.g. it's already past 8pm on Sunday), the search automatically rolls over into
  next week instead of failing; the proposal notes "(next week)" when that happens.
- When no specific day is requested and more than one slot is being proposed (the
  3 "Pick Different Time" alternatives, or multiple `/week` tasks in one call),
  results are spread across different days first rather than clustering into the
  same afternoon.
- Every proposal has a **Cancel** button alongside Confirm / Pick Different Time —
  a graceful way to back out without adding anything to the calendar. Once
  confirmed, the message instead shows an **Undo** button, so you can also remove
  an already-booked event without having to do it manually in Google Calendar.
- On any day flagged as an office day for either person (see the `#this-week`
  section above for how those are detected), proposals don't start until 5pm
  instead of 9am — the assumption being that either of you might not be home
  during the day, so it's safer to default chores/tasks to after work.
- Clicking Confirm re-checks the calendar one more time first, in case something
  else got booked in that slot since it was proposed — if so, nothing is added
  and you're asked to run the command again instead of silently double-booking.
- Once a task is booked, the confirmation message gets a **✅ reaction pre-added**
  to it — react to it (anyone in the server, not just whoever booked it) once
  you've actually done the task to mark it completed. This is separate from the
  recurring-chore `/done` system, since one-off tasks aren't chores; it rewrites
  the message to a "✅ **Task** — Day, Mon DD at H:MM — marked done by X" summary,
  removes the Undo button, and prefixes the event's title on the calendar itself
  with ✅ (so it's visibly distinguished if you look at Google Calendar directly,
  outside Discord) — `#this-week` picks up the new title on its next refresh,
  same as any other event name change. The completion message's date/time is
  re-fetched from Google Calendar at the moment you react, not carried over from
  the original booking — so if you'd manually rescheduled the event in Google
  Calendar since it was booked (found by its event ID, which a reschedule
  doesn't change), completing it still shows accurate, current information
  instead of stale text from whenever it was first proposed.
- **`/open_tasks`** — lists every task that was never marked done (shown only to
  you), most overdue first. Each task name links straight to its original
  confirmation message, so you can jump there and ✅ it. Each line shows when it
  was due (read live from Google Calendar, so a manual reschedule is reflected)
  and who booked it, and flags a **deleted calendar event**. Unlike the journal
  dashboard widget, which hides those, this list keeps them, since they're the
  ones that need a look. A Google Calendar outage only turns the due times into
  "unknown"; the list still shows. A task whose **Discord message was deleted**
  is never listed: with nothing left to react on it could never be completed, so
  the command drops it from the database and tells you which it removed.
- **Deleting a task's message forgets the task.** If you delete an unfinished
  task's confirmation message, Rosie drops the task from the database right away
  (also for a bulk delete), instead of leaving it open forever. A **completed**
  task is kept even if its message is deleted, because the weekly digest counts
  it — clearing out chat shouldn't silently change last week's recap. Only
  Discord's explicit "unknown message/channel" answer counts as deleted; a
  hiccup, missing access, or an uncached channel never removes anything. The
  calendar event itself is never touched. (The listener only sees deletions that
  happen while Rosie is running; `/open_tasks` catches the rest.)
- **Missed ✅ catch-up.** Discord reports a reaction to Rosie exactly once, at the
  instant it's added, so a ✅ that lands while she's restarting, reconnecting or
  busy would otherwise be lost for good — the task would sit open even though
  someone had checked it. So at startup and then every 30 minutes she re-reads
  the confirmation messages of tasks booked in the last 14 days that are still
  open, and completes any that a person has ✅'d (her own pre-added ✅ doesn't
  count), exactly as if she'd seen the reaction live. Older tasks are left alone
  on purpose: completing a months-old backlog "now" would credit all of it to
  whichever week the sweep ran in; for those, add a fresh ✅ yourself and the
  live handler picks it up.
- To change an already-booked task's time or duration without cancelling and
  redoing it, right-click (or long-press on mobile) its confirmation message →
  **Apps → Edit Task Time**. A form asks for a new time, optionally a new day
  and/or duration (blank keeps the current value for each), re-checks for a
  conflict at the new time, and updates the calendar event in place.
