import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import gi
gi.require_version("Goa", "1.0")
from gi.repository import Goa

MODE = "action"
CATEGORY = "web"
CATEGORY_TITLE = "Web & HTTP"
CATEGORY_ICON = "x-office-calendar-symbolic"
TYPE = "google_calendar"
LABEL = "Google Calendar (Today)"
DESCRIPTION = "Fetch today's scheduled events from Google Calendar via GNOME Online Accounts."

CAL_API_BASE = "https://www.googleapis.com/calendar/v3"
TIMEOUT_SECONDS = 8


def _get_google_token(account_filter: str = "") -> str | None:
    try:
        client = Goa.Client.new_sync(None)
        acc_filter = account_filter.strip().lower()

        for obj in client.get_accounts():
            acc = obj.get_account()
            if not acc or acc.props.provider_type != "google":
                continue
            user_id = (acc.props.presentation_identity or "").lower()
            if acc_filter and acc_filter not in user_id:
                continue
            oauth2 = obj.get_oauth2_based()
            if oauth2:
                return oauth2.call_get_access_token_sync(None)[0]
    except Exception:
        pass
    return None


def _api_get(url: str, token: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _fetch_calendars(token: str) -> list[tuple[str, str]]:
    """Visszaadja a kiválasztott/látható naptárak (calendar_id, summary) párjait."""
    data = _api_get(f"{CAL_API_BASE}/users/me/calendarList?maxResults=50", token)
    result = []
    for item in data.get("items") or []:
        if item.get("deleted") or item.get("hidden"):
            continue
        cid = item.get("id")
        name = (item.get("summaryOverride") or item.get("summary") or cid or "Calendar").strip()
        if cid:
            result.append((cid, name))
    return result


def _build_calendar_options() -> list[tuple[str, str]]:
    options = [
        ("primary", "Primary Calendar (Default)"),
        ("__all__", "All Calendars Combined"),
    ]
    token = _get_google_token()
    if token:
        try:
            for cid, name in _fetch_calendars(token):
                options.append((cid, name))
        except Exception:
            pass
    return options


SCHEMA = [
    {
        "key": "calendar_id",
        "type": "choice",
        "title": "Calendar",
        "options": _build_calendar_options(),
        "default": "primary",
    },
    {
        "key": "include_all_day",
        "type": "bool",
        "title": "Include All-Day Events (Birthdays, Holidays)",
        "default": False,
    },
    {
        "key": "line_style",
        "type": "choice",
        "title": "Output Style",
        "options": [
            ("bullet_bold", "Markdown Bullet (- **09:00–10:00** Event)"),
            ("bullet", "Simple Bullet (- 09:00–10:00 Event)"),
            ("plain", "Plain Lines (09:00–10:00 Event)"),
        ],
        "default": "bullet_bold",
    },
    {
        "key": "account",
        "type": "entry",
        "title": "Google Account Email (optional)",
        "default": "",
    },
]


def format_subtitle(params: dict) -> str:
    cal = (params.get("calendar_id") or "primary").strip() or "primary"
    scope = "All calendars" if cal == "__all__" else ("Primary calendar" if cal == "primary" else "Selected calendar")
    all_day = " + all-day" if params.get("include_all_day") else " (timed only)"
    return f"Today's events ({scope}{all_day})"


def _format_event(time_label: str, summary: str, loc_str: str, style: str, cal_prefix: str = "") -> str:
    prefix = f"[{cal_prefix}] " if cal_prefix else ""
    if style == "bullet_bold":
        return f"- **{time_label}** {prefix}{summary}{loc_str}"
    if style == "plain":
        return f"{time_label} {prefix}{summary}{loc_str}"
    return f"- {time_label} {prefix}{summary}{loc_str}"


def _fetch_events_from_calendar(
    token: str,
    cal_id: str,
    time_min: str,
    time_max: str,
    include_all_day: bool,
    style: str,
    cal_prefix: str = "",
) -> list[tuple[str, str]]:
    """Visszaadja a (sort_key, formatted_line) párokat az adott naptárból."""
    qs = urllib.parse.urlencode({
        "timeMin": time_min,
        "timeMax": time_max,
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": 50,
    })
    enc_cal = urllib.parse.quote(cal_id, safe="")
    url = f"{CAL_API_BASE}/calendars/{enc_cal}/events?{qs}"
    data = _api_get(url, token)

    entries: list[tuple[str, str]] = []
    for ev in data.get("items") or []:
        if ev.get("status") == "cancelled":
            continue

        start = ev.get("start") or {}
        end = ev.get("end") or {}
        summary = (ev.get("summary") or "(Névtelen esemény)").strip()
        location = (ev.get("location") or "").strip()
        loc_str = f" ({location})" if location else ""

        if "dateTime" in start:
            s_time = start["dateTime"][11:16]
            e_time = end.get("dateTime", "")[11:16]
            time_range = f"{s_time}–{e_time}" if e_time else s_time
            line = _format_event(time_range, summary, loc_str, style, cal_prefix)
            entries.append((start["dateTime"], line))
        elif include_all_day and "date" in start:
            line = _format_event("Egész nap", summary, loc_str, style, cal_prefix)
            entries.append(("00:00", line))

    return entries


def run(params: dict, context: str = "") -> dict | bool:
    include_all_day = bool(params.get("include_all_day", False))
    cal_id = (params.get("calendar_id") or "primary").strip() or "primary"
    style = params.get("line_style", "bullet_bold")
    account_filter = (params.get("account") or "").strip()

    try:
        token = _get_google_token(account_filter)
        if not token:
            print("[G-Flow] Google Calendar error: no Google GOA account/token found.")
            return False

        now_local = datetime.now().astimezone()
        start_of_day = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        end_of_day = start_of_day + timedelta(days=1) - timedelta(seconds=1)
        time_min = start_of_day.isoformat()
        time_max = end_of_day.isoformat()

        all_entries: list[tuple[str, str]] = []

        if cal_id == "__all__":
            cals = _fetch_calendars(token)
            show_prefix = len(cals) > 1
            for cid, cname in cals:
                try:
                    all_entries.extend(
                        _fetch_events_from_calendar(
                            token,
                            cid,
                            time_min,
                            time_max,
                            include_all_day,
                            style,
                            cal_prefix=cname if show_prefix else "",
                        )
                    )
                except Exception:
                    continue
        else:
            all_entries.extend(
                _fetch_events_from_calendar(
                    token, cal_id, time_min, time_max, include_all_day, style
                )
            )

        all_entries.sort(key=lambda item: item[0])
        lines = [item[1] for item in all_entries]

        output = "\n".join(lines) if lines else "Nincs mára ütemezett program"
        return {"context": output}

    except Exception as e:
        print(f"[G-Flow] Google Calendar error: {e}")
        return False