import json
import gi

gi.require_version("Nautilus", "4.0")
from gi.repository import GObject, Gio, GLib, Nautilus


class GnomeFlowMenuProvider(GObject.GObject, Nautilus.MenuProvider):
    def get_file_items(self, files):
        if not files:
            return []

        # Csak helyi fájlrendszeren lévő elemek útvonalát gyűjtjük ki
        paths = []
        for f in files:
            gfile = f.get_location()
            if gfile:
                p = gfile.get_path()
                if p:
                    paths.append(p)
        if not paths:
            return []

        flows = self._fetch_menu_flows()
        if not flows:
            return []

        top_item = Nautilus.MenuItem(
            name="GnomeFlow::RootMenu",
            label="GNOME Flow",
            tip="Run a GNOME Flow automation on selected files",
        )
        submenu = Nautilus.Menu()
        top_item.set_submenu(submenu)

        payload = "\n".join(paths)
        for flow in flows:
            item = Nautilus.MenuItem(
                name=f"GnomeFlow::Run::{flow['slug']}",
                label=flow["name"],
            )
            item.connect("activate", self._on_activate, flow["slug"], payload)
            submenu.append_item(item)

        return [top_item]

    def _fetch_menu_flows(self) -> list[dict]:
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            res = bus.call_sync(
                "io.github.pelach.GFlow.Daemon",
                "/io/github/pelach/GFlow/Daemon",
                "io.github.pelach.GFlow.Daemon",
                "ListFlows",
                None,
                GLib.VariantType("(s)"),
                Gio.DBusCallFlags.NONE,
                300,
                None,
            )
            raw_json = res.unpack()[0]
            items = json.loads(raw_json)
            return [f for f in items if f.get("enabled") and f.get("show_in_files_menu")]
        except Exception:
            return []

    def _on_activate(self, _menu_item, slug: str, payload: str):
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call(
                "io.github.pelach.GFlow.Daemon",
                "/io/github/pelach/GFlow/Daemon",
                "io.github.pelach.GFlow.Daemon",
                "RunFlow",
                GLib.Variant("(ss)", (slug, payload)),
                GLib.VariantType("(b)"),
                Gio.DBusCallFlags.NONE,
                2000,
                None,
                None,
            )
        except Exception as e:
            print(f"[GNOME Flow Nautilus] RunFlow error: {e}")