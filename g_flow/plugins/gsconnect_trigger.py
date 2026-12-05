from gi.repository import Gio, GLib

MODE = "trigger"
CATEGORY = "system"
CATEGORY_TITLE = "System State"
CATEGORY_ICON = "preferences-system-symbolic"
TYPE = "gsconnect_event"
LABEL = "GSConnect (Phone)"
DESCRIPTION = "Triggers when a paired phone connects, disconnects, or changes battery/network state via GSConnect."

SCHEMA = [
    {
        "key": "event",
        "type": "choice",
        "title": "GSConnect Event",
        "options": [
            ("connected", "Device Connected"),
            ("disconnected", "Device Disconnected"),
            ("battery_charging", "Battery Charging State Changed"),
            ("battery_low", "Battery Low (< 20%)"),
            ("network_changed", "Mobile Network Changed"),
            ("any", "Any Device Event"),
        ],
        "default": "connected",
    },
]


def format_subtitle(params: dict) -> str:
    ev = params.get("event", "connected")
    labels = {
        "connected": "Device Connected",
        "disconnected": "Device Disconnected",
        "battery_charging": "Battery Charging Changed",
        "battery_low": "Battery Low (< 20%)",
        "network_changed": "Mobile Network Changed",
        "any": "Any Device Event",
    }
    return f"GSConnect: {labels.get(ev, ev)}"


def _resolve_device_name(bus: Gio.DBusConnection, dev_path: str, cache: dict) -> str:
    if dev_path in cache:
        return cache[dev_path]
    try:
        res = bus.call_sync(
            "org.gnome.Shell.Extensions.GSConnect",
            dev_path,
            "org.freedesktop.DBus.Properties",
            "Get",
            GLib.Variant("(ss)", ("org.gnome.Shell.Extensions.GSConnect.Device", "Name")),
            GLib.VariantType("(v)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        name = str(res.unpack()[0])
        cache[dev_path] = name
        return name
    except Exception:
        return dev_path.rsplit("/", 1)[-1]


def start_watch(trigger, fire_callback):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    wanted = trigger.params.get("event", "connected")

    device_names = {}
    last_state = {}

    def on_device_props_changed(_conn, _sender, path, _iface, _signal, params, _data):
        if not path or "/Device/" not in path:
            return
        iface_name, changed, _invalidated = params.unpack()
        if iface_name != "org.gnome.Shell.Extensions.GSConnect.Device":
            return

        if "Name" in changed:
            device_names[path] = str(changed["Name"])

        if "Connected" in changed:
            is_conn = bool(changed["Connected"])
            prev = last_state.get((path, "connected"))
            if prev == is_conn:
                return
            last_state[(path, "connected")] = is_conn

            dev_name = _resolve_device_name(bus, path, device_names)
            if is_conn and wanted in ("connected", "any"):
                fire_callback(context=f"{dev_name}: connected")
            elif not is_conn and wanted in ("disconnected", "any"):
                fire_callback(context=f"{dev_name}: disconnected")

    def on_actions_changed(_conn, _sender, path, _iface, _signal, params, _data):
        if not path or "/Device/" not in path:
            return
        _removals, _enable_changes, state_changes, _additions = params.unpack()
        if not state_changes:
            return

        dev_name = _resolve_device_name(bus, path, device_names)

        # battery: (charging: bool, icon: str, percentage: int, seconds: int)
        if "battery" in state_changes:
            raw = state_changes["battery"]
            if isinstance(raw, (tuple, list)) and len(raw) >= 3:
                charging, _icon, pct = bool(raw[0]), raw[1], int(raw[2])

                prev_chg = last_state.get((path, "charging"))
                if prev_chg != charging:
                    last_state[(path, "charging")] = charging
                    if wanted in ("battery_charging", "any"):
                        st_txt = "charging" if charging else "discharging"
                        fire_callback(context=f"{dev_name}: {st_txt} ({pct}%)")

                is_low = (not charging) and (pct <= 20)
                prev_low = last_state.get((path, "battery_low"), False)
                if is_low and not prev_low:
                    last_state[(path, "battery_low")] = True
                    if wanted in ("battery_low", "any"):
                        fire_callback(context=f"{dev_name}: battery low ({pct}%)")
                elif not is_low:
                    last_state[(path, "battery_low")] = False

        # connectivityReport: (network_type: str, icon: str, strength: int, strength_icon: str)
        if "connectivityReport" in state_changes:
            raw = state_changes["connectivityReport"]
            if isinstance(raw, (tuple, list)) and len(raw) >= 3:
                net_type, _icon, strength = str(raw[0]), raw[1], int(raw[2])
                sig_key = f"{net_type}:{strength}"
                if last_state.get((path, "net")) != sig_key:
                    last_state[(path, "net")] = sig_key
                    if wanted in ("network_changed", "any"):
                        fire_callback(context=f"{dev_name}: {net_type} (signal {strength}/4)")

    sub_props = bus.signal_subscribe(
        "org.gnome.Shell.Extensions.GSConnect",
        "org.freedesktop.DBus.Properties",
        "PropertiesChanged",
        None,
        None,
        Gio.DBusSignalFlags.NONE,
        on_device_props_changed,
        None,
    )

    sub_actions = bus.signal_subscribe(
        "org.gnome.Shell.Extensions.GSConnect",
        "org.gtk.Actions",
        "Changed",
        None,
        None,
        Gio.DBusSignalFlags.NONE,
        on_actions_changed,
        None,
    )

    def stop_watch():
        for sid in (sub_props, sub_actions):
            try:
                bus.signal_unsubscribe(sid)
            except Exception:
                pass

    return stop_watch