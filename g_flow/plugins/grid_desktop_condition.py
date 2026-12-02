from gi.repository import Gio, GLib

MODE = "condition"
CATEGORY = "system"
TYPE = "grid_desktop_profile_active"
LABEL = "Grid-Desktop Profile"
DESCRIPTION = "Valid only when the selected Grid-Desktop layout profile is active (or inactive)."

BUS_DEST = "org.gnome.Shell"
BUS_PATH = "/org/gnome/Shell/Extensions/GridDesktop"
BUS_IFACE = "org.gnome.Shell.Extensions.GridDesktop"


def _fetch_profile_options() -> list[tuple[str, str]]:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            BUS_DEST,
            BUS_PATH,
            BUS_IFACE,
            "GetProfiles",
            None,
            GLib.VariantType.new("(as)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        names = res.unpack()[0]
        if names:
            return [(n, n) for n in names]
    except Exception:
        pass
    return [("default", "default")]


SCHEMA = [
    {
        "key": "profile",
        "type": "choice",
        "title": "Profile Name",
        "options": _fetch_profile_options(),
        "default": "default",
    },
    {
        "key": "match",
        "type": "bool",
        "title": "Require Profile to Be Active (off = must NOT be active)",
        "default": True,
    },
]


def format_subtitle(params: dict) -> str:
    profile = params.get("profile", "default")
    must_match = params.get("match", True)
    return f"Profile is '{profile}'" if must_match else f"Profile is NOT '{profile}'"


def check(params: dict) -> bool:
    target = (params.get("profile") or "").strip()
    if not target:
        return False

    must_match = bool(params.get("match", True))

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            BUS_DEST,
            BUS_PATH,
            BUS_IFACE,
            "GetActiveProfile",
            None,
            GLib.VariantType.new("(s)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        active_profile = (res.unpack()[0] or "").strip()
        return (active_profile == target) == must_match
    except Exception as e:
        print(f"[G-Flow] Grid-Desktop GetActiveProfile condition error: {e}")
        return False