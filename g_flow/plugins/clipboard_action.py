import shutil
import subprocess
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from gi.repository import Gio, GLib

MODE = "action"
CATEGORY = "clipboard"
CATEGORY_TITLE = "Clipboard"
CATEGORY_ICON = "edit-paste-symbolic"
TYPE = "clipboard_action"
LABEL = "Clipboard & Selection Action"
DESCRIPTION = "Read selected text (Primary Selection), read/clear clipboard, or strip tracking params from URLs."

SCHEMA = [
    {
        "key": "mode",
        "type": "choice",
        "title": "Action",
        "options": [
            ("get_selected", "Get Selected Text (Primary Selection → {context})"),
            ("get_clipboard", "Get Clipboard Text (→ {context})"),
            ("clean_url", "Strip Tracking Params from URL"),
            ("clear", "Clear Clipboard"),
        ],
        "default": "get_selected",
    }
]

TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "si")


def format_subtitle(params: dict) -> str:
    mode = params.get("mode", "clean_url")
    labels = {
        "get_selected": "Get selected text (Primary)",
        "get_clipboard": "Get clipboard text",
        "clean_url": "Clean URL tracking params",
        "clear": "Clear clipboard",
    }
    return labels.get(mode, mode)


def _read_via_shell_bridge(primary: bool) -> str | None:
    """Villanás- és fókuszvesztés-mentes olvasás a GNOME Shell Bridge D-Bus-on keresztül."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            "io.github.pelach.GFlow.ShellBridge",
            "/io/github/pelach/GFlow/ShellBridge",
            "io.github.pelach.GFlow.ShellBridge",
            "GetSelection",
            GLib.Variant("(b)", (primary,)),
            GLib.VariantType("(s)"),
            Gio.DBusCallFlags.NONE,
            1000,
            None,
        )
        (text,) = res.unpack()
        return text
    except Exception:
        return None


def _strip_tracking(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return url
    clean_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not any(k.lower().startswith(p) for p in TRACKING_PREFIXES)
    ]
    return urlunparse(parsed._replace(query=urlencode(clean_query)))


def run(params: dict, context: str = "") -> dict | bool:
    mode = params.get("mode", "clean_url")

    if mode == "get_selected":
        bridged = _read_via_shell_bridge(primary=True)
        if bridged is not None:
            return {"context": bridged}
        if not shutil.which("wl-paste"):
            return False
        res = subprocess.run(
            ["wl-paste", "--primary", "--no-newline"],
            capture_output=True,
            text=True,
            check=False,
        )
        return {"context": res.stdout if res.returncode == 0 else ""}

    if mode == "get_clipboard":
        bridged = _read_via_shell_bridge(primary=False)
        if bridged is not None:
            return {"context": bridged}
        if not shutil.which("wl-paste"):
            return False
        res = subprocess.run(
            ["wl-paste", "--no-newline"],
            capture_output=True,
            text=True,
            check=False,
        )
        return {"context": res.stdout if res.returncode == 0 else ""}

    if not shutil.which("wl-copy"):
        return False

    if mode == "clear":
        subprocess.run(["wl-copy", "--clear"], check=False)
        return True

    if mode == "clean_url":
        raw = context
        if not raw:
            bridged = _read_via_shell_bridge(primary=False)
            if bridged is not None:
                raw = bridged
            elif shutil.which("wl-paste"):
                res = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True, check=False)
                raw = res.stdout
        cleaned = _strip_tracking(raw)
        if cleaned and cleaned != raw:
            subprocess.run(["wl-copy"], input=cleaned, text=True, check=False)
        return {"context": cleaned or raw}

    return False