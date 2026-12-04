# Recipe box 🍒

How importing, tagging, reviewing and shopping from recipes works. For a quick one-line-per-command list, see [commands.md](commands.md) or run `/help` in Discord.

## Recipe commands

- **`/recipe [url]`** — imports a recipe.
  - Scrapes title, ingredients, instructions, prep/cook/total time, servings, and
    image via [`recipe-scrapers`](https://github.com/hhursev/recipe-scrapers) for
    most sites. NYT Cooking gets a fallback scraper
    ([`services/nyt_fallback.py`](../services/nyt_fallback.py)) that reads the page
    directly, since `recipe_scrapers` currently misses NYT's `legacyTime` field.
    Pages are downloaded with `httpx` ([`fetch_recipe_html`](../services/scraper.py))
    rather than the library's built-in `scrape_me()`: that uses plain `urllib`,
    which can't decompress, and NYT Cooking now replies with gzip even when it
    isn't asked to, so every NYT import used to crash decoding the raw bytes.
  - If the URL is a TikTok link, opens a two-step hand-entry modal directly —
    name/ingredients/instructions/image/source URL, then prep/cook/total time and
    servings — producing the exact same `Recipe` object, fields, tags, and card
    layout as a scraped recipe. For any other site, it attempts the scrape first;
    if that fails (site blocks automated imports, unsupported layout, etc.), a
    followup message offers an **Add Manually** button that opens the same modal.
  - Checks for an existing import by URL first and links you to the existing
    thread instead of creating a duplicate.
  - Posts a numbered-step instructions embed as a separate follow-up message
    (4,096-character room, vs. 1,024 on a card field).
- **`/recipe` with no link** — for a recipe with no source at all (a handwritten card, a
  friend's text message). Same hand-entry modal as `/recipe`'s fallback, minus the
  URL requirement — the "Source" field is free text (e.g. "Handwritten from
  Sarah") instead of a required link. Internally stored with an empty
  `source_url` rather than `NULL` (the DB column is `NOT NULL`, but an empty
  string satisfies that while every place that would render a "View the original
  recipe" link already skips it for a falsy `source_url`).
- **`/review`** (run inside a recipe's thread) — logs that you made or reviewed a
  recipe: pick a status (📝 Needs Review / ✅ Made Before / 🔁 Make Again / ⭐
  Favorite), rate it 1–5 stars, and leave notes. Made Before / Make Again /
  Favorite always log as "Made"; only Needs Review can mean you revisited it
  without cooking. This swaps the thread's status forum tag and appends a dated,
  attributed entry to **one growing journal message** per recipe, rebuilt fresh
  from the full cooking-log history each time so it can never drift out of sync
  with the database. The full history is always in SQLite even if the rendered
  message ever hits Discord's embed character limit and has to drop old entries
  from view.
- **`/fix [what]`** (run inside a recipe's thread; `what` picks name/times/servings (the default), image, instructions, or tags) — corrects a recipe's name,
  prep/cook/total time, or servings (the fields most likely to come back wrong
  from a bad scrape), prefilled with the current values. Re-saves to SQLite,
  regenerates and reapplies forum tags, renames the thread if the title changed,
  and edits the recipe card in place — all while preserving whatever human status
  (⭐ Favorite, etc.) the recipe already has. Tags are *unioned* with what's
  already stored, not replaced, so a manual `/fix tags` addition never gets silently
  dropped by a later `/fix`.
- **`/fix image`** (the *image* choice of `/fix`) — adds or corrects just the
  image, prefilled with the current URL. Separate from the default `/fix` form since Discord caps
  modals at 5 fields and that one's already full; leaving it blank removes the
  image entirely. The image is downloaded and attached to the recipe card itself,
  so it keeps showing even if the site later moves it or blocks Discord. Its
  thumbnail-vs-banner layout comes from the real dimensions. A page link (rather
  than a direct image), a dead link, an oversized or unsupported image, or a
  missing `http(s)://` gets a clear message and changes nothing. If the site only
  refuses Rosie's download, the link is saved as-is instead.
- **`/fix instructions`** (the *instructions* choice of `/fix`) — appends new steps to
  the end of a recipe's instructions instead of replacing them, for when a
  scrape or manual entry missed the tail end. Takes just the new steps (not the
  whole thing) since the instructions follow-up message isn't tracked by ID the
  way the journal message is, so there's nothing to prefill accurately against
  or edit in place — it posts a fresh instructions embed with the combined text
  instead; the old one (and any manual comment used as a stopgap) can be deleted
  by hand once it's redundant.
- **`/fix tags`** (the *tags* choice of `/fix`) — a multi-select menu, pre-checked
  with the recipe's current tags, for manually adding or removing any of the 16
  non-human tags (e.g. marking a recipe `dinner` even though nothing in its text
  matched that keyword). Syncs immediately to both SQLite and the thread's
  applied forum tags.
- **`/find_ingredient <query>`** — searches recipes by title or ingredient. Each
  word in the query is matched independently across both fields (so
  `chicken thighs` matches a recipe titled "Slow Cooker Chicken" whose
  ingredients just say "thighs"), and words that match a known tag (like `beef`)
  reuse that tag's exact include/exclude guardrails from auto-tagging — a search
  for `beef` won't match a recipe whose only beef text is "beef broth," but will
  match one whose only beef text is "ribeye."
- **`/needs_review`** — lists every recipe still marked 📝 Needs Review, oldest
  first, so the backlog doesn't just silently accumulate.
- **`/cooking_stats`** — box size, review backlog, top-rated recipes (by average
  rating), most-cooked recipes (counted from logged "Made" entries only), and
  how many entries each household member has logged.
- **Rosie Wrapped** — a year in review posted to `#this-week` at 7pm on New Year's
  Eve: times cooked, the most-cooked recipes, the first thing cooked that year, new
  recipes (and the best-rated of them), ones saved but never made, top reviewers,
  the busiest month, the most common tag, and chores/tasks done and by whom. If Rosie
  was down that night, it posts the next time she's up during the first week of
  January, once per year. **`/wrapped [year]`** shows a private peek any time.
- **`/dinner_vote [tag]`** — three random recipes with numbered vote buttons; **Lock
  it in** puts the winner on this week's dinners. Votes are saved, so they survive a
  restart. See [commands](commands.md).
- **Seasonal picks** — `/suggest_recipe`, `/dinner_vote` and #this-week's "Haven't Had
  This In A While" make a recipe three times as likely when its name fits the season
  (soups and stews in winter, grilling and salads in summer). Edit the keyword lists in
  [`services/seasons.py`](../services/seasons.py).
- **`/suggest_recipe [count] [tag]`** — suggests a random recipe, optionally filtered to
  one of the configured tags, with a jump link to its thread. With a count of 2-5
  it picks that many and runs the combined-shopping-list flow (as
  `/shopping_list` does with several recipes), but the recipes are chosen for you.
- **`/shopping_list [recipe_1..recipe_5]`** — adds a recipe's
  ingredients to an OurGroceries list. Run it inside a recipe's thread with
  nothing filled in to use that recipe, or name up to 5 recipes (autocomplete
  search by title) to merge them into one deduplicated shopping trip. Prompts you to pick which list (built
  dynamically from whatever lists exist on the account, e.g. per-store lists),
  then shows every ingredient as a toggle button (pre-checked, tap to
  uncheck) so you can skip anything you already have before anything's
  added — including ones already sitting on *any* of your lists, not just
  the one you're adding to, each labeled with which list it's already on. If
  a recipe has more ingredients than fit in Discord's 24-button cap, common
  pantry staples (flour, sugar, salt, etc., ranked by how universally people
  already have them) are dropped first. After adding, an "Undo" button lets
  you remove exactly what was just added. See
  [OurGroceries integration](#ourgroceries-integration) below.
- **`/grocery_list`** — pick one of your OurGroceries lists and see what's
  currently on it (and how many items are already crossed off), without
  leaving Discord.
- **`/check_setup`** (its recipe-forum section) — compares every tag in `config/discord_tags.py` against
  what's actually configured on the recipe forum channel and reports exact
  matches, near-matches (e.g. an invisible emoji variation-selector mismatch —
  the kind of bug that silently drops a tag with no error anywhere), and tags
  missing from the forum entirely.
- **`/help`** — lists every command above, grouped by category, from within Discord.

## How tagging works

- **Automatic tagging** — keyword-based tagging (protein, dish type, meal,
  method, time) via [`config/recipe_keywords.py`](../config/recipe_keywords.py),
  matched with word boundaries so "pie" doesn't match inside "piece" and "cake"
  doesn't match inside "pancake". Discord forum channels cap out at 20 total
  tags and 5 applied per thread — both limits are already reached, so any new
  tag category requires retiring an existing one first.
- **Tag-name matching is normalized**, not exact-string. Discord's real forum
  tag and our config can disagree on invisible characters (emoji variation
  selectors) while looking visually identical; `services/forum.py` strips those
  before comparing so a tag still applies correctly either way.

## OurGroceries integration

OurGroceries has no official public API. `/shopping_list` and `/grocery_list` use the
community-maintained [`ourgroceries`](https://pypi.org/project/ourgroceries/)
package, which reverse-engineers the same endpoints their mobile app uses
(username/password login — there's no API key system to speak of). This is
unofficial and response shapes aren't guaranteed by anyone; it was built
against `ourgroceries==1.5.4` and cross-checked against Home Assistant's
production integration (which uses the same library), and has since been
verified live against a real account. If something errors, that's the first
place to look — see [`services/grocery_list.py`](../services/grocery_list.py).

Two non-obvious things this project ran into while reverse-engineering the response
shapes (crossed-off status living under a different field than the library's own
default assumes, and item text appearing under two different keys depending on the
response path) are written up in
[`docs/ourgroceries-api-notes.md`](ourgroceries-api-notes.md), in case it saves
someone else the same digging.

Set these in `.env` to enable it (see [setup.md](setup.md)):
```
OURGROCERIES_USERNAME=your-ourgroceries-email
OURGROCERIES_PASSWORD=your-ourgroceries-password
```
`/shopping_list` fails gracefully with a clear message if these aren't set.
