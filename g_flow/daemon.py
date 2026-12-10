import json
import signal
import subprocess
import time
from datetime import datetime
import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from .model import Flow, load_flows, save_flows
from .engine import FlowEngine
from .plugins import discover_plugins, get_plugin

from collections import deque

BUS_NAME = "io.github.pelach.GFlow.Daemon"
OBJECT_PATH = "/io/github/pelach/GFlow/Daemon"

# D-Bus interfész definíciója (ezen keresztül kommunikál a CLI és a GUI a daemonnal)
DBUS_XML = """
<node>
  <interface name="io.github.pelach.GFlow.Daemon">
    <method name="RunFlow">
      <arg type="s" name="name_or_slug" direction="in"/>
      <arg type="s" name="context" direction="in"/>
      <arg type="b" name="success" direction="out"/>
    </method>
    <method name="ToggleFlow">
      <arg type="s" name="name_or_slug" direction="in"/>
      <arg type="b" name="new_state" direction="out"/>
    </method>
    <method name="ListFlows">
      <arg type="s" name="json_list" direction="out"/>
    </method>
    <method name="Reload"/>
  </interface>
</node>
"""
SEARCH_PROVIDER_XML = """
<node>
  <interface name="org.gnome.Shell.SearchProvider2">
    <method name="GetInitialResultSet">
      <arg type="as" name="terms" direction="in" />
      <arg type="as" name="results" direction="out" />
    </method>
    <method name="GetSubsearchResultSet">
      <arg type="as" name="previous_results" direction="in" />
      <arg type="as" name="terms" direction="in" />
      <arg type="as" name="results" direction="out" />
    </method>
    <method name="GetResultMetas">
      <arg type="as" name="identifiers" direction="in" />
      <arg type="aa{sv}" name="metas" direction="out" />
    </method>
    <method name="ActivateResult">
      <arg type="s" name="identifier" direction="in" />
      <arg type="as" name="terms" direction="in" />
      <arg type="u" name="timestamp" direction="in" />
    </method>
    <method name="LaunchSearch">
      <arg type="as" name="terms" direction="in" />
      <arg type="u" name="timestamp" direction="in" />
    </method>
  </interface>
</node>
"""

class FlowDaemon:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.engine = FlowEngine(on_flows_changed=self.reload_watchers)
        self.flows = []
        self.dir_monitors: list[Gio.FileMonitor] = []
        self._plugin_stoppers: list = []
        self.trigger_timestamps: dict[tuple[str, str], float] = {}

        # Időzítő nyilvántartás
        self._last_schedule_key = ""
        self._schedule_timer_id: int | None = None

        # D-Bus erőforrás-azonosítók a tiszta leiratkozáshoz
        self._bus_owner_id: int | None = None
        self._dbus_reg_id: int | None = None
        self._search_reg_id: int | None = None
        self._session_bus: Gio.DBusConnection | None = None
        self._udisks_sub_id: int | None = None

        self._schedule_next_minute_check()

        # Rendszerbusz csatlakozás az UDisks2 meghajtó-figyeléshez
        self.system_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self._setup_udisks_watcher()

        self._recent_created_files: dict[str, float] = {}

        # Végtelen ciklus / hurok elleni védelem
        self._flow_cooldowns: dict[str, float] = {}
        self._recent_executions: deque[float] = deque(maxlen=20)
        self._circuit_broken_until: float = 0.0
        self.FLOW_COOLDOWN_SEC = 1.5
        self.BURST_WINDOW_SEC = 5.0
        self.BURST_MAX_RUNS = 10
        self.CIRCUIT_PAUSE_SEC = 10.0


    def start(self):
        """Elindítja a D-Bus szolgáltatást és betölti a figyelőket."""
        self._bus_owner_id = Gio.bus_own_name(
            Gio.BusType.SESSION,
            BUS_NAME,
            Gio.BusNameOwnerFlags.NONE,
            self._on_bus_acquired,
            None,
            None,
        )
        self.reload_watchers()

        # SIGTERM (pl. pkill vagy systemd stop) tiszta kezelése
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._on_sigterm)

        print("[G-Flow Daemon] Started and listening...")
        try:
            self.loop.run()
        except KeyboardInterrupt:
            print("\n[G-Flow Daemon] Shutting down.")
        finally:
            self.cleanup()

    def _on_sigterm(self) -> bool:
        print("\n[G-Flow Daemon] Received SIGTERM, shutting down.")
        self.loop.quit()
        return False

    def cleanup(self):
        """Minden figyelőt, időzítőt és D-Bus feliratkozást szabályosan bont leálláskor."""
        self._clear_dir_monitors()
        self._clear_plugin_watchers()

        if self._schedule_timer_id is not None:
            GLib.source_remove(self._schedule_timer_id)
            self._schedule_timer_id = None

        if self._udisks_sub_id is not None and self.system_bus:
            self.system_bus.signal_unsubscribe(self._udisks_sub_id)
            self._udisks_sub_id = None

        if self._dbus_reg_id is not None and self._session_bus:
            self._session_bus.unregister_object(self._dbus_reg_id)
            self._dbus_reg_id = None

        if self._search_reg_id is not None and self._session_bus:
            self._session_bus.unregister_object(self._search_reg_id)
            self._search_reg_id = None

        if self._bus_owner_id is not None:
            Gio.bus_unown_name(self._bus_owner_id)
            self._bus_owner_id = None

    def _clear_dir_monitors(self):
        """Leállítja az összes aktív GIO mappafigyelőt."""
        for monitor in self.dir_monitors:
            try:
                monitor.cancel()
            except Exception:
                pass
        self.dir_monitors.clear()

    def _clear_plugin_watchers(self):
        """Leállítja és leiratkoztatja az összes aktív trigger plug-int."""
        for stop_fn in self._plugin_stoppers:
            try:
                if callable(stop_fn):
                    stop_fn()
            except Exception as e:
                print(f"[G-Flow Daemon] Plugin cleanup error: {e}")
        self._plugin_stoppers.clear()

    def _on_bus_acquired(self, connection, name):
        """Regisztrálja a D-Bus metódusokat a session buszon."""
        self._session_bus = connection
        node_info = Gio.DBusNodeInfo.new_for_xml(DBUS_XML)
        self._dbus_reg_id = connection.register_object(
            OBJECT_PATH,
            node_info.interfaces[0],
            self._handle_method_call,
            None,
            None,
        )
        self._register_search_provider(connection)

    def _register_search_provider(self, connection: Gio.DBusConnection):
        node_info = Gio.DBusNodeInfo.new_for_xml(SEARCH_PROVIDER_XML)
        self._search_reg_id = connection.register_object(
            "/io/github/pelach/GFlow/SearchProvider",
            node_info.interfaces[0],
            self._on_search_method_call,
            None,
            None,
        )

    def _handle_method_call(self, connection, sender, object_path, interface_name, method_name, parameters, invocation):
        """Kezeli a CLI-ből vagy GUI-ból érkező D-Bus hívásokat."""
        if method_name == "RunFlow":
            target, context = parameters.unpack()
            ok = self.run_by_name(target, context)
            invocation.return_value(GLib.Variant("(b)", (ok,)))

        elif method_name == "ToggleFlow":
            target, = parameters.unpack()
            state = self.toggle_by_name(target)
            invocation.return_value(GLib.Variant("(b)", (state,)))

        elif method_name == "ListFlows":
            flows = load_flows()
            summary = [
                {
                    "id": f.id,
                    "name": f.name,
                    "slug": f.slug,
                    "enabled": f.enabled,
                    "show_in_menu": f.show_in_menu,
                    "show_in_files_menu": f.show_in_files_menu,
                    "show_in_widget": f.show_in_widget,
                    "color": f.color,
                    "icon": f.icon,
                    "category": f.category,
                }
                for f in flows
            ]
            invocation.return_value(GLib.Variant("(s)", (json.dumps(summary),)))

        elif method_name == "Reload":
            self.reload_watchers()
            invocation.return_value(None)

    def reload_watchers(self):
        """Újratölti a szabályokat, a mappafigyelőket, a plug-in figyelőket és a gyorsbillentyűket."""
        discover_plugins(force_reload=True)
        self.flows = load_flows()
        self._clear_dir_monitors()
        self._clear_plugin_watchers()
        self.trigger_timestamps.clear()

        self._recent_created_files.clear()

        custom_shortcuts = []

        for flow in self.flows:
            if not flow.enabled:
                continue

            for trig in flow.triggers:
                # 1. Mappaváltozás figyelő (GIO FileMonitor)
                if trig.type == "dir_changed":
                    path = trig.params.get("path", "")
                    if path:
                        gfile = Gio.File.new_for_path(path)
                        if gfile.query_exists(None):
                            monitor = gfile.monitor_directory(Gio.FileMonitorFlags.NONE, None)
                            monitor.connect("changed", self._on_dir_changed, flow.id, trig.id)
                            self.dir_monitors.append(monitor)

                # 2. Globális gyorsbillentyű összegyűjtése
                elif trig.type == "shortcut":
                    accel = trig.params.get("accel", "")
                    if accel:
                        custom_shortcuts.append((flow.slug, flow.name, accel))

                # 3. Plug-in alapú triggerek indítása
                elif trig.type not in ("time", "drive_mounted", "flow_finished"):
                    plugin = get_plugin(trig.type)
                    if plugin and hasattr(plugin, "start_watch"):
                        try:
                            def make_fire_cb(fid=flow.id, tid=trig.id):
                                return lambda context="": self._fire_specific_trigger(fid, tid, context=context)

                            stopper = plugin.start_watch(trig, make_fire_cb())
                            if stopper:
                                self._plugin_stoppers.append(stopper)
                        except Exception as e:
                            print(f"[G-Flow Daemon] Trigger plugin '{trig.type}' start error: {e}")

        if self._session_bus:
            self._session_bus.emit_signal(
                None, OBJECT_PATH, BUS_NAME, "FlowsUpdated", None
            )

        self._sync_gnome_shortcuts(custom_shortcuts)


    def _sync_gnome_shortcuts(self, shortcuts: list[tuple[str, str, str]]):
        base_schema = "org.gnome.settings-daemon.plugins.media-keys"
        item_schema = f"{base_schema}.custom-keybinding"
        prefix = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/g-flow-"

        settings = Gio.Settings.new(base_schema)
        existing_paths = list(settings.get_strv("custom-keybindings"))

        kept_paths = [p for p in existing_paths if not p.startswith(prefix)]
        active_flow_paths = []

        for slug, name, accel in shortcuts:
            path = f"{prefix}{slug}/"
            item_settings = Gio.Settings.new_with_path(item_schema, path)
            item_settings.set_string("name", f"G-Flow: {name}")
            item_settings.set_string("command", f"flow {slug}")
            item_settings.set_string("binding", accel)
            if path not in active_flow_paths:
                active_flow_paths.append(path)

        # Az árva g-flow gyorsbillentyűk kulcsainak törlése dconf-ból
        for old_path in existing_paths:
            if old_path.startswith(prefix) and old_path not in active_flow_paths:
                stale = Gio.Settings.new_with_path(item_schema, old_path)
                stale.reset("name")
                stale.reset("command")
                stale.reset("binding")

        final_paths = kept_paths + active_flow_paths
        if final_paths != existing_paths:
            settings.set_strv("custom-keybindings", final_paths)

        Gio.Settings.sync()

    def _setup_udisks_watcher(self):
        """Feliratkozik az UDisks2 D-Bus jelére meghajtók csatlakoztatásához."""
        if self._udisks_sub_id is not None:
            self.system_bus.signal_unsubscribe(self._udisks_sub_id)

        self._udisks_sub_id = self.system_bus.signal_subscribe(
            "org.freedesktop.UDisks2",
            "org.freedesktop.DBus.ObjectManager",
            "InterfacesAdded",
            "/org/freedesktop/UDisks2",
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_udisks_interfaces_added,
            None,
        )

    def _on_udisks_interfaces_added(self, connection, sender, path, interface, signal_name, parameters, user_data):
        """Akkor fut le, amikor új eszköz vagy fájlrendszer csatlakozik."""
        obj_path, interfaces = parameters.unpack()
        if "org.freedesktop.UDisks2.Filesystem" in interfaces:
            GLib.timeout_add_seconds(1, self._check_mounted_drive, obj_path)

    def _check_mounted_drive(self, obj_path):
        """Lekérdezi a csatolási útvonalat (MountPoints) az UDisks2-től."""
        try:
            proxy = Gio.DBusProxy.new_sync(
                self.system_bus,
                Gio.DBusProxyFlags.NONE,
                None,
                "org.freedesktop.UDisks2",
                obj_path,
                "org.freedesktop.UDisks2.Filesystem",
                None,
            )
            mount_points = proxy.get_cached_property("MountPoints")
            if mount_points:
                paths = mount_points.unpack()
                if paths:
                    raw_bytes = bytes(paths[0]).rstrip(b"\x00")
                    mount_path = raw_bytes.decode("utf-8", errors="ignore")
                    if mount_path:
                        self._fire_trigger_type("drive_mounted", context=mount_path)
        except Exception as e:
            print(f"[G-Flow Daemon] UDisks2 read error: {e}")
        return False

    def _on_dir_changed(self, monitor, file, other_file, event_type, flow_id, trigger_id):
        """Akkor fut le, ha egy figyelt mappában a kijelölt fájlesemény (added/modified/removed) történik."""
        flow = next((f for f in self.flows if f.id == flow_id), None)
        if not flow or not flow.enabled:
            return
        trig = next((t for t in flow.triggers if t.id == trigger_id), None)
        if not trig:
            return

        allowed = trig.params.get("events", ["added", "modified"])
        filepath = file.get_path() or ""
        now = time.time()

        matched = False
        if event_type in (Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.MOVED_IN):
            self._recent_created_files[filepath] = now
            matched = "added" in allowed

        elif event_type == Gio.FileMonitorEvent.CHANGES_DONE_HINT:
            # Ha az imént jött létre (< 0.8 mp), az Added már kezelte, nem sütjük el Modified-ként is
            created_at = self._recent_created_files.get(filepath, 0.0)
            if (now - created_at) > 0.8:
                matched = "modified" in allowed

        elif event_type in (Gio.FileMonitorEvent.DELETED, Gio.FileMonitorEvent.MOVED_OUT):
            self._recent_created_files.pop(filepath, None)
            matched = "removed" in allowed

        if matched:
            self._fire_specific_trigger(flow_id, trigger_id, context=filepath)

    def _fire_trigger_type(self, trigger_type: str, context: str = ""):
        """Elsüt minden olyan triggert, amelyik az adott típusra vár (pl. drive_mounted)."""
        for flow in self.flows:
            if not flow.enabled:
                continue
            for trig in flow.triggers:
                if trig.type == trigger_type:
                    filter_str = trig.params.get("filter", "")
                    if filter_str and filter_str not in context:
                        continue
                    self._fire_specific_trigger(flow.id, trig.id, context)

    def _can_auto_execute(self, flow: Flow) -> bool:
        """Végtelen ciklus és túl gyakori újraindulás elleni védelem automatikus triggerekhez."""
        now = time.monotonic()

        # 1. Globális megszakító (Circuit Breaker) ellenőrzése
        if now < self._circuit_broken_until:
            return False

        # 2. Szabályszintű cooldown (ugyanaz a flow ne ping-pongozzon)
        last_run = self._flow_cooldowns.get(flow.id, 0.0)
        if (now - last_run) < self.FLOW_COOLDOWN_SEC:
            print(f"[G-Flow Daemon] Cooldown aktív, kihagyva: '{flow.name}'")
            return False

        # 3. Globális burst figyelés (többszereplős körök ellen: A -> B -> C -> A)
        while self._recent_executions and (now - self._recent_executions[0]) > self.BURST_WINDOW_SEC:
            self._recent_executions.popleft()

        if len(self._recent_executions) >= self.BURST_MAX_RUNS:
            self._circuit_broken_until = now + self.CIRCUIT_PAUSE_SEC
            self._recent_executions.clear()
            print(f"[G-Flow Daemon] VÉGTELEN CIKLUS ÉSZLELVE! Triggerek szüneteltetve {self.CIRCUIT_PAUSE_SEC} mp-re.")
            self._send_loop_warning()
            return False

        # Regisztráljuk a futást
        self._flow_cooldowns[flow.id] = now
        self._recent_executions.append(now)
        return True

    def _send_loop_warning(self):
        """Asztali értesítést küld D-Buson, ha a megszakító leoldott."""
        if not self._session_bus:
            return
        try:
            self._session_bus.call(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "Notify",
                GLib.Variant(
                    "(susssasa{sv}i)",
                    (
                        "G-Flow",
                        0,
                        "dialog-warning-symbolic",
                        "Végtelen ciklus észlelve",
                        f"Túl sok automatizmus futott le egyszerre. A triggerek {int(self.CIRCUIT_PAUSE_SEC)} másodpercre szünetelnek.",
                        [],
                        {"urgency": GLib.Variant("y", 2)},
                        5000,
                    ),
                ),
                None,
                Gio.DBusCallFlags.NONE,
                -1,
                None,
                None,
            )
        except Exception as e:
            print(f"[G-Flow Daemon] Notification error: {e}")

    def _fire_specific_trigger(self, flow_id: str, trigger_id: str, context: str = ""):
        """Kiértékeli a HA ág logikáját ('any' = Bármelyik vs 'all' = Minden feltétel)."""
        flow = next((f for f in self.flows if f.id == flow_id), None)
        if not flow or not flow.enabled:
            return

        if flow.trigger_mode == "any":
            if self._can_auto_execute(flow):
                self.engine.execute_flow(flow, context=context)
        else:
            now = time.time()
            self.trigger_timestamps[(flow.id, trigger_id)] = now
            all_met = all(
                (now - self.trigger_timestamps.get((flow.id, t.id), 0)) <= 10.0
                for t in flow.triggers
            )
            if all_met:
                for t in flow.triggers:
                    self.trigger_timestamps.pop((flow.id, t.id), None)
                if self._can_auto_execute(flow):
                    self.engine.execute_flow(flow, context=context)

    def run_by_name(self, name_or_slug: str, context: str = "") -> bool:
        """Név vagy slug alapján elindít egy automatizmust (CLI vagy gyorsbillentyű hívja)."""
        target_slug = Flow.make_slug(name_or_slug)
        for flow in load_flows():
            if flow.slug == target_slug or flow.name.lower() == name_or_slug.lower() or flow.id == name_or_slug:
                return self.engine.execute_flow(flow, context=context, force=True)
        print(f"[G-Flow] Flow not found: '{name_or_slug}'")
        return False

    def toggle_by_name(self, name_or_slug: str) -> bool:
        """Ki- vagy bekapcsol egy automatizmust név alapján."""
        target_slug = Flow.make_slug(name_or_slug)
        flows = load_flows()
        for flow in flows:
            if flow.slug == target_slug or flow.name.lower() == name_or_slug.lower():
                flow.enabled = not flow.enabled
                save_flows(flows)
                self.reload_watchers()
                return flow.enabled
        return False

    def _schedule_next_minute_check(self):
        if self._schedule_timer_id is not None:
            GLib.source_remove(self._schedule_timer_id)
        delay = max(1, 60 - datetime.now().second)
        self._schedule_timer_id = GLib.timeout_add_seconds(delay, self._check_schedules)

    def _check_schedules(self) -> bool:
        self._schedule_timer_id = None
        now = datetime.now()
        current_time = now.strftime("%H:%M")
        current_day = now.weekday()
        minute_key = now.strftime("%Y-%m-%d %H:%M")

        if minute_key != self._last_schedule_key:
            for flow in self.flows:
                if not flow.enabled:
                    continue
                for trig in flow.triggers:
                    if trig.category == "schedule" and trig.type == "time":
                        if (
                            trig.params.get("time") == current_time
                            and current_day in trig.params.get("days", [])
                        ):
                            self._last_schedule_key = minute_key
                            self.engine.execute_flow(flow, context=current_time)
                            break

        self._schedule_next_minute_check()
        return False

    def _register_search_provider(self, connection: Gio.DBusConnection):
        node_info = Gio.DBusNodeInfo.new_for_xml(SEARCH_PROVIDER_XML)
        connection.register_object(
            "/io/github/pelach/GFlow/SearchProvider",
            node_info.interfaces[0],
            self._on_search_method_call,
            None,
            None,
        )

    def _match_flows(self, terms: list[str], subset: list[str] | None = None) -> list[str]:
        q = [t.lower() for t in terms if t.strip()]
        if not q:
            return []
        matched = []
        for f in load_flows():
            if subset is not None and f.id not in subset:
                continue
            haystack = f"{f.name} {f.slug}".lower()
            if all(term in haystack for term in q):
                matched.append(f.id)
        return matched

    def _on_search_method_call(
        self, connection, sender, object_path, interface_name, method_name, parameters, invocation
    ):
        if method_name == "GetInitialResultSet":
            (terms,) = parameters.unpack()
            res = self._match_flows(terms)
            invocation.return_value(GLib.Variant("(as)", (res,)))

        elif method_name == "GetSubsearchResultSet":
            prev_results, terms = parameters.unpack()
            res = self._match_flows(terms, subset=prev_results)
            invocation.return_value(GLib.Variant("(as)", (res,)))

        elif method_name == "GetResultMetas":
            (identifiers,) = parameters.unpack()
            flows_by_id = {f.id: f for f in load_flows()}
            metas = []
            for fid in identifiers:
                f = flows_by_id.get(fid)
                if not f:
                    continue
                status = "Aktív" if f.enabled else "Letiltva"
                metas.append({
                    "id": GLib.Variant("s", f.id),
                    "name": GLib.Variant("s", f.name),
                    "description": GLib.Variant("s", f"G-Flow szabály ({status}) – kattints a futtatáshoz"),
                    "gicon": GLib.Variant("s", "io.github.pelach.gflow"),
                })
            invocation.return_value(GLib.Variant("(aa{sv})", (metas,)))

        elif method_name == "ActivateResult":
            identifier, _terms, _timestamp = parameters.unpack()
            for f in load_flows():
                if f.id == identifier:
                    # Külön szálon futtatjuk, hogy ne blokkolja a D-Bus hívást
                    GLib.idle_add(lambda fl=f: self.engine.execute_flow(fl, force=True) and False)
                    break
            invocation.return_value(None)

        elif method_name == "LaunchSearch":
            # Ha a bal oldali G-Flow ikonra kattintanak az Áttekintésben, nyissa meg a UI-t
            subprocess.Popen(["flow"])
            invocation.return_value(None)