"""/vacation: pause the household while everyone's away.

Chore days stop counting (except the chores picked to keep going), food and
cooking drop off #this-week, and an hourly check handles the rest: Rosie's
holiday picture, a heads-up the day before, a welcome home, and asking about
trips it spots on the calendar."""

import asyncio
import logging
import os
from datetime import date, datetime, time, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from commands.schedule_commands import refresh_this_week
from services.chores import chores_due_soon, is_overdue
from services.database import (
    DATABASE_PATH,
    cancel_vacation,
    get_all_chores,
    get_state,
    get_vacations,
    save_vacation,
    set_keeps_counting,
    set_state,
)
from services.google_calendar import HOUSEHOLD_TZ, get_events
from services.grocy import Grocy, GrocyError, grocy_configured
from services.pantry import expiring_items
from services.pantry_embed import format_expiring_lines
from services.vacation import current_or_next, find_flight_trips, is_away, keeps_counting_by_default, parse_date

logger = logging.getLogger(__name__)

VACATION_AVATAR = DATABASE_PATH.parent / "avatar_vacation.png"
HOME_AVATAR = DATABASE_PATH.parent / "avatar_home.png"  # saved before swapping
AVATAR_STATE_KEY = "vacation_avatar_on"
DEFAULTS_STATE_KEY = "vacation_keep_defaults_set"
AWAY_STATUS = "On vacation 🏖️"
MAX_TRIP_DAYS = 60
MAX_PHOTO_BYTES = 8 * 1024 * 1024
MESSAGE_HOURS = range(8, 21)  # don't post from the hourly check overnight
SELECT_SIZE = 25  # Discord's limit for one menu
MAX_SELECTS = 4


def now_here() -> datetime:
    return datetime.now(HOUSEHOLD_TZ)


def day_label(day: date) -> str:
    return day.strftime("%a, %b %d")


def apply_default_choices() -> None:
    """The first time vacation mode is used, start filters and the full litter
    box clean as "keeps counting". After that the household's choice stands."""
    if get_state(DEFAULTS_STATE_KEY):
        return
    set_keeps_counting({c["name"]: True for c in get_all_chores() if keeps_counting_by_default(c["name"])})
    set_state(DEFAULTS_STATE_KEY, "yes")


class KeepCountingSelect(discord.ui.Select):
    def __init__(self, chores: list[dict]):
        self.names = [chore["name"] for chore in chores]
        super().__init__(
            placeholder="Which chores keep counting while you're away?",
            min_values=0,
            max_values=len(chores),
            options=[
                discord.SelectOption(label=chore["name"][:100], value=chore["name"][:100],
                                     default=bool(chore["keeps_counting_away"]))
                for chore in chores
            ],
        )

    async def callback(self, interaction: discord.Interaction):
        chosen = set(self.values)
        set_keeps_counting({name: name[:100] in chosen for name in self.names})
        for option in self.options:
            option.default = option.value in chosen
        await interaction.response.edit_message(content=vacation_summary(), view=self.view)
        await refresh_this_week(interaction.client)


class KeepCountingView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=900)
        chores = get_all_chores()[: SELECT_SIZE * MAX_SELECTS]
        for start in range(0, len(chores), SELECT_SIZE):
            self.add_item(KeepCountingSelect(chores[start:start + SELECT_SIZE]))


def vacation_summary() -> str:
    today = now_here().date()
    period = current_or_next(today, get_vacations())
    if period is None:
        return "🏠 No vacation planned. Set one with `/vacation leave: back:`."
    leave, back = period
    state = "On now" if leave <= today else "Planned"
    keeping = [chore["name"] for chore in get_all_chores() if chore["keeps_counting_away"]]
    return (
        f"🏖️ **{state}:** leaving {day_label(leave)}, back {day_label(back)}.\n"
        "Chore days pause, and food and cooking stay off #this-week.\n"
        f"**Still counting:** {', '.join(keeping) if keeping else 'nothing'} (change below)"
    )


async def set_rosie_look(bot, away: bool) -> None:
    """Swap the profile picture for a vacation and back again. Only acts when
    something changed: Discord limits how often a bot may change it."""
    wearing = get_state(AVATAR_STATE_KEY) == "yes"
    if away == wearing or not VACATION_AVATAR.exists():
        return
    try:
        if away:
            if bot.user.avatar is None:
                return  # nothing to put back afterwards
            HOME_AVATAR.write_bytes(await bot.user.avatar.read())
            await bot.user.edit(avatar=VACATION_AVATAR.read_bytes())
        elif HOME_AVATAR.exists():
            await bot.user.edit(avatar=HOME_AVATAR.read_bytes())
        else:
            logger.warning("Can't restore Rosie's usual picture: %s is missing", HOME_AVATAR)
            return
    except discord.HTTPException as error:
        logger.warning("Couldn't change Rosie's picture (will retry): %s", error)
        return
    set_state(AVATAR_STATE_KEY, "yes" if away else "no")


async def before_you_go_message(leave: date, back: date, today: date) -> str:
    departure = datetime.combine(leave, time(12, 0), tzinfo=HOUSEHOLD_TZ)
    chores = get_all_chores()
    overdue = [c["name"] for c in chores if not c["keeps_counting_away"] and is_overdue(c, departure)]
    lines = [f"🧳 **Before you go** (leaving {day_label(leave)}, back {day_label(back)})"]
    if overdue:
        lines.append("\n**Overdue by the time you leave:**")
        lines += [f"• {name}" for name in overdue]
    if grocy_configured():
        try:
            async with Grocy() as grocy:
                volatile = await grocy.get_volatile_stock(due_soon_days=max(1, (back - today).days))
            expiring = expiring_items(volatile)
            if expiring:
                lines.append("\n**Will expire while you're gone** (eat or freeze):")
                lines += format_expiring_lines(expiring, today, limit=15)
        except GrocyError as error:
            logger.warning("Couldn't check the pantry before vacation: %s", error)
    keeping = [c["name"] for c in chores if c["keeps_counting_away"]]
    if keeping:
        lines.append(f"\n**Still counting while you're away** (for the sitter?): {', '.join(keeping)}")
    lines.append("\nHave a great trip! 🏖️")
    return "\n".join(lines)[:2000]


def welcome_home_message(now: datetime) -> str:
    chores = get_all_chores()
    overdue = [c["name"] for c in chores if is_overdue(c, now)]
    soon = [c["name"] for c in chores_due_soon(chores, now)]
    lines = ["🏠 **Welcome home!** Chores are counting again."]
    if overdue:
        lines.append(f"**Overdue:** {', '.join(overdue)}")
    if soon:
        lines.append(f"**Coming up:** {', '.join(soon)}")
    if not overdue and not soon:
        lines.append("✅ Nothing's due. Go unpack.")
    return "\n".join(lines)[:2000]


async def check_vacation(bot, now: datetime) -> None:
    """Bring Rosie in line with the calendar: picture, status, and the two
    one-off messages."""
    today = now.date()
    periods = get_vacations()
    away = is_away(today, periods)
    await set_rosie_look(bot, away)
    await bot.change_presence(activity=discord.CustomActivity(name=AWAY_STATUS) if away else None)

    channel_id = os.getenv("NUDGES_CHANNEL_ID")
    channel = bot.get_channel(int(channel_id)) if channel_id else None
    if channel is None or now.hour not in MESSAGE_HOURS:
        return
    for leave, back in periods:
        heads_up_key = f"vacation_heads_up:{leave}"
        if leave - timedelta(days=1) <= today <= leave < back and not get_state(heads_up_key):
            await channel.send(await before_you_go_message(leave, back, today))
            set_state(heads_up_key, "sent")
        welcome_key = f"vacation_welcome:{back}"
        if leave < back <= today <= back + timedelta(days=2) and not get_state(welcome_key):
            await channel.send(welcome_home_message(now))
            set_state(welcome_key, "sent")


async def ask_about_flights(bot, now: datetime) -> None:
    """Spot a trip on the calendar and ask - once - whether to pause for it.
    It always asks: a flight might be only one of you."""
    channel_id = os.getenv("NUDGES_CHANNEL_ID")
    channel = bot.get_channel(int(channel_id)) if channel_id else None
    if channel is None or now.hour not in MESSAGE_HOURS:
        return
    today = now.date()
    events = await asyncio.to_thread(get_events, today - timedelta(days=30), 90)
    for trip in find_flight_trips(events, today):
        leave, back = trip["start"], trip["end"]
        key = f"flight_asked:{leave}:{back}"
        if get_state(key) or any(leave < end and back > start for start, end in get_vacations()):
            continue
        whose = f" on the {' and '.join(trip['sources'])} calendar" if trip["sources"] else ""
        message = await channel.send(
            f"✈️ I see a trip to **{trip['destination']}**{whose}: "
            f"**{day_label(leave)} → {day_label(back)}**.\n"
            "Are you **both** going? I can pause chores and cooking while you're away.",
            view=FlightTripView(),
        )
        set_state(f"flight_message:{message.id}", f"{leave}|{back}")
        set_state(key, "asked")


async def apply_change(bot) -> None:
    """After the dates change: update Rosie and #this-week straight away."""
    await check_vacation(bot, now_here())
    await refresh_this_week(bot)


class FlightTripView(discord.ui.View):
    """Buttons on the "are you both going?" message. Fixed custom_ids, and the
    dates are saved by message, so they still work after a restart."""

    def __init__(self):
        super().__init__(timeout=None)

    async def _dates(self, interaction: discord.Interaction) -> tuple[date, date] | None:
        saved = get_state(f"flight_message:{interaction.message.id}")
        if not saved:
            await interaction.response.send_message("❌ I've lost track of this one. Use `/vacation`.", ephemeral=True)
            return None
        leave, back = saved.split("|")
        return date.fromisoformat(leave), date.fromisoformat(back)

    @discord.ui.button(label="Yes, we're both going", style=discord.ButtonStyle.success, custom_id="vacation:yes")
    async def yes(self, interaction: discord.Interaction, button: discord.ui.Button):
        dates = await self._dates(interaction)
        if dates is None:
            return
        apply_default_choices()
        save_vacation(*dates, interaction.user.display_name)
        await interaction.response.edit_message(content=vacation_summary(), view=KeepCountingView())
        await apply_change(interaction.client)

    @discord.ui.button(label="No", style=discord.ButtonStyle.secondary, custom_id="vacation:no")
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="👍 No vacation mode for that trip.", view=None)


class Vacation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        bot.add_view(FlightTripView())
        self.hourly_check.start()

    def cog_unload(self):
        self.hourly_check.cancel()

    @tasks.loop(hours=1)
    async def hourly_check(self):
        now = now_here()
        # Separately: a calendar hiccup mustn't stop the rest, or the loop.
        for step in (check_vacation, ask_about_flights):
            try:
                await step(self.bot, now)
            except Exception:
                logger.exception("Vacation check failed (%s)", step.__name__)

    @hourly_check.before_loop
    async def before_hourly_check(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="vacation", description="Pause chores and cooking while you're both away")
    @app_commands.describe(
        leave="The day you leave, e.g. 12/18 or friday",
        back="The day you get home, e.g. 12/27",
        cancel="Come home early, or drop a planned trip",
        photo="Set the picture Rosie wears on vacation",
    )
    async def vacation(
        self,
        interaction: discord.Interaction,
        leave: str | None = None,
        back: str | None = None,
        cancel: bool = False,
        photo: discord.Attachment | None = None,
    ):
        today = now_here().date()
        leave_date = back_date = None
        if not cancel and (leave or back):
            leave_date = parse_date(leave, today) if leave else None
            back_date = parse_date(back, today) if back else None
            if back_date and leave_date and back_date <= leave_date and back.strip().isalpha():
                back_date += timedelta(days=7)  # "friday" to "friday" means next week's
            problem = None
            if not (leave_date and back_date):
                problem = "I need both dates, like `leave: 12/18` and `back: 12/27`."
            elif back_date <= leave_date:
                problem = "The day you get back has to be after the day you leave."
            elif (back_date - leave_date).days > MAX_TRIP_DAYS:
                problem = f"That's more than {MAX_TRIP_DAYS} days. Check the dates?"
            if problem:
                await interaction.response.send_message(f"❌ {problem}", ephemeral=True)
                return
        if photo and (not (photo.content_type or "").startswith(("image/png", "image/jpeg"))
                      or photo.size > MAX_PHOTO_BYTES):
            await interaction.response.send_message("❌ The photo needs to be a PNG or JPG under 8 MB.", ephemeral=True)
            return

        await interaction.response.defer(thinking=True)
        notes = []
        if photo:
            VACATION_AVATAR.write_bytes(await photo.read())
            notes.append("📸 Saved my vacation picture.")
            if get_state(AVATAR_STATE_KEY) == "yes":
                set_state(AVATAR_STATE_KEY, "no")
                if HOME_AVATAR.exists():  # keep the usual picture as the one to return to
                    await self.bot.user.edit(avatar=VACATION_AVATAR.read_bytes())
                    set_state(AVATAR_STATE_KEY, "yes")
        if cancel:
            outcome = cancel_vacation(today)
            notes.append({"ended": "🏠 Welcome home early! Chores are counting again.",
                          "removed": "🗑️ Cancelled that trip.",
                          None: "There's no vacation to cancel."}[outcome])
        elif leave_date:
            apply_default_choices()
            save_vacation(leave_date, back_date, interaction.user.display_name)

        has_trip = current_or_next(today, get_vacations()) is not None
        if has_trip or not notes:
            notes.append(vacation_summary())
        if has_trip and not VACATION_AVATAR.exists():
            notes.append("_Tip: attach a picture with `/vacation photo:` and I'll wear it while you're away._")
        await interaction.followup.send(
            "\n".join(notes), view=KeepCountingView() if has_trip else discord.utils.MISSING
        )
        await apply_change(self.bot)


async def setup(bot):
    await bot.add_cog(Vacation(bot))
