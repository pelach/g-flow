import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import gi
gi.require_version("Goa", "1.0")
from gi.repository import Goa

MODE = "action"
CATEGORY = "web"
CATEGORY_TITLE = "Web & HTTP"
CATEGORY_ICON = "checkbox-checked-symbolic"
TYPE = "google_tasks"
LABEL = "Google Tasks"
DESCRIPTION = "Fetch open/due tasks or add a new task via GNOME Online Accounts."

TASKS_API_BASE = "https://tasks.googleapis.com/tasks/v1"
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


def _api_request(method: str, url: str, token: str, payload: dict | None = None) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _fetch_task_lists(token: str) -> list[tuple[str, str]]:
    """Visszaadja a (list_id, title) párokat."""
    data = _api_request("GET", f"{TASKS_API_BASE}/users/@me/lists?maxResults=50", token)
    result = []
    for item in data.get("items") or []:
        lid = item.get("id")
        title = (item.get("title") or "Google Tasks").strip()
        if lid:
            result.append((lid, title))
    return result


def _build_list_options() -> list[tuple[str, str]]:
    options = [
        ("@default", "Primary Task List (Default)"),
        ("__all__", "All Task Lists Combined"),
    ]
    token = _get_google_token()
    if token:
        try:
            for lid, title in _fetch_task_lists(token):
                options.append((lid, title))
        except Exception:
            pass
    return options


SCHEMA = [
    {
        "key": "operation",
        "type": "choice",
        "title": "Action",
        "options": [
            ("list_open", "Get Open Tasks"),
            ("list_due_today", "Get Tasks Due Today or Overdue"),
            ("add_task", "Add New Task (uses Title or {context})"),
        ],
        "default": "list_open",
    },
    {
        "key": "list_id",
        "type": "choice",
        "title": "Task List",
        "options": _build_list_options(),
        "default": "@default",
    },
    {
        "key": "line_style",
        "type": "choice",
        "title": "Output Style",
        "options": [
            ("bullet", "Bullet List (- Task)"),
            ("checkbox", "Markdown Checkbox (- [ ] Task)"),
            ("plain", "Plain Lines (Task)"),
        ],
        "default": "bullet",
    },
    {
        "key": "task_title",
        "type": "entry",
        "title": "Task Title (for Add New Task, default: {context})",
        "default": "{context}",
    },
    {
        "key": "account",
        "type": "entry",
        "title": "Google Account Email (optional)",
        "default": "",
    },
]


def format_subtitle(params: dict) -> str:
    op = params.get("operation", "list_open")
    lid = params.get("list_id", "@default")
    scope = "All lists" if lid == "__all__" else ("Primary list" if lid == "@default" else "Selected list")

    if op == "add_task":
        t = (params.get("task_title") or "{context}").strip() or "{context}"
        return f"Add task: {t} ({scope})"
    if op == "list_due_today":
        return f"Get due today tasks ({scope})"
    return f"Get open tasks ({scope})"


def _format_line(title: str, due_date: str, style: str, list_prefix: str = "") -> str:
    prefix_str = f"[{list_prefix}] " if list_prefix else ""
    due_str = f" *(határidő: {due_date})*" if due_date else ""
    body = f"{prefix_str}{title}{due_str}"

    if style == "checkbox":
        return f"- [ ] {body}"
    if style == "plain":
        return body
    return f"- {body}"


def _fetch_items_from_list(
    token: str,
    list_id: str,
    only_due_today: bool,
    style: str,
    list_prefix: str = "",
) -> list[str]:
    enc_list = urllib.parse.quote(list_id, safe="@")
    url = (
        f"{TASKS_API_BASE}/lists/{enc_list}/tasks"
        f"?showCompleted=false&showHidden=false&maxResults=100"
    )
    data = _api_request("GET", url, token)
    items = data.get("items") or []
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    lines: list[str] = []
    for item in items:
        if item.get("deleted") or item.get("status") == "completed":
            continue
        title = (item.get("title") or "").strip()
        if not title:
            continue

        due_raw = item.get("due") or ""
        due_date = due_raw[:10] if len(due_raw) >= 10 else ""

        if only_due_today and (not due_date or due_date > today_str):
            continue

        lines.append(_format_line(title, due_date, style, list_prefix))
    return lines


def run(params: dict, context: str = "") -> dict | bool:
    op = params.get("operation", "list_open")
    list_id = (params.get("list_id") or "@default").strip()
    style = params.get("line_style", "bullet")
    account_filter = (params.get("account") or "").strip()

    try:
        token = _get_google_token(account_filter)
        if not token:
            print("[G-Flow] Google Tasks error: no Google GOA account/token found.")
            return False

        if op == "add_task":
            target_lid = "@default" if list_id == "__all__" else list_id
            enc_list = urllib.parse.quote(target_lid, safe="@")
            raw_title = (params.get("task_title") or "{context}").strip()
            title = context.strip() if raw_title == "{context}" else raw_title
            if not title:
                print("[G-Flow] Google Tasks skipped: empty task title.")
                return False
            created = _api_request(
                "POST",
                f"{TASKS_API_BASE}/lists/{enc_list}/tasks",
                token,
                {"title": title, "status": "needsAction"},
            )
            return {"context": created.get("title", title)}

        only_due_today = (op == "list_due_today")
        all_lines: list[str] = []

        if list_id == "__all__":
            lists = _fetch_task_lists(token)
            show_prefix = len(lists) > 1
            for lid, ltitle in lists:
                all_lines.extend(
                    _fetch_items_from_list(
                        token,
                        lid,
                        only_due_today,
                        style,
                        list_prefix=ltitle if show_prefix else "",
                    )
                )
        else:
            all_lines.extend(
                _fetch_items_from_list(token, list_id, only_due_today, style)
            )

        output = "\n".join(all_lines) if all_lines else "Nincs nyitott teendő"
        return {"context": output}

    except Exception as e:
        print(f"[G-Flow] Google Tasks error: {e}")
        return False