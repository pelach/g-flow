import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';


const BRIDGE_IFACE = `
<node>
  <interface name="io.github.pelach.GFlow.ShellBridge">
    <method name="ManageWindow">
      <arg type="s" name="app_filter" direction="in"/>
      <arg type="s" name="action" direction="in"/>
      <arg type="b" name="success" direction="out"/>
    </method>
    <signal name="ClipboardChanged">
      <arg type="s" name="text"/>
    </signal>
    <signal name="FocusChanged">
        <arg type="s" name="wm_class"/>
        <arg type="s" name="title"/>
    </signal>
    <signal name="MonitorsChanged">
      <arg type="i" name="total_count"/>
      <arg type="i" name="external_count"/>
      <arg type="as" name="external_names"/>
    </signal>
    <method name="GetSelection">
      <arg type="b" name="primary" direction="in"/>
      <arg type="s" name="text" direction="out"/>
    </method>
  </interface>
</node>
`;

export default class GFlowBridgeExtension extends Extension {
    enable() {
        this._selection = global.display.get_selection();
        this._clipboard = St.Clipboard.get_default();
        this._lastText = '';

        // 1. Vágólap-figyelés
        this._ownerChangedId = this._selection.connect(
            'owner-changed',
            (_sel, selectionType) => {
                if (selectionType !== Meta.SelectionType.SELECTION_CLIPBOARD)
                    return;

                this._clipboard.get_text(St.ClipboardType.CLIPBOARD, (_cb, text) => {
                    if (!text)
                        return;
                    const trimmed = text.trim();
                    if (!trimmed || trimmed === this._lastText)
                        return;
                    this._lastText = trimmed;

                    Gio.DBus.session.emit_signal(
                        null,
                        '/io/github/pelach/GFlow/ShellBridge',
                        'io.github.pelach.GFlow.ShellBridge',
                        'ClipboardChanged',
                        new GLib.Variant('(s)', [trimmed])
                    );
                });
            }
        );

        this._focusSignalId = global.display.connect('notify::focus-window', () => {
            const win = global.display.get_focus_window();
            if (!win)
                return;
            const wmClass = win.get_wm_class() || '';
            const title = win.get_title() || '';
            Gio.DBus.session.emit_signal(
                null,
                '/io/github/pelach/GFlow/ShellBridge',
                'io.github.pelach.GFlow.ShellBridge',
                'FocusChanged',
                new GLib.Variant('(ss)', [wmClass, title])
            );
        });

        // 2. D-Bus metódusok regisztrálása (ablakkezeléshez)
        this._dbusImpl = Gio.DBusExportedObject.wrapJSObject(BRIDGE_IFACE, this);
        this._dbusImpl.export(Gio.DBus.session, '/io/github/pelach/GFlow/ShellBridge');

        // 3. Külső monitorok figyelése
        this._monitorManager = global.backend.get_monitor_manager();
        this._lastMonitorSig = '';
        this._monitorDebounceId = 0;

        this._monitorsChangedId = this._monitorManager.connect('monitors-changed', () => {
            if (this._monitorDebounceId) {
                GLib.source_remove(this._monitorDebounceId);
            }
            this._monitorDebounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 400, () => {
                this._monitorDebounceId = 0;
                this._emitMonitorsChanged();
                return GLib.SOURCE_REMOVE;
            });
        });
        // 4. Felső panel gyorsindító menü
        this._indicator = new PanelMenu.Button(0.0, 'G-Flow', false);
        this._indicator.visible = false;

        const icon = new St.Icon({
            icon_name: 'io.github.pelach.gflow-symbolic',
            style_class: 'system-status-icon',
        });
        this._indicator.add_child(icon);

        this._indicator.menu.connect('open-state-changed', (_menu, isOpen) => {
            if (isOpen)
                this._rebuildPanelMenu();
        });

        Main.panel.addToStatusArea('g-flow', this._indicator);

        // Frissítés, ha a démonban változtak a szabályok
        this._flowsUpdatedSubId = Gio.DBus.session.signal_subscribe(
            null,
            'io.github.pelach.GFlow.Daemon',
            'FlowsUpdated',
            '/io/github/pelach/GFlow/Daemon',
            null,
            Gio.DBusSignalFlags.NONE,
            () => this._rebuildPanelMenu()
        );

        // Frissítés akkor is, ha a démon csak a GNOME Shell után indul el
        this._daemonWatchId = Gio.bus_watch_name(
            Gio.BusType.SESSION,
            'io.github.pelach.GFlow.Daemon',
            Gio.BusNameWatcherFlags.NONE,
            () => this._rebuildPanelMenu(),
            () => {
                if (this._indicator)
                    this._indicator.visible = false;
            }
        );
    }

    disable() {
        if (this._dbusImpl) {
            this._dbusImpl.unexport();
            this._dbusImpl = null;
        }
        if (this._selection && this._ownerChangedId) {
            this._selection.disconnect(this._ownerChangedId);
            this._ownerChangedId = null;
        }
        if (this._focusSignalId) {
            global.display.disconnect(this._focusSignalId);
            this._focusSignalId = 0;
        }
        if (this._monitorDebounceId) {
            GLib.source_remove(this._monitorDebounceId);
            this._monitorDebounceId = 0;
        }
        if (this._monitorManager && this._monitorsChangedId) {
            this._monitorManager.disconnect(this._monitorsChangedId);
            this._monitorsChangedId = 0;
        }
        if (this._flowsUpdatedSubId) {
            Gio.DBus.session.signal_unsubscribe(this._flowsUpdatedSubId);
            this._flowsUpdatedSubId = 0;
        }
        if (this._daemonWatchId) {
            Gio.bus_unwatch_name(this._daemonWatchId);
            this._daemonWatchId = 0;
        }
        if (this._indicator) {
            this._indicator.destroy();
            this._indicator = null;
        }
        this._monitorManager = null;
        this._selection = null;
        this._clipboard = null;
        
    }

    ManageWindow(appFilter, action) {
        try {
            const win = this._findTargetWindow(appFilter);
            if (!win)
                return false;

            const now = global.get_current_time();

            if (action === 'close') {
                win.delete(now);
                return true;
            }
            if (action === 'minimize') {
                win.minimize();
                return true;
            }

            // Előtérbe hozzuk és feloldjuk a minimalizálást
            if (win.minimized)
                win.unminimize();
            win.activate(now);

            if (action === 'focus')
                return true;

            if (action === 'ws-next' || action === 'ws-prev') {
                const wm = global.workspace_manager;
                const curIdx = win.get_workspace()?.index() ?? wm.get_active_workspace_index();
                const targetIdx = action === 'ws-next'
                    ? Math.min(curIdx + 1, wm.get_n_workspaces() - 1)
                    : Math.max(curIdx - 1, 0);
                const targetWs = wm.get_workspace_by_index(targetIdx);
                if (targetWs) {
                    win.change_workspace(targetWs);
                    targetWs.activate(now);
                }
                return true;
            }

            if (action === 'maximize') {
                win.maximize(Meta.MaximizeFlags.BOTH);
                return true;
            }

            if (action === 'unmaximize') {
                win.unmaximize(Meta.MaximizeFlags.BOTH);
                return true;
            }

            // Pozicionálás / csempézés előtt feloldjuk a maximalizálást
            if (win.get_maximized() !== 0)
                win.unmaximize(Meta.MaximizeFlags.BOTH);

            const monitor = win.get_monitor();
            const workArea = win.get_work_area_for_monitor(monitor);

            let x = workArea.x;
            let y = workArea.y;
            let w = workArea.width;
            let h = workArea.height;

            switch (action) {
            case 'left':
                w = Math.floor(workArea.width / 2);
                break;
            case 'right':
                w = Math.floor(workArea.width / 2);
                x = workArea.x + w;
                break;
            case 'top':
                h = Math.floor(workArea.height / 2);
                break;
            case 'bottom':
                h = Math.floor(workArea.height / 2);
                y = workArea.y + h;
                break;
            case 'top-left':
                w = Math.floor(workArea.width / 2);
                h = Math.floor(workArea.height / 2);
                break;
            case 'top-right':
                w = Math.floor(workArea.width / 2);
                h = Math.floor(workArea.height / 2);
                x = workArea.x + w;
                break;
            case 'bottom-left':
                w = Math.floor(workArea.width / 2);
                h = Math.floor(workArea.height / 2);
                y = workArea.y + h;
                break;
            case 'bottom-right':
                w = Math.floor(workArea.width / 2);
                h = Math.floor(workArea.height / 2);
                x = workArea.x + w;
                y = workArea.y + h;
                break;
            case 'center':
                w = Math.floor(workArea.width * 0.7);
                h = Math.floor(workArea.height * 0.8);
                x = workArea.x + Math.floor((workArea.width - w) / 2);
                y = workArea.y + Math.floor((workArea.height - h) / 2);
                break;
            default:
                return false;
            }

            win.move_resize_frame(true, x, y, w, h);
            return true;
        } catch (e) {
            logError(e, '[G-Flow Bridge] ManageWindow failed');
            return false;
        }
    }
    
    GetSelectionAsync(params, invocation) {
        const [primary] = params;
        const clipType = primary
            ? St.ClipboardType.PRIMARY
            : St.ClipboardType.CLIPBOARD;

        const clipboard = this._clipboard || St.Clipboard.get_default();
        clipboard.get_text(clipType, (_cb, text) => {
            invocation.return_value(new GLib.Variant('(s)', [text || '']));
        });
    }

    _findTargetWindow(appFilter) {
        const query = (appFilter || '').trim().toLowerCase();
        if (!query)
            return global.display.get_focus_window();

        const tracker = Shell.WindowTracker.get_default();
        // MRU (legutóbb fókuszált) sorrendben kérjük le az összes normál ablakot
        const actors = global.get_window_actors();
        const windows = actors
            .map(a => a.get_meta_window())
            .filter(w => w && w.get_window_type() === Meta.WindowType.NORMAL)
            .sort((a, b) => b.get_user_time() - a.get_user_time());

        for (const win of windows) {
            const wmClass = (win.get_wm_class() || '').toLowerCase();
            const wmInst = (win.get_wm_class_instance() || '').toLowerCase();
            const title = (win.get_title() || '').toLowerCase();
            const app = tracker.get_window_app(win);
            const appId = (app ? app.get_id() : '').toLowerCase();
            const appName = (app ? app.get_name() : '').toLowerCase();

            if (
                wmClass.includes(query) ||
                wmInst.includes(query) ||
                title.includes(query) ||
                appId.includes(query) ||
                appName.includes(query)
            )
                return win;
        }
        return null;
    }

    _emitMonitorsChanged() {
        const totalCount = global.display.get_n_monitors();
        const monitors = this._monitorManager.get_monitors();
        const externalNames = [];

        for (const mon of monitors) {
            if (mon.is_builtin())
                continue;
            const vendor = mon.get_vendor() || '';
            const product = mon.get_product() || '';
            const connector = mon.get_connector() || '';
            const label = [vendor, product].filter(Boolean).join(' ').trim() || connector || 'External';
            externalNames.push(`${label} (${connector})`);
        }

        const sig = `${totalCount}|${externalNames.join(',')}`;
        if (sig === this._lastMonitorSig)
            return;
        this._lastMonitorSig = sig;

        Gio.DBus.session.emit_signal(
            null,
            '/io/github/pelach/GFlow/ShellBridge',
            'io.github.pelach.GFlow.ShellBridge',
            'MonitorsChanged',
            new GLib.Variant('(iias)', [totalCount, externalNames.length, externalNames])
        );
    }
    _rebuildPanelMenu() {
        if (!this._indicator)
            return;

        Gio.DBus.session.call(
            'io.github.pelach.GFlow.Daemon',
            '/io/github/pelach/GFlow/Daemon',
            'io.github.pelach.GFlow.Daemon',
            'ListFlows',
            null,
            new GLib.VariantType('(s)'),
            Gio.DBusCallFlags.NONE,
            1000,
            null,
            (conn, res) => {
                if (!this._indicator)
                    return;
                try {
                    const [jsonStr] = conn.call_finish(res).deep_unpack();
                    const flows = JSON.parse(jsonStr).filter(f => f.enabled && f.show_in_menu);

                    // Ha nincs aktív, kitűzött flow -> az egész ikon eltűnik a panelről
                    this._indicator.visible = flows.length > 0;
                    if (flows.length === 0)
                        return;

                    this._indicator.menu.removeAll();
                    for (const flow of flows) {
                        const item = new PopupMenu.PopupMenuItem(flow.name);
                        item.connect('activate', () => {
                            Gio.DBus.session.call(
                                'io.github.pelach.GFlow.Daemon',
                                '/io/github/pelach/GFlow/Daemon',
                                'io.github.pelach.GFlow.Daemon',
                                'RunFlow',
                                new GLib.Variant('(ss)', [flow.slug, '']),
                                new GLib.VariantType('(b)'),
                                Gio.DBusCallFlags.NONE,
                                2000,
                                null,
                                null
                            );
                        });
                        this._indicator.menu.addMenuItem(item);
                    }

                    this._indicator.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
                    const openGui = new PopupMenu.PopupMenuItem('Open G-Flow...');
                    openGui.connect('activate', () => {
                        GLib.spawn_command_line_async('flow');
                    });
                    this._indicator.menu.addMenuItem(openGui);
                } catch (_e) {
                    this._indicator.visible = false;
                }
            }
        );
    }
}