import json
import subprocess

MODE = "action"
CATEGORY = "audio"
CATEGORY_TITLE = "Audio & Media"
CATEGORY_ICON = "audio-speakers-symbolic"
TYPE = "audio_output"
LABEL = "Audio Output Device"
DESCRIPTION = "Switch the default PipeWire audio output device/port or cycle through available outputs."


def _get_default_sink_name() -> str:
    try:
        out = subprocess.check_output(
            ["wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        for line in out.splitlines():
            line = line.strip().lstrip("* ")
            if line.startswith("node.name ="):
                return line.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    return ""


def _get_outputs() -> list[dict]:
    """
    Visszaadja az elérhető PipeWire kimeneteket (sink + route):
    [{"label": "Speaker", "node_id": 90, "device_id": 48, "route_index": 2, "active": True/False}, ...]
    """
    try:
        raw = subprocess.check_output(["pw-dump"], text=True, stderr=subprocess.DEVNULL)
        objects = json.loads(raw)
    except Exception:
        return []

    default_sink_name = _get_default_sink_name()

    # 1. Eszközök (PipeWire:Interface:Device) összegyűjtése
    devices: dict[int, dict] = {}
    for obj in objects:
        if obj.get("type") == "PipeWire:Interface:Device":
            dev_id = obj.get("id")
            info = obj.get("info", {})
            params = info.get("params", {})
            devices[dev_id] = {
                "props": info.get("props", {}),
                "enum_routes": params.get("EnumRoute", []),
                "routes": params.get("Route", []),
            }

    outputs: list[dict] = []
    handled_devices: set[int] = set()

    # 2. Audio/Sink node-ok bejárása
    for obj in objects:
        if obj.get("type") != "PipeWire:Interface:Node":
            continue
        info = obj.get("info", {})
        props = info.get("props", {})
        if props.get("media.class") != "Audio/Sink":
            continue

        node_id = obj.get("id")
        node_name = props.get("node.name", "")
        node_desc = props.get("node.description") or props.get("node.nick") or node_name
        dev_id = props.get("device.id")
        is_default_sink = (node_name == default_sink_name)

        dev = devices.get(dev_id) if dev_id is not None else None

        if dev and dev_id not in handled_devices:
            # Az eszköz összes kimeneti (Output) route-ja
            output_routes = [
                er for er in dev["enum_routes"] if er.get("direction") == "Output"
            ]
            if output_routes:
                handled_devices.add(dev_id)
                active_route_indices = {r.get("index") for r in dev["routes"]}

                for er in output_routes:
                    r_idx = er.get("index")
                    r_name = er.get("name", "")
                    r_desc = er.get("description") or r_name
                    avail = er.get("available", "yes")

                    # Nem csatlakoztatott HDMI/DP portok kihagyása
                    low = f"{r_name} {r_desc}".lower()
                    if avail == "no" and ("hdmi" in low or "displayport" in low):
                        continue

                    outputs.append({
                        "label": r_desc,
                        "node_id": node_id,
                        "device_id": dev_id,
                        "route_index": r_idx,
                        "active": is_default_sink and (r_idx in active_route_indices),
                    })
                continue

        if dev_id in handled_devices:
            # Ugyanahhoz a hangkártyához tartozó többi sink node (pl. nem csatlakoztatott HDMI sinkek) átugrása
            continue

        # Port nélküli virtuális/USB sinkek (pl. Easy Effects Sink)
        outputs.append({
            "label": node_desc,
            "node_id": node_id,
            "device_id": None,
            "route_index": None,
            "active": is_default_sink,
        })

    return outputs


def _build_device_options() -> list[tuple[str, str]]:
    options = [("__cycle__", "Cycle to Next Output Device")]
    for item in _get_outputs():
        options.append((item["label"], item["label"]))
    return options


SCHEMA = [
    {
        "key": "device",
        "type": "choice",
        "title": "Output Device",
        "options": _build_device_options(),
        "default": "__cycle__",
    },
]


def format_subtitle(params: dict) -> str:
    dev = params.get("device", "__cycle__")
    if dev == "__cycle__" or not dev:
        return "Cycle to next audio output"
    return f"Output: {dev}"


def _apply_output(item: dict) -> bool:
    if item["device_id"] is not None and item["route_index"] is not None:
        # Előbb a Device útvonalát (Speaker / Headphones) állítjuk át, utána a default sinket
        subprocess.run(
            ["wpctl", "set-route", str(item["device_id"]), str(item["route_index"])],
            check=False,
        )
    subprocess.run(["wpctl", "set-default", str(item["node_id"])], check=False)
    print(f"[G-Flow] Switched audio output to: {item['label']}")
    return True


def run(params: dict, context: str = "") -> bool:
    target = params.get("device", "__cycle__")
    outputs = _get_outputs()

    if not outputs:
        print("[G-Flow] No PipeWire audio outputs found.")
        return False

    if target == "__cycle__" or not target:
        if len(outputs) == 1:
            return _apply_output(outputs[0])
        cur_idx = next((i for i, o in enumerate(outputs) if o["active"]), 0)
        next_item = outputs[(cur_idx + 1) % len(outputs)]
        return _apply_output(next_item)

    target_low = target.lower()
    for item in outputs:
        if item["label"].lower() == target_low or target_low in item["label"].lower():
            return _apply_output(item)

    print(f"[G-Flow] Audio output '{target}' not currently available.")
    return False