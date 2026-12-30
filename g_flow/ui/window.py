import threading
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gio, Gdk, GLib

from ..model import Flow, Block, load_flows, save_flows
from ..engine import FlowEngine
from ..daemon import BUS_NAME, OBJECT_PATH
from .picker import BlockPickerDialog
from .scope import ValidityScopeDialog

import os
import threading
from pathlib import Path

PRESET_ICONS = [
    "system-run-symbolic",
    "utilities-terminal-symbolic",
    "media-playback-start-symbolic",
    "audio-speakers-symbolic",
    "audio-headphones-symbolic",
    "folder-symbolic",
    "folder-download-symbolic",
    "document-edit-symbolic",
    "weather-clear-night-symbolic",
    "weather-clear-symbolic",
    "preferences-desktop-display-symbolic",
    "preferences-system-symbolic",
    "network-wireless-symbolic",
    "bluetooth-active-symbolic",
    "battery-good-symbolic",
    "alarm-symbolic",
    "input-keyboard-symbolic",
    "edit-paste-symbolic",
    "web-browser-symbolic",
    "camera-photo-symbolic",
    "emblem-favorite-symbolic",
    "applications-games-symbolic",
    "applications-development-symbolic",
]

OP_SHORT = {
            "equals": "==",
            "not_equals": "!=",
            "contains": "contains",
            "not_contains": "!contains",
            "starts_with": "starts",
            "ends_with": "ends",
            "regex": "~=",
            "is_empty": "empty",
            "not_empty": "not empty",
            "gt": ">",
            "lt": "<",
        }


custom_dir = Path("/usr/share/g-flow/data/icons/hicolor/symbolic/actions")

def make_icon_image(icon_name: str, pixel_size: int = 20) -> Gtk.Widget:
    svg_path = custom_dir / f"{icon_name}.svg"
    if svg_path.is_file():
        gfile = Gio.File.new_for_path(str(svg_path))
        paintable = Gtk.IconPaintable.new_for_file(gfile, pixel_size, 1)
        img = Gtk.Image.new_from_paintable(paintable)
        img.set_pixel_size(pixel_size)
        return img
    img = Gtk.Image.new_from_icon_name(icon_name)
    img.set_pixel_size(pixel_size)
    return img


def notify_daemon_reload():
    """Szól a háttérben futó daemonnak D-Bus-on, hogy töltse újra a szabályokat."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        proxy = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, BUS_NAME, OBJECT_PATH, BUS_NAME, None
        )
        if proxy.get_name_owner():
            proxy.call_sync("Reload", None, Gio.DBusCallFlags.NONE, -1, None)
    except Exception:
        pass


def rgba_to_hex(rgba: Gdk.RGBA) -> str:
    r = max(0, min(255, int(round(rgba.red * 255))))
    g = max(0, min(255, int(round(rgba.green * 255))))
    b = max(0, min(255, int(round(rgba.blue * 255))))
    return f"#{r:02x}{g:02x}{b:02x}"


def build_dynamic_card_css(flows: list[Flow]) -> str:
    """Legenerálja az összes flow kártyájának színátmenetes és kontrasztos CSS szabályát."""
    rules = [
        """
        .gflow-card {
            border-radius: 16px;
            padding: 14px;
            box-shadow: 0 2px 6px rgba(0, 0, 0, 0.16);
            transition: transform 120ms ease, box-shadow 120ms ease;
        }
        .gflow-card:hover {
            box-shadow: 0 5px 14px rgba(0, 0, 0, 0.26);
        }
        .gflow-card-btn {
            border-radius: 999px;
            min-width: 28px;
            min-height: 28px;
            padding: 2px;
        }
        .gflow-badge {
            font-size: 0.78em;
            font-weight: 700;
            padding: 2px 8px;
            border-radius: 999px;
            background-color: alpha(currentColor, 0.12);
        }
        .gflow-if-pill {
            font-size: 0.76em;
            font-weight: 700;
            padding: 2px 9px;
            border-radius: 999px;
            background-color: alpha(@accent_bg_color, 0.18);
            color: @accent_color;
        }
        """
    ]

    for f in flows:
        rgba = Gdk.RGBA()
        if not rgba.parse(f.color or "#3584e4"):
            rgba.parse("#3584e4")

        r1, g1, b1 = min(1.0, rgba.red * 1.12), min(1.0, rgba.green * 1.12), min(1.0, rgba.blue * 1.12)
        r2, g2, b2 = rgba.red * 0.80, rgba.green * 0.80, rgba.blue * 0.80

        luminance = 0.2126 * rgba.red + 0.7152 * rgba.green + 0.0722 * rgba.blue
        fg = "#1c1c1e" if luminance > 0.58 else "#ffffff"
        btn_bg = "rgba(0, 0, 0, 0.12)" if luminance > 0.58 else "rgba(255, 255, 255, 0.18)"
        btn_hover = "rgba(0, 0, 0, 0.22)" if luminance > 0.58 else "rgba(255, 255, 255, 0.30)"

        c_top = f"rgb({int(r1 * 255)}, {int(g1 * 255)}, {int(b1 * 255)})"
        c_bot = f"rgb({int(r2 * 255)}, {int(g2 * 255)}, {int(b2 * 255)})"

        rules.append(
            f"""
            .gflow-card-{f.id} {{
                background-image: linear-gradient(145deg, {c_top}, {c_bot});
                color: {fg};
            }}
            .gflow-card-{f.id} .gflow-card-btn {{
                background-color: {btn_bg};
                color: {fg};
            }}
            .gflow-card-{f.id} .gflow-card-btn:hover {{
                background-color: {btn_hover};
            }}
            """
        )
    return "\n".join(rules)


class FlowEditorPage(Adw.NavigationPage):
    """Egyetlen automatizmus szerkesztő nézete (Fókusz: When -> Then -> Scope)."""

    def __init__(self, flow: Flow, is_new: bool, on_save_callback, on_delete_callback):
        super().__init__(title=flow.name if not is_new else "New Automation")
        self.flow = flow
        self.is_new = is_new
        self.on_save_callback = on_save_callback
        self.on_delete_callback = on_delete_callback

        self.trigger_rows = []
        self.action_rows = []
        self._selected_icon = flow.icon or "system-run-symbolic"

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()

        if not is_new:
            del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete Flow")
            del_btn.add_css_class("destructive-action")
            del_btn.connect("clicked", lambda _: self.on_delete_callback(self.flow))
            header.pack_end(del_btn)

        toolbar.add_top_bar(header)
        page = Adw.PreferencesPage()

        # 0. Kompakt fejléc-kártya: Név + Ikon/Szín + Összecsukható beállítások
        info_group = Adw.PreferencesGroup()
        self.name_entry = Adw.EntryRow(title="Automation Name")
        self.name_entry.set_text(flow.name)
        self.name_entry.connect("changed", self._on_name_changed)

        # Szín- és ikonválasztó közvetlenül a név sorának jobb szélén
        style_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)

        color_dialog = Gtk.ColorDialog(title="Choose Flow Color", with_alpha=False)
        self.color_btn = Gtk.ColorDialogButton(dialog=color_dialog, tooltip_text="Card Color")
        init_rgba = Gdk.RGBA()
        if not init_rgba.parse(flow.color or "#3584e4"):
            init_rgba.parse("#3584e4")
        self.color_btn.set_rgba(init_rgba)
        style_box.append(self.color_btn)

        self.icon_preview = make_icon_image(self._selected_icon, 18)
        icon_btn = Gtk.MenuButton(tooltip_text="Select Card Icon")
        icon_btn.set_child(self.icon_preview)
        icon_btn.set_popover(self._build_icon_popover(icon_btn))
        style_box.append(icon_btn)

        self.name_entry.add_suffix(style_box)
        info_group.add(self.name_entry)

        # Összecsukható részletbeállítások (CLI, kategória, kitűzések)
        self.meta_expander = Adw.ExpanderRow(
            title="Pinning, Category &amp; CLI",
            subtitle=self._build_meta_subtitle(),
        )

        self.slug_row = Adw.ActionRow(
            title="CLI Command",
            subtitle=f"flow {Flow.make_slug(flow.name)}",
        )
        self.meta_expander.add_row(self.slug_row)

        self.category_entry = Adw.EntryRow(title="Category / Folder (optional)")
        self.category_entry.set_text(flow.category or "")
        self.category_entry.connect("changed", lambda _: self._refresh_meta_subtitle())
        existing_cats = sorted({f.category.strip() for f in load_flows() if f.category and f.category.strip()})
        if existing_cats:
            cat_btn = Gtk.MenuButton(
                icon_name="pan-down-symbolic",
                tooltip_text="Choose Existing Category",
                valign=Gtk.Align.CENTER,
            )
            cat_btn.add_css_class("flat")
            cat_pop = Gtk.Popover()
            cat_list = Gtk.ListBox()
            cat_list.add_css_class("boxed-list")
            cat_list.set_selection_mode(Gtk.SelectionMode.NONE)
            for cat in existing_cats:
                crow = Adw.ActionRow(title=GLib.markup_escape_text(cat, -1))
                crow.set_activatable(True)
                crow.connect("activated", lambda _r, c=cat, p=cat_pop: (self.category_entry.set_text(c), p.popdown()))
                cat_list.append(crow)
            cat_pop.set_child(cat_list)
            cat_btn.set_popover(cat_pop)
            self.category_entry.add_suffix(cat_btn)
        self.meta_expander.add_row(self.category_entry)

        self.menu_switch = Adw.SwitchRow(
            title="Show in Top Bar Menu",
            subtitle="Pin to the GNOME panel quick-run menu",
            active=flow.show_in_menu,
        )
        self.menu_switch.connect("notify::active", lambda *_: self._refresh_meta_subtitle())
        self.meta_expander.add_row(self.menu_switch)

        self.files_menu_switch = Adw.SwitchRow(
            title="Show in Files Context Menu",
            subtitle="Add to Nautilus right-click Quick Actions",
            active=flow.show_in_files_menu,
        )
        self.files_menu_switch.connect("notify::active", lambda *_: self._refresh_meta_subtitle())
        self.meta_expander.add_row(self.files_menu_switch)

        self.widget_switch = Adw.SwitchRow(
            title="Show in Desktop Widget",
            subtitle="Display in the grid-desktop G-Flow widget",
            active=flow.show_in_widget,
        )
        self.widget_switch.connect("notify::active", lambda *_: self._refresh_meta_subtitle())
        self.meta_expander.add_row(self.widget_switch)

        info_group.add(self.meta_expander)
        page.add(info_group)

        # 1. WHEN (HA ág)
        self.when_group = Adw.PreferencesGroup(
            title="When",
            description="Events that start this automation (leave empty for manual / CLI run).",
        )
        add_trig_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add Trigger")
        add_trig_btn.add_css_class("flat")
        add_trig_btn.connect("clicked", self._open_trigger_picker)
        self.when_group.set_header_suffix(add_trig_btn)

        self.trig_mode_row = Adw.ComboRow(title="Trigger Logic")
        self.trig_mode_row.set_model(Gtk.StringList.new(["Any trigger fires (OR)", "All triggers fire (AND)"]))
        self.trig_mode_row.set_selected(1 if flow.trigger_mode == "all" else 0)
        self.when_group.add(self.trig_mode_row)
        page.add(self.when_group)

        # 2. THEN (AKKOR ág)
        self.then_group = Adw.PreferencesGroup(
            title="Then",
            description="Steps executed in order when triggered.",
        )
        add_act_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add Action")
        add_act_btn.add_css_class("flat")
        add_act_btn.connect("clicked", self._open_action_picker)
        self.then_group.set_header_suffix(add_act_btn)
        page.add(self.then_group)

        # 3. VALIDITY SCOPE
        scope_group = Adw.PreferencesGroup()
        self.scope_row = Adw.ActionRow(title="Validity Scope")
        self.scope_row.set_activatable(True)
        self.scope_row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.scope_row.connect("activated", self._open_scope_dialog)
        scope_group.add(self.scope_row)
        page.add(scope_group)

        # 4. Mentés gomb
        save_group = Adw.PreferencesGroup()
        self.save_btn = Gtk.Button(label="Save Automation")
        self.save_btn.add_css_class("suggested-action")
        self.save_btn.connect("clicked", self._on_save)
        save_group.add(self.save_btn)
        page.add(save_group)

        toolbar.set_content(page)
        self.set_child(toolbar)

        self._refresh_triggers()
        self._refresh_actions()
        self._update_scope_summary()
        self._validate_name()

    def _build_meta_subtitle(self) -> str:
        parts = [f"flow {Flow.make_slug(self.name_entry.get_text() if hasattr(self, 'name_entry') else self.flow.name)}"]
        cat = self.category_entry.get_text().strip() if hasattr(self, "category_entry") else (self.flow.category or "")
        if cat:
            parts.append(cat)
        pins = []
        if getattr(self, "menu_switch", None) and self.menu_switch.get_active():
            pins.append("Top Bar")
        elif not hasattr(self, "menu_switch") and self.flow.show_in_menu:
            pins.append("Top Bar")
        if getattr(self, "files_menu_switch", None) and self.files_menu_switch.get_active():
            pins.append("Files")
        elif not hasattr(self, "files_menu_switch") and self.flow.show_in_files_menu:
            pins.append("Files")
        if getattr(self, "widget_switch", None) and self.widget_switch.get_active():
            pins.append("Widget")
        elif not hasattr(self, "widget_switch") and self.flow.show_in_widget:
            pins.append("Widget")
        if pins:
            parts.append("Pinned: " + ", ".join(pins))
        return GLib.markup_escape_text(" · ".join(parts), -1)

    def _refresh_meta_subtitle(self):
        if hasattr(self, "meta_expander"):
            self.meta_expander.set_subtitle(self._build_meta_subtitle())

    def _build_icon_popover(self, menu_btn: Gtk.MenuButton) -> Gtk.Popover:
        popover = Gtk.Popover()
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=8,
            margin_top=10,
            margin_bottom=10,
            margin_start=10,
            margin_end=10,
        )

        # 1. Felül: gyorskereső a rács szűréséhez
        search_entry = Gtk.SearchEntry(placeholder_text="Search icons...")
        box.append(search_entry)

        # 2. Középen: görgethető FlowBox (fix magassággal, hogy ne nőjön nagyra)
        scrolled = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            min_content_width=240,
            max_content_height=210,
            propagate_natural_height=True,
        )

        flowbox = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            max_children_per_line=6,
            min_children_per_line=6,
            column_spacing=4,
            row_spacing=4,
            valign=Gtk.Align.START,
        )
        scrolled.set_child(flowbox)
        box.append(scrolled)

        # 3. Alul: a jelenlegi ikon nevének beírása / szerkesztése
        custom_entry = Gtk.Entry(
            text=self._selected_icon,
            placeholder_text="Icon name (e.g. branch-symbolic)",
        )
        box.append(custom_entry)

        updating = {"lock": False}

        def _update_preview(icon_name: str):
            clean = icon_name.strip() or "system-run-symbolic"
            self._selected_icon = clean
            svg_path = custom_dir / f"{clean}.svg"
            if svg_path.is_file():
                paintable = Gtk.IconPaintable.new_for_file(
                    Gio.File.new_for_path(str(svg_path)), 18, 1
                )
                self.icon_preview.set_from_paintable(paintable)
            else:
                self.icon_preview.set_from_icon_name(clean)

        def _set_icon_from_preset(icon_name: str):
            _update_preview(icon_name)
            updating["lock"] = True
            custom_entry.set_text(self._selected_icon)
            updating["lock"] = False
            popover.popdown()

        def _on_entry_changed(entry: Gtk.Entry):
            if updating["lock"]:
                return
            _update_preview(entry.get_text())

        all_icons = list(PRESET_ICONS)
        if custom_dir.is_dir():
            for svg in sorted(custom_dir.glob("*-symbolic.svg")):
                name = svg.stem
                if name not in all_icons:
                    all_icons.append(name)
       

        # Ikonok betöltése
        icon_buttons = []
        for ic in all_icons:
            btn = Gtk.Button(tooltip_text=ic)
            btn.add_css_class("flat")
            img = make_icon_image(ic, 20)  # <-- _make_icon_image helyett
            btn.set_child(img)
            btn.connect("clicked", lambda _b, name=ic: _set_icon_from_preset(name))
            flowbox.append(btn)
            # FlowBoxChild-ként tároljuk a szűréshez
            icon_buttons.append((btn.get_parent(), ic.lower()))

        # Élő szűrés kereséskor
        def _on_search_changed(entry: Gtk.SearchEntry):
            q = entry.get_text().strip().lower()
            for child, name in icon_buttons:
                child.set_visible(not q or q in name)

        search_entry.connect("search-changed", _on_search_changed)
        custom_entry.connect("changed", _on_entry_changed)
        custom_entry.connect("activate", lambda _e: popover.popdown())

        popover.set_child(box)
        return popover

    def _update_scope_summary(self):
        s = self.flow.scope
        parts = []
        if s.time_enabled:
            parts.append(f"{s.start_time}–{s.end_time}")
        else:
            parts.append("All Day")
        if s.conditions:
            parts.append(f"{len(s.conditions)} condition(s)")
        self.scope_row.set_subtitle(" · ".join(parts))

    def _refresh_triggers(self):
        for r in self.trigger_rows:
            self.when_group.remove(r)
        self.trigger_rows.clear()

        # A Trigger Logic sor csak akkor kell, ha legalább 2 trigger van
        self.trig_mode_row.set_visible(len(self.flow.triggers) > 1)

        for idx, trig in enumerate(self.flow.triggers):
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(trig.label, -1),
                subtitle=GLib.markup_escape_text(trig.subtitle, -1),
            )
            row.set_activatable(True)
            row.connect("activated", lambda _, i=idx: self._edit_trigger(i))
            del_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
            del_btn.add_css_class("flat")
            del_btn.connect("clicked", lambda _, i=idx: self._remove_trigger(i))
            row.add_suffix(del_btn)
            self.when_group.add(row)
            self.trigger_rows.append(row)

    def _remove_trigger(self, idx: int):
        self.flow.triggers.pop(idx)
        self._refresh_triggers()

    def _refresh_actions(self):
        for row in self.action_rows:
            self.then_group.remove(row)
        self.action_rows.clear()

        total = len(self.flow.actions)
        for idx, act in enumerate(self.flow.actions):
            params = act.params if isinstance(act.params, dict) else {}
            match_op = params.get("match_op", "")
            match_val = params.get("match_context", "").strip()
            if not match_op and match_val:
                match_op = "equals"

            # Régi formátumú felirat tisztítása, ha még benne maradt volna
            clean_sub = act.subtitle
            if match_val and f" (if {{context}} == '{match_val}')" in clean_sub:
                clean_sub = clean_sub.replace(f" (if {{context}} == '{match_val}')", "")

            row = Adw.ActionRow(
                title=GLib.markup_escape_text(f"{idx + 1}. {act.label}", -1),
                subtitle=GLib.markup_escape_text(clean_sub, -1),
            )
            row.set_activatable(True)
            row.connect("activated", lambda _, i=idx: self._edit_action(i))

            has_branch = act.type == "toggle_flow" and match_op and match_op != "always"
            if has_branch:
                branch_icon = Gtk.Image.new_from_icon_name("format-indent-more-symbolic")
                branch_icon.add_css_class("dim-label")
                row.add_prefix(branch_icon)

                op_txt = OP_SHORT.get(match_op, match_op)
                badge_txt = f"IF {op_txt}" if match_op in ("is_empty", "not_empty") else f"IF {op_txt} '{match_val}'"
                if_badge = Gtk.Label(
                    label=badge_txt,
                    valign=Gtk.Align.CENTER,
                )
                if_badge.add_css_class("gflow-if-pill")
                row.add_suffix(if_badge)

            btn_box = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL,
                spacing=2,
                valign=Gtk.Align.CENTER,
            )

            if idx > 0:
                up_btn = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="Move up")
                up_btn.add_css_class("flat")
                up_btn.connect("clicked", self._move_action, idx, -1)
                btn_box.append(up_btn)

            if idx < total - 1:
                down_btn = Gtk.Button(icon_name="go-down-symbolic", tooltip_text="Move down")
                down_btn.add_css_class("flat")
                down_btn.connect("clicked", self._move_action, idx, 1)
                btn_box.append(down_btn)

            del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Remove action")
            del_btn.add_css_class("flat")
            del_btn.connect("clicked", self._remove_action, idx)
            btn_box.append(del_btn)

            row.add_suffix(btn_box)
            self.then_group.add(row)
            self.action_rows.append(row)

    def _remove_action(self, _btn, idx: int):
        self.flow.actions.pop(idx)
        self._refresh_actions()

    def _move_action(self, _btn, idx: int, delta: int):
        new_idx = idx + delta
        if 0 <= new_idx < len(self.flow.actions):
            actions = self.flow.actions
            actions[idx], actions[new_idx] = actions[new_idx], actions[idx]
            self._refresh_actions()

    def _open_trigger_picker(self, _):
        dlg = BlockPickerDialog("trigger", on_selected=self._on_trigger_added)
        dlg.set_transient_for(self.get_root())
        dlg.present()

    def _on_trigger_added(self, block: Block):
        self.flow.triggers.append(block)
        self._refresh_triggers()

    def _open_action_picker(self, _):
        dlg = BlockPickerDialog(
            "action",
            on_selected=self._on_action_added,
            prior_actions=list(self.flow.actions),
            triggers=list(self.flow.triggers),
        )
        dlg.set_transient_for(self.get_root())
        dlg.present()

    def _on_action_added(self, block: Block):
        self.flow.actions.append(block)
        self._refresh_actions()

    def _open_scope_dialog(self, _):
        ValidityScopeDialog(self.flow.scope, on_saved=lambda _: self._update_scope_summary()).present(self)

    def _on_save(self, _):
        if not self._validate_name():
            return
        name = self.name_entry.get_text().strip()
        self.flow.name = name
        self.flow.slug = Flow.make_slug(name)
        self.flow.category = self.category_entry.get_text().strip()
        self.flow.color = rgba_to_hex(self.color_btn.get_rgba())
        self.flow.icon = self._selected_icon.strip() or "system-run-symbolic"
        self.flow.show_in_menu = self.menu_switch.get_active()
        self.flow.show_in_files_menu = self.files_menu_switch.get_active()
        self.flow.show_in_widget = self.widget_switch.get_active()
        self.flow.trigger_mode = "all" if self.trig_mode_row.get_selected() == 1 else "any"
        self.on_save_callback(self.flow, self.is_new)

    def _edit_trigger(self, idx: int):
        def on_updated(updated: Block):
            self.flow.triggers[idx] = updated
            self._refresh_triggers()

        dlg = BlockPickerDialog("trigger", on_selected=on_updated, edit_block=self.flow.triggers[idx])
        dlg.set_transient_for(self.get_root())
        dlg.present()

    def _edit_action(self, idx: int):
        def on_updated(updated: Block):
            self.flow.actions[idx] = updated
            self._refresh_actions()

        dlg = BlockPickerDialog(
            "action",
            on_selected=on_updated,
            edit_block=self.flow.actions[idx],
            prior_actions=list(self.flow.actions[:idx]),
            triggers=list(self.flow.triggers),
        )
        dlg.set_transient_for(self.get_root())
        dlg.present()

    def _validate_name(self) -> bool:
        raw_name = self.name_entry.get_text().strip()
        if not raw_name:
            self.name_entry.add_css_class("error")
            self.slug_row.set_subtitle("Name cannot be empty")
            self.save_btn.set_sensitive(False)
            return False

        candidate_slug = Flow.make_slug(raw_name)
        conflict = any(
            f.slug == candidate_slug and f.id != self.flow.id
            for f in load_flows()
        )
        if conflict:
            self.name_entry.add_css_class("error")
            self.slug_row.set_subtitle(f"flow {candidate_slug}  —  already in use!")
            self.save_btn.set_sensitive(False)
            return False

        self.name_entry.remove_css_class("error")
        self.slug_row.set_subtitle(f"flow {candidate_slug}")
        self.save_btn.set_sensitive(True)
        self._refresh_meta_subtitle()
        return True

    def _on_name_changed(self, entry):
        name = entry.get_text().strip() or "New Flow"
        self.set_title(name)
        self._validate_name()


class MainWindow(Adw.ApplicationWindow):
    """A G-Flow főablaka oldalsávval és kártyás/listás nézetváltóval."""

    AUTO_FILTERS = [
        ("all", "All Flows", "view-grid-symbolic"),
        ("manual", "Manual / CLI", "media-playback-start-symbolic"),
        ("automations", "Automations", "alarm-symbolic"),
        ("shortcuts", "Keyboard Shortcuts", "input-keyboard-symbolic"),
        ("menu", "Top Bar Menu", "open-menu-symbolic"),
        ("files", "Files Quick Actions", "folder-symbolic"),
        ("widget", "Desktop Widget", "preferences-desktop-wallpaper-symbolic"),
    ]

    def __init__(self, app):
        super().__init__(application=app, title="G-Flow")

        self.set_default_size(900, 640)
        self.engine = FlowEngine(on_flows_changed=self._reload_view)

        self._active_filter_type = "auto"   # 'auto' vagy 'category'
        self._active_filter_value = "all"
        self._view_mode = "grid"            # 'grid' vagy 'list'
        self._suppress_sidebar_signal = False

        # Dinamikus kártya CSS betöltő
        self.css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            self.css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self.nav = Adw.NavigationView()
        self.set_content(self.nav)

        # Főoldal: Adw.NavigationSplitView (bal: kategóriák, jobb: kártyák/lista)
        self.home_page = Adw.NavigationPage(title="G-Flow")
        self.split_view = Adw.NavigationSplitView()
        self.split_view.set_min_sidebar_width(210)
        self.split_view.set_max_sidebar_width(270)

        # --- BAL OLDALSÁV (Library + Categories) ---
        sidebar_page = Adw.NavigationPage(title="Library")
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar()

        # Főmenü a Library mellett (Nautilus stílus)
        menu_model = Gio.Menu()
        top_section = Gio.Menu()
        top_section.append("Reload Daemon", "win.reload-daemon")
        top_section.append("Open Flows Folder", "win.open-flows-folder")
        menu_model.append_section(None, top_section)

        about_section = Gio.Menu()
        about_section.append("About G-Flow", "win.about")
        menu_model.append_section(None, about_section)

        menu_btn = Gtk.MenuButton(
            icon_name="view-more-symbolic",
            tooltip_text="Main Menu",
            menu_model=menu_model,
        )
        sidebar_header.pack_end(menu_btn)

        sidebar_toolbar.add_top_bar(sidebar_header)

        self.sidebar_list = Gtk.ListBox()
        self.sidebar_list.add_css_class("navigation-sidebar")
        self.sidebar_list.connect("row-selected", self._on_sidebar_row_selected)

        sidebar_scroll = Gtk.ScrolledWindow(vexpand=True)
        sidebar_scroll.set_child(self.sidebar_list)
        sidebar_toolbar.set_content(sidebar_scroll)
        sidebar_page.set_child(sidebar_toolbar)
        self.split_view.set_sidebar(sidebar_page)

        # --- JOBB TARTALOM TERÜLET ---
        self.content_page = Adw.NavigationPage(title="All Flows")
        content_toolbar = Adw.ToolbarView()
        content_header = Adw.HeaderBar()

        # Alsó sáv (csak keskeny ablaknál látszik)
        self.bottom_bar = Gtk.ActionBar(visible=False)

        self.show_sidebar_btn = Gtk.Button(
            icon_name="sidebar-show-symbolic",
            tooltip_text="Show Library",
        )
        self.show_sidebar_btn.connect(
            "clicked", lambda _: self.split_view.set_show_content(False)
        )
        self.bottom_bar.pack_start(self.show_sidebar_btn)
        content_toolbar.add_bottom_bar(self.bottom_bar)


        # Nézetváltó (Kártyás / Listás)
        view_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        view_box.add_css_class("linked")

        self.grid_toggle = Gtk.ToggleButton(
            icon_name="view-grid-symbolic",
            tooltip_text="Card Grid View",
            active=True,
        )
        self.list_toggle = Gtk.ToggleButton(
            icon_name="view-list-symbolic",
            tooltip_text="Detailed List View",
            group=self.grid_toggle,
        )
        self.grid_toggle.connect("toggled", self._on_view_mode_toggled)
        view_box.append(self.grid_toggle)
        view_box.append(self.list_toggle)
        content_header.pack_end(view_box)

        # Új flow gomb
        add_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Create New Flow")
        add_btn.add_css_class("suggested-action")
        add_btn.connect("clicked", self._on_create_flow)
        content_header.pack_end(add_btn)

        content_toolbar.add_top_bar(content_header)

        # Stack a Kártyás (grid) és a Listás (list) nézet között
        self.view_stack = Gtk.Stack()
        self.view_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        # 1. Kártyás rács oldal
        grid_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.flow_box = Gtk.FlowBox(
            valign=Gtk.Align.START,
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=True,
            min_children_per_line=1,
            max_children_per_line=5,
            column_spacing=14,
            row_spacing=14,
            margin_top=18,
            margin_bottom=18,
            margin_start=18,
            margin_end=18,
        )
        grid_scroll.set_child(self.flow_box)
        self.view_stack.add_named(grid_scroll, "grid")

        # 2. Listás oldal
        pref_page = Adw.PreferencesPage()
        self.list_group = Adw.PreferencesGroup(
            title="Automations",
            description="Click a flow to edit, press Play to run manually, or invoke via CLI: flow &lt;name&gt;",
        )
        pref_page.add(self.list_group)
        self.view_stack.add_named(pref_page, "list")

        content_toolbar.set_content(self.view_stack)
        self.content_page.set_child(content_toolbar)
        self.split_view.set_content(self.content_page)

        self.home_page.set_child(self.split_view)
        self.nav.add(self.home_page)

        self.flow_rows = []

        def _safe_reload():
            if self.nav.get_visible_page() == self.home_page:
                self._reload_view()
            return False

        self._flows_updated_sub = None
        try:
            self._session_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._flows_updated_sub = self._session_bus.signal_subscribe(
                None,
                BUS_NAME,
                "FlowsUpdated",
                OBJECT_PATH,
                None,
                Gio.DBusSignalFlags.NONE,
                lambda *_: GLib.idle_add(_safe_reload),
            )
        except Exception:
            self._session_bus = None

        self.connect("notify::is-active", lambda *_: _safe_reload() if self.is_active() else None)

        # Reszponzív töréspont: 700sp alatt összecsukja az oldalsávot
        bp = Adw.Breakpoint.new(
            Adw.BreakpointCondition.parse("max-width: 700sp")
        )
        grid_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        bp.add_setter(self.split_view, "collapsed", True)
        bp.add_setter(self.split_view, "show-content", True)
        bp.add_setter(self.bottom_bar, "visible", True)
        self.add_breakpoint(bp)

        self._register_window_actions()

        self._reload_view()

    def _matches_filter(self, f: Flow, ftype: str, fval: str) -> bool:
        if ftype == "category":
            return (f.category or "").strip().lower() == fval.lower()

        if fval == "all":
            return True
        if fval == "manual":
            non_manual = [t for t in f.triggers if t.type != "shortcut"]
            return len(non_manual) == 0
        if fval == "automations":
            return any(t.type != "shortcut" for t in f.triggers)
        if fval == "shortcuts":
            return any(t.type == "shortcut" for t in f.triggers)
        if fval == "menu":
            return bool(f.show_in_menu)
        if fval == "files":
            return bool(f.show_in_files_menu)
        if fval == "widget":
            return bool(f.show_in_widget)
        return True

    def _rebuild_sidebar(self, flows: list[Flow]):
        self._suppress_sidebar_signal = True
        while (child := self.sidebar_list.get_first_child()) is not None:
            self.sidebar_list.remove(child)

        selected_row = None

        lib_hdr = Gtk.ListBoxRow(selectable=False, activatable=False)
        lib_lbl = Gtk.Label(
            label="Library",
            xalign=0,
            margin_top=8,
            margin_bottom=4,
            margin_start=12,
        )
        lib_lbl.add_css_class("caption-heading")
        lib_lbl.add_css_class("dim-label")
        lib_hdr.set_child(lib_lbl)
        self.sidebar_list.append(lib_hdr)

        for key, title, icon_name in self.AUTO_FILTERS:
            count = sum(1 for f in flows if self._matches_filter(f, "auto", key))
            row = self._make_sidebar_row(title, icon_name, count, "auto", key)
            self.sidebar_list.append(row)
            if self._active_filter_type == "auto" and self._active_filter_value == key:
                selected_row = row

        categories = sorted({f.category.strip() for f in flows if f.category and f.category.strip()})
        if categories:
            cat_hdr = Gtk.ListBoxRow(selectable=False, activatable=False)
            cat_lbl = Gtk.Label(
                label="Categories",
                xalign=0,
                margin_top=14,
                margin_bottom=4,
                margin_start=12,
            )
            cat_lbl.add_css_class("caption-heading")
            cat_lbl.add_css_class("dim-label")
            cat_hdr.set_child(cat_lbl)
            self.sidebar_list.append(cat_hdr)

            for cat in categories:
                count = sum(1 for f in flows if self._matches_filter(f, "category", cat))
                row = self._make_sidebar_row(cat, "folder-symbolic", count, "category", cat)
                self.sidebar_list.append(row)
                if self._active_filter_type == "category" and self._active_filter_value == cat:
                    selected_row = row

        if selected_row is None:
            self._active_filter_type = "auto"
            self._active_filter_value = "all"
            selected_row = self.sidebar_list.get_row_at_index(1)

        if selected_row is not None:
            self.sidebar_list.select_row(selected_row)
            self.content_page.set_title(selected_row.filter_title)

        self._suppress_sidebar_signal = False

    def _make_sidebar_row(self, title: str, icon_name: str, count: int, ftype: str, fval: str) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.filter_type = ftype
        row.filter_value = fval
        row.filter_title = title

        box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=10,
            margin_top=8,
            margin_bottom=8,
            margin_start=10,
            margin_end=10,
        )
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        lbl = Gtk.Label(label=title, xalign=0, hexpand=True)
        lbl.set_ellipsize(3)
        box.append(lbl)

        badge = Gtk.Label(label=str(count))
        badge.add_css_class("dim-label")
        badge.add_css_class("caption")
        box.append(badge)

        row.set_child(box)
        return row

    def _on_sidebar_row_selected(self, _listbox, row):
        if self._suppress_sidebar_signal or row is None or not hasattr(row, "filter_type"):
            return
        self._active_filter_type = row.filter_type
        self._active_filter_value = row.filter_value
        self.content_page.set_title(row.filter_title)
        self._reload_view(rebuild_sidebar=False)

    def _on_view_mode_toggled(self, btn: Gtk.ToggleButton):
        self._view_mode = "grid" if btn.get_active() else "list"
        self.view_stack.set_visible_child_name(self._view_mode)

    def _reload_view(self, rebuild_sidebar: bool = True):
        all_flows = load_flows()
        self.css_provider.load_from_data(build_dynamic_card_css(all_flows).encode("utf-8"))

        if rebuild_sidebar:
            self._rebuild_sidebar(all_flows)

        filtered = [
            f for f in all_flows
            if self._matches_filter(f, self._active_filter_type, self._active_filter_value)
        ]

        while (child := self.flow_box.get_first_child()) is not None:
            self.flow_box.remove(child)

        for f in filtered:
            self.flow_box.append(self._build_flow_card(f))

        for r in self.flow_rows:
            self.list_group.remove(r)
        self.flow_rows.clear()

        self.list_group.set_title(self.content_page.get_title())

        if not filtered:
            empty = Adw.ActionRow(
                title="No flows in this view",
                subtitle="Create a new flow with the + button or change the filter on the left.",
            )
            self.list_group.add(empty)
            self.flow_rows.append(empty)
            return

        for f in filtered:
            trig_summary = ", ".join(t.label for t in f.triggers) or "Manual / CLI only"
            act_summary = " → ".join(a.label for a in f.actions) or "No actions"
            cat_prefix = f"[{f.category}]  " if f.category else ""
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(f.name, -1),
                subtitle=GLib.markup_escape_text(
                    f"{cat_prefix}When: {trig_summary}  |  Then: {act_summary}  (cli: flow {f.slug})", -1
                ),
            )
            icon_img = make_icon_image(f.icon or "system-run-symbolic", 20)
            row.add_prefix(icon_img)

            row.set_activatable(True)
            row.connect("activated", lambda _, target=f: self._open_editor(target, is_new=False))

            run_btn = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text="Run Now", valign=Gtk.Align.CENTER)
            run_btn.add_css_class("flat")
            run_btn.connect("clicked", self._on_play_clicked, f)
            row.add_suffix(run_btn)

            sw = Gtk.Switch(active=f.enabled, valign=Gtk.Align.CENTER)
            sw.connect("state-set", lambda _, state, target=f: self._on_toggle_enabled(target, state))
            row.add_suffix(sw)

            self.list_group.add(row)
            self.flow_rows.append(row)

    def _build_flow_card(self, flow: Flow) -> Gtk.Widget:
        card = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            width_request=175,
            height_request=112,
        )
        card.add_css_class("gflow-card")
        card.add_css_class(f"gflow-card-{flow.id}")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        icon = make_icon_image(flow.icon or "system-run-symbolic", 28)
        icon.set_halign(Gtk.Align.START)
        icon.set_hexpand(True)
        top_row.append(icon)

        play_btn = Gtk.Button(
            icon_name="media-playback-start-symbolic",
            tooltip_text="Run Now",
            valign=Gtk.Align.CENTER,
        )
        play_btn.add_css_class("flat")
        play_btn.add_css_class("gflow-card-btn")
        play_btn.connect("clicked", self._on_play_clicked, flow)
        top_row.append(play_btn)

        sw = Gtk.Switch(active=flow.enabled, valign=Gtk.Align.CENTER)
        sw.connect("state-set", lambda _, state, target=flow: self._on_toggle_enabled(target, state))
        top_row.append(sw)

        card.append(top_row)

        bottom_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.END, vexpand=True)

        title_lbl = Gtk.Label(
            label=flow.name,
            xalign=0,
            wrap=True,
            lines=2,
            max_width_chars=18,
        )
        title_lbl.set_ellipsize(3)
        title_lbl.add_css_class("heading")
        bottom_box.append(title_lbl)

        sub_parts = []
        if flow.category:
            sub_parts.append(flow.category)
        sub_parts.append(f"{len(flow.actions)} step{'s' if len(flow.actions) != 1 else ''}")

        sub_lbl = Gtk.Label(label=" · ".join(sub_parts), xalign=0)
        sub_lbl.add_css_class("caption")
        sub_lbl.set_opacity(0.82)
        bottom_box.append(sub_lbl)

        card.append(bottom_box)

        click = Gtk.GestureClick()
        click.connect("released", lambda _g, _n, _x, _y, target=flow: self._open_editor(target, is_new=False))
        card.add_controller(click)

        return card

    def _on_play_clicked(self, _btn, target: Flow):
        def _fallback_local():
            threading.Thread(
                target=self.engine.execute_flow,
                args=(target,),
                kwargs={"force": True},
                daemon=True,
            ).start()

        def _on_dbus_done(bus, res):
            try:
                bus.call_finish(res)
            except GLib.Error as e:
                if e.code in (Gio.DBusError.SERVICE_UNKNOWN, Gio.DBusError.NAME_HAS_NO_OWNER):
                    _fallback_local()
            except Exception:
                pass

        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call(
                BUS_NAME,
                OBJECT_PATH,
                BUS_NAME,
                "RunFlow",
                GLib.Variant("(ss)", (target.slug, "")),
                GLib.VariantType("(b)"),
                Gio.DBusCallFlags.NONE,
                -1,
                None,
                _on_dbus_done,
            )
        except Exception:
            _fallback_local()

    def _on_toggle_enabled(self, flow: Flow, state: bool):
        flows = load_flows()
        for item in flows:
            if item.id == flow.id:
                item.enabled = state
        save_flows(flows)
        notify_daemon_reload()
        return False

    def _on_create_flow(self, _):
        existing = load_flows()
        unique_name = Flow.make_unique_name("New Flow", existing)
        default_cat = self._active_filter_value if self._active_filter_type == "category" else ""
        new_flow = Flow(
            name=unique_name,
            slug=Flow.make_slug(unique_name),
            category=default_cat,
        )
        self._open_editor(new_flow, is_new=True)

    def _open_editor(self, flow: Flow, is_new: bool):
        editor = FlowEditorPage(
            flow=flow,
            is_new=is_new,
            on_save_callback=self._on_save_flow,
            on_delete_callback=self._on_delete_flow,
        )
        self.nav.push(editor)

    def _on_save_flow(self, flow: Flow, is_new: bool):
        flows = load_flows()
        if is_new:
            flows.append(flow)
        else:
            flows = [flow if item.id == flow.id else item for item in flows]
        save_flows(flows)
        notify_daemon_reload()
        self.nav.pop()
        self._reload_view()

    def _on_delete_flow(self, flow: Flow):
        flows = [item for item in load_flows() if item.id != flow.id]
        save_flows(flows)
        notify_daemon_reload()
        self.nav.pop()
        self._reload_view()

    def _register_window_actions(self):
        act_reload = Gio.SimpleAction.new("reload-daemon", None)
        act_reload.connect("activate", self._on_reload_daemon)
        self.add_action(act_reload)

        act_folder = Gio.SimpleAction.new("open-flows-folder", None)
        act_folder.connect("activate", self._on_open_flows_folder)
        self.add_action(act_folder)

        act_about = Gio.SimpleAction.new("about", None)
        act_about.connect("activate", self._on_about)
        self.add_action(act_about)

    def _on_reload_daemon(self, _action, _param):
        notify_daemon_reload()
        self._reload_view()

    def _on_open_flows_folder(self, _action, _param):
        # Ha a model.py-ban van dedikált konstans (pl. FLOWS_DIR), azt is importálhatod helyette
        config_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "g-flow"
        config_dir.mkdir(parents=True, exist_ok=True)
        Gio.AppInfo.launch_default_for_uri(config_dir.as_uri(), None)

    def _on_about(self, _action, _param):
        about = Adw.AboutDialog(
            application_name="G-Flow",
            application_icon="io.github.pelach.gflow",
            developer_name="Pelach András",
            version="1.5.0",
            website="https://github.com/pelach/g-flow",
            issue_url="https://github.com/pelach/g-flow/issues",
            comments="Visual IF-THEN desktop automation suite for GNOME.",
            license_type=Gtk.License.GPL_3_0,
        )
        about.present(self)

    def _on_sidebar_row_selected(self, _listbox, row):
        if self._suppress_sidebar_signal or row is None or not hasattr(row, "filter_type"):
            return
        self._active_filter_type = row.filter_type
        self._active_filter_value = row.filter_value
        self.content_page.set_title(row.filter_title)
        self._reload_view(rebuild_sidebar=False)
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)



class GFlowApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="io.github.pelach.gflow")

    def do_activate(self):
        win = self.props.active_window
        if not win:
            win = MainWindow(self)
        win.present()


def run_gui():
    app = GFlowApp()
    app.run(None)