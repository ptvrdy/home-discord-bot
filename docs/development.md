# Development

## Project layout

```
bot.py                     Entry point: loads the cogs, syncs slash commands, initializes the DB

commands/
    recipe_commands.py     Recipe box slash commands + modals/views
    chore_commands.py      /done + the background nudge scheduler
    schedule_commands.py   Calendar diagnostics, the #this-week refresh loop, and
                            the /task and /week scheduling flows
    pantry_commands.py     Pantry: /put_away, #pantry messages, /what_can_i_make, catalog
                            sync, use-soon nudges, recall checks

models/
    recipe_card.py         Recipe dataclass — the shape every recipe takes regardless of source

services/
    scraper.py              Scrapes a URL into a Recipe via recipe_scrapers
    nyt_fallback.py          Fallback time-scraper for NYT Cooking's legacyTime field
    recipe_tags.py           Keyword-based auto-tagging
    embed.py                 Builds recipe card / instructions / stats embeds
    forum.py                 Forum tag selection/priority/matching, thread creation, setup diagnostics
    journal.py               Renders the cooking-log history into the journal embed
    grocery_list.py          OurGroceries integration
    chores.py                Pure chore-overdue logic (no Discord, no SQLite)
    chore_stats_embed.py     Builds the /chore_stats embed
    weekly_digest_embed.py  Builds the weekly digest embed
    google_calendar.py       Google Calendar service-account integration
    schedule.py               Pure event date-math/dedup/free-slot-finding/formatting logic
    this_week_embed.py        Builds the #this-week embed layout
    image_layout.py          Decides thumbnail vs. full-size image based on aspect ratio
    time_parser.py           Parses "PT1H30M" / "2 hours" / "20" into minutes
    database.py              SQLite schema, migrations, and all persistence
    grocy.py                 Grocy REST API client
    tj_catalog.py            Trader Joe's catalog fetch/parse
    ingredient_match.py      Pure text -> pantry product / TJ's item matching
    pantry_parser.py         Pure plain-English pantry message parsing
    pantry.py                Pantry operations (Grocy + catalog + matching)
    pantry_embed.py          Pure recipe scoring and pantry message formatting
    recalls.py               openFDA recall lookups + matching against stock

config/
    discord_tags.py          Maps logical tag keys to Discord forum tag names/emoji
    recipe_keywords.py       Include/exclude keyword rules per tag
    chores.py                Default chores and their nudge thresholds
    waste_schedule.py        Weekly trash/recycling/compost pickup days
    shelf_life.py            Pantry storage location + shelf life per TJ's category

tests/                       Unit tests (unittest) for the services above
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
  credentials/access (`/check_calendar_setup`), ✅ reading + deduplicating events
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
  `#nudges` reminder, ✅ a house wishlist (`/want`, `/wishlist`, ✅ reaction to
  mark bought) with best-effort title/image/price scraping from any link,
  ✅ a weekly meal plan (`/meal_plan`, `/meal_plan_clear`) shown as a
  Breakfast/Lunch/Dinner list on `#this-week`, deliberately not tied to a
  specific day. Every originally-scoped and subsequently requested piece is
  built.
