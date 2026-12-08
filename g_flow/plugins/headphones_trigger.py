import json
import subprocess
from gi.repository import Gio, GLib

MODE = "trigger"
CATEGORY = "audio"
CATEGORY_TITLE = "Audio"
CATEGORY_ICON = "audio-headphones-symbolic"
TYPE = "headphones_event"
LABEL = "Wired Headphones"
DESCRIPTION = "Triggers when wired headphones are plugged in or unplugged."

SCHEMA = [
    {
        "key": "state",
        "type": "choice",
        "title": "Headphones Event",
        "options": [
            ("plugged", "Plugged In"),
            ("unplugged", "Unplugged"),
            ("any", "Any Change"),
        ],
        "default": "plugged",
    },
]


def format_subtitle(params: dict) -> str:
    st = params.get("state", "plugged")
    labels = {"plugged": "Plugged in", "unplugged": "Unplugged", "any": "Any change"}
    return f"Headphones: {labels.get(st, st)}"


def _are_headphones_plugged() -> bool | None:
    try:
        raw = subprocess.check_output(["pw-dump"], text=True, stderr=subprocess.DEVNULL)
        objects = json.loads(raw)
        for obj in objects:
            if obj.get("type") != "PipeWire:Interface:Device":
                continue
            enum_routes = obj.get("info", {}).get("params", {}).get("EnumRoute", [])
            for er in enum_routes:
                if er.get("direction") != "Output":
                    continue
                name = f"{er.get('name', '')} {er.get('description', '')}".lower()
                if "headphone" in name:
                    avail = str(er.get("available", "")).lower()
                    if avail in ("yes", "true"):
                        return True
                    if avail in ("no", "false"):
                        return False
    except Exception:
        pass
    return None


def start_watch(trigger, fire_callback):
    wanted = trigger.params.get("state", "plugged")
    last_state = {"plugged": _are_headphones_plugged()}
    debounce_id = {"id": 0}
    proc = None
    cancellable = Gio.Cancellable()

    def _check_change():
        debounce_id["id"] = 0
        if cancellable.is_cancelled():
            return False
        cur = _are_headphones_plugged()
        if cur is not None and cur != last_state["plugged"]:
            last_state["plugged"] = cur
            if wanted == "any" or (wanted == "plugged" and cur) or (wanted == "unplugged" and not cur):
                fire_callback(context="plugged" if cur else "unplugged")
        return False

    def _schedule_check():
        if debounce_id["id"]:
            GLib.source_remove(debounce_id["id"])
        debounce_id["id"] = GLib.timeout_add(150, _check_change)

    def _read_line(stream):
        def _on_line(src, res):
            try:
                line, _ = src.read_line_finish_utf8(res)
                if line is None:
                    return
                low = line.lower()
                if "route" in low or "device" in low or "alsa" in low:
                    _schedule_check()
                if not cancellable.is_cancelled():
                    src.read_line_async(GLib.PRIORITY_DEFAULT, cancellable, _on_line)
            except Exception:
                pass

        stream.read_line_async(GLib.PRIORITY_DEFAULT, cancellable, _on_line)

    try:
        proc = Gio.Subprocess.new(
            ["pw-mon", "-N"],
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE,
        )
        stdout = proc.get_stdout_pipe()
        if stdout:
            data_stream = Gio.DataInputStream.new(stdout)
            _read_line(data_stream)
    except Exception as e:
        print(f"[G-Flow] headphones_trigger error: {e}")

    def stop_watch():
        cancellable.cancel()
        if debounce_id["id"]:
            GLib.source_remove(debounce_id["id"])
            debounce_id["id"] = 0
        if proc:
            try:
                proc.force_exit()
            except Exception:
                pass

    return stop_watch

def get_output_values(params: dict) -> list[str]:
    st = params.get("state", "plugged")
    if st == "any":
        return ["plugged", "unplugged"]
    return [st]