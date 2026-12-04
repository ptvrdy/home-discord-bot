# Setup

## Install and configure

1. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
2. Create a `.env` file in the project root:
   ```
   DISCORD_TOKEN=your-bot-token
   RECIPE_FORUM_ID=123456789012345678
   HOUSEHOLD_TIMEZONE=America/New_York   # optional, defaults to America/New_York
   OURGROCERIES_USERNAME=your-ourgroceries-email   # optional, enables /shopping_list
   OURGROCERIES_PASSWORD=your-ourgroceries-password
   NUDGES_CHANNEL_ID=123456789012345678   # optional, enables chore nudges
   GOOGLE_SERVICE_ACCOUNT_FILE=google-service-account.json   # optional, see below
   PERSONAL_CALENDAR_ID=you@gmail.com                        # optional, see below
   PARTNER_CALENDAR_ID=partner@gmail.com                     # optional, see below
   FAMILY_CALENDAR_ID=abc123@group.calendar.google.com       # optional, see below
   DISCORD_CALENDAR_ID=def456@group.calendar.google.com      # optional, see below
   THIS_WEEK_CHANNEL_ID=123456789012345678                   # optional, enables #this-week
   SCHEDULE_BUILDER_CHANNEL_ID=123456789012345678             # optional, confines /task + /week to one channel
   TASK_CALENDAR_ID=abc123@group.calendar.google.com          # optional, defaults to the Family calendar
   PERSONAL_NAME=YourName                                     # optional, enables office/home status - see #this-week
   PARTNER_NAME=PartnerName                                   # optional, enables office/home status - see #this-week
   PERSONAL_DISCORD_ID=123456789012345678                     # optional, pings you by name in chore fairness callouts
   PARTNER_DISCORD_ID=123456789012345678                      # optional, pings your partner in chore fairness callouts
   ```
   `RECIPE_FORUM_ID` is the channel ID of your Discord **forum channel** where
   recipes get posted. The bot needs forum tags matching your logical tags
   (`beef`, `chicken`, `dessert`, `needs_review`, `favorite`, etc. — see
   [`config/discord_tags.py`](../config/discord_tags.py) for the full list) already
   created on that forum. Run `/check_setup` after creating them to confirm
   they're recognized correctly. Either way of making a tag works: typing the
   emoji into the name (`🥩 Beef`) or picking it with Discord's emoji picker
   (stored as the name `Beef` plus a separate emoji) — Rosie matches on the
   emoji-then-name label either way. Discord caps a forum at 20 tags, so adding
   one means retiring another (`vegetarian` made room for `thanksgiving`).

   `NUDGES_CHANNEL_ID` is the channel ID of a plain text channel (e.g. `#nudges`)
   where overdue-chore reminders get posted. Without it, `/done` still works —
   the background nudge check just has nowhere to post, so it silently no-ops.

   `PERSONAL_DISCORD_ID`/`PARTNER_DISCORD_ID` are Discord **user IDs** (a numeric
   snowflake, not a username) — enable Developer Mode in Discord (User Settings →
   Advanced), then right-click your name and pick "Copy User ID". Without these
   set, the chore fairness callout still works, it just prints the plain name
   instead of pinging.
3. Run the bot:
   ```
   python bot.py
   ```

On first run, `bot.py` creates `data/rosies_recipe_box.db` automatically and syncs
slash commands globally (global command updates can take up to an hour to appear
on all clients — if a command doesn't show up right away, try fully restarting
your Discord client before assuming something's broken).

## Google Calendar setup

The bot reads (and will eventually write to) up to 4 calendars — your personal
calendar, your partner's personal calendar, a shared family calendar, and a separate
"Discord (Gaming)" calendar used to schedule game nights for a friends' Discord
server — using a single Google **service
account** rather than a per-user OAuth login. That means no browser consent screen
inside the bot and no refresh tokens to manage; instead, the bot has its own Google
identity, and each calendar owner does a one-time share, the same way you'd share a
calendar with another person. Any subset of the 4 can be configured — there's no
requirement to have all of them set up before the bot is useful.

1. **Create a Google Cloud project.** Go to
   [console.cloud.google.com](https://console.cloud.google.com), create a new project
   (any name, e.g. "Household Hub Bot").
2. **Enable the Calendar API.** In that project, go to *APIs & Services → Library*,
   search "Google Calendar API", and enable it.
3. **Create a service account.** *APIs & Services → Credentials → Create Credentials
   → Service account*. Give it any name (e.g. `household-hub-bot`) — no roles needed.
4. **Create a key for it.** Open the new service account → *Keys → Add Key → Create
   new key → JSON*. This downloads a `.json` file — save it as
   `google-service-account.json` in the project root (already covered by
   `.gitignore`, so it won't get committed). **Never commit or share this file** —
   it's a live credential.
5. **Copy the service account's email.** It looks like
   `household-hub-bot@your-project-id.iam.gserviceaccount.com` — find it on the
   service account's details page.
6. **Share each calendar with that email**, once per calendar (yours, your
   partner's, the shared family one, and/or the Discord gaming one): open Google
   Calendar → hover the calendar → ⋮ → *Settings and sharing* → *Share with
   specific people* → paste the service account's email → set permission to
   **"Make changes to events"** (needed so `/week` and `/task` can create events,
   not just read).
7. **Find each calendar's ID.** Same *Settings and sharing* page, under
   "Integrate calendar" → **Calendar ID**. For a personal calendar this is usually
   just the Gmail address; for a created shared calendar it looks like
   `abc123@group.calendar.google.com`.
8. Set these in `.env`:
   ```
   GOOGLE_SERVICE_ACCOUNT_FILE=google-service-account.json   # optional, this is the default
   PERSONAL_CALENDAR_ID=you@gmail.com
   PARTNER_CALENDAR_ID=partner@gmail.com
   FAMILY_CALENDAR_ID=abc123@group.calendar.google.com
   DISCORD_CALENDAR_ID=def456@group.calendar.google.com
   ```
   All 4 are optional and independent — set however many are ready. Run
   `/check_calendar_setup` afterward to confirm the bot can actually reach each one
   (a calendar that hasn't been shared yet, or a typo'd ID, shows up there instead of
   failing silently later).

## Backups

Every piece of the bot's state — recipes, chore history, wishlist, meal plan,
scheduled tasks — lives in the single `data/rosies_recipe_box.db` file. A background
task copies it into `data/backups/` at 3am daily (timestamped, e.g.
`rosies_recipe_box_20260810_030000.db`), keeping the most recent 14 and pruning
older ones automatically. Run **`/backup_now`** any time for an on-demand backup
instead of waiting for the next 3am run.

This protects against DB corruption or an accidental delete, but the backups still
live on the same disk as the live database — it won't help if that whole machine or
drive is lost. Periodically copying `data/backups/` somewhere else (a second
computer, external drive, cloud storage) closes that gap; `data/backups/` is
git-ignored, so it's never at risk of being swept up in a commit.
