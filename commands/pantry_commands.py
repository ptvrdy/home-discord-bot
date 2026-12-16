"""Pantry commands: Grocy inventory driven entirely from Discord.

- /put_away - turn items crossed off in OurGroceries into pantry stock
- #pantry channel (or /pantry) - plain-English updates: "used 4 eggs"
- /what_can_i_make - recipes ranked by what's in stock
- /pantry with nothing typed shows what's in stock; /pantry_fix, /sync_tj_catalog
- Background: monthly TJ's catalog sync (1st, 4am), evening "looks like you
  shopped" check (7pm), morning use-soon nudges (9am), weekly recall check.

Grocy is optional - without GROCY_URL/GROCY_API_KEY every command explains
what's missing and every background task quietly does nothing.
"""

import asyncio
import logging
import os
from datetime import datetime, time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config.discord_tags import DISCORD_TAGS
from config.stores import is_grocery_list, is_trader_joes, match_store, store_lists
from services.database import (
    forget_og_imported,
    get_all_recipes,
    get_imported_og_keys,
    get_vacations,
    get_new_tj_products,
    get_pantry_products,
    get_state,
    get_tj_catalog,
    record_og_imported,
    search_tj_products,
    set_state,
    upsert_tj_products,
)
from services.forum import HUMAN_TAGS
from services.google_calendar import HOUSEHOLD_TZ
from services.grocery_list import (
    _staple_rank,
    add_items,
    find_existing_locations,
    get_grocery_lists,
    get_list_items_with_status,
)
from services.grocy import Grocy, GrocyError, GrocyNotConfigured, grocy_configured
from services.ingredient_match import CONFIDENT_SCORE
from services.pantry import (
    PantryState,
    adopt_scanned_products,
    apply_action,
    backfill_missing_prices,
    ensure_setup,
    expiring_items,
    in_pantry_ingredients,
    learn,
    load_state,
    plan_put_away,
    put_away,
    recipe_consumption,
    group_restock_by_list,
    import_order,
    merge_duplicate,
    plan_order_import,
    plan_restock,
    store_id,
    store_names,
    preferred_list,
    publish_shelf_life_rules,
    relink_tj_item,
    sync_barcode_prices,
    this_week_pantry,
    RESTOCKED_STATE_KEY,
    SHELF_LIFE_RULES_STATE_KEY,
    THIS_WEEK_PANTRY_STATE_KEY,
    USE_SOON_DAYS,
)
from commands.schedule_commands import refresh_this_week
from services.pantry_embed import (
    autocomplete_order,
    build_sync_summary,
    build_what_can_i_make_embed,
    chunk_lines,
    format_expiring_lines,
    score_recipes,
)
from services.pantry_parser import ADD, CONSUME, CONSUME_ALL, FREEZE, PantryAction, parse_pantry_message
from services.backup import BACKUP_DIR
from services.order_import import clean_title, parse_order_text
from services.pantry_status import (
    FAIL,
    OFF,
    OK,
    UPKEEP_STATE_KEY,
    WARN,
    CATALOG_STALE_DAYS,
    UPKEEP_STALE_MINUTES,
    Check,
    age_label,
    backup_check,
    build_status_embed,
    grocy_backup_dir,
    parse_time,
)
from services.recalls import fetch_recent_recalls, format_recall_alert, match_recalls
from services.tj_catalog import barcodes_for_sku, fetch_catalog, store_code
from services.vacation import is_away

logger = logging.getLogger(__name__)

CATALOG_SYNC_TIME = time(4, 0, tzinfo=HOUSEHOLD_TZ)  # checked daily, runs on the 1st
SHOPPING_CHECK_TIME = time(19, 0, tzinfo=HOUSEHOLD_TZ)
EXPIRY_CHECK_TIME = time(9, 0, tzinfo=HOUSEHOLD_TZ)
RECALL_CHECK_TIME = time(10, 0, tzinfo=HOUSEHOLD_TZ)  # checked daily, runs Mondays
RECALL_CHECK_WEEKDAY = 0
ADOPT_SCANNED_MINUTES = 10

CATALOG_SYNCED_STATE_KEY = "tj_catalog_synced_at"
SHOPPING_NUDGE_STATE_KEY = "pantry_shopping_nudge_keys"
EXPIRY_NUDGED_STATE_KEY = "pantry_expiry_nudged"
RECALLS_SEEN_STATE_KEY = "pantry_recalls_seen"

PUT_AWAY_BUTTON_LIMIT = 23  # 25 components, minus Confirm and Cancel
EXPIRY_NUDGE_LIMIT = 5      # two buttons each, 5 rows max

NOT_CONFIGURED_MESSAGE = (
    "🥫 The pantry isn't set up yet — add `GROCY_URL` and `GROCY_API_KEY` to `.env` "
    "(see docs/grocy-setup.md)."
)

PANTRY_TAG_CHOICES = [
    app_commands.Choice(name=tag_info["discord_name"], value=tag_key)
    for tag_key, tag_info in DISCORD_TAGS.items()
    if tag_key not in HUMAN_TAGS
]


def _channel_id(name: str) -> int | None:
    value = os.getenv(name)
    return int(value) if value else None


async def store_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    """The grocery stores from config/stores.py, for /put_away and /restock."""
    return [
        app_commands.Choice(name=name, value=name)
        for name in store_lists()
        if current.lower() in name.lower()
    ][:25]


def _pantry_list_name() -> str | None:
    """The OurGroceries list "add to shopping list" buttons default to,
    e.g. "Trader Joe's". Unset = ask which list."""
    return os.getenv("PANTRY_LIST_NAME")


async def _undo_all(transaction_ids: list[str]) -> None:
    async with Grocy() as grocy:
        for transaction_id in reversed(transaction_ids):
            await grocy.undo_transaction(transaction_id)


async def refresh_this_week_if_stale(bot: commands.Bot) -> None:
    """Rebuild #this-week when its pantry sections (Use Soon, Cook This
    Week) no longer match the pantry - after a put-away, a #pantry message,
    a button, or (via the 10-minute pass) something bought by scanning in
    Grocy directly. A no-op when nothing changed, so it doesn't rebuild on
    every pantry action. Never raises: a stale #this-week isn't worth
    failing a reply over."""
    if not os.getenv("THIS_WEEK_CHANNEL_ID") or not grocy_configured():
        return
    try:
        async with Grocy() as grocy:
            current = await this_week_pantry(grocy, datetime.now(HOUSEHOLD_TZ).date())
        shown = get_state(THIS_WEEK_PANTRY_STATE_KEY)
        if shown is None and not (current.use_soon or current.cook):
            return  # never shown, and nothing to show
        if current.signature() == shown:
            return
        await refresh_this_week(bot)
    except Exception as error:
        logger.warning("Couldn't refresh #this-week after a pantry change: %s", error)


async def _claim(view: discord.ui.View, interaction: discord.Interaction) -> bool:
    """Make a confirm/undo button fire once. A quick double-tap would
    otherwise put everything away (or use it up) twice before the first
    click's response replaces the buttons."""
    if getattr(view, "claimed", False):
        await interaction.response.send_message("⏳ Already on it.", ephemeral=True)
        return False
    view.claimed = True
    return True


# --- shared buttons ---


class UndoPantryButton(discord.ui.Button):
    def __init__(self, transaction_ids: list[str], og_item_ids: list[str] | None = None):
        super().__init__(label="Undo", style=discord.ButtonStyle.danger)
        self.transaction_ids = transaction_ids
        self.og_item_ids = og_item_ids or []

    async def callback(self, interaction: discord.Interaction):
        if not await _claim(self.view, interaction):
            return
        await interaction.response.defer()
        try:
            await _undo_all(self.transaction_ids)
        except (GrocyError, GrocyNotConfigured) as error:
            self.view.claimed = False  # let them retry
            await interaction.followup.send(f"❌ I couldn't undo that: {error}", ephemeral=True)
            return
        # Put-away undo: offer these list items again next time.
        forget_og_imported(self.og_item_ids)
        await interaction.edit_original_response(content="↩️ Undone — the pantry is back the way it was.", view=None)
        await refresh_this_week_if_stale(interaction.client)


class AddToListButton(discord.ui.Button):
    """After something runs out: one tap to put it back on the shopping list."""

    def __init__(self, items: list[str]):
        label = f"🛒 Add {', '.join(items)} to the list"
        super().__init__(label=label[:80], style=discord.ButtonStyle.secondary)
        self.items = items

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            lists = await get_grocery_lists()
        except Exception as error:
            await interaction.followup.send(f"❌ I couldn't connect to OurGroceries: {error}", ephemeral=True)
            return

        target = preferred_list(lists, _pantry_list_name())
        if target is None:
            await interaction.followup.send(
                "Which list?", view=ChooseListView(self.items, lists), ephemeral=True
            )
            return

        try:
            await add_items(target["id"], self.items)
        except Exception as error:
            await interaction.followup.send(f"❌ I couldn't update OurGroceries: {error}", ephemeral=True)
            return
        self.disabled = True
        self.label = f"✅ Added to {target['name']}"[:80]
        await interaction.message.edit(view=self.view)
        await interaction.followup.send(f"🛒 Added {', '.join(self.items)} to **{target['name']}**.", ephemeral=True)


class ChooseListSelect(discord.ui.Select):
    def __init__(self, items: list[str], lists: list[dict]):
        super().__init__(
            placeholder="Which list?",
            options=[discord.SelectOption(label=entry["name"][:100], value=entry["id"]) for entry in lists[:25]],
        )
        self.items = items

    async def callback(self, interaction: discord.Interaction):
        list_id = self.values[0]
        list_name = next(option.label for option in self.options if option.value == list_id)
        await interaction.response.defer()
        try:
            await add_items(list_id, self.items)
        except Exception as error:
            await interaction.edit_original_response(content=f"❌ I couldn't update OurGroceries: {error}", view=None)
            return
        await interaction.edit_original_response(
            content=f"🛒 Added {', '.join(self.items)} to **{list_name}**.", view=None
        )


class ChooseListView(discord.ui.View):
    def __init__(self, items: list[str], lists: list[dict]):
        super().__init__(timeout=300)
        self.add_item(ChooseListSelect(items, lists))


class ResultView(discord.ui.View):
    def __init__(self, transaction_ids: list[str], ran_out: list[str] | None = None, og_item_ids: list[str] | None = None):
        super().__init__(timeout=900)
        if transaction_ids:
            self.add_item(UndoPantryButton(transaction_ids, og_item_ids))
        if ran_out:
            self.add_item(AddToListButton(ran_out))


# --- toggle lists (put-away, recipe consumption) ---


class ToggleButton(discord.ui.Button):
    """Same look and feel as the /shopping_list ingredient toggles."""

    def __init__(self, label_text: str, payload, checked: bool = True):
        self.label_text = label_text
        self.payload = payload
        self.checked = checked
        super().__init__(label=self._label(), style=self._style())

    def _label(self) -> str:
        return f"{'✅' if self.checked else '⬜'} {self.label_text}"[:80]

    def _style(self) -> discord.ButtonStyle:
        return discord.ButtonStyle.success if self.checked else discord.ButtonStyle.secondary

    async def callback(self, interaction: discord.Interaction):
        self.checked = not self.checked
        self.style = self._style()
        self.label = self._label()
        await interaction.response.edit_message(view=self.view)


class CancelButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Cancel", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.edit_message(content="Cancelled — nothing changed.", view=None)


def _checked_payloads(view: discord.ui.View) -> list:
    return [child.payload for child in view.children if isinstance(child, ToggleButton) and child.checked]


class ConfirmPutAwayButton(discord.ui.Button):
    def __init__(self, list_id: str, store: str | None = None):
        super().__init__(label="Put Away", style=discord.ButtonStyle.primary)
        self.list_id = list_id
        self.store = store  # the OurGroceries list's name = the Grocy store

    async def callback(self, interaction: discord.Interaction):
        if not await _claim(self.view, interaction):
            return
        chosen = _checked_payloads(self.view)
        unchosen = [
            child.payload for child in self.view.children if isinstance(child, ToggleButton) and not child.checked
        ]
        await interaction.response.defer()

        now = datetime.now(HOUSEHOLD_TZ)
        # Unchecked = "didn't actually buy it" - remember those too, so they
        # aren't offered again for this same cross-off.
        record_og_imported([(item.og_item_id, item.crossed_off_at) for item in unchosen], self.list_id, now)
        if not chosen:
            await interaction.edit_original_response(content="Nothing selected — nothing put away.", view=None)
            return

        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
                result = await put_away(grocy, state, chosen, interaction.user.display_name, store=self.store)
        except (GrocyError, GrocyNotConfigured) as error:
            await interaction.edit_original_response(content=f"❌ I couldn't reach the pantry: {error}", view=None)
            return

        # Only what actually made it into stock counts as put away; anything
        # that failed is offered again next /put_away.
        record_og_imported([(item.og_item_id, item.crossed_off_at) for item in result.done], self.list_id, now)
        await interaction.edit_original_response(
            content="🧺 Put away:\n" + "\n".join(result.lines),
            view=ResultView(result.transactions, og_item_ids=[item.og_item_id for item in result.done]),
        )
        await refresh_this_week_if_stale(interaction.client)


class PutAwayView(discord.ui.View):
    def __init__(self, items: list, list_id: str, store: str | None = None):
        super().__init__(timeout=900)
        for item in items[:PUT_AWAY_BUTTON_LIMIT]:
            self.add_item(ToggleButton(item.label(), item))
        self.add_item(ConfirmPutAwayButton(list_id, store))
        self.add_item(CancelButton())


# --- imported delivery orders (Shipt / Target) ---

ORDER_PASTE_LIMIT = 4000  # Discord's cap on a modal text box
ORDER_FILE_LIMIT = 200_000


class ConfirmOrderButton(discord.ui.Button):
    def __init__(self, store: str):
        super().__init__(label="Add to Pantry", style=discord.ButtonStyle.primary)
        self.store = store

    async def callback(self, interaction: discord.Interaction):
        if not await _claim(self.view, interaction):
            return
        chosen = _checked_payloads(self.view)
        if not chosen:
            await interaction.response.edit_message(content="Nothing selected — nothing added.", view=None)
            return
        await interaction.response.defer()
        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
                result = await import_order(grocy, state, chosen, self.store, interaction.user.display_name)
        except (GrocyError, GrocyNotConfigured) as error:
            await interaction.edit_original_response(content=f"❌ I couldn't reach the pantry: {error}", view=None)
            return
        chunks = chunk_lines([f"🧾 Added from **{self.store}**:"] + result.lines)
        await interaction.edit_original_response(content=chunks[0], view=ResultView(result.transactions))
        for chunk in chunks[1:]:
            await interaction.followup.send(chunk, ephemeral=True)
        await refresh_this_week_if_stale(interaction.client)


class OrderImportView(discord.ui.View):
    def __init__(self, lines: list, store: str):
        super().__init__(timeout=1800)
        for line in lines[:PUT_AWAY_BUTTON_LIMIT]:
            # Items that weren't picked (no price in the order) start unchecked.
            self.add_item(ToggleButton(line.label(), line, checked=line.item.received))
        self.add_item(ConfirmOrderButton(store))
        self.add_item(CancelButton())


class OrderPasteModal(discord.ui.Modal, title="Import a grocery order"):
    def __init__(self, store: str):
        super().__init__()
        self.store = store
        self.order = discord.ui.TextInput(
            label="Paste the order (names, prices, Qty)",
            style=discord.TextStyle.paragraph,
            placeholder="Chobani Plain Nonfat Greek Yogurt - 32oz\n$6.59 unit price\nQty 1\n...",
            max_length=ORDER_PASTE_LIMIT,
        )
        self.add_item(self.order)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await send_order_import(interaction, self.order.value, self.store)


async def send_order_import(interaction: discord.Interaction, text: str, store: str) -> None:
    """Parse a pasted order and send the checklist(s). Expects a deferred interaction."""
    items = parse_order_text(text)
    if not items:
        await interaction.followup.send(
            "🤔 I couldn't find any items. I'm looking for each item's name, then a line like "
            "`$4.99 unit price`, then `Qty 1` — the way Shipt/Target order pages list them.",
            ephemeral=True,
        )
        return
    try:
        async with Grocy() as grocy:
            state = await load_state(grocy)
    except (GrocyError, GrocyNotConfigured) as error:
        await interaction.followup.send(f"❌ I couldn't reach the pantry: {error}", ephemeral=True)
        return

    lines = plan_order_import(items, state)
    header = [
        f"🧾 **{len(items)} items** from **{store}** — uncheck anything that didn't arrive, then **Add to Pantry**. "
        "Prices are what you paid; quantities are from the order."
    ]
    replaced = [item for item in items if item.replaced]
    if replaced:
        header.append("Substitutions:")
        header += [f"• got **{item.title}** instead of {clean_title(item.replaced)}" for item in replaced]
    for chunk in chunk_lines(header):
        await interaction.followup.send(chunk, ephemeral=True)

    batches = [lines[start:start + PUT_AWAY_BUTTON_LIMIT] for start in range(0, len(lines), PUT_AWAY_BUTTON_LIMIT)]
    for number, batch in enumerate(batches, start=1):
        note = f"Part {number} of {len(batches)}:" if len(batches) > 1 else "Items:"
        await interaction.followup.send(note, view=OrderImportView(batch, store), ephemeral=True)


async def order_store_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    names = ["Target"] + [name for name in store_lists() if name != "Target"]
    return [app_commands.Choice(name=name, value=name) for name in names if current.lower() in name.lower()][:25]


class ConfirmConsumeButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Use Up Selected", style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction):
        if not await _claim(self.view, interaction):
            return
        chosen = _checked_payloads(self.view)
        if not chosen:
            await interaction.response.edit_message(content="Nothing selected — pantry unchanged.", view=None)
            return
        await interaction.response.defer()

        lines, transactions, ran_out = [], [], []
        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
                for row in chosen:
                    # One failure shouldn't hide (or lose the undo for) the rest.
                    try:
                        result = await apply_action(
                            grocy, state, PantryAction(CONSUME, row["ingredient"], row["amount"]), row["product"]
                        )
                    except GrocyError as error:
                        lines.append(f"❌ {row['product']['name']}: {error}")
                        continue
                    lines.append(result.line)
                    if result.transaction_id:
                        transactions.append(result.transaction_id)
                    if result.ran_out:
                        ran_out.append(result.ran_out)
        except (GrocyError, GrocyNotConfigured) as error:
            await interaction.edit_original_response(content=f"❌ I couldn't reach the pantry: {error}", view=None)
            return

        await interaction.edit_original_response(
            content="\n".join(lines), view=ResultView(transactions, ran_out)
        )
        await refresh_this_week_if_stale(interaction.client)


class RecipeConsumeView(discord.ui.View):
    def __init__(self, rows: list[dict]):
        super().__init__(timeout=900)
        for row in rows[:PUT_AWAY_BUTTON_LIMIT]:
            # Staples start unchecked: a pinch of salt isn't worth a package.
            checked = _staple_rank(row["ingredient"]) is None
            amount = f"{row['amount']:g}× " if row["amount"] != 1 else ""
            self.add_item(ToggleButton(f"{amount}{row['product']['name']}", row, checked))
        self.add_item(ConfirmConsumeButton())
        self.add_item(CancelButton())


async def offer_recipe_consumption(interaction: discord.Interaction, ingredients: list[str]) -> None:
    """Called after /review logs a "Made" entry: offer to deduct the
    recipe's in-stock ingredients. Silent if the pantry isn't set up or
    nothing matches - this is a bonus, never an error."""
    if not grocy_configured():
        return
    try:
        async with Grocy() as grocy:
            state = await load_state(grocy)
    except GrocyError as error:
        logger.warning("Skipping recipe consumption offer: %s", error)
        return

    rows = recipe_consumption(ingredients, state)
    if not rows:
        return
    await interaction.followup.send(
        "🥫 Use up what went into it? Uncheck anything you didn't use:",
        view=RecipeConsumeView(rows),
        ephemeral=True,
    )


async def in_pantry_locations(ingredients: list[str]) -> dict[str, str]:
    """For /shopping_list: {ingredient_lower: "in pantry"} for ingredients
    already in stock, merged into the existing "already on a list" check so
    those start unchecked. Empty (never an error) if Grocy isn't reachable."""
    if not grocy_configured():
        return {}
    try:
        async with Grocy() as grocy:
            state = await load_state(grocy)
    except GrocyError as error:
        logger.warning("Skipping pantry check for shopping list: %s", error)
        return {}
    return {ingredient: "in pantry" for ingredient in in_pantry_ingredients(ingredients, state)}


# --- plain-English: ambiguous matches ---


class ChooseProductButton(discord.ui.Button):
    def __init__(self, action: PantryAction, product: dict | None, label: str):
        super().__init__(label=label[:80], style=discord.ButtonStyle.secondary if product else discord.ButtonStyle.primary)
        self.action = action
        self.product = product

    async def callback(self, interaction: discord.Interaction):
        if not await _claim(self.view, interaction):
            return
        await interaction.response.defer()
        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
                if self.product:
                    learn(self.action.item, self.product["id"], interaction.user.display_name)
                result = await apply_action(grocy, state, self.action, self.product, interaction.user.display_name)
        except (GrocyError, GrocyNotConfigured) as error:
            await interaction.edit_original_response(content=f"❌ I couldn't update the pantry: {error}", view=None)
            return
        await interaction.edit_original_response(
            content=result.line,
            view=ResultView([result.transaction_id] if result.transaction_id else [], [result.ran_out] if result.ran_out else None),
        )
        await refresh_this_week_if_stale(interaction.client)


class ChooseProductView(discord.ui.View):
    def __init__(self, action: PantryAction, candidates: list[dict]):
        super().__init__(timeout=900)
        for product in candidates[:3]:
            self.add_item(ChooseProductButton(action, product, product["name"]))
        if action.kind == ADD:
            self.add_item(ChooseProductButton(action, None, f"➕ New: {action.item}"))
        self.add_item(CancelButton())


async def handle_pantry_text(text: str, user_name: str) -> list[tuple[str, discord.ui.View | None]]:
    """Run a plain-English pantry message. Returns the replies to send:
    one combined summary (with Undo / add-to-list), plus one "did you
    mean?" prompt per ambiguous item."""
    parsed = parse_pantry_message(text)
    if not parsed.actions:
        return [(
            "🤔 I didn't catch that. Try things like *used 4 eggs*, *finished the milk*, "
            "*bought bananas*, *the spinach went bad*, or *froze the chicken*.",
            None,
        )]

    replies: list[tuple[str, discord.ui.View | None]] = []
    lines, transactions, ran_out = [], [], []
    async with Grocy() as grocy:
        await ensure_setup(grocy)
        state: PantryState = await load_state(grocy)
        for action in parsed.actions:
            match = state.match(action.item)
            confident = match is not None and match.score >= CONFIDENT_SCORE
            if not confident and action.kind != ADD and not state.candidates(action.item):
                lines.append(f"❓ I don't have **{action.item}** in the pantry.")
                continue
            if not confident and (action.kind != ADD or state.candidates(action.item)):
                candidates = [candidate.item for candidate in state.candidates(action.item)]
                replies.append((f"Which one did you mean by **{action.item}**?", ChooseProductView(action, candidates)))
                continue

            product = match.item if confident else None
            try:
                result = await apply_action(grocy, state, action, product, user_name)
            except GrocyError as error:
                lines.append(f"❌ {action.item}: {error}")
                continue
            if product is not None:
                learn(action.item, product["id"], user_name)
            lines.append(result.line)
            if result.transaction_id:
                transactions.append(result.transaction_id)
            if result.ran_out:
                ran_out.append(result.ran_out)

    if parsed.unparsed:
        lines.append(f"_(skipped: {'; '.join(parsed.unparsed)})_")
    if lines:
        replies.insert(0, ("\n".join(lines), ResultView(transactions, ran_out) if transactions or ran_out else None))
    return replies


# --- expiry nudges ---


# The 9am expiry nudge and 7pm put-away nudge sit in #nudges for hours, so
# their buttons are DynamicItems: everything they need is in the custom_id,
# and they keep working after Rosie restarts (e.g. a git pull + restart).

EXPIRY_KINDS = {"freeze": FREEZE, "used": CONSUME_ALL}


class ExpiryActionButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pantry:expiry:(?P<kind>freeze|used):(?P<product_id>\d+)",
):
    def __init__(self, kind: str, product_id: int, name: str = "", row: int | None = None):
        label = f"🧊 Froze {name}" if kind == "freeze" else f"✅ Used {name}"
        super().__init__(
            discord.ui.Button(
                label=label[:80],
                style=discord.ButtonStyle.primary if kind == "freeze" else discord.ButtonStyle.success,
                custom_id=f"pantry:expiry:{kind}:{product_id}",
                row=row,
            )
        )
        self.kind = kind
        self.product_id = product_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(match["kind"], int(match["product_id"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
                product = state.product(self.product_id)
                action = PantryAction(EXPIRY_KINDS[self.kind], product["name"] if product else "that")
                result = await apply_action(grocy, state, action, product)
        except (GrocyError, GrocyNotConfigured) as error:
            await interaction.followup.send(f"❌ I couldn't update the pantry: {error}", ephemeral=True)
            return

        # Grey out both of this product's buttons; rebuilt from the message
        # itself since after a restart there's no in-memory view to edit.
        view = discord.ui.View.from_message(interaction.message, timeout=None)
        for child in view.children:
            if getattr(child, "custom_id", "").endswith(f":{self.product_id}"):
                child.disabled = True
        await interaction.message.edit(view=view)
        await interaction.followup.send(f"{result.line} (by {interaction.user.display_name})")
        await refresh_this_week_if_stale(interaction.client)


class MergeButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pantry:merge:(?P<action>yes|no):(?P<remove_id>\d+):(?P<keep_id>\d+)",
):
    """"Is this scanned product the same as one already in the pantry?"
    Restart-proof like the expiry buttons: the IDs live in the custom_id."""

    def __init__(self, action: str, remove_id: int, keep_id: int, keep_name: str = ""):
        label = f"🔀 Merge into {keep_name}" if action == "yes" else "Keep separate"
        super().__init__(
            discord.ui.Button(
                label=label[:80],
                style=discord.ButtonStyle.primary if action == "yes" else discord.ButtonStyle.secondary,
                custom_id=f"pantry:merge:{action}:{remove_id}:{keep_id}",
            )
        )
        self.action = action
        self.remove_id = remove_id
        self.keep_id = keep_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(match["action"], int(match["remove_id"]), int(match["keep_id"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            async with Grocy() as grocy:
                names = {int(row["id"]): row["name"] for row in await grocy.get_objects("products")}
                remove_name, keep_name = names.get(self.remove_id), names.get(self.keep_id)
                if remove_name is None or keep_name is None:
                    await interaction.edit_original_response(
                        content="ℹ️ One of those products is already gone — nothing to merge.", view=None
                    )
                    return
                if self.action == "yes":
                    await merge_duplicate(grocy, self.remove_id, self.keep_id)
        except (GrocyError, GrocyNotConfigured) as error:
            await interaction.followup.send(f"❌ I couldn't merge those: {error}", ephemeral=True)
            return

        who = interaction.user.display_name
        if self.action == "yes":
            content = (
                f"🔀 Merged **{remove_name}** into **{keep_name}** (by {who}) — its stock moved over, "
                f"and scanning that package adds to {keep_name} from now on."
            )
        else:
            content = f"👍 Keeping **{remove_name}** separate from **{keep_name}** (by {who})."
        await interaction.edit_original_response(content=content, view=None)
        if self.action == "yes":
            await refresh_this_week_if_stale(interaction.client)


class MergeView(discord.ui.View):
    def __init__(self, suggestion: dict):
        super().__init__(timeout=None)
        self.add_item(MergeButton("yes", suggestion["remove_id"], suggestion["keep_id"], suggestion["keep_name"]))
        self.add_item(MergeButton("no", suggestion["remove_id"], suggestion["keep_id"]))


def merge_prompt(suggestion: dict) -> str:
    return (
        f"🔀 You scanned **{suggestion['remove_name']}** — is that the same thing as **{suggestion['keep_name']}** "
        f"in the pantry? Merging moves its stock and barcode onto {suggestion['keep_name']}, "
        "so the two don't get counted separately."
    )


class ExpiryNudgeView(discord.ui.View):
    def __init__(self, items: list[dict]):
        super().__init__(timeout=None)
        for row, item in enumerate(items[:EXPIRY_NUDGE_LIMIT]):
            self.add_item(ExpiryActionButton("freeze", item["product_id"], item["name"], row=row))
            self.add_item(ExpiryActionButton("used", item["product_id"], item["name"], row=row))


# --- the cog ---


class Pantry(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.pantry_channel_id = _channel_id("PANTRY_CHANNEL_ID")
        self.nudges_channel_id = _channel_id("NUDGES_CHANNEL_ID")
        publish_shelf_life_rules()  # for Grocy's TJ's barcode plugin
        self.catalog_sync_task.start()
        self.shopping_check_task.start()
        self.expiry_check_task.start()
        self.recall_check_task.start()
        self.adopt_scanned_task.start()

    def cog_unload(self):
        self.catalog_sync_task.cancel()
        self.shopping_check_task.cancel()
        self.expiry_check_task.cancel()
        self.recall_check_task.cancel()
        self.adopt_scanned_task.cancel()

    # --- products scanned straight into Grocy ---

    @tasks.loop(minutes=ADOPT_SCANNED_MINUTES)
    async def adopt_scanned_task(self):
        """Pantry upkeep every 10 minutes - mostly for things done in Grocy's
        own app rather than through Rosie. Grocy calls are local, so a short
        interval is fine; OurGroceries is only touched when something newly
        runs low.

        1. Link products created by scanning to TJ's (photo, price, shelf
           life) and ask about any that look like a duplicate
        2. Fill in TJ's price on purchases saved without one
        3. Add anything that dropped below its /restock minimum to the list
        4. Rebuild #this-week if its Use Soon section is out of date"""
        if not grocy_configured():
            return
        try:
            async with Grocy() as grocy:
                adoption = await adopt_scanned_products(grocy)
                filled = await backfill_missing_prices(grocy)
        except GrocyError as error:
            logger.warning("Pantry upkeep failed: %s", error)
            return
        if adoption.adopted:
            logger.info("Linked scanned products to Trader Joe's: %s", ", ".join(adoption.adopted))
        if filled:
            logger.info("Filled in TJ's price on %d purchase(s) saved without one", filled)

        channel = self._pantry_channel()
        for suggestion in adoption.merge_suggestions:
            if channel:
                await channel.send(merge_prompt(suggestion), view=MergeView(suggestion))

        await self.restock_low_items()
        await refresh_this_week_if_stale(self.bot)
        set_state(UPKEEP_STATE_KEY, datetime.now(HOUSEHOLD_TZ).isoformat())

    # --- /check_setup's pantry section ---

    async def _status_checks(self) -> tuple[list[Check], str | None]:
        now = datetime.now(HOUSEHOLD_TZ).replace(tzinfo=None)
        checks: list[Check] = []
        numbers = None

        # Grocy itself - everything else in the pantry depends on it.
        if not grocy_configured():
            checks.append(Check("Grocy", OFF, "not set up (`GROCY_URL` / `GROCY_API_KEY`)"))
        else:
            try:
                async with Grocy() as grocy:
                    info = await grocy.system_info()
                    version = (info.get("grocy_version") or {}).get("Version", "?")
                    state = await load_state(grocy)  # also proves the API key works
                    checks.append(Check("Grocy", OK, f"version {version}, API key works"))
                    checks.append(await self._plugin_check(grocy))
                    volatile = await grocy.get_volatile_stock(due_soon_days=USE_SOON_DAYS)
                    products = await grocy.get_objects("products")
            except (GrocyError, GrocyNotConfigured) as error:
                checks.append(Check("Grocy", FAIL, str(error)))
                state = None
            if state is not None:
                watched = sum(1 for row in products if float(row.get("min_stock_amount") or 0) > 0)
                in_stock = sum(1 for product in state.products if state.amount(product["id"]) > 0)
                linked = sum(1 for row in get_pantry_products() if row["tj_sku"])
                numbers = (
                    f"{len(state.products)} products · {in_stock} in stock · {linked} linked to TJ's · "
                    f"{watched} on /restock · {len(expiring_items(volatile))} to use soon"
                )

        # The TJ's catalog and the rules the barcode plugin reads.
        catalog = get_tj_catalog()
        synced = parse_time(get_state(CATALOG_SYNCED_STATE_KEY))
        if not catalog:
            checks.append(Check("TJ's catalog", WARN, "empty — run `/sync_tj_catalog`"))
        else:
            stale = synced is None or (now - synced).days > CATALOG_STALE_DAYS
            checks.append(Check(
                "TJ's catalog", WARN if stale else OK,
                f"{len(catalog):,} items, store {store_code()}, synced {age_label(synced, now)}",
            ))
        checks.append(Check(
            "Shelf-life rules", OK if get_state(SHELF_LIFE_RULES_STATE_KEY) else WARN,
            "shared with the barcode plugin" if get_state(SHELF_LIFE_RULES_STATE_KEY) else "not shared yet — restart Rosie",
        ))

        # The 10-minute pass (links scans, fills prices, restocks, #this-week).
        if grocy_configured():
            upkeep = parse_time(get_state(UPKEEP_STATE_KEY))
            stale = upkeep is None or (now - upkeep).total_seconds() > UPKEEP_STALE_MINUTES * 60
            checks.append(Check("10-minute pantry check", WARN if stale else OK, f"last ran {age_label(upkeep, now)}"))

        # Backups: Rosie's (her own folder) and Grocy's (the backup container's).
        checks.append(backup_check("Rosie's backups", BACKUP_DIR, "*.db", now))
        if grocy_configured():
            checks.append(backup_check("Grocy's backups", grocy_backup_dir(), "grocy_*", now))

        # OurGroceries - put-away, restock, and "add to list" all need it.
        if not (os.getenv("OURGROCERIES_USERNAME") and os.getenv("OURGROCERIES_PASSWORD")):
            checks.append(Check("OurGroceries", OFF, "not set up"))
        else:
            try:
                lists = await get_grocery_lists()
                target = preferred_list(lists, _pantry_list_name())
                if target is None:
                    checks.append(Check(
                        "OurGroceries", WARN,
                        f"{len(lists)} lists, but no `PANTRY_LIST_NAME` list to restock to"
                        + (f" (looked for \"{_pantry_list_name()}\")" if _pantry_list_name() else ""),
                    ))
                else:
                    checks.append(Check("OurGroceries", OK, f"{len(lists)} lists, restocks go to **{target['name']}**"))
            except Exception as error:
                checks.append(Check("OurGroceries", FAIL, f"couldn't connect: {error}"))

        # Channels pantry messages go to.
        missing = [
            name for name, channel_id in (
                ("#pantry", self.pantry_channel_id),
                ("#nudges", self.nudges_channel_id),
                ("#this-week", _channel_id("THIS_WEEK_CHANNEL_ID")),
            )
            if channel_id is None or not isinstance(self.bot.get_channel(channel_id), discord.abc.Messageable)
        ]
        checks.append(Check(
            "Channels", OK if not missing else WARN,
            "#pantry, #nudges, #this-week all set" if not missing else f"not set or not visible: {', '.join(missing)}",
        ))
        return checks, numbers

    async def _plugin_check(self, grocy: Grocy) -> Check:
        """Is Grocy's Trader Joe's barcode plugin on, and can it read Rosie's
        catalog? Looks up a real TJ's barcode (add=false, so nothing is
        created) from a section that already exists in Grocy."""
        config = await grocy.system_config()
        plugin = config.get("STOCK_BARCODE_LOOKUP_PLUGIN")
        if plugin != "TraderJoesBarcodeLookupPlugin":
            return Check("Barcode plugin", WARN, f"Grocy is using `{plugin}`, not the Trader Joe's one")

        groups = {row["name"] for row in await grocy.get_objects("product_groups")}
        sample = next((row for row in get_tj_catalog() if row.get("category") in groups), None)
        if sample is None:
            return Check("Barcode plugin", OK, "on (full check runs once the pantry has a TJ's item)")
        result = await grocy.external_barcode_lookup(barcodes_for_sku(sample["sku"])[0])
        if result and result.get("name") == sample["name"]:
            return Check("Barcode plugin", OK, "on, and reading Rosie's catalog")
        return Check(
            "Barcode plugin", WARN,
            "on, but can't read Rosie's catalog — check `ROSIE_DATA_DIR` / `ROSIE_DB_FILE` in grocy/.env",
        )

    async def status_embed(self) -> discord.Embed:
        """/check_setup's pantry section: is every part of the pantry working?"""
        checks, numbers = await self._status_checks()
        return build_status_embed(checks, numbers)

    @adopt_scanned_task.before_loop
    async def before_adopt_scanned(self):
        await self.bot.wait_until_ready()

    def _nudges_channel(self) -> discord.abc.Messageable | None:
        if self.nudges_channel_id is None:
            return None
        channel = self.bot.get_channel(self.nudges_channel_id)
        return channel if isinstance(channel, discord.abc.Messageable) else None

    def _pantry_channel(self) -> discord.abc.Messageable | None:
        """#pantry if configured, otherwise #nudges - where pantry questions
        and notes (merges, restocks) go."""
        if self.pantry_channel_id is not None:
            channel = self.bot.get_channel(self.pantry_channel_id)
            if isinstance(channel, discord.abc.Messageable):
                return channel
        return self._nudges_channel()

    # --- auto-restock ---

    async def restock_low_items(self) -> None:
        """Add anything that just dropped below its /restock minimum to the
        shopping list - its usual store's list if it has one (e.g. milk ->
        Farmers Market), otherwise PANTRY_LIST_NAME - once per dip,
        skipping what's already on a list. Posts a short note. Never raises."""
        try:
            async with Grocy() as grocy:
                volatile = await grocy.get_volatile_stock(due_soon_days=USE_SOON_DAYS)
                products = {int(row["id"]): row for row in await grocy.get_objects("products")}
                stores = await store_names(grocy)
        except GrocyError as error:
            logger.warning("Restock check failed: %s", error)
            return

        already = {int(value) for value in (get_state(RESTOCKED_STATE_KEY) or "").split(",") if value}
        new, below = plan_restock(volatile.get("missing_products") or [], already)
        if not new:
            set_state(RESTOCKED_STATE_KEY, ",".join(str(product_id) for product_id in sorted(below)))
            return

        usual_store = {
            int(row["id"]): stores.get(int(products[int(row["id"])].get("shopping_location_id") or 0))
            for row in new if int(row["id"]) in products
        }
        channel = self._pantry_channel()
        try:
            lists = await get_grocery_lists()
            by_list, no_list = group_restock_by_list(new, usual_store, lists, _pantry_list_name())
            names = [row["name"] for row in new]
            on_a_list = await find_existing_locations(names)
            lines = []
            for target, list_names in by_list:
                to_add = [name for name in list_names if name.strip().lower() not in on_a_list]
                if to_add:
                    await add_items(target["id"], to_add)
                    lines.append(f"🛒 Running low — added to **{target['name']}**:")
                    lines += [f"• **{name}**" for name in to_add]
            skipped = [name for name in names if name.strip().lower() in on_a_list]
            if skipped:
                lines.append("📉 Also low, but already on a list:")
                lines += [f"• {name}" for name in skipped]
            no_list = [name for name in no_list if name.strip().lower() not in on_a_list]
            if no_list:
                lines.append("📉 Running low (no list set for these):")
                lines += [f"• **{name}**" for name in no_list]
            if channel and lines:
                chunks = chunk_lines(lines)
                for index, chunk in enumerate(chunks):
                    # The last message gets an "add to list" button for anything without a list.
                    view = ResultView([], no_list) if no_list and index == len(chunks) - 1 else None
                    if view:
                        await channel.send(chunk, view=view)
                    else:
                        await channel.send(chunk)
        except Exception as error:
            # Leave the remembered set alone, so this dip is retried next pass.
            logger.warning("Couldn't add low items to OurGroceries: %s", error)
            return
        set_state(RESTOCKED_STATE_KEY, ",".join(str(product_id) for product_id in sorted(below)))

    async def _grocy_product_autocomplete(self, interaction: discord.Interaction, current: str):
        if not grocy_configured():
            return []
        try:
            async with Grocy() as grocy:
                products = await grocy.get_objects("products")
        except GrocyError:
            return []
        active = [row for row in products if str(row.get("active", 1)) != "0"]
        return [
            app_commands.Choice(name=row["name"][:100], value=str(row["id"]))
            for row in autocomplete_order(active, current)
        ]

    @app_commands.command(name="restock", description="Auto-add an item to the shopping list when it runs low")
    @app_commands.describe(
        product="Pantry item (leave empty to see everything Rosie restocks)",
        minimum="Add it to the list when you have fewer than this; 0 turns it off",
        store="Which store's list it goes on (default: your usual list)",
    )
    @app_commands.autocomplete(product=_grocy_product_autocomplete, store=store_autocomplete)
    async def restock(
        self,
        interaction: discord.Interaction,
        product: str | None = None,
        minimum: app_commands.Range[int, 0, 99] | None = None,
        store: str | None = None,
    ):
        if not grocy_configured():
            await interaction.response.send_message(NOT_CONFIGURED_MESSAGE, ephemeral=True)
            return
        store_name = match_store(store) if store else None
        if store and store_name is None:
            await interaction.response.send_message(
                f"❌ \"{store}\" isn't one of the grocery stores ({', '.join(store_lists())}).", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with Grocy() as grocy:
                products = {str(row["id"]): row for row in await grocy.get_objects("products")}
                state = await load_state(grocy)
                stores = await store_names(grocy)
                if product is None:
                    watched = sorted(
                        (row for row in products.values() if float(row.get("min_stock_amount") or 0) > 0),
                        key=lambda row: row["name"].lower(),
                    )
                    if not watched:
                        await interaction.followup.send(
                            "Nothing's set to restock yet. Try `/restock product: Egg minimum: 4`.", ephemeral=True
                        )
                        return
                    default_list = _pantry_list_name() or "your list"
                    lines = [
                        f"• **{row['name']}** — below {float(row['min_stock_amount']):g} "
                        f"(have {state.amount(int(row['id'])):g}) → "
                        f"{stores.get(int(row.get('shopping_location_id') or 0)) or default_list}"
                        for row in watched
                    ]
                    for chunk in chunk_lines([f"🔁 Rosie restocks {len(watched)} item(s):"] + lines):
                        await interaction.followup.send(chunk, ephemeral=True)
                    return

                row = products.get(product)
                if row is None:
                    await interaction.followup.send("❌ Pick a pantry item from the suggestions.", ephemeral=True)
                    return
                if minimum is None and store_name is None:
                    current = float(row.get("min_stock_amount") or 0)
                    status = f"restocked below {current:g}" if current else "not restocked automatically"
                    usual = stores.get(int(row.get("shopping_location_id") or 0))
                    if usual:
                        status += f", from **{usual}**"
                    await interaction.followup.send(f"**{row['name']}** is {status}.", ephemeral=True)
                    return
                update = {}
                if minimum is not None:
                    update["min_stock_amount"] = minimum
                if store_name is not None:
                    update["shopping_location_id"] = await store_id(grocy, store_name)
                await grocy.update_object("products", int(row["id"]), update)
                usual = store_name or stores.get(int(row.get("shopping_location_id") or 0))
        except GrocyError as error:
            await interaction.followup.send(f"❌ I couldn't update the pantry: {error}", ephemeral=True)
            return

        have = state.amount(int(row["id"]))
        minimum = minimum if minimum is not None else int(float(row.get("min_stock_amount") or 0))
        if minimum == 0:
            message = f"✅ **{row['name']}** won't be added to the list automatically"
            message += f" (its usual store is now **{usual}**)." if store_name else " anymore."
        else:
            list_name = usual or _pantry_list_name() or "your shopping list"
            message = (
                f"✅ Rosie will add **{row['name']}** to **{list_name}** when you're down to fewer than "
                f"{minimum} (you have {have:g})."
            )
            if have < minimum:
                message += " That's now — it'll be added within 10 minutes."
        await interaction.followup.send(message, ephemeral=True)

    # --- catalog sync ---

    async def run_catalog_sync(self) -> str:
        rows = await fetch_catalog()
        if not rows:
            raise RuntimeError("Trader Joe's returned an empty catalog - leaving the old one in place")
        now = datetime.now(HOUSEHOLD_TZ)
        stats = upsert_tj_products(rows, now)
        set_state(CATALOG_SYNCED_STATE_KEY, now.isoformat())

        if grocy_configured():
            try:
                async with Grocy() as grocy:
                    await sync_barcode_prices(grocy)  # today's TJ's price on the Purchase page
            except GrocyError as error:
                logger.warning("Couldn't refresh pantry prices after the catalog sync: %s", error)

        pantry = get_pantry_products()
        bought_skus = {row["tj_sku"]: row["name"] for row in pantry if row["tj_sku"]}
        returned = [bought_skus[sku] for sku in stats["returned_skus"] if sku in bought_skus]
        return build_sync_summary(stats, len(rows), returned, get_new_tj_products(limit=8))

    @tasks.loop(time=CATALOG_SYNC_TIME)
    async def catalog_sync_task(self):
        # Monthly (the catalog churns), or the first 4am after a fresh install.
        if datetime.now(HOUSEHOLD_TZ).day != 1 and get_state(CATALOG_SYNCED_STATE_KEY):
            return
        try:
            summary = await self.run_catalog_sync()
        except Exception as error:
            logger.warning("Monthly TJ's catalog sync failed: %s", error)
            return
        channel = self._nudges_channel()
        if channel:
            await channel.send(summary)

    @catalog_sync_task.before_loop
    async def before_catalog_sync(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="sync_tj_catalog", description="Refresh Rosie's copy of the Trader Joe's product catalog now")
    async def sync_tj_catalog(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        try:
            summary = await self.run_catalog_sync()
        except Exception as error:
            await interaction.followup.send(f"❌ Catalog sync failed: {error}")
            return
        await interaction.followup.send(summary)

    # --- put-away ---

    async def _pending_put_away(self) -> tuple[list[dict], dict[str, str]]:
        """Crossed-off items not yet put away, from grocery-store lists only
        (config/stores.py - never CVS or Marshalls). Also forgets put-away
        records for items that are active again."""
        items = [item for item in await get_list_items_with_status() if is_grocery_list(item["list_name"])]
        forget_og_imported([item["item_id"] for item in items if not item["crossed_off"]])
        imported = get_imported_og_keys()
        pending = [
            item for item in items
            if item["crossed_off"] and (item["item_id"], item["crossed_off_at"]) not in imported
        ]
        list_names = {item["list_id"]: item["list_name"] for item in items}
        return pending, list_names

    async def send_put_away(self, interaction: discord.Interaction, list_name: str | None = None) -> None:
        """Shared by /put_away and the evening nudge's button. Expects the
        interaction to already be deferred."""
        if not grocy_configured():
            await interaction.followup.send(NOT_CONFIGURED_MESSAGE, ephemeral=True)
            return
        try:
            pending, list_names = await self._pending_put_away()
        except Exception as error:
            await interaction.followup.send(f"❌ I couldn't read OurGroceries: {error}", ephemeral=True)
            return

        if list_name:
            pending = [item for item in pending if item["list_name"].lower() == list_name.lower()]
        if not pending:
            await interaction.followup.send(
                "🧺 Nothing new to put away — cross things off in OurGroceries while you shop, then run this.",
                ephemeral=True,
            )
            return

        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
        except GrocyError as error:
            await interaction.followup.send(f"❌ I couldn't reach the pantry: {error}", ephemeral=True)
            return

        catalog = get_tj_catalog()
        by_list: dict[str, list[dict]] = {}
        for item in pending:
            by_list.setdefault(item["list_id"], []).append(item)

        for list_id, list_items in by_list.items():
            store = list_names[list_id]
            at_trader_joes = is_trader_joes(store)
            plan = plan_put_away(list_items, state, catalog, trader_joes=at_trader_joes)
            content = (
                f"🧺 Crossed off on **{store}** — uncheck anything you didn't actually buy, "
                "then **Put Away**:"
            )
            if len(plan) > PUT_AWAY_BUTTON_LIMIT:
                content += f"\n_(first {PUT_AWAY_BUTTON_LIMIT} of {len(plan)} — run /put_away again for the rest)_"
            if at_trader_joes and not catalog:
                content += "\n_(TJ's catalog isn't loaded yet — run /sync_tj_catalog for photos and prices.)_"
            await interaction.followup.send(content, view=PutAwayView(plan, list_id, store), ephemeral=True)

    @app_commands.command(name="put_away", description="Add what you crossed off in OurGroceries to the pantry")
    @app_commands.describe(list_name="Optional: only this store's list (default: every grocery list)")
    @app_commands.autocomplete(list_name=store_autocomplete)
    async def put_away_command(self, interaction: discord.Interaction, list_name: str | None = None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.send_put_away(interaction, list_name)

    @tasks.loop(time=SHOPPING_CHECK_TIME)
    async def shopping_check_task(self):
        """Once a day: if new things were crossed off, nudge to put them
        away. One OurGroceries read per list - nowhere near their limits."""
        channel = self._nudges_channel()
        if channel is None or not grocy_configured() or is_away(datetime.now(HOUSEHOLD_TZ).date(), get_vacations()):
            return
        try:
            pending, _ = await self._pending_put_away()
        except Exception as error:
            logger.warning("Evening shopping check failed: %s", error)
            return

        keys = sorted(f"{item['item_id']}:{item['crossed_off_at']}" for item in pending)
        if not keys or ",".join(keys) == get_state(SHOPPING_NUDGE_STATE_KEY):
            return  # nothing new since the last nudge
        set_state(SHOPPING_NUDGE_STATE_KEY, ",".join(keys))
        await channel.send(
            f"🛒 Looks like you shopped — **{len(pending)}** item(s) crossed off. Put them in the pantry?",
            view=PutAwayNudgeView(),
        )

    @shopping_check_task.before_loop
    async def before_shopping_check(self):
        await self.bot.wait_until_ready()

    # --- plain-English ---

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if (
            self.pantry_channel_id is None
            or message.channel.id != self.pantry_channel_id
            or message.author.bot
            or not message.content.strip()
        ):
            return
        if not grocy_configured():
            await message.reply(NOT_CONFIGURED_MESSAGE)
            return
        try:
            async with message.channel.typing():
                replies = await handle_pantry_text(message.content, message.author.display_name)
        except (GrocyError, GrocyNotConfigured) as error:
            await message.reply(f"❌ I couldn't update the pantry: {error}")
            return
        for content, view in replies:
            if view:
                await message.reply(content, view=view, mention_author=False)
            else:
                await message.reply(content, mention_author=False)
        await refresh_this_week_if_stale(self.bot)

    @app_commands.command(
        name="pantry",
        description="See what's in stock - or update it in plain English, e.g. 'used 4 eggs, finished the milk'",
    )
    @app_commands.describe(update="Optional: what happened - used, finished, bought, tossed, froze... Leave blank to see what's in stock")
    async def pantry_command(self, interaction: discord.Interaction, update: str | None = None):
        if not grocy_configured():
            await interaction.response.send_message(NOT_CONFIGURED_MESSAGE, ephemeral=True)
            return
        if not (update and update.strip()):
            await self.show_stock(interaction)
            return
        await interaction.response.defer(thinking=True)
        try:
            replies = await handle_pantry_text(update, interaction.user.display_name)
        except (GrocyError, GrocyNotConfigured) as error:
            await interaction.followup.send(f"❌ I couldn't update the pantry: {error}")
            return
        for content, view in replies:
            if view:
                await interaction.followup.send(content, view=view)
            else:
                await interaction.followup.send(content)
        await refresh_this_week_if_stale(self.bot)

    # --- what's in stock / what can I make ---

    @app_commands.command(name="import_order", description="Add a delivery order (Shipt/Target) to the pantry")
    @app_commands.describe(
        store="Where it's from (default: Target)",
        order_file="Optional: the order as a .txt file - for orders too long to paste (over 4,000 characters)",
    )
    @app_commands.autocomplete(store=order_store_autocomplete)
    async def import_order_command(
        self,
        interaction: discord.Interaction,
        store: str = "Target",
        order_file: discord.Attachment | None = None,
    ):
        if not grocy_configured():
            await interaction.response.send_message(NOT_CONFIGURED_MESSAGE, ephemeral=True)
            return
        store = match_store(store) or store.strip() or "Target"
        if order_file is None:
            await interaction.response.send_modal(OrderPasteModal(store))
            return
        if order_file.size > ORDER_FILE_LIMIT:
            await interaction.response.send_message("❌ That file's too big to be an order.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        text = (await order_file.read()).decode("utf-8", errors="replace")
        await send_order_import(interaction, text, store)

    async def show_stock(self, interaction: discord.Interaction):
        """What's in stock, plus anything to use soon - shown only to whoever asked."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
                volatile = await grocy.get_volatile_stock(due_soon_days=3)
        except GrocyError as error:
            await interaction.followup.send(f"❌ I couldn't reach the pantry: {error}", ephemeral=True)
            return

        in_stock = sorted(
            (product["name"], state.amount(product["id"])) for product in state.products if state.amount(product["id"]) > 0
        )
        if not in_stock:
            await interaction.followup.send("🥫 The pantry's empty — `/put_away` after your next shop!", ephemeral=True)
            return
        lines = [f"• {name}" + (f" ×{amount:g}" if amount != 1 else "") for name, amount in in_stock]
        expiring = expiring_items(volatile)
        if expiring:
            lines += ["", "**Use soon:**"] + format_expiring_lines(expiring, datetime.now(HOUSEHOLD_TZ).date())
        for chunk in chunk_lines(lines):
            await interaction.followup.send(chunk, ephemeral=True)

    @app_commands.command(name="what_can_i_make", description="Recipes ranked by what's already in the pantry")
    @app_commands.describe(tag="Optional: only recipes with this tag")
    @app_commands.choices(tag=PANTRY_TAG_CHOICES)
    async def what_can_i_make(self, interaction: discord.Interaction, tag: app_commands.Choice[str] | None = None):
        if not grocy_configured():
            await interaction.response.send_message(NOT_CONFIGURED_MESSAGE, ephemeral=True)
            return
        await interaction.response.defer(thinking=True)
        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
                volatile = await grocy.get_volatile_stock(due_soon_days=3)
        except GrocyError as error:
            await interaction.followup.send(f"❌ I couldn't reach the pantry: {error}")
            return

        expiring_ids = {item["product_id"] for item in expiring_items(volatile)}
        scored = await asyncio.to_thread(  # CPU-heavy with a big pantry; keep Discord responsive
            lambda: score_recipes(
                get_all_recipes(tag.value if tag else None), state.products, state.aliases, state.stock, expiring_ids
            )
        )
        await interaction.followup.send(embed=build_what_can_i_make_embed(scored, tag.name if tag else None))

    # --- fixing matches ---

    async def _product_autocomplete(self, interaction: discord.Interaction, current: str):
        return [
            app_commands.Choice(name=row["name"][:100], value=str(row["grocy_product_id"]))
            for row in autocomplete_order(get_pantry_products(), current)
        ]

    async def _tj_autocomplete(self, interaction: discord.Interaction, current: str):
        return [
            app_commands.Choice(name=f"{row['name']} (${row['price']:.2f})"[:100] if row["price"] else row["name"][:100], value=row["sku"])
            for row in search_tj_products(current or "", limit=25)
        ]

    @app_commands.command(name="pantry_fix", description="Point a pantry item at a different Trader Joe's product")
    @app_commands.describe(product="The pantry item to fix", tj_item="The right TJ's product (type to search)")
    @app_commands.autocomplete(product=_product_autocomplete, tj_item=_tj_autocomplete)
    async def pantry_fix(self, interaction: discord.Interaction, product: str, tj_item: str):
        if not grocy_configured():
            await interaction.response.send_message(NOT_CONFIGURED_MESSAGE, ephemeral=True)
            return
        row = next((row for row in get_pantry_products() if str(row["grocy_product_id"]) == product), None)
        if row is None:
            await interaction.response.send_message("❌ Pick a pantry item from the suggestions.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with Grocy() as grocy:
                await relink_tj_item(grocy, row["grocy_product_id"], row["name"], tj_item)
        except GrocyError as error:
            await interaction.followup.send(f"❌ I couldn't update the pantry: {error}", ephemeral=True)
            return
        await interaction.followup.send(f"✅ **{row['name']}** is now linked to that TJ's product.", ephemeral=True)

    # --- use-soon nudges ---

    @tasks.loop(time=EXPIRY_CHECK_TIME)
    async def expiry_check_task(self):
        channel = self._nudges_channel()
        if channel is None or not grocy_configured() or is_away(datetime.now(HOUSEHOLD_TZ).date(), get_vacations()):
            return
        try:
            async with Grocy() as grocy:
                volatile = await grocy.get_volatile_stock(due_soon_days=1)
        except GrocyError as error:
            logger.warning("Expiry check failed: %s", error)
            return

        today = datetime.now(HOUSEHOLD_TZ).date()
        already = set(filter(None, (get_state(EXPIRY_NUDGED_STATE_KEY) or "").split(",")))
        items = [
            item for item in expiring_items(volatile)
            if f"{item['product_id']}:{item['best_before_date']}" not in already
        ]
        if not items:
            return
        # Remember what's been nudged (product + date, so a re-bought pack
        # with a new date nudges again); keep only the most recent entries.
        nudged = sorted(already | {f"{item['product_id']}:{item['best_before_date']}" for item in items},
                        key=lambda key: key.split(":", 1)[1])
        set_state(EXPIRY_NUDGED_STATE_KEY, ",".join(nudged[-200:]))
        await channel.send(
            "⏰ **Use it or freeze it:**\n" + "\n".join(format_expiring_lines(items, today, limit=EXPIRY_NUDGE_LIMIT)),
            view=ExpiryNudgeView(items),
        )

    @expiry_check_task.before_loop
    async def before_expiry_check(self):
        await self.bot.wait_until_ready()

    # --- recalls ---

    @tasks.loop(time=RECALL_CHECK_TIME)
    async def recall_check_task(self):
        if datetime.now(HOUSEHOLD_TZ).weekday() != RECALL_CHECK_WEEKDAY:
            return
        channel = self._nudges_channel()
        if channel is None or not grocy_configured():
            return
        try:
            async with Grocy() as grocy:
                state = await load_state(grocy)
            recalls = await fetch_recent_recalls(datetime.now(HOUSEHOLD_TZ).date())
        except Exception as error:
            logger.warning("Recall check failed: %s", error)
            return

        linked = {row["grocy_product_id"]: row for row in get_pantry_products()}
        on_hand = [
            {
                "name": product["name"],
                "tj_name": (linked.get(product["id"]) or {}).get("tj_name"),
                "tj_sku": (linked.get(product["id"]) or {}).get("tj_sku"),
            }
            for product in state.products
            if state.amount(product["id"]) > 0
        ]
        seen = set(filter(None, (get_state(RECALLS_SEEN_STATE_KEY) or "").split(",")))
        for match in match_recalls(recalls, on_hand):
            if match["recall_number"] in seen:
                continue
            seen.add(match["recall_number"])
            await channel.send(format_recall_alert(match))
        set_state(RECALLS_SEEN_STATE_KEY, ",".join(sorted(seen)))

    @recall_check_task.before_loop
    async def before_recall_check(self):
        await self.bot.wait_until_ready()


class PutAwayNudgeButton(discord.ui.DynamicItem[discord.ui.Button], template=r"pantry:put_away"):
    def __init__(self):
        super().__init__(
            discord.ui.Button(label="🧺 Put away", style=discord.ButtonStyle.primary, custom_id="pantry:put_away")
        )

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        cog = interaction.client.get_cog("Pantry")
        if cog is None:
            await interaction.followup.send("❌ The pantry isn't loaded right now.", ephemeral=True)
            return
        await cog.send_put_away(interaction)


class PutAwayNudgeView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(PutAwayNudgeButton())


async def setup(bot):
    bot.add_dynamic_items(PutAwayNudgeButton, ExpiryActionButton, MergeButton)
    await bot.add_cog(Pantry(bot))
