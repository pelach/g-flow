import os
import subprocess
import threading
import time
from gi.repository import Gio, GLib
from typing import Any


try:
    import cv2
    import numpy as np
    HAS_CV2 = True
except ImportError:
    cv2 = None
    np = None
    HAS_CV2 = False

MODE = "trigger"
CATEGORY = "hardware"
CATEGORY_TITLE = "Hardware & Sensors"
CATEGORY_ICON = "camera-web-symbolic"
TYPE = "camera_presence"
LABEL = "Camera Presence (Face & Motion)"
DESCRIPTION = "Detects user presence via OpenCV face detection, motion, and input activity. Passes 'present' or 'away' as {context}."
OUTPUT_VALUES = ["present", "away"]

SCHEMA = [
    {
        "key": "event",
        "type": "choice",
        "title": "Trigger When",
        "options": [
            ("away", "User Left (Away)"),
            ("present", "User Returned (Present)"),
            ("any", "Presence State Changed"),
        ],
        "default": "any",
    },
    {
        "key": "away_seconds",
        "type": "entry",
        "title": "Away Timeout in Seconds (e.g. 60)",
        "default": "60",
    },
    {
        "key": "require_input_idle",
        "type": "choice",
        "title": "Prevent Away While Typing / Moving Mouse",
        "options": [
            ("yes", "Yes (Combine with GNOME Idle Monitor)"),
            ("no", "No (Camera Only)"),
        ],
        "default": "yes",
    },
    {
        "key": "sensitivity",
        "type": "choice",
        "title": "Detection Sensitivity",
        "options": [
            ("low", "Low (Strict face + large motion)"),
            ("medium", "Medium (Balanced)"),
            ("high", "High (Lenient face + subtle motion)"),
        ],
        "default": "medium",
    },
    {
        "key": "device",
        "type": "entry",
        "title": "Camera Device Path",
        "default": "/dev/video0",
    },
]

_SENSITIVITY_MAP = {
    # (haar_min_neighbors, pixel_diff_thresh, motion_ratio_thresh)
    "low": (6, 35, 0.04),
    "medium": (4, 25, 0.02),
    "high": (3, 18, 0.01),
}


def _parse_int(val, fallback: int) -> int:
    try:
        v = int(str(val).strip())
        return max(5, v)
    except (ValueError, TypeError):
        return fallback


def format_subtitle(params: dict) -> str:
    if not HAS_CV2:
        return "Missing dependency: python3-opencv"
    ev = params.get("event", "any")
    sec = _parse_int(params.get("away_seconds", 60), 60)
    labels = {
        "away": f"Away after {sec}s",
        "present": f"Returned (after {sec}s away)",
        "any": f"Presence changed ({sec}s timeout)",
    }
    return labels.get(ev, "Camera presence")


def _find_haar_cascade(filename: str) -> str | None:
    if not HAS_CV2:
        return None
    candidates = []
    if hasattr(cv2, "data") and hasattr(cv2.data, "haarcascades"):
        candidates.append(os.path.join(cv2.data.haarcascades, filename))
    # Debian / Ubuntu standard útvonalak fallbackként
    candidates.extend([
        f"/usr/share/opencv4/haarcascades/{filename}",
        f"/usr/share/opencv/haarcascades/{filename}",
    ])
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def _is_lid_closed() -> bool:
    for lid_name in ("LID0", "LID"):
        path = f"/proc/acpi/button/lid/{lid_name}/state"
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    if "closed" in f.read().lower():
                        return True
            except OSError:
                pass
    return False


def _get_gnome_idle_seconds() -> float | None:
    """Lekérdezi a GNOME Mutter IdleMonitor-tól az utolsó billentyű/egér aktivitás óta eltelt mp-et."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            "org.gnome.Mutter.IdleMonitor",
            "/org/gnome/Mutter/IdleMonitor/Core",
            "org.gnome.Mutter.IdleMonitor",
            "GetIdletime",
            None,
            GLib.VariantType("(t)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        (idle_ms,) = res.unpack()
        return idle_ms / 1000.0
    except Exception:
        return None


def start_watch(trigger, fire_callback):
    if not HAS_CV2:
        print("[G-Flow] Camera trigger disabled: 'python3-opencv' is not installed.", flush=True)
        return lambda: None

    wanted = trigger.params.get("event", "any")
    away_timeout = _parse_int(trigger.params.get("away_seconds", 60), 60)
    use_idle_guard = trigger.params.get("require_input_idle", "yes") == "yes"
    sens_key = trigger.params.get("sensitivity", "medium")
    min_neighbors, pixel_thresh, ratio_thresh = _SENSITIVITY_MAP.get(
        sens_key, _SENSITIVITY_MAP["medium"]
    )
    device = (trigger.params.get("device") or "/dev/video0").strip()

    frontal_path = _find_haar_cascade("haarcascade_frontalface_default.xml")
    profile_path = _find_haar_cascade("haarcascade_profileface.xml")
    frontal_cascade = cv2.CascadeClassifier(frontal_path) if frontal_path else None
    profile_cascade = cv2.CascadeClassifier(profile_path) if profile_path else None

    width, height = 320, 180
    frame_bytes = width * height
    stop_event = threading.Event()
    proc_holder = {"proc": None}

    def _emit(ctx: str):
        fire_callback(context=ctx)
        return False

    def _kill_proc():
        p = proc_holder["proc"]
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=1.5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        proc_holder["proc"] = None

    def _detect_face(gray: Any, neighbors: int) -> bool:
        if frontal_cascade is None and profile_cascade is None:
            return False
        # Kontraszt-kiegyenlítés (sokat javít ablak előtti ellenfényben!)
        eq = cv2.equalizeHist(gray)

        if frontal_cascade is not None:
            faces = frontal_cascade.detectMultiScale(
                eq,
                scaleFactor=1.15,
                minNeighbors=neighbors,
                minSize=(36, 36),
            )
            if len(faces) > 0:
                return True

        if profile_cascade is not None:
            profiles = profile_cascade.detectMultiScale(
                eq,
                scaleFactor=1.15,
                minNeighbors=neighbors,
                minSize=(36, 36),
            )
            if len(profiles) > 0:
                return True

        return False

    def _worker():
        prev_frame = None
        last_seen_ts = time.monotonic()
        is_present = True

        while not stop_event.is_set():
            if _is_lid_closed() or not os.path.exists(device):
                _kill_proc()
                prev_frame = None
                idle_sec = _get_gnome_idle_seconds() if use_idle_guard else None
                input_active = idle_sec is not None and idle_sec < away_timeout

                if not input_active and is_present and (time.monotonic() - last_seen_ts) >= away_timeout:
                    is_present = False
                    if wanted in ("away", "any"):
                        GLib.idle_add(_emit, "away")
                stop_event.wait(2.0)
                continue

            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel", "error",
                "-f", "v4l2",
                "-video_size", f"{width}x{height}",
                "-i", device,
                "-vf", "fps=1",
                "-f", "rawvideo",
                "-pix_fmt", "gray",
                "pipe:1",
            ]

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                proc_holder["proc"] = proc

                while not stop_event.is_set() and proc.poll() is None:
                    if _is_lid_closed():
                        break

                    raw = proc.stdout.read(frame_bytes)
                    if len(raw) != frame_bytes:
                        break

                    frame = np.frombuffer(raw, dtype=np.uint8).reshape((height, width))

                    # Auto-expozíció beállási fázis (hófehér képkockák) átugrása
                    if frame.mean() > 245.0:
                        prev_frame = None
                        continue

                    # 1. Arcfelismerés (visszatérésnél engedékenyebb szomszédszámmal)
                    active_neighbors = max(2, min_neighbors - 1) if not is_present else min_neighbors
                    face_found = _detect_face(frame, active_neighbors)

                    # 2. Mozgásérzékelés kiegészítésként
                    motion_found = False
                    if prev_frame is not None:
                        diff = np.abs(frame.astype(np.int16) - prev_frame.astype(np.int16))
                        ratio = np.count_nonzero(diff > pixel_thresh) / frame.size
                        active_ratio = ratio_thresh * 0.6 if not is_present else ratio_thresh
                        motion_found = ratio >= active_ratio
                    prev_frame = frame

                    # 3. Billentyűzet / egér aktivitás ellenőrzése (ha engedélyezve van)
                    idle_sec = _get_gnome_idle_seconds() if use_idle_guard else None
                    input_recently_active = idle_sec is not None and idle_sec < min(away_timeout, 15.0)

                    if face_found or motion_found or input_recently_active:
                        last_seen_ts = time.monotonic()
                        if not is_present and (face_found or motion_found):
                            is_present = True
                            if wanted in ("present", "any"):
                                GLib.idle_add(_emit, "present")

                    # Away ellenőrzés: csak akkor vált away-re, ha a kamera ÉS a bevitel is tétlen
                    if is_present and (time.monotonic() - last_seen_ts) >= away_timeout:
                        if not use_idle_guard or idle_sec is None or idle_sec >= away_timeout:
                            is_present = False
                            if wanted in ("away", "any"):
                                GLib.idle_add(_emit, "away")

            except Exception as e:
                print(f"[G-Flow] Camera worker error: {e}", flush=True)
            finally:
                _kill_proc()
                prev_frame = None

            if not stop_event.is_set():
                stop_event.wait(2.0)

    thread = threading.Thread(target=_worker, name="gflow-camera-watch", daemon=True)
    thread.start()

    def stop_watch():
        stop_event.set()
        _kill_proc()

    return stop_watch