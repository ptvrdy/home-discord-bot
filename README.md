# Rosie's Recipe Box 🍒

A household Discord bot. It started as a family cookbook that turns a forum
channel into a recipe box, and grew into a small household hub:

- **Recipes:** import from the web (or by hand), automatic tagging, a vintage-style
  recipe card, and a running journal of every time you cook something.
- **Shopping:** send a recipe's ingredients (or several recipes' combined) to
  OurGroceries.
- **Chores:** log what got done, get nudged about what's overdue, and get a weekly recap.
- **Schedule:** a `#this-week` overview built from Google Calendar, plus `/task` and
  `/week` to book one-off jobs into free time.
- **Pantry (optional):** stock tracking through a self-hosted Grocy, fed from
  OurGroceries and plain-English messages.

SQLite is the source of truth; Discord is just the interface. Nothing important
lives only in a Discord message.

## Documentation

| Guide | What's in it |
|---|---|
| [Commands](docs/commands.md) | Every slash command, one line each (also `/help` in Discord) |
| [Recipe box](docs/recipes.md) | Importing, `/fix`, reviews, search, shopping lists, tagging, OurGroceries |
| [Household chores](docs/chores.md) | `/done`, nudges, stats, the weekly digest |
| [#this-week and scheduling](docs/schedule.md) | The weekly overview, `/task`, `/week`, completing and editing tasks |
| [Pantry](docs/pantry.md) | Grocy + Trader Joe's stock tracking ([setup](docs/grocy-setup.md)) |
| [Setup](docs/setup.md) | Install, `.env` settings, Google Calendar, backups |
| [Development](docs/development.md) | Project layout, tests, roadmap |
| [OurGroceries API notes](docs/ourgroceries-api-notes.md) | Quirks of the unofficial API |

## Quick start

```
pip install -r requirements.txt
```

Create a `.env` with at least:

```
DISCORD_TOKEN=your-bot-token
RECIPE_FORUM_ID=123456789012345678
```

Then run:

```
python bot.py
```

Everything else (chores, calendars, OurGroceries, the pantry) is optional and switched
on by more `.env` settings; see [Setup](docs/setup.md).

## Testing

```
python -m unittest discover tests
```

More in [Development](docs/development.md#testing).
