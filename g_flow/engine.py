import datetime
import re
import subprocess
import time
import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
from .model import Flow, Block, load_flows, save_flows
from .plugins import get_plugin

_STEP_RE = re.compile(r"\{step:([a-zA-Z0-9_-]+)\}")
_VAR_RE = re.compile(r"\{var:([a-zA-Z0-9_-]+)\}")

def eval_text_condition(subject: str, op: str, target: str) -> bool:
    """Közös szöveges / numerikus / regex feltétel-kiértékelő elágazásokhoz és őrkapukhoz."""
    if not op or op == "always":
        return True

    s = str(subject or "")
    t = str(target or "")
    s_clean = s.strip()
    t_clean = t.strip()

    if op == "is_empty":
        return s_clean == ""
    if op == "not_empty":
        return s_clean != ""
    if op == "equals":
        return s_clean.lower() == t_clean.lower()
    if op == "not_equals":
        return s_clean.lower() != t_clean.lower()
    if op == "contains":
        return t_clean.lower() in s.lower()
    if op == "not_contains":
        return t_clean.lower() not in s.lower()
    if op == "starts_with":
        return s_clean.lower().startswith(t_clean.lower())
    if op == "ends_with":
        return s_clean.lower().endswith(t_clean.lower())
    if op == "regex":
        try:
            return bool(re.search(t, s))
        except re.error:
            return False
    if op in ("gt", "lt"):
        try:
            num_s = float(re.sub(r"[^\d.\-+]", "", s_clean.replace(",", ".")))
            num_t = float(re.sub(r"[^\d.\-+]", "", t_clean.replace(",", ".")))
            return (num_s > num_t) if op == "gt" else (num_s < num_t)
        except ValueError:
            return False

    return True

class FlowEngine:
    def __init__(self, on_flows_changed=None):
        self.on_flows_changed = on_flows_changed

    def check_scope(self, flow: Flow) -> bool:
        """Kiértékeli az Érvényességi kört (Hatékony időszak + Feltételek)."""
        scope = flow.scope
        now = datetime.datetime.now()

        # 1. Hatékony időszak ellenőrzése
        if scope.time_enabled:
            if now.weekday() not in scope.days:
                return False
            try:
                sh, sm = map(int, scope.start_time.split(":"))
                eh, em = map(int, scope.end_time.split(":"))
                start_t = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
                end_t = now.replace(hour=eh, minute=em, second=59, microsecond=0)
                if start_t <= end_t:
                    if not (start_t <= now <= end_t):
                        return False
                else:
                    # Éjszakába nyúló időszak (pl. 22:00 - 06:00)
                    if not (now >= start_t or now <= end_t):
                        return False
            except ValueError:
                pass

        # 2. Feltételek ellenőrzése (Bármilyen / Összes)
        if not scope.conditions:
            return True

        results = [self._eval_condition(c) for c in scope.conditions]
        if scope.condition_mode == "all":
            return all(results)
        return any(results)

    def _eval_condition(self, cond: Block) -> bool:
        ctype = cond.type
        p = cond.params

        if ctype == "app_running":
            proc_name = p.get("process", "")
            if not proc_name:
                return False
            res = subprocess.run(["pgrep", "-f", proc_name], capture_output=True)
            return res.returncode == 0

        if ctype == "file_exists":
            path = p.get("path", "")
            return bool(path) and Gio.File.new_for_path(path).query_exists(None)

        if ctype == "flow_enabled":
            target_id = p.get("flow_id", "")
            for f in load_flows():
                if f.id == target_id:
                    return f.enabled
            return False

        if ctype == "dark_mode":
            settings = Gio.Settings.new("org.gnome.desktop.interface")
            scheme = settings.get_string("color-scheme")
            want_dark = p.get("dark", True)
            return (scheme == "prefer-dark") == want_dark

        # Plug-in feltétel kiértékelése
        plugin = get_plugin(ctype)
        if plugin and hasattr(plugin, "check"):
            try:
                return bool(plugin.check(p))
            except Exception as e:
                print(f"[G-Flow] Condition plugin '{ctype}' error: {e}")
                return False

        return True

    def execute_flow(
        self,
        flow: Flow,
        context: str = "",
        force: bool = False,
        _depth: int = 0,
        _out_context: list[str] | None = None,
    ) -> bool:
        if _depth > 10:
            print(f"[G-Flow] Max recursion depth reached at '{flow.name}'.")
            return False

        if not flow.enabled and not force:
            return False

        if not self.check_scope(flow):
            print(f"[G-Flow] Skipped '{flow.name}' (validity scope not met).")
            return False

        now = datetime.datetime.now()
        trigger_ctx = str(context)
        current_ctx = trigger_ctx

        # Izolált futási névtér (csak ezen az egy futáson belül él)
        variables: dict[str, str] = {
            "initial": trigger_ctx,
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M"),
            "datetime": now.strftime("%Y-%m-%d %H:%M"),
        }
        step_outputs: dict[str, str] = {}

        print(f"[G-Flow] Running '{flow.name}' (trigger='{trigger_ctx}')")
        for idx, action in enumerate(flow.actions):
            res = self._run_action(
                action,
                current_ctx,
                trigger_ctx,
                variables,
                step_outputs,
                _depth=_depth,
            )
            if isinstance(res, dict):
                if res.get("abort"):
                    print(f"[G-Flow] Aborted '{flow.name}' by action '{action.label}'.")
                    return False
                if "set_var" in res:
                    vname, vval = res["set_var"]
                    variables[str(vname).strip()] = str(vval)
                if "context" in res:
                    current_ctx = str(res["context"])

            # Minden lépés után rögzítjük az aktuális kimenetet sorszám és action.id alapján is
            step_outputs[str(idx + 1)] = current_ctx
            if action.id:
                step_outputs[action.id] = current_ctx

        if _out_context is not None:
            _out_context.append(current_ctx)

        self._trigger_chained_flows(flow.id, current_ctx)
        return True

    def _run_action(
        self,
        action: Block,
        context: str,
        trigger_ctx: str,
        variables: dict[str, str],
        step_outputs: dict[str, str],
        _depth: int = 0,
    ):
        atype = action.type
        p = action.params

        def sub(val):
            if not isinstance(val, str):
                return val
            if action.type == "text_transform" and p.get("operation") == "get_var" and not val.startswith("{"):
                return variables.get(val.strip(), "")

            out = val.replace("{trigger}", trigger_ctx).replace("{context}", context)
            out = _STEP_RE.sub(lambda m: step_outputs.get(m.group(1), ""), out)
            out = _VAR_RE.sub(lambda m: variables.get(m.group(1), ""), out)
            return out

        if atype == "open_app":
            desktop_id = p.get("desktop_id", "")
            if desktop_id:
                app_info = Gio.DesktopAppInfo.new(desktop_id)
                if app_info:
                    app_info.launch([], None)

        elif atype == "open_path":
            target = sub(p.get("path", "")) or context
            if target:
                uri = target if "://" in target else Gio.File.new_for_path(target).get_uri()
                Gio.AppInfo.launch_default_for_uri(uri, None)

        elif atype == "notify":
            title = sub(p.get("title", "G-Flow"))
            body = sub(p.get("body", ""))
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "Notify",
                GLib.Variant(
                    "(susssasa{sv}i)",
                    (
                        "G-Flow",
                        0,
                        "io.github.pelach.gflow",
                        title,
                        body,
                        [],
                        {"desktop-entry": GLib.Variant("s", "io.github.pelach.gflow")},
                        -1,
                    ),
                ),
                None,
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )

        elif atype == "delay":
            sec = float(p.get("seconds", 1))
            time.sleep(sec)

        elif atype == "command":
            cmd = sub(p.get("command", ""))
            if cmd:
                subprocess.Popen(cmd, shell=True)

        elif atype == "flow_guard":
            subject = sub(p.get("subject", "{context}"))
            op = p.get("match_op", "is_empty")
            target_val = sub(p.get("match_value", ""))
            matched = eval_text_condition(subject, op, target_val)

            if matched:
                err_msg = sub(p.get("error_message", "")).strip()
                if err_msg:
                    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                    bus.call_sync(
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
                                "Flow Stopped",
                                err_msg,
                                [],
                                {"desktop-entry": GLib.Variant("s", "io.github.pelach.gflow")},
                                -1,
                            ),
                        ),
                        None,
                        Gio.DBusCallFlags.NONE,
                        -1,
                        None,
                    )
                return {"abort": True}
            return None

        elif atype == "toggle_flow":
            match_ctx = sub(p.get("match_context", "")).strip()
            # Visszafelé kompatibilitás: ha régi szabályban csak match_context van, az 'equals'
            match_op = p.get("match_op") or ("equals" if match_ctx else "always")
            stop_after = bool(p.get("stop_after", False))
            stop_on_mismatch = bool(p.get("stop_on_mismatch", False))

            cond_ok = eval_text_condition(context, match_op, match_ctx)
            if not cond_ok:
                if stop_on_mismatch:
                    return {"abort": True}
                return None

            raw_target = sub(p.get("flow_id", "")).strip()
            target_slug = Flow.make_slug(raw_target)
            mode = p.get("state", "run")  # 'run', 'enable', 'disable', 'toggle'
            flows = load_flows()
            changed = False
            out_dict: dict = {}

            for f in flows:
                if (
                    f.id == raw_target
                    or f.slug == target_slug
                    or f.name.lower() == raw_target.lower()
                ):
                    if mode == "run":
                        sub_out: list[str] = []
                        ok = self.execute_flow(
                            f,
                            context=context,
                            force=True,
                            _depth=_depth + 1,
                            _out_context=sub_out,
                        )
                        if ok and sub_out:
                            out_dict["context"] = sub_out[-1]
                        if stop_after:
                            out_dict["abort"] = True
                        return out_dict or None
                    elif mode == "enable":
                        f.enabled = True
                    elif mode == "disable":
                        f.enabled = False
                    elif mode == "toggle":
                        f.enabled = not f.enabled
                    changed = True

            if changed:
                save_flows(flows)
                if self.on_flows_changed:
                    self.on_flows_changed()
            if stop_after:
                return {"abort": True}

        elif atype == "for_each":
            target_id = p.get("flow_id", "").strip()
            raw_sep = p.get("separator", "\\n")
            sep = raw_sep.replace("\\n", "\n").replace("\\t", "\t") or "\n"

            items = [item.strip() for item in context.split(sep) if item.strip()]
            if not items:
                print("[G-Flow] For Each: no items to iterate.")
                return None

            target_flow = next((f for f in load_flows() if f.id == target_id), None)
            if not target_flow:
                print(f"[G-Flow] For Each: target flow '{target_id}' not found.")
                return None

            results: list[str] = []
            for item in items:
                step_out: list[str] = []
                ok = self.execute_flow(
                    target_flow,
                    context=item,
                    force=True,
                    _depth=_depth + 1,
                    _out_context=step_out,
                )
                if ok and step_out:
                    results.append(step_out[-1])

            return {"context": "\n".join(results)}

        else:
            # Plug-in művelet futtatása
            plugin = get_plugin(atype)
            if plugin and hasattr(plugin, "run"):
                try:
                    resolved_params = {k: sub(v) for k, v in p.items()}
                    return plugin.run(resolved_params, context=context)
                except Exception as e:
                    print(f"[G-Flow] Action plugin '{atype}' error: {e}")
        return None

    def _trigger_chained_flows(self, finished_flow_id: str, context: str):
        for f in load_flows():
            if not f.enabled or f.id == finished_flow_id:
                continue
            for trig in f.triggers:
                if trig.type == "flow_finished" and trig.params.get("flow_id") == finished_flow_id:
                    self.execute_flow(f, context=context)