# Development

## Project layout

```
bot.py                       Entry point: loads the cogs, sets up logging, syncs slash commands,
                              initializes the DB

commands/
    recipe_commands.py       Recipe box: /recipe, /review, /fix, /shopping_list, /suggest_recipe,
                              search, stats, /help, plus their modals/views
    recipe_sync_commands.py  /check_recipes and its repair buttons (re-import, rebuild journals,
                              label sources, forget deleted recipes)
    chore_commands.py        /done, /undo_done, /chore_stats, weekly digest, the nudge scheduler
    schedule_commands.py     The #this-week refresh loop, /task and /week, ✅ completion,
                              the missed-✅ catch-up sweep, /open_tasks
    meal_plan_commands.py    /meal_plan and /meal_plan_clear (this week's food list), and the
                              #this-week "Shop for this week's food" flow
    dinner_vote_commands.py  /dinner_vote and its restart-proof vote / Lock it in buttons
    wrapped_commands.py      /wrapped and the New Year's Eve Wrapped post
    wishlist_commands.py     /wishlist and ✅-to-mark-bought
    pantry_commands.py       Pantry: /pantry, /put_away, /import_order, /what_can_i_make,
                              catalog sync, use-soon nudges, recall checks
    setup_check_commands.py  /check_setup: forum tags, calendars and pantry in one report
    backup_commands.py       /backup_now and the daily 3am backup

models/
    recipe_card.py           Recipe dataclass — the shape every recipe takes regardless of source

services/
    scraper.py               Downloads and scrapes a URL into a Recipe; names known source sites
    nyt_fallback.py          Fallback time-scraper for NYT Cooking's legacyTime field
    recipe_sources.py        What a recipe's source label should be (e.g. "YouTube")
    recipe_sync.py           Forum-vs-database comparison; rebuilding a recipe from its post
    recipe_tags.py           Keyword-based auto-tagging
    embed.py                 Builds recipe card / instructions / stats / help embeds
    forum.py                 Forum tag selection/priority/matching, thread creation, setup diagnostics
    journal.py               Renders the cooking-log history into the journal embed
    image_check.py           Downloads a recipe image so it can be attached to the card
    image_layout.py          Decides thumbnail vs. full-size image based on aspect ratio
    time_parser.py           Parses "PT1H30M" / "2 hours" / "20" into minutes
    grocery_list.py          OurGroceries integration
    chores.py                Pure chore-overdue logic (no Discord, no SQLite)
    chore_stats_embed.py     Builds the /chore_stats embed
    weekly_digest_embed.py   Builds the weekly digest embed
    chore_streaks.py         Pure weekly-chore streaks and all-time milestones for the digest
    wrapped.py               Pure year-in-review stats and the Wrapped embed
    resurface.py             Picks #this-week's "Haven't Had This In A While" recipe
    dinner_vote.py           Pure vote counting and message text for /dinner_vote
    seasons.py               Seasonal keyword weighting for random recipe picks
    birthdays.py             Birthday events: the #this-week 🎂 line and #nudges reminders
    google_calendar.py       Google Calendar service-account integration
    schedule.py              Pure event date-math/dedup/free-slot-finding/formatting logic
    this_week_embed.py       Builds the #this-week embed layout
    task_sweep.py            Which open tasks the missed-✅ catch-up sweep should re-check
    open_tasks.py            The /open_tasks list: calendar lookups and formatting
    journal_export.py        Writes open tasks into the Obsidian journal as a dashboard widget
    timezone.py              The household time zone, decided in one place
    wishlist_scraper.py      Best-effort title/image/price scraping for any wishlist link
    wishlist_embed.py        Builds a wishlist item's card
    database.py              SQLite schema, migrations, and all persistence
    backup.py                Timestamped database backups and pruning
    grocy.py                 Grocy REST API client
    tj_catalog.py            Trader Joe's catalog fetch/parse
    ingredient_match.py      Pure text -> pantry product / TJ's item matching
    pantry_parser.py         Pure plain-English pantry message parsing
    order_import.py          Reads a pasted Shipt/Target order into items
    pantry.py                Pantry operations (Grocy + catalog + matching)
    pantry_embed.py          Pure recipe scoring and pantry message formatting
    pantry_status.py         Pieces of /check_setup's pantry report
    recalls.py               openFDA recall lookups + matching against stock

config/
    discord_tags.py          Maps logical tag keys to Discord forum tag names/emoji
    recipe_keywords.py       Include/exclude keyword rules per tag
    chores.py                Default chores and their nudge thresholds
    waste_schedule.py        Weekly trash/recycling/compost pickup days
    shelf_life.py            Pantry storage location + shelf life per TJ's category
    stores.py                Which OurGroceries lists are grocery stores, for the pantry

tests/                       Unit tests (unittest) for the services and commands above
```

## Testing

```
python -m unittest discover tests
```

Tests are self-contained (temp SQLite databases, mocked OurGroceries client, no
real network calls, no live Discord connection) and should run in well under a
second.

## Roadmap

- Broader tag set — blocked on Discord's 20-tag-per-forum cap; would need to
  retire an existing tag, or track new categories in SQLite only (searchable via
  `/find_ingredient`/`/suggest_recipe`, not shown as a forum tag chip)
- `/recipe_history` or similar for recipes whose journal has grown past what fits
  in a single Discord embed
- Household hub — ✅ chore tracking (`/done`, nudges), ✅ Google Calendar
  credentials/access (`/check_setup`), ✅ reading + deduplicating events
  across all 4 calendars, ✅ the daily `#this-week` summary embed, ✅ `/task` and
  `/week` scheduling flows (including a Cancel button on every proposal), ✅
  office-day-aware scheduling (5pm-only proposals on a day either person is
  marked in-office, plus an office/home status line on `#this-week`), ✅
  `/chore_stats` (with a windowed "last 30 days" view alongside all-time), ✅ a
  trash/recycling/compost line on `#this-week` driven by
  `config/waste_schedule.py`, ✅ a chore history table + `/undo_done`, ✅ a
  weekly digest (recurring chores AND one-off `/task`/`/week` completions,
  combined leaderboard), ✅ `/random_chore`, ✅ the pre-booking conflict
  re-check, ✅ per-task duration + undoing an already-confirmed booking, ✅
  automatic rollover into next week when the current week has no time left,
  ✅ marking a one-off task done via a ✅ reaction, ✅ editing an
  already-confirmed task's time/duration in place, ✅ a chore fairness
  callout ("Whose Turn?") when one person logs a chore's last 3+
  completions in a row, shown on `#this-week`, `/chore_stats`, and in the
  `#nudges` reminder, ✅ a house wishlist (`/wishlist`, ✅ reaction to
  mark bought) with best-effort title/image/price scraping from any link,
  ✅ a weekly meal plan (`/meal_plan`, `/meal_plan_clear`) shown as a
  Breakfast/Lunch/Dinner list on `#this-week`, deliberately not tied to a
  specific day. Every originally-scoped and subsequently requested piece is
  built.
