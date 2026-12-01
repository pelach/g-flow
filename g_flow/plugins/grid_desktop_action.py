from gi.repository import Gio, GLib

MODE = "action"
CATEGORY = "display"
TYPE = "grid_desktop_profile"
LABEL = "Grid-Desktop Profile"
DESCRIPTION = "Switch the active widget layout profile in Grid-Desktop."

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
        "title": "Target Profile",
        "options": _fetch_profile_options(),
        "default": "default",
    }
]


def format_subtitle(params: dict) -> str:
    profile = params.get("profile", "default")
    return f"Switch layout to '{profile}'"


def run(params: dict, context: str = "") -> bool:
    target = (params.get("profile") or "").strip()
    if not target:
        return False

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            BUS_DEST,
            BUS_PATH,
            BUS_IFACE,
            "SetProfile",
            GLib.Variant("(s)", (target,)),
            GLib.VariantType.new("(b)"),
            Gio.DBusCallFlags.NONE,
            1000,
            None,
        )
        return bool(res.unpack()[0])
    except Exception as e:
        print(f"[G-Flow] Grid-Desktop SetProfile error: {e}")
        return False