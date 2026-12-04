"""Google Calendar integration via a service account.

No per-user OAuth flow lives in this bot - no browser consent screen, no
refresh tokens to store or rotate. Instead, the bot has its own Google
identity (the service account) and each calendar owner does a one-time
manual step: share their calendar with that identity's email address, the
same way you'd share a calendar with another person. The bot then reads and
writes using that one set of credentials for as long as access is granted.

Setup (see docs/setup.md's Google Calendar section for the full walkthrough):
1. Create a Google Cloud project and enable the Calendar API.
2. Create a service account, download its JSON key.
3. Share each calendar with the service account's email, with
   "Make changes to events" permission.
4. Point GOOGLE_SERVICE_ACCOUNT_FILE at the downloaded key and set
   PERSONAL_CALENDAR_ID / PARTNER_CALENDAR_ID / FAMILY_CALENDAR_ID /
   DISCORD_CALENDAR_ID in .env.
"""

import os
from datetime import date, datetime, timedelta

from google.oauth2 import service_account
from googleapiclient.discovery import build

from services.schedule import deduplicate_events, normalize_event
from services.timezone import household_timezone, timezone_name


SCOPES = ["https://www.googleapis.com/auth/calendar"]

# Env vars holding each calendar's ID, in display/priority order. Personal
# and Partner are each household member's own calendar; Family is the shared
# household calendar; Discord is the separate calendar used to schedule
# gaming nights (Minecraft Mondays, BG3, movie nights) for the friends'
# Discord server - not household chores/tasks, but still useful to show
# alongside everything else on #this-week.
CALENDAR_ENV_VARS_IN_ORDER = [
    "PERSONAL_CALENDAR_ID",
    "PARTNER_CALENDAR_ID",
    "FAMILY_CALENDAR_ID",
    "DISCORD_CALENDAR_ID",
]


def _calendar_label(env_var: str) -> str:
    """The display label for a calendar. Personal/Partner use
    PERSONAL_NAME/PARTNER_NAME if set - kept out of the public repo (unlike
    this source file) since they're real names - falling back to the
    generic "Personal"/"Partner" labels otherwise."""
    if env_var == "PERSONAL_CALENDAR_ID":
        return os.getenv("PERSONAL_NAME", "Personal")
    if env_var == "PARTNER_CALENDAR_ID":
        return os.getenv("PARTNER_NAME", "Partner")
    if env_var == "FAMILY_CALENDAR_ID":
        return "Family"
    return "Discord (Gaming)"


HOUSEHOLD_TZ = household_timezone()


def _event_time(moment: datetime) -> dict:
    """The {"dateTime", "timeZone"} object for an event's start or end.

    The zone name is sent EXPLICITLY. Without it Google files the event under the
    calendar's own default zone - and a calendar made through the API, or owned
    by a service account, is often UTC, which is how tasks ended up "in UTC".
    The dateTime is converted to household time too, so its offset always
    agrees with the zone name. (A fixed-offset fallback has no IANA name, so
    then only the dateTime is sent - see services/timezone.py.)"""
    if moment.tzinfo is not None:
        moment = moment.astimezone(HOUSEHOLD_TZ)
    body = {"dateTime": moment.isoformat()}
    name = timezone_name(HOUSEHOLD_TZ)
    if name:
        body["timeZone"] = name
    return body


def _credentials_path() -> str:
    return os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "google-service-account.json")


def get_service():
    """Build an authenticated Calendar API client from the service account key."""
    credentials = service_account.Credentials.from_service_account_file(
        _credentials_path(), scopes=SCOPES
    )
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)


def get_configured_calendars() -> dict[str, str]:
    """Return {label: calendar_id} for whichever of the 4 household calendars
    have an ID set in .env - lets setup proceed incrementally rather than
    requiring all 4 at once."""
    calendars = {
        _calendar_label(env_var): os.getenv(env_var) for env_var in CALENDAR_ENV_VARS_IN_ORDER
    }
    return {label: calendar_id for label, calendar_id in calendars.items() if calendar_id}


def check_calendar_access(service=None) -> dict[str, dict]:
    """For each configured calendar, confirm the service account can actually
    read it (i.e. it's been shared). Returns, per label:
    {"ok": True, "summary": <calendar display name>} or
    {"ok": False, "error": <what went wrong>}."""
    service = service or get_service()
    results = {}
    for label, calendar_id in get_configured_calendars().items():
        try:
            info = service.calendars().get(calendarId=calendar_id).execute()
            results[label] = {"ok": True, "summary": info.get("summary", calendar_id)}
        except Exception as error:
            results[label] = {"ok": False, "error": str(error)}
    return results


def list_events(
    calendar_id: str,
    time_min: datetime,
    time_max: datetime,
    service=None,
) -> list[dict]:
    """Return raw event resources from one calendar in [time_min, time_max).
    Expands recurring events into individual instances (singleEvents=True) so
    a weekly event like "Minecraft Mondays" shows up on each Monday it
    covers, rather than as one unexpanded recurring master."""
    service = service or get_service()
    response = (
        service.events()
        .list(
            calendarId=calendar_id,
            timeMin=time_min.isoformat(),
            timeMax=time_max.isoformat(),
            singleEvents=True,
            orderBy="startTime",
        )
        .execute()
    )
    return response.get("items", [])


def get_week_events(monday: date, service=None) -> list[dict]:
    """Fetch this week's events (Monday 00:00 through the following Monday
    00:00, household time) from every configured calendar, deduplicated
    across calendars and tagged with which calendar(s) each one came from."""
    return get_events(monday, 7, service=service)


def get_events(first_day: date, days: int, service=None) -> list[dict]:
    """Events from first_day 00:00 for `days` days (household time), from
    every configured calendar, deduplicated like get_week_events."""
    service = service or get_service()
    time_min = datetime.combine(first_day, datetime.min.time(), tzinfo=HOUSEHOLD_TZ)
    time_max = time_min + timedelta(days=days)

    raw_events = []
    for label, calendar_id in get_configured_calendars().items():
        for item in list_events(calendar_id, time_min, time_max, service=service):
            if item.get("status") == "cancelled":
                continue
            raw_events.append(normalize_event(item, label, household_tz=HOUSEHOLD_TZ))

    source_order = [_calendar_label(env_var) for env_var in CALENDAR_ENV_VARS_IN_ORDER]
    return deduplicate_events(raw_events, source_order=source_order)


def default_write_calendar_id() -> str:
    """Which calendar /task and /week write new events to: an explicit
    TASK_CALENDAR_ID override if set, else the shared Family calendar, else
    whichever calendar happens to be configured first."""
    override = os.getenv("TASK_CALENDAR_ID")
    if override:
        return override

    configured = get_configured_calendars()
    if "Family" in configured:
        return configured["Family"]
    if configured:
        return next(iter(configured.values()))

    raise RuntimeError("No calendars configured - set at least one *_CALENDAR_ID in .env.")


def create_event(
    name: str,
    start: datetime,
    end: datetime,
    calendar_id: str | None = None,
    service=None,
) -> dict:
    """Create a timed event and return the raw API response. Defaults to
    default_write_calendar_id() when no calendar is specified."""
    service = service or get_service()
    calendar_id = calendar_id or default_write_calendar_id()
    body = {
        "summary": name,
        "start": _event_time(start),
        "end": _event_time(end),
    }
    return service.events().insert(calendarId=calendar_id, body=body).execute()


def delete_event(
    event_id: str,
    calendar_id: str | None = None,
    service=None,
) -> None:
    """Delete an event by ID - used to undo an already-confirmed /task or
    /week booking. Defaults to default_write_calendar_id() when no calendar
    is specified, matching where create_event() would have put it."""
    service = service or get_service()
    calendar_id = calendar_id or default_write_calendar_id()
    service.events().delete(calendarId=calendar_id, eventId=event_id).execute()


def get_event(
    event_id: str,
    calendar_id: str | None = None,
    service=None,
) -> dict:
    """Fetch a single event's current raw data by ID - used before editing
    one, to know its current start/end so it can be excluded from conflict
    checks against the new proposed time."""
    service = service or get_service()
    calendar_id = calendar_id or default_write_calendar_id()
    return service.events().get(calendarId=calendar_id, eventId=event_id).execute()


def update_event(
    event_id: str,
    start: datetime,
    end: datetime,
    calendar_id: str | None = None,
    service=None,
) -> dict:
    """Move an already-confirmed event to a new start/end. Defaults to
    default_write_calendar_id() when no calendar is specified, matching
    where create_event() would have put it."""
    service = service or get_service()
    calendar_id = calendar_id or default_write_calendar_id()
    body = {
        "start": _event_time(start),
        "end": _event_time(end),
    }
    return service.events().patch(calendarId=calendar_id, eventId=event_id, body=body).execute()


def rename_event(
    event_id: str,
    name: str,
    calendar_id: str | None = None,
    service=None,
) -> dict:
    """Change an event's title - used to prefix a completed task with ✅ so
    it's visually distinguished on the calendar itself, not just in Discord.
    Defaults to default_write_calendar_id() when no calendar is specified,
    matching where create_event() would have put it."""
    service = service or get_service()
    calendar_id = calendar_id or default_write_calendar_id()
    body = {"summary": name}
    return service.events().patch(calendarId=calendar_id, eventId=event_id, body=body).execute()
