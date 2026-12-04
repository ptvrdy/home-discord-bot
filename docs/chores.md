# Household chores 🧹

The bot also tracks recurring household chores (SQLite, same database as everything
else). Each chore has a nudge threshold in days; every completion is logged to a
full history table (`chore_log`), and the chore's own "last done" snapshot is
always recomputed from that history's true most-recent entry — so logging things
out of order (e.g. backdating an older completion after a more recent one) never
corrupts the current state.

- **`/done <chore>`** — logs a completion under whichever Discord user ran
  the command, or under someone else if you pass `completed_by`. Autocomplete
  helps you pick the exact chore name. Doing a chore also clears any pending
  overdue reminder for it. Pass `days_ago` to backdate it (e.g. `days_ago: 3`
  for "3 days ago") instead of logging it as just now — handy for entering
  chore history after setting up a new install.
- **`/undo_done <chore>`** — removes the most recent `/done` you logged for a
  chore and recomputes its current state from whatever history remains (or
  clears it entirely if that was the only logged completion).
- **`/chore_stats`** — chore board size, overdue/coming-up counts, the single
  most overdue chore, and a **cumulative** completions-per-person breakdown
  pulled from the full chore history, not just a last-completer snapshot.
- **Weekly digest** — posted automatically every Sunday at 8pm household time
  to the `#this-week` channel (same one set via `THIS_WEEK_CHANNEL_ID`),
  recapping the week that just ended: chores completed and by whom, a
  per-person leaderboard, and what's still overdue. Run **`/weekly_digest`**
  any time to post it on demand instead of waiting for Sunday.
  A **🔥 Streaks & Milestones** field appears when there's something to
  celebrate: any chore done every week for 3+ weeks running (only chores with
  a threshold of 7 days or less; a monthly chore can't have a weekly streak),
  and anyone (or the household as a whole) passing 25, 50, 100, 250, 500,
  1,000 or 2,500 chores all-time that week. Chores seeded at install
  (logged as "System") don't count.
- **`/random_chore`** — suggests what to do today, picked randomly but
  weighted toward whatever's most overdue. Congratulates you instead if
  nothing's currently overdue.
- **Automatic nudges** — a background task checks every chore at 9am and 5pm
  (household timezone) and posts to `#nudges` (set via `NUDGES_CHANNEL_ID`) the
  first time a chore crosses its threshold, mentioning who last did it and how
  long ago. It won't repeat the same reminder — a chore only nudges again after
  `/done` is run and it goes overdue again.
- The default chore list and thresholds live in
  [`config/chores.py`](../config/chores.py); editing that file only affects new
  installs, since existing chores already have their own history in SQLite.
