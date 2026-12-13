import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

MODE = "action"
CATEGORY = "audio"
CATEGORY_TITLE = "Audio & Media"
CATEGORY_ICON = "audio-speakers-symbolic"
TYPE = "speak_text"
LABEL = "Speak Text (Piper TTS)"
DESCRIPTION = "Clean Markdown/emojis from text or {context} and read it aloud locally using piper-tts."

SCHEMA = [
    {
        "key": "text",
        "type": "entry",
        "title": "Text to Speak (leave empty for {context})",
        "default": "",
    },
    {
        "key": "model_path",
        "type": "path_picker",
        "title": "Piper Voice Model (.onnx, leave empty for auto-detect)",
        "allow_file": True,
        "allow_folder": False,
        "default": "",
    },
    {
        "key": "speed",
        "type": "float",
        "title": "Speech Speed (1.0 = normal, <1.0 = faster)",
        "min": 0.5,
        "max": 2.0,
        "step": 0.05,
        "default": 1.0,
    },
    {
        "key": "clean_markdown",
        "type": "bool",
        "title": "Filter Markdown, URLs & Emojis Before Speaking",
        "default": True,
    },
    {
        "key": "wait_for_finish",
        "type": "bool",
        "title": "Wait Until Speech Finishes",
        "default": False,
    },
]


def _find_piper_bin() -> str | None:
    found = shutil.which("piper-tts") or shutil.which("piper")
    if found:
        return found
    for candidate in (
        "/usr/local/bin/piper-tts",
        "/usr/local/bin/piper",
        os.path.expanduser("~/.local/bin/piper-tts"),
        os.path.expanduser("~/.local/bin/piper"),
        "/usr/bin/piper-tts",
        "/usr/bin/piper",
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _find_default_model() -> str:
    search_dirs = [
        Path("/usr/local/share/piper-voices"),
        Path("/usr/local/share/piper"),
        Path.home() / ".local" / "share" / "piper-voices",
        Path.home() / ".local" / "share" / "piper",
        Path.home() / ".local" / "share" / "piper-tts",
        Path("/usr/share/piper-voices"),
        Path("/usr/share/piper"),
        Path("/usr/share/piper-tts"),
    ]
    for d in search_dirs:
        if d.is_dir():
            hu_models = sorted(d.rglob("*hu_HU*.onnx"))
            if hu_models:
                return str(hu_models[0])
            any_models = sorted(d.rglob("*.onnx"))
            if any_models:
                return str(any_models[0])
    return ""


def _clean_for_speech(raw: str) -> str:
    text = str(raw or "")
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\s*[-*]\s*\[[ xX]\]\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*>\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = text.replace("**", "").replace("__", "").replace("*", "")
    text = text.replace("°C", " fok").replace("°", " fok")
    text = re.sub(r"\s*\.\.\s*", " és ", text)
    text = re.sub(r"[^\w\s.,!?;:()\-–—/%\"'„”]", " ", text, flags=re.UNICODE)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    return ". ".join(lines)


def format_subtitle(params: dict) -> str:
    raw = (params.get("text") or "").strip()
    if not raw or raw == "{context}":
        return "Speak {context}"
    preview = raw.replace("\n", " ")
    if len(preview) > 36:
        preview = preview[:33] + "..."
    return f"Speak: {preview}"


def _speak_worker(text: str, model_path: str, length_scale: float):
    piper_bin = _find_piper_bin()
    if not piper_bin or not model_path or not os.path.exists(model_path):
        print(f"[G-Flow Speak] Missing piper binary or model: bin={piper_bin}, model={model_path}")
        return

    cmd = [
        piper_bin,
        "-m", model_path,
        "--length-scale", f"{length_scale:.2f}",
        "--", text,
    ]

    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0 and res.stderr:
        print(f"[G-Flow Speak] piper error: {res.stderr.strip()}")


def run(params: dict, context: str = "") -> dict | bool:
    raw_text = params.get("text", "")
    text = raw_text if raw_text != "" else context
    if not str(text).strip():
        return {"context": ""}

    if params.get("clean_markdown", True):
        spoken_text = _clean_for_speech(text)
    else:
        spoken_text = str(text).strip()

    if not spoken_text:
        return {"context": str(text)}

    model_path = os.path.expanduser((params.get("model_path") or "").strip()) or _find_default_model()
    speed = float(params.get("speed", 1.0))
    wait_for_finish = bool(params.get("wait_for_finish", False))

    payload = json.dumps({
        "text": spoken_text,
        "model_path": model_path,
        "speed": speed,
    })

    cmd = [sys.executable, __file__, "--speak"]
    env = os.environ.copy()
    env["GFLOW_SPEAK_PAYLOAD"] = payload

    try:
        if wait_for_finish:
            subprocess.run(cmd, env=env, check=False)
        else:
            subprocess.Popen(
                cmd,
                env=env,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
            )
        return {"context": str(text)}
    except Exception as e:
        print(f"[G-Flow] Speak Text error: {e}")
        return False


if __name__ == "__main__":
    if "--speak" in sys.argv:
        data = json.loads(os.environ.get("GFLOW_SPEAK_PAYLOAD", "{}"))
        _speak_worker(
            text=data.get("text", ""),
            model_path=data.get("model_path", ""),
            length_scale=float(data.get("speed", 1.0)),
        )