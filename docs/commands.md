# Commands

Run `/help` in Discord any time for this same list. Commands marked **(run in its thread)**
only work inside a recipe's forum thread — run them from within that specific thread, not
from `#general` or anywhere else.

## 📥 Import

| Command | What it does |
|---|---|
| `/recipe [url]` | Imports a recipe from the web, or opens a hand-entry modal for TikTok links / anything that can't be scraped. Checks for an existing import by URL first. Leave the link blank to type in a recipe with no source at all (a handwritten card, a friend's text): same two-step form, with a free-text Source box. Paste a link there and it's saved as a real link, named for its site. |

## 🏷️ Organize & Fix

| Command | What it does |
|---|---|
| `/fix [what]` **(run in its thread)** | Edit a recipe. The default is its name, prep/cook/total time and servings (the fields most likely to come back wrong from a bad scrape). Pick **Image**, **Add instructions** or **Tags** from the `what` choice for those instead. |
| `/fix` → Image | Add or correct a recipe's image — separate from `/fix` since Discord modals cap out at 5 fields and that one's already full. Leave the URL blank to remove an image entirely. The picture is saved onto the card itself, so it won't break if the site moves it later. Page links and dead links are rejected with an explanation. |
| `/fix` → Tags | Manually add or remove any of this recipe's tags via a checkbox menu. |
| `/fix` → Add instructions | Append steps to a recipe's instructions — useful when a scrape or manual entry missed the tail end. Posts a fresh instructions embed with the combined steps (the old one isn't tracked, so it can't be edited in place — delete it by hand if it's now redundant). |

## 🔍 Find

| Command | What it does |
|---|---|
| `/find_ingredient <query>` | Search recipes by title or ingredient. Each word in the query is matched independently, and tag-name words reuse the same include/exclude rules as auto-tagging. |
| `/suggest_recipe [count] [tag]` | Suggest a random recipe (count 1, the default) with a link to its thread, optionally filtered to one tag. With a count of 2-5 it picks that many and combines their ingredients into one shopping list, same as `/shopping_list` with several recipes, but picked for you. |
| `/needs_review` | List every recipe still marked 📝 Needs Review, oldest first. |

## ⭐ Review & Stats

| Command | What it does |
|---|---|
| `/review` **(run in its thread)** | Log that you made or reviewed a recipe: pick a status, rate it 1–5 stars, leave notes. Appends to that recipe's single growing journal message. If the recipe isn't in the database (a post `/check_recipes` would list as missing), it says so up front instead of losing the review — run `/check_recipes` to add it, then try again. |
| `/cooking_stats` | Box size, review backlog, top-rated recipes, most-cooked recipes, and per-person activity. |
| `/wrapped [year]` | A private peek at Rosie Wrapped: the year in review so far (times cooked, most-cooked recipes, the first thing cooked, new recipes and the best-rated one, recipes saved but never made, top reviewers, busiest month, chores and tasks done and by whom). The full Wrapped posts publicly in #this-week at 7pm on New Year's Eve (or within the first week of January, if Rosie was down that night). Defaults to this year. |

## 🛒 Grocery Shopping

| Command | What it does |
|---|---|
| `/shopping_list [recipe_1..recipe_5]` | Put a recipe's ingredients on an OurGroceries list. Run it in a recipe's thread with nothing filled in to use that recipe, or name up to 5 recipes (autocomplete by title) to combine them into one deduplicated list. Pick which list, then uncheck anything you already have (pre-unchecked if it's already on *any* list, or a common pantry staple). An Undo button appears after adding. |
| `/grocery_list` | View what's currently on one of your OurGroceries lists, without leaving Discord. |

## 🧹 Household Chores

| Command | What it does |
|---|---|
| `/done <chore>` | Log a chore as completed (autocomplete search by name). Optionally attribute it to someone else instead of yourself, or backdate it with `days_ago` (e.g. 3 for "3 days ago"). Chore reminders post automatically in #nudges at 9am and 5pm once a chore passes its threshold. Refreshes #this-week immediately. |
| `/undo_done <chore>` | Remove the most recent `/done` you logged for a chore, reverting its current state to whatever history remains. |
| `/chore_stats` | Chore board size, overdue/coming-up counts, the single most overdue chore, a completions-per-person breakdown both all-time and over the last 30 days, and a "Whose Turn?" callout for any chore one person has done 3+ times in a row. |
| `/weekly_digest` | Manually post the weekly recap (chores completed and by whom, one-off tasks completed, combined leaderboard, streaks and milestones, still overdue) instead of waiting for the automatic Sunday 8pm post. **🔥 Streaks & Milestones** shows any weekly chore done 3+ weeks in a row (only chores with a nudge threshold of 7 days or less) and anyone who passed 25, 50, 100, 250… chores all-time that week, plus the household's total. |
| `/random_chore` | Suggest what to do today, weighted toward whatever's most overdue. Congratulates you if nothing's currently overdue. |

## 🛍️ House Wishlist

| Command | What it does |
|---|---|
| `/wishlist [url]` | See everything still on the house wishlist. Give a link to add it: pulls the title, image, and price from the page when available and posts it as a card. React ✅ once it's bought to mark it off (anyone can). |

## 🍽️ Meal Plan

| Command | What it does |
|---|---|
| `/meal_plan <meal> <recipe>` | Add a recipe to this week's Breakfast/Lunch/Dinner list — deliberately *not* tied to a specific day, since dinner plans shift (takeout, forgot to defrost, ran out of an ingredient). Autocomplete suggests your saved recipes, but you can type anything. Shows up in the "🍽️ This Week's Food" section of #this-week, and auto-clears every Monday. |
| `/meal_plan_clear` | Clear this week's food list and start over. |
| `/dinner_vote [tag]` | Can't decide? Rosie posts 3 random recipes (optionally with one tag) with numbered buttons. Everyone taps one, and tapping another changes your vote. **🍽️ Lock it in** adds the winner to this week's dinners (a tie is broken at random) and refreshes #this-week. Votes are saved, so they keep working through a Rosie restart and stay open until someone locks one in. |

#this-week also gets:
- A **🛒 Shop for this week's food** button whenever something's planned: it combines every
  saved recipe on this week's plan into one shopping list, like `/shopping_list` with several
  recipes (in-stock items start unchecked). Anything typed in that isn't a saved recipe, like
  "Takeout", is skipped and listed.
- A **💭 Haven't Had This In A While** line each week: a ⭐ Favorite or 🔁 Make Again recipe
  last made 2+ months ago (and not already on this week's plan). It stays the same all week
  and changes on Monday.

`/suggest_recipe`, `/dinner_vote` and that line all lean seasonal: a recipe whose name fits
the time of year (soups, stews and chili in winter; grilling, salads and corn in summer) is
three times as likely to come up. Nothing is ruled out. The keyword lists are in
[`services/seasons.py`](../services/seasons.py).

## 🥫 Pantry

Needs Grocy — see [`docs/grocy-setup.md`](grocy-setup.md). Pantry items are generic names
("Chicken thigh", "Egg") filled in from the Trader Joe's catalog: photo, price, category,
and how long they keep.

| Command | What it does |
|---|---|
| `/put_away [list_name]` | Shows everything crossed off on your grocery-store lists since the last put-away (one message per store; CVS, Marshalls etc. are ignored), pre-checked. Uncheck anything you didn't actually buy, then **Put Away** adds one of each to the pantry, recorded at that store. Trader Joe's items get TJ's price and catalog match; other stores' items get their section and shelf life from the name. Undo button included. Rosie also offers this in #nudges at 7pm whenever new items have been crossed off. |
| `/import_order [store] [order_file]` | Add a delivery order to the pantry. Paste the order page's text into the box (or attach it as a `.txt` file if it's over 4,000 characters). Rosie reads each item's name, unit price and quantity, trims the name ("Fleischmann's RapidRise Yeast - 0.25oz/3ct: Gluten-Free" → "Fleischmann's RapidRise Yeast"), matches it to an existing pantry item when it's clearly the same thing, and shows a checklist. Uncheck what didn't arrive, then **Add to Pantry** records everything at that store (default Target) with the price paid. Substitutions are noted, and only the item you actually got is added. New items get their section, location and shelf life from the name: "Frozen" goes to the Freezer. Undo included. |
| `/pantry [update]` | Leave blank to see what's in the pantry right now, plus anything to use soon (only you see it). Type an update in plain English to change it: "used 4 eggs, finished the milk". Same as typing in #pantry. |
| `/what_can_i_make [tag]` | Ranks your recipes by how much of each is already in stock (pantry staples like salt and oil are assumed), with a boost for recipes that use something about to expire. |
| `/restock [item] [minimum] [store]` | Have Rosie add an item to a shopping list automatically when you have fewer than the minimum, e.g. `/restock Egg 4`. It goes on its usual store's list if you set one (`/restock Milk 1 store: Farmers Market`), otherwise your `PANTRY_LIST_NAME` list. She does it once per dip, skips items already on a list, and posts a note in #pantry. Use `0` to stop, or leave everything empty to see what's set. |
| `/pantry_fix <product> <tj_item>` | Point a pantry item at a different Trader Joe's product when the automatic match was wrong (updates its photo and price). |
| `/sync_tj_catalog` | Refresh Rosie's copy of the Trader Joe's catalog now. Runs automatically on the 1st of each month and posts a summary (with "back at TJ's" for seasonal items you've bought before) in #nudges. |

Also automatic: `/review` → Made offers to use up the recipe's in-stock ingredients;
`/shopping_list` and `/suggest_recipe` (2+) start in-stock ingredients unchecked
"(in pantry)"; #this-week gets a "⏰ Use Soon" section; #nudges gets a 9am "use it or freeze
it" reminder for meat (and produce, if enabled in `config/shelf_life.py`) and a Monday check
of FDA recalls against what's in stock. If something scanned in Grocy looks like the same
thing as an existing pantry item (TJ's eggs vs. "Egg"), Rosie asks in #pantry whether to
merge them, so stock isn't split across two products.

## 📅 Schedule

| Command | What it does |
|---|---|
| `/task <request>` | Schedule a quick one-off task. `/task call vet` finds a free slot anywhere this week; `/task call vet thursday` finds a free slot that day; `/task call vet thursday at 5pm` skips the proposal and adds it straight to the calendar, still checking for a conflict first (nothing gets added if that slot's already taken). Also understands `today` and `next <day>` (e.g. `call vet next monday at 5pm` means the *following* Monday, not today even if today is Monday). A day that's already passed this week automatically rolls to its upcoming occurrence — it never books into the past. Proposals show Confirm / Pick Different Time buttons — only the person who ran the command can respond. |
| `/week` | Schedule up to 5 one-off tasks this week in one go — 5 separate text fields, each with autocomplete suggesting your real chore names as you type (you can still type anything). Proposes a free slot for each, each with its own Confirm / Pick Different Time buttons. |
| `/refresh_this_week` | Manually rebuild the single #this-week schedule embed (events across every configured calendar, deduplicated, chore status, this week's food plan) instead of waiting for the daily 6am refresh. |
| `/vacation` | Pause chores and cooking while you're both away: `leave:` and `back:` dates, `cancel:` to come home early, `photo:` for Rosie's holiday picture. See [chores](chores.md#vacation-mode-️). |

**Birthdays:** any calendar event with "birthday", "bday" or "b-day" in its name shows in a
🎂 line at the top of #this-week (only in weeks that have one) instead of in that day's list.
#nudges gets a heads-up a week ahead ("🎁 Mom's Birthday is a week from today. Time for a card
or a gift?") and a 🎂 message on the day, each sent once.
| `/open_tasks` | Lists every `/task`/`/week` task that was never marked done (privately, to you), most overdue first, each name linking to its original message so you can jump there and ✅ it. Shows when each was due and who booked it, and flags a deleted calendar event. A task whose Discord message was deleted can never be checked off, so it's dropped from the database (and the reply says which). The same happens live: deleting an unfinished task's message forgets the task, while completed tasks are kept for the weekly digest. |
| **Edit Task Time** (right-click a confirmation message → Apps) | Change an already-booked task's time, day, and/or duration in place, instead of undoing and rebooking it. |

Once a task is booked, its confirmation message gets a ✅ reaction pre-added — react to
it once you've actually done the task to mark it completed (anyone in the server can,
not just whoever booked it). This also prefixes the event's title on the calendar
itself with ✅, so it's visibly distinguished if you check Google Calendar directly.
The completion message shows the event's *current* date/time (re-fetched from Google
Calendar), so it stays accurate even if you'd manually rescheduled the task there
since it was originally booked.

Overdue/coming-up chores on #this-week (and the "Whose Turn?" list in `/chore_stats`,
and the `#nudges` reminder) get a "whose turn?" callout whenever one household member
has logged a chore's last 3+ completions in a row (only when `PERSONAL_NAME`/
`PARTNER_NAME` are both configured) — a nudge to keep chores from quietly settling
onto one person. If `PERSONAL_DISCORD_ID`/`PARTNER_DISCORD_ID` are also set, it's a
real @-mention that pings them; otherwise it just prints their name.

## ⚙️ Admin

| Command | What it does |
|---|---|
| `/check_setup` | One health check for everything that needs configuring, shown only to you: every configured tag against the recipe forum (mismatches or missing tags), whether the Google service account can reach each calendar, and every part of the pantry: Grocy (version, API key), the Trader Joe's barcode plugin (a real test lookup), the catalog's age, Rosie's pantry check, both backups, OurGroceries and the pantry channels. One broken area still shows the others. Try this first if something seems off. |
| `/check_recipes` | Compares every post in the recipe forum (archived ones too) with the database. Lists posts the database is missing (invisible to search, `/suggest_recipe`, `/review`, `/what_can_i_make`) and database recipes whose post was deleted. **Re-import** saves the missing ones: re-scraped from the original link when it still works (keeping any `/fix` rename and the post's status), otherwise rebuilt from the post's card and instructions. It also finds recipes whose review journal message was deleted from the post (the reviews stay saved) and **Rebuild** reposts it from them. **Forget** removes database recipes whose post was deleted (with their tags and reviews) - it backs the database up first and re-checks each post is really gone. **Label sources** gives recipes a site name (a YouTube link whose card said "the original recipe" now says **From YouTube**) and refreshes their cards, never overwriting a name someone chose; it also lists sites Rosie has no name for yet. Up to 25 per click for each button. |
| `/backup_now` | Manually back up the database right now instead of waiting for the automatic daily 3am backup. Keeps the most recent 14 backups in `data/backups/`, pruning older ones. |

---

For how each area works in more depth, see the guides listed in the main
[README](../README.md#documentation), and
[`services/grocery_list.py`](../services/grocery_list.py) /
[`docs/ourgroceries-api-notes.md`](ourgroceries-api-notes.md) for the OurGroceries
integration specifically.
