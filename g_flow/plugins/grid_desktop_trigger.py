from gi.repository import Gio, GLib

MODE = "trigger"
CATEGORY = "system"
CATEGORY_TITLE = "System State"
CATEGORY_ICON = "preferences-system-symbolic"
TYPE = "grid_desktop_profile_changed"
LABEL = "Grid-Desktop Profile"
DESCRIPTION = "Triggers when the active Grid-Desktop widget layout profile changes."

BUS_DEST = "org.gnome.Shell"
BUS_PATH = "/org/gnome/Shell/Extensions/GridDesktop"
BUS_IFACE = "org.gnome.Shell.Extensions.GridDesktop"


def _fetch_trigger_options() -> list[tuple[str, str]]:
    opts = [("any", "Any Profile Change")]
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
        for name in res.unpack()[0]:
            opts.append((name, f"Switched to '{name}'"))
    except Exception:
        opts.append(("default", "Switched to 'default'"))
    return opts


SCHEMA = [
    {
        "key": "profile",
        "type": "choice",
        "title": "Trigger When Profile Changes",
        "options": _fetch_trigger_options(),
        "default": "any",
    }
]


def format_subtitle(params: dict) -> str:
    target = params.get("profile", "any")
    if target == "any":
        return "Grid-Desktop: Any Profile Change"
    return f"Grid-Desktop: Switched to '{target}'"


def start_watch(trigger, fire_callback):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    wanted = trigger.params.get("profile", "any")

    def on_signal(_conn, _sender, _path, _iface, _signal_name, parameters):
        try:
            new_profile = parameters.unpack()[0]
            if wanted == "any" or new_profile == wanted:
                fire_callback(context=new_profile)
        except Exception as e:
            print(f"[G-Flow] Grid-Desktop signal parse error: {e}")

    sub_id = bus.signal_subscribe(
        None,  # Bármely sender (org.gnome.Shell egyedi buszneve)
        BUS_IFACE,
        "ProfileChanged",
        BUS_PATH,
        None,
        Gio.DBusSignalFlags.NONE,
        on_signal,
    )

    def stop_watch():
        try:
            bus.signal_unsubscribe(sub_id)
        except Exception:
            pass

    return stop_watch

def get_output_values(params: dict) -> list[str]:
    target = params.get("profile", "any")
    if target == "any":
        return [k for k, _ in _fetch_trigger_options() if k != "any"]
    return [target]
