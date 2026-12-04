# Pantry (Grocy + Trader Joe's) 🥫

Optional pantry inventory, backed by a self-hosted [Grocy](https://grocy.info) that you
almost never have to open, with Rosie as the interface.

- **Getting things into the pantry:** items crossed off in OurGroceries become stock
  after a quick "did you actually buy these?" check (`/put_away`, also offered at 7pm).
  - **No product setup:** new pantry items are created from Rosie's copy of the Trader
    Joe's catalog, re-synced monthly, with photo, price, category and shelf life filled in.
- **Day-to-day updates:** plain-English messages in `#pantry` ("used 4 eggs, finished
  the milk") keep stock current, with no AI or token cost.
- **Recipes:** `/what_can_i_make` ranks recipes by what's in stock. `/review` → Made
  offers to use up the ingredients, and `/shopping_list` skips what you already have.
- **Alerts:** "Use soon" for meat on `#this-week` and in `#nudges`, plus a weekly FDA
  recall check against what's in stock.

Setup, configuration and moving servers: [`docs/grocy-setup.md`](grocy-setup.md).
Grocy itself (Docker compose, Trader Joe's barcode plugin, nightly backups) lives in
[`grocy/`](../grocy/README.md).
Commands: [`docs/commands.md`](commands.md#-pantry).
