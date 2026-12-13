import os
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gio, Gdk, GLib

from ..model import Block, load_flows
from ..plugins import get_plugins_by_mode

CATEGORY_META = {
    "keyboard": ("Keyboard Shortcut", "input-keyboard-symbolic"),
    "schedule": ("Schedule & Time", "alarm-symbolic"),
    "dbus": ("Hardware & D-Bus", "drive-removable-media-symbolic"),
    "hardware": ("Hardware & Sensors", "camera-web-symbolic"),
    "file": ("Files & Folders", "folder-open-symbolic"),
    "flow": ("Other Flows", "media-playlist-repeat-symbolic"),
    "app": ("Applications", "application-x-executable-symbolic"),
    "system": ("System & Notify", "preferences-system-symbolic"),
    "time": ("Wait / Delay", "alarm-symbolic"),
    "network": ("Network & Connectivity", "network-wireless-symbolic"),
    "display": ("Display & Appearance", "preferences-desktop-display-symbolic"),
    "audio": ("Audio & Media", "audio-speakers-symbolic"),
    "text": ("Text & Data", "insert-text-symbolic"),
    "clipboard": ("Clipboard", "edit-paste-symbolic"),
    "user_idle": ("User Idle", "preferences-desktop-screensaver-symbolic"),
    "idle": ("User Idle", "preferences-desktop-screensaver-symbolic"),
    "power": ("Power", "battery-symbolic"),
    "web": ("Web & HTTP", "web-browser-symbolic"),
    "prompt": ("Interaction & Prompts", "dialog-question-symbolic"),
}


def _get_installed_process_options() -> list[tuple[str, str]]:
    seen: set[str] = set()
    items: list[tuple[str, str]] = [("", "— Custom Process Name Below —")]
    apps = [a for a in Gio.AppInfo.get_all() if a.should_show()]
    apps.sort(key=lambda a: (a.get_name() or "").lower())

    for app in apps:
        exe = app.get_executable()
        if not exe:
            continue
        proc_name = os.path.basename(exe).strip()
        if not proc_name or proc_name in ("env", "sh", "bash", "python3", "flatpak"):
            continue
        if proc_name.lower() in seen:
            continue
        seen.add(proc_name.lower())
        title = app.get_name() or proc_name
        items.append((proc_name, f"{title} ({proc_name})"))
    return items


class ShortcutCaptureDialog(Adw.Window):
    """GNOME Beállítások stílusú gyorsbillentyű-rögzítő ablak."""

    MODIFIER_KEYS = {
        Gdk.KEY_Control_L, Gdk.KEY_Control_R,
        Gdk.KEY_Alt_L, Gdk.KEY_Alt_R,
        Gdk.KEY_Super_L, Gdk.KEY_Super_R,
        Gdk.KEY_Shift_L, Gdk.KEY_Shift_R,
        Gdk.KEY_Meta_L, Gdk.KEY_Meta_R,
        Gdk.KEY_Hyper_L, Gdk.KEY_Hyper_R,
        Gdk.KEY_ISO_Level3_Shift,
    }

    def __init__(self, parent: Gtk.Window, on_captured):
        super().__init__(
            title="Set Shortcut",
            modal=True,
            transient_for=parent,
            default_width=380,
            default_height=220,
            resizable=False,
        )
        self.on_captured = on_captured

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            margin_top=24,
            margin_bottom=24,
            margin_start=24,
            margin_end=24,
            valign=Gtk.Align.CENTER,
        )

        title_lbl = Gtk.Label(label="Enter the new shortcut")
        title_lbl.add_css_class("title-3")
        box.append(title_lbl)

        icon = Gtk.Image.new_from_icon_name("input-keyboard-symbolic")
        icon.set_pixel_size(64)
        icon.add_css_class("dim-label")
        box.append(icon)

        hint_lbl = Gtk.Label(
            label="Press Esc to cancel or Backspace to clear",
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        hint_lbl.add_css_class("dim-label")
        box.append(hint_lbl)

        toolbar.set_content(box)
        self.set_content(toolbar)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

    def _on_key_pressed(self, _ctrl, keyval, _keycode, state):
        if keyval in self.MODIFIER_KEYS:
            return True

        clean_state = state & Gtk.accelerator_get_default_mod_mask()

        if keyval == Gdk.KEY_Escape and not clean_state:
            self.close()
            return True

        if keyval == Gdk.KEY_BackSpace and not clean_state:
            self.on_captured("")
            self.close()
            return True

        accel = Gtk.accelerator_name(keyval, clean_state)
        if accel:
            self.on_captured(accel)
            self.close()
        return True


class BlockPickerDialog(Adw.Window):
    """Kétpaneles, 2 lépcsős választóablak: kategória -> tiszta blokklista -> konfiguráció."""

    def __init__(
        self,
        mode: str,
        on_selected,
        edit_block: Block | None = None,
        prior_actions: list[Block] | None = None,
        triggers: list[Block] | None = None,
    ):
        super().__init__()
        self.mode = mode
        self.on_selected = on_selected
        self.edit_block = edit_block
        self.prior_actions = prior_actions or []
        self.triggers = triggers or []
        self._category_groups: dict[str, Adw.PreferencesGroup] = {}
        self._plugin_builders: dict[str, tuple[str, object]] = {}

        titles = (
            {"trigger": "Edit Trigger", "action": "Edit Action", "condition": "Edit Condition"}
            if edit_block
            else {"trigger": "Add Trigger (When)", "action": "Add Action (Then)", "condition": "Add Condition (Valid When)"}
        )
        
        self.set_title(titles.get(mode, "Configure Block"))
        self.set_default_size(960, 640)
        self.set_modal(True)

        split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        split.set_position(240)
        split.set_shrink_start_child(False)
        split.set_shrink_end_child(False)

        # --- BAL OLDALSÁV (Kategóriák) ---
        left_toolbar = Adw.ToolbarView()
        left_header = Adw.HeaderBar(
            show_end_title_buttons=False,
        )
        left_header.set_title_widget(Gtk.Label(label="Categories", css_classes=["heading"]))
        left_toolbar.add_top_bar(left_header)

        self.cat_list = Gtk.ListBox()
        self.cat_list.add_css_class("navigation-sidebar")
        self.cat_list.connect("row-selected", self._on_category_selected)

        left_scroll = Gtk.ScrolledWindow(
            vexpand=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        left_scroll.set_child(self.cat_list)
        left_toolbar.set_content(left_scroll)
        split.set_start_child(left_toolbar)

        # --- JOBB TERÜLET (Adw.NavigationView: 1. Lista -> 2. Beállítások) ---
        self.right_nav = Adw.NavigationView()

        self.list_page = Adw.NavigationPage(title=self.get_title())
        list_toolbar = Adw.ToolbarView()
        list_toolbar.add_top_bar(Adw.HeaderBar(
            show_start_title_buttons=False,
        ))

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        right_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        right_scroll.set_child(self.stack)
        list_toolbar.set_content(right_scroll)
        self.list_page.set_child(list_toolbar)

        self.right_nav.add(self.list_page)
        split.set_end_child(self.right_nav)

        self.set_content(split)
        self._populate_categories()

    def _extract_block_values(self, block: Block) -> list[str]:
        """Kiolvas minden lehetséges konkrét kimeneti értéket egy triggerből vagy előző lépésből."""
        values: list[str] = []

        plugin_mode = "trigger" if block in self.triggers else "action"
        for plugin in get_plugins_by_mode(plugin_mode):
            if getattr(plugin, "TYPE", None) == block.type:
                if hasattr(plugin, "get_output_values"):
                    values.extend(plugin.get_output_values(block.params) or [])
                elif hasattr(plugin, "OUTPUT_VALUES"):
                    values.extend(getattr(plugin, "OUTPUT_VALUES") or [])
                break

        if not values and isinstance(block.params, dict):
            for key in ("options", "choices", "items", "buttons", "menu_items"):
                raw = block.params.get(key)
                if isinstance(raw, list):
                    values.extend(str(x).strip() for x in raw if str(x).strip())
                elif isinstance(raw, str) and raw.strip():
                    sep = "\n" if "\n" in raw else ","
                    values.extend(x.strip() for x in raw.split(sep) if x.strip())

        seen: set[str] = set()
        unique: list[str] = []
        for v in values:
            if v and v not in seen:
                seen.add(v)
                unique.append(v)
        return unique

    def _get_available_tokens(self) -> list[tuple[str, str, bool]]:
        """
        Visszaadja a beszúrható elemeket: (beszúrandó_szöveg, leírás, replace_mode).
        replace_mode=False -> változó beszúrása a kurzorhoz (pl. {context})
        replace_mode=True  -> konkrét érték beírása a mezőbe (pl. away, Munka)
        """
        tokens: list[tuple[str, str, bool]] = [
            ("{trigger}", "Trigger Input (initial value)", False),
            ("{context}", "Previous Step Output", False),
        ]

        for trig in self.triggers:
            short_lbl = trig.label.split(" (")[0]
            for val in self._extract_block_values(trig):
                tokens.append((val, f"Trigger ({short_lbl}) → '{val}'", True))

        seen_vars: set[str] = set()
        for idx, act in enumerate(self.prior_actions, start=1):
            short_act = act.label.split(" (")[0]
            tokens.append((f"{{step:{idx}}}", f"Step {idx}: {short_act}", False))

            for val in self._extract_block_values(act):
                tokens.append((val, f"Step {idx} ({short_act}) → '{val}'", True))

            if act.type == "text_transform" and act.params.get("operation") == "set_var":
                vname = act.params.get("arg1", "").strip()
                if vname and vname not in seen_vars:
                    seen_vars.add(vname)
                    tokens.append((f"{{var:{vname}}}", f"Variable: {vname}", False))

        tokens.extend([
            ("{var:date}", "Current Date (YYYY-MM-DD)", False),
            ("{var:time}", "Current Time (HH:MM)", False),
        ])
        return tokens

    def _attach_var_inserter(self, entry_row: Adw.EntryRow):
        """Hozzáad egy kompakt '{}' változó- és érték-beszúró gombot az Adw.EntryRow végére."""
        if self.mode != "action":
            return

        menu_btn = Gtk.MenuButton(
            label="{}",
            tooltip_text="Insert Trigger, Step Output, Value, or Variable",
            valign=Gtk.Align.CENTER,
        )
        menu_btn.add_css_class("flat")

        popover = Gtk.Popover()
        listbox = Gtk.ListBox()
        listbox.add_css_class("boxed-list")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)

        for token, desc, replace_mode in self._get_available_tokens():
            sub_label = f"Value: {token}" if replace_mode else token
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(desc, -1),
                subtitle=GLib.markup_escape_text(sub_label, -1),
            )
            row.set_activatable(True)

            def _on_pick(_row, tok=token, repl=replace_mode, pop=popover, ent=entry_row):
                pop.popdown()
                if repl:
                    ent.set_text(tok)
                    ent.grab_focus()
                    ent.set_position(len(tok))
                else:
                    cur_text = ent.get_text()
                    pos = ent.get_position()
                    if pos == 0 and cur_text:
                        pos = len(cur_text)
                    new_text = cur_text[:pos] + tok + cur_text[pos:]
                    ent.set_text(new_text)
                    ent.grab_focus()
                    ent.set_position(pos + len(tok))

            row.connect("activated", _on_pick)
            listbox.append(row)

        scroll = Gtk.ScrolledWindow(
            min_content_width=320,
            max_content_height=340,
            propagate_natural_width=True,
            propagate_natural_height=True,
        )
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(listbox)
        popover.set_child(scroll)
        menu_btn.set_popover(popover)

        entry_row.add_suffix(menu_btn)

    def _add_category_page(self, key: str, title: str, icon_name: str, widget: Gtk.Widget):
        row = Gtk.ListBoxRow()
        box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=10,
            margin_top=10,
            margin_bottom=10,
            margin_start=12,
            margin_end=12,
        )
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        box.append(Gtk.Label(label=title, xalign=0))
        row.set_child(box)
        row.cat_key = key
        row.cat_title = title

        self.cat_list.append(row)
        self.stack.add_named(widget, key)

    def _ensure_category_group(self, cat_key: str, default_title: str, default_icon: str) -> Adw.PreferencesGroup:
        if cat_key in self._category_groups:
            return self._category_groups[cat_key]

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title=GLib.markup_escape_text(default_title, -1))
        page.add(group)
        self._category_groups[cat_key] = group
        self._add_category_page(cat_key, default_title, default_icon, page)
        return group

    def _on_category_selected(self, _listbox, row):
        if not row:
            return
        # Ha éppen egy részletes beállítási aloldalon vagyunk, lépjünk vissza a listára
        if self.right_nav.get_visible_page() != self.list_page:
            self.right_nav.pop_to_page(self.list_page)
        self.list_page.set_title(row.cat_title)
        self.stack.set_visible_child_name(row.cat_key)

    def _populate_categories(self):
        if self.mode == "trigger":
            self._add_category_page("flow", *CATEGORY_META["flow"], self._build_flow_trigger())
        elif self.mode == "action":
            self._add_category_page("app", *CATEGORY_META["app"], self._build_app_action())
            self._add_category_page("flow", *CATEGORY_META["flow"], self._build_flow_action())
        elif self.mode == "condition":
            self._add_category_page("flow", *CATEGORY_META["flow"], self._build_flow_condition())

        for plugin in get_plugins_by_mode(self.mode):
            self._register_plugin_item(plugin)

        target_row = None
        if self.edit_block:
            idx = 0
            while (r := self.cat_list.get_row_at_index(idx)) is not None:
                if r.cat_key == self.edit_block.category:
                    target_row = r
                    break
                idx += 1

        if not target_row:
            target_row = self.cat_list.get_row_at_index(0)
        if target_row:
            self.cat_list.select_row(target_row)

        # Ha meglévő blokkot szerkesztünk, egyből nyissuk meg a konfigurációs oldalát
        if self.edit_block and self.edit_block.type in self._plugin_builders:
            title, builder = self._plugin_builders[self.edit_block.type]
            self._push_config_page(title, builder())

    def _push_config_page(self, title: str, content_widget: Gtk.Widget):
        nav_page = Adw.NavigationPage(title=title)
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar(show_start_title_buttons=False))
        scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        scroll.set_child(content_widget)
        toolbar.set_content(scroll)
        nav_page.set_child(toolbar)
        self.right_nav.push(nav_page)

    def _register_plugin_item(self, plugin):
        """1. lépés: Tiszta lista-elem felvétele a kategóriába; kattintásra megnyílik a 2. lépés (űrlap)."""
        block_type = getattr(plugin, "TYPE")
        label = getattr(plugin, "LABEL", block_type)
        desc = getattr(plugin, "DESCRIPTION", "")

        cat_key = getattr(plugin, "CATEGORY", block_type)
        default_title, default_icon = CATEGORY_META.get(
            cat_key,
            (getattr(plugin, "CATEGORY_TITLE", label), getattr(plugin, "CATEGORY_ICON", "preferences-system-symbolic")),
        )

        group = self._ensure_category_group(cat_key, default_title, default_icon)

        # Rövid, letisztult egysoros leírás a listába
        short_desc = desc.split(". ")[0].rstrip(".")
        row = Adw.ActionRow(
            title=GLib.markup_escape_text(label, -1),
            subtitle=GLib.markup_escape_text(short_desc, -1),
        )
        row.set_activatable(True)
        row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))

        def _build_form(p=plugin):
            return self._build_plugin_form(p)

        self._plugin_builders[block_type] = (label, _build_form)
        row.connect("activated", lambda _r, t=label, b=_build_form: self._push_config_page(t, b()))
        group.add(row)

    def _build_plugin_form(self, plugin) -> Gtk.Widget:
        """2. lépés: Egyetlen kiválasztott plugin beállító űrlapja."""
        block_type = getattr(plugin, "TYPE")
        label = getattr(plugin, "LABEL", block_type)
        desc = getattr(plugin, "DESCRIPTION", "")
        schema = getattr(plugin, "SCHEMA", [])
        cat_key = getattr(plugin, "CATEGORY", block_type)

        ep = self._edit_params(block_type)
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title=GLib.markup_escape_text(label, -1),
            description=GLib.markup_escape_text(desc, -1),
        )
        field_rows = {}
        readers = {}
        for field in schema:
            key = field["key"]
            ftype = field.get("type", "entry")
            ftitle = GLib.markup_escape_text(field.get("title", key), -1)
            default_val = field.get("default")
            current_val = ep.get(key, default_val) if ep else default_val

            if ftype in ("entry", "str"):
                row = Adw.EntryRow(title=ftitle)
                row.set_text(str(current_val or ""))
                self._attach_var_inserter(row)
                group.add(row)
                field_rows[key] = row
                readers[key] = lambda r=row: r.get_text().strip()

            elif ftype == "int":
                row = Adw.SpinRow.new_with_range(float(field.get("min", 0)), float(field.get("max", 999999)), float(field.get("step", 1)))
                row.set_title(ftitle)
                row.set_value(float(current_val if current_val is not None else 0))
                group.add(row)
                field_rows[key] = row
                readers[key] = lambda r=row: int(r.get_value())

            elif ftype == "float":
                row = Adw.SpinRow.new_with_range(float(field.get("min", 0.0)), float(field.get("max", 999999.0)), float(field.get("step", 0.5)))
                row.set_title(ftitle)
                row.set_value(float(current_val if current_val is not None else 0.0))
                group.add(row)
                field_rows[key] = row
                readers[key] = lambda r=row: float(r.get_value())

            elif ftype == "bool":
                row = Adw.SwitchRow(title=ftitle, active=bool(current_val))
                group.add(row)
                field_rows[key] = row
                readers[key] = lambda r=row: bool(r.get_active())

            elif ftype == "choice":
                options = list(field.get("options", []))
                if current_val and current_val not in [o[0] for o in options]:
                    options.append((current_val, f"{current_val} (offline)"))
                opt_keys = [o[0] for o in options]
                opt_labels = [o[1] for o in options]

                row = Adw.ComboRow(title=ftitle, use_subtitle=True)
                row.set_model(Gtk.StringList.new(opt_labels))
                if current_val in opt_keys:
                    row.set_selected(opt_keys.index(current_val))

                # A lenyíló lista elemei ne vágják le a szöveget (...)
                factory = Gtk.SignalListItemFactory()
                factory.connect(
                    "setup",
                    lambda _f, item: item.set_child(
                        Gtk.Label(xalign=0, margin_start=6, margin_end=6, margin_top=4, margin_bottom=4)
                    ),
                )
                factory.connect(
                    "bind",
                    lambda _f, item: item.get_child().set_text(item.get_item().get_string()),
                )
                row.set_list_factory(factory)

                group.add(row)
                field_rows[key] = row
                readers[key] = lambda r=row, keys=opt_keys: keys[r.get_selected()] if keys else ""

            elif ftype == "app_picker":
                app_opts = _get_installed_process_options()
                opt_keys, opt_labels = [o[0] for o in app_opts], [o[1] for o in app_opts]
                combo = Adw.ComboRow(title="Choose Installed Application")
                combo.set_model(Gtk.StringList.new(opt_labels))
                group.add(combo)

                entry = Adw.EntryRow(title=ftitle)
                entry.set_text(str(current_val or ""))
                if current_val and str(current_val) in opt_keys:
                    combo.set_selected(opt_keys.index(str(current_val)))
                group.add(entry)
                combo.connect("notify::selected", lambda c, _ps, e=entry, keys=opt_keys: e.set_text(keys[c.get_selected()]) if keys[c.get_selected()] else None)
                readers[key] = lambda r=entry: r.get_text().strip()

            elif ftype == "path_picker":
                entry = Adw.EntryRow(title=ftitle)
                entry.set_text(str(current_val or ""))
                self._attach_var_inserter(entry)
                group.add(entry)

                browse_row = Adw.ActionRow(title="Browse from Disk...")
                btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
                allow_file = field.get("allow_file", True)
                allow_folder = field.get("allow_folder", True)

                if allow_file:
                    fbtn = Gtk.Button(label="Select File...")
                    fbtn.connect("clicked", lambda _, e=entry: Gtk.FileDialog(title="Select File").open(self, None, lambda d, res: self._apply_picked_path(d, res, e, False)))
                    btn_box.append(fbtn)
                if allow_folder:
                    dbtn = Gtk.Button(label="Select Folder...")
                    dbtn.connect("clicked", lambda _, e=entry: Gtk.FileDialog(title="Select Folder").select_folder(self, None, lambda d, res: self._apply_picked_path(d, res, e, True)))
                    btn_box.append(dbtn)

                browse_row.add_suffix(btn_box)
                group.add(browse_row)
                readers[key] = lambda r=entry: r.get_text().strip()

            elif ftype == "shortcut_capture":
                state_holder = {"accel": str(current_val or "")}

                row = Adw.ActionRow(
                    title=ftitle,
                    subtitle="Click to record a key combination",
                )
                row.set_activatable(True)

                shortcut_label = Gtk.ShortcutLabel(
                    accelerator=state_holder["accel"],
                    disabled_text="Set Shortcut...",
                    valign=Gtk.Align.CENTER,
                )
                row.add_suffix(shortcut_label)
                row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))

                def _apply_accel(new_accel: str):
                    state_holder["accel"] = new_accel
                    shortcut_label.set_accelerator(new_accel)

                def _open_capture(_row):
                    dlg = ShortcutCaptureDialog(self, on_captured=_apply_accel)
                    dlg.present()

                row.connect("activated", _open_capture)
                group.add(row)

                readers[key] = lambda: state_holder["accel"]

            elif ftype == "schedule_picker":
                init_time = ep.get("time", "07:00") if ep else "07:00"
                init_days = ep.get("days", [0, 1, 2, 3, 4]) if ep else [0, 1, 2, 3, 4]
                try:
                    ih, im = map(int, init_time.split(":"))
                except ValueError:
                    ih, im = 7, 0

                trow = Adw.ActionRow(title="Trigger Time")
                tbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
                hspin = Gtk.SpinButton.new_with_range(0, 23, 1)
                hspin.set_wrap(True)
                hspin.set_value(ih)
                hspin.set_width_chars(2)
                hspin.connect("output", lambda s: (s.set_text(f"{int(s.get_value()):02d}"), True)[1])

                mspin = Gtk.SpinButton.new_with_range(0, 59, 1)
                mspin.set_wrap(True)
                mspin.set_value(im)
                mspin.set_width_chars(2)
                mspin.connect("output", lambda s: (s.set_text(f"{int(s.get_value()):02d}"), True)[1])

                tbox.append(hspin)
                tbox.append(Gtk.Label(label=":"))
                tbox.append(mspin)
                trow.add_suffix(tbox)
                group.add(trow)

                drow = Adw.ActionRow(title="Repeat Days")
                dbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0, valign=Gtk.Align.CENTER)
                dbox.add_css_class("linked")
                day_btns = []
                for idx, dname in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
                    b = Gtk.ToggleButton(label=dname, active=(idx in init_days))
                    dbox.append(b)
                    day_btns.append((idx, b))
                drow.add_suffix(dbox)
                group.add(drow)

                readers["time"] = lambda hs=hspin, ms=mspin: f"{int(hs.get_value()):02d}:{int(ms.get_value()):02d}"
                readers["days"] = lambda btns=day_btns: [i for i, b in btns if b.get_active()] or [0]

            elif ftype == "folder_watch":
                default_dir = (ep.get("path") if (ep and ep.get("path")) else str(Gio.File.new_for_path("~").get_path()))
                saved_ev = ep.get("events", ["added"]) if ep else ["added"]

                frow = Adw.ActionRow(title=Gio.File.new_for_path(default_dir).get_basename() or default_dir, subtitle=default_dir)
                frow._selected_path = default_dir
                cbtn = Gtk.Button(label="Change Folder...", valign=Gtk.Align.CENTER)
                cbtn.connect("clicked", lambda _, r=frow: Gtk.FileDialog(title="Select Folder to Watch").select_folder(self, None, lambda d, res: self._on_folder_chosen(d, res, r)))
                frow.add_suffix(cbtn)
                group.add(frow)

                chks = {}
                for ev_key, ev_title in [("added", "When Item Added"), ("modified", "When Item Modified"), ("removed", "When Item Removed")]:
                    sr = Adw.SwitchRow(title=ev_title, active=(ev_key in saved_ev))
                    group.add(sr)
                    chks[ev_key] = sr

                readers["path"] = lambda r=frow: r._selected_path
                readers["events"] = lambda c=chks: [k for k, sw in c.items() if sw.get_active()] or ["added"]

        for field in schema:
            key = field["key"]
            row = field_rows.get(key)
            if not row:
                continue

            vis_rule = field.get("visible_when")  # pl. ("operation", ["replace", "split_pick"])
            title_map = field.get("dynamic_titles")  # pl. ("operation", {"json_get": "JSON Path", ...})

            if vis_rule or title_map:
                ctrl_key = (vis_rule or title_map)[0]

                def _update_field(*_, f_row=row, v_rule=vis_rule, t_map=title_map, base_title=field.get("title", key)):
                    cur_val = readers[ctrl_key]() if ctrl_key in readers else None
                    if v_rule:
                        f_row.set_visible(cur_val in v_rule[1])
                    if t_map:
                        new_t = t_map[1].get(cur_val, base_title)
                        f_row.set_title(GLib.markup_escape_text(new_t, -1))

                # Ha a vezérlő mező ComboRow, kössük rá a notify::selected jelre
                ctrl_widget = field_rows.get(ctrl_key)
                if isinstance(ctrl_widget, Adw.ComboRow):
                    ctrl_widget.connect("notify::selected", _update_field)
                _update_field()


        page.add(group)

        btn_group = Adw.PreferencesGroup()
        add_btn = Gtk.Button(label="Save Changes" if ep else f"Add {label}")
        add_btn.add_css_class("suggested-action")
        add_btn.add_css_class("pill")

        def on_submit(_):
            params = {k: fn() for k, fn in readers.items()}
            subtitle = str(plugin.format_subtitle(params)) if hasattr(plugin, "format_subtitle") else ", ".join(f"{k}={v}" for k, v in params.items())
            self._finish(Block(category=cat_key, type=block_type, label=label, subtitle=subtitle, params=params))

        add_btn.connect("clicked", on_submit)
        btn_group.add(add_btn)
        page.add(btn_group)

        return page

    def _apply_picked_path(self, dialog, result, entry: Adw.EntryRow, is_folder: bool):
        try:
            gfile = dialog.select_folder_finish(result) if is_folder else dialog.open_finish(result)
            if gfile and gfile.get_path():
                entry.set_text(gfile.get_path())
        except Exception:
            pass

    def _on_folder_chosen(self, dialog, result, folder_row):
        try:
            folder = dialog.select_folder_finish(result)
            if folder:
                path = folder.get_path()
                folder_row._selected_path = path
                folder_row.set_title(folder.get_basename() or path)
                folder_row.set_subtitle(path)
        except Exception:
            pass

    def _edit_params(self, block_type: str) -> dict | None:
        return self.edit_block.params if (self.edit_block and self.edit_block.type == block_type) else None

    def _finish(self, block: Block):
        self.on_selected(block)
        self.close()

    def _wrap_page(self, title: str, subtitle: str = "") -> tuple[Adw.PreferencesPage, Adw.PreferencesGroup]:
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title=title, description=subtitle)
        page.add(group)
        return page, group

    # --- SPECIÁLIS LISTÁZÓ PANELEK ---

    def _build_flow_trigger(self) -> Gtk.Widget:
        page, group = self._wrap_page("Chained Flow Trigger", "Run this flow immediately after another flow finishes.")
        flows = load_flows()
        if not flows:
            group.add(Adw.ActionRow(title="No other flows available yet"))
            return page
        for f in flows:
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(f.name, -1),
                subtitle=f"CLI: flow {f.slug}",
            )
            row.set_activatable(True)
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda _, target=f: self._finish(Block(category="flow", type="flow_finished", label="After Flow Finishes", subtitle=target.name, params={"flow_id": target.id})))
            group.add(row)
        return page

    def _build_app_action(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_bottom=12, margin_start=16, margin_end=16)
        search = Gtk.SearchEntry(placeholder_text="Search installed applications...")
        box.append(search)

        listbox = Gtk.ListBox()
        listbox.add_css_class("boxed-list")
        ep = self._edit_params("open_app")
        selected_id = ep.get("desktop_id") if ep else None

        apps = sorted([a for a in Gio.AppInfo.get_all() if a.should_show()], key=lambda a: (a.get_name() or "").lower())
        for app in apps:
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(app.get_name() or "Unknown", -1),
                subtitle=GLib.markup_escape_text(app.get_id() or "", -1),
            )
            if gicon := app.get_icon():
                img = Gtk.Image.new_from_gicon(gicon)
                img.set_pixel_size(24)
                row.add_prefix(img)
            if selected_id and app.get_id() == selected_id:
                row.add_suffix(Gtk.Image.new_from_icon_name("object-select-symbolic"))
            row.set_activatable(True)
            row.connect("activated", lambda _, a=app: self._finish(Block(category="app", type="open_app", label=f"Open {a.get_name()}", subtitle=a.get_id() or "", params={"desktop_id": a.get_id()})))
            listbox.append(row)

        listbox.set_filter_func(lambda r: (q := search.get_text().strip().lower()) == "" or q in r.get_title().lower() or q in (r.get_subtitle() or "").lower())
        search.connect("search-changed", lambda _: listbox.invalidate_filter())

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(listbox)
        box.append(scroll)
        return box

    def _build_flow_action(self) -> Gtk.Widget:
        page, group = self._wrap_page(
            "Flow Control & Branching",
            "Run or toggle other flows conditionally, loop over items, or stop execution on a condition.",
        )

        items = [
            (
                "toggle_flow",
                "Control Another Flow",
                "Run, enable, disable, or toggle a saved flow with optional IF condition and stop gate",
                self._build_toggle_flow_form,
            ),
            (
                "for_each",
                "Repeat Flow for Each Item",
                "Split {context} by a separator and run a flow once for every item",
                self._build_for_each_form,
            ),
            (
                "flow_guard",
                "Condition Gate (Stop Flow If...)",
                "Stop the current flow immediately if a condition is met (e.g. empty input or error)",
                self._build_flow_guard_form,
            ),
        ]

        for btype, title, subtitle, builder in items:
            self._plugin_builders[btype] = (title, builder)
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(title, -1),
                subtitle=GLib.markup_escape_text(subtitle, -1),
            )
            row.set_activatable(True)
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda _r, t=title, b=builder: self._push_config_page(t, b()))
            group.add(row)

        return page

    def _make_flow_combo(self, selected_id: str | None, include_dynamic: bool = False) -> tuple[Adw.ComboRow, list[str], list[str]]:
        """Kereshető legördülő lista a mentett flow-kból."""
        saved_flows = load_flows()
        keys: list[str] = []
        labels: list[str] = []

        if include_dynamic:
            keys.append("{context}")
            labels.append("— Flow Matching {context} Name —")

        for f in saved_flows:
            keys.append(f.id)
            labels.append(f"{f.name}  (flow {f.slug})")

        if selected_id and selected_id not in keys:
            keys.append(selected_id)
            labels.append(f"{selected_id} (missing)")

        combo = Adw.ComboRow(title="Target Flow")
        combo.set_enable_search(True)
        combo.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        combo.set_model(Gtk.StringList.new(labels))

        if selected_id in keys:
            combo.set_selected(keys.index(selected_id))
        elif keys:
            combo.set_selected(0)

        return combo, keys, labels

    def _build_toggle_flow_form(self) -> Gtk.Widget:
        ep = self._edit_params("toggle_flow")
        page = Adw.PreferencesPage()

        # 1. Cél és művelet
        target_group = Adw.PreferencesGroup(
            title="Control Another Flow",
            description="Choose which saved flow to run or change state on.",
        )

        mode_row = Adw.ComboRow(title="Operation")
        mode_row.set_model(Gtk.StringList.new(["Run Flow Now", "Enable Flow", "Disable Flow", "Toggle Flow"]))
        mode_keys = ["run", "enable", "disable", "toggle"]
        mode_labels = ["Run", "Enable", "Disable", "Toggle"]
        if ep and ep.get("state") in mode_keys:
            mode_row.set_selected(mode_keys.index(ep["state"]))
        target_group.add(mode_row)

        saved_map = {f.id: f.name for f in load_flows()}
        flow_combo, flow_keys, _ = self._make_flow_combo(
            ep.get("flow_id") if ep else None,
            include_dynamic=True,
        )
        target_group.add(flow_combo)
        page.add(target_group)

        # 2. Feltételes elágazás (IF)
        cond_group = Adw.PreferencesGroup(
            title="Conditional Execution (Optional)",
            description="Only execute if {context} satisfies the condition below.",
        )

        op_defs = [
            ("always", "Always Run (No Condition)"),
            ("equals", "Equals (==)"),
            ("not_equals", "Not Equals (!=)"),
            ("contains", "Contains"),
            ("not_contains", "Does Not Contain"),
            ("starts_with", "Starts With"),
            ("ends_with", "Ends With"),
            ("regex", "Matches Regex"),
            ("is_empty", "Is Empty"),
            ("not_empty", "Is Not Empty"),
            ("gt", "Greater Than (>)"),
            ("lt", "Less Than (<)"),
        ]
        op_keys = [o[0] for o in op_defs]
        op_labels = [o[1] for o in op_defs]

        init_op = "always"
        if ep:
            init_op = ep.get("match_op") or ("equals" if ep.get("match_context") else "always")

        op_row = Adw.ComboRow(title="Condition on {context}")
        op_row.set_model(Gtk.StringList.new(op_labels))
        if init_op in op_keys:
            op_row.set_selected(op_keys.index(init_op))
        cond_group.add(op_row)

        val_entry = Adw.EntryRow(title="Expected Value")
        if ep:
            val_entry.set_text(ep.get("match_context", ""))
        self._attach_var_inserter(val_entry)
        cond_group.add(val_entry)

        def _sync_val_visibility(*_):
            cur_op = op_keys[op_row.get_selected()]
            val_entry.set_visible(cur_op not in ("always", "is_empty", "not_empty"))

        op_row.connect("notify::selected", _sync_val_visibility)
        _sync_val_visibility()
        page.add(cond_group)

        # 3. Megállás kapcsolók
        stop_group = Adw.PreferencesGroup(title="Flow Control")
        stop_after_sw = Adw.SwitchRow(
            title="Stop Current Flow After Running",
            subtitle="Halt remaining steps once this branch runs (useful for IF / ELSE chains)",
            active=bool(ep.get("stop_after", False)) if ep else False,
        )
        stop_group.add(stop_after_sw)

        stop_mismatch_sw = Adw.SwitchRow(
            title="Stop Current Flow If Condition Fails",
            subtitle="Abort this flow if the condition above is not met",
            active=bool(ep.get("stop_on_mismatch", False)) if ep else False,
        )
        stop_group.add(stop_mismatch_sw)
        page.add(stop_group)

        # Mentés gomb
        btn_group = Adw.PreferencesGroup()
        save_btn = Gtk.Button(label="Save Changes" if ep else "Add Flow Action")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")

        def _on_submit(_):
            if not flow_keys:
                return
            fid = flow_keys[flow_combo.get_selected()]
            m_idx = mode_row.get_selected()
            op_val = op_keys[op_row.get_selected()]
            match_val = val_entry.get_text().strip() if op_val not in ("always", "is_empty", "not_empty") else ""
            stop_after = bool(stop_after_sw.get_active())
            stop_mismatch = bool(stop_mismatch_sw.get_active())

            fname = "{context}" if fid == "{context}" else saved_map.get(fid, fid)
            sub = fname
            if stop_after:
                sub += " · Stop after"

            self._finish(Block(
                category="flow",
                type="toggle_flow",
                label=f"{mode_labels[m_idx]} Flow",
                subtitle=sub,
                params={
                    "flow_id": fid,
                    "state": mode_keys[m_idx],
                    "match_op": op_val,
                    "match_context": match_val,
                    "stop_after": stop_after,
                    "stop_on_mismatch": stop_mismatch,
                },
            ))

        save_btn.connect("clicked", _on_submit)
        btn_group.add(save_btn)
        page.add(btn_group)
        return page

    def _build_for_each_form(self) -> Gtk.Widget:
        ep = self._edit_params("for_each")
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Repeat Flow for Each Item",
            description="Split {context} and execute the target flow once for every non-empty item.",
        )

        saved_map = {f.id: f.name for f in load_flows()}
        flow_combo, flow_keys, _ = self._make_flow_combo(
            ep.get("flow_id") if ep else None,
            include_dynamic=False,
        )
        group.add(flow_combo)

        sep_entry = Adw.EntryRow(title="Item Separator (default: \\n for lines)")
        sep_entry.set_text(ep.get("separator", "\\n") if ep else "\\n")
        group.add(sep_entry)
        page.add(group)

        btn_group = Adw.PreferencesGroup()
        save_btn = Gtk.Button(label="Save Changes" if ep else "Add Loop Action")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")

        def _on_submit(_):
            if not flow_keys:
                return
            fid = flow_keys[flow_combo.get_selected()]
            sep = sep_entry.get_text() or "\\n"
            fname = saved_map.get(fid, fid)
            self._finish(Block(
                category="flow",
                type="for_each",
                label="For Each Item → Run Flow",
                subtitle=f"{fname} (sep: '{sep}')",
                params={"flow_id": fid, "separator": sep},
            ))

        save_btn.connect("clicked", _on_submit)
        btn_group.add(save_btn)
        page.add(btn_group)
        return page

    def _build_flow_guard_form(self) -> Gtk.Widget:
        ep = self._edit_params("flow_guard")
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Condition Gate (Stop Flow If...)",
            description="Stop the current flow immediately when the condition matches.",
        )

        subj_entry = Adw.EntryRow(title="Value to Check")
        subj_entry.set_text(ep.get("subject", "{context}") if ep else "{context}")
        self._attach_var_inserter(subj_entry)
        group.add(subj_entry)

        op_defs = [
            ("is_empty", "Is Empty"),
            ("not_empty", "Is Not Empty"),
            ("equals", "Equals (==)"),
            ("not_equals", "Not Equals (!=)"),
            ("contains", "Contains"),
            ("not_contains", "Does Not Contain"),
            ("starts_with", "Starts With"),
            ("ends_with", "Ends With"),
            ("regex", "Matches Regex"),
            ("gt", "Greater Than (>)"),
            ("lt", "Less Than (<)"),
        ]
        op_keys = [o[0] for o in op_defs]
        op_labels = [o[1] for o in op_defs]

        op_row = Adw.ComboRow(title="Stop Flow When")
        op_row.set_model(Gtk.StringList.new(op_labels))
        init_op = ep.get("match_op", "is_empty") if ep else "is_empty"
        if init_op in op_keys:
            op_row.set_selected(op_keys.index(init_op))
        group.add(op_row)

        val_entry = Adw.EntryRow(title="Comparison Value")
        if ep:
            val_entry.set_text(ep.get("match_value", ""))
        self._attach_var_inserter(val_entry)
        group.add(val_entry)

        err_entry = Adw.EntryRow(title="Error Notification (leave empty to stop silently)")
        if ep:
            err_entry.set_text(ep.get("error_message", ""))
        self._attach_var_inserter(err_entry)
        group.add(err_entry)

        def _sync_val_visibility(*_):
            cur_op = op_keys[op_row.get_selected()]
            val_entry.set_visible(cur_op not in ("is_empty", "not_empty"))

        op_row.connect("notify::selected", _sync_val_visibility)
        _sync_val_visibility()
        page.add(group)

        btn_group = Adw.PreferencesGroup()
        save_btn = Gtk.Button(label="Save Changes" if ep else "Add Condition Gate")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")

        def _on_submit(_):
            op_val = op_keys[op_row.get_selected()]
            op_lbl = op_labels[op_row.get_selected()]
            mval = val_entry.get_text().strip() if op_val not in ("is_empty", "not_empty") else ""
            subj = subj_entry.get_text().strip() or "{context}"
            err_msg = err_entry.get_text().strip()

            sub = f"If {subj} {op_lbl}" + (f" '{mval}'" if mval else "")
            if err_msg:
                sub += " (notify)"

            self._finish(Block(
                category="flow",
                type="flow_guard",
                label="Stop Flow If...",
                subtitle=sub,
                params={
                    "subject": subj,
                    "match_op": op_val,
                    "match_value": mval,
                    "error_message": err_msg,
                },
            ))

        save_btn.connect("clicked", _on_submit)
        btn_group.add(save_btn)
        page.add(btn_group)
        return page

    def _build_flow_condition(self) -> Gtk.Widget:
        page, group = self._wrap_page("Another Flow State", "Valid only while the selected flow is enabled.")
        ep = self._edit_params("flow_enabled")
        for f in load_flows():
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(f.name, -1),
            )
            if ep and ep.get("flow_id") == f.id:
                row.add_suffix(Gtk.Image.new_from_icon_name("object-select-symbolic"))
            row.set_activatable(True)
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda _, target=f: self._finish(Block(category="flow", type="flow_enabled", label="Flow is Enabled", subtitle=target.name, params={"flow_id": target.id})))
            group.add(row)
        return page