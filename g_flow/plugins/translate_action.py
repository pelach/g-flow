import json
import subprocess
import urllib.parse
import urllib.request

MODE = "action"
CATEGORY = "text"
CATEGORY_TITLE = "Text & Data"
CATEGORY_ICON = "insert-text-symbolic"
TYPE = "translate_text"
LABEL = "Translate Text (Google)"
DESCRIPTION = "Translate {context} text between languages using Google Translate and pass the result as {context}."

_SOURCE_LANGS = [
    ("auto", "Auto-detect"),
    ("en", "English (en)"),
    ("hu", "Hungarian (hu)"),
    ("de", "German (de)"),
    ("fr", "French (fr)"),
    ("es", "Spanish (es)"),
    ("it", "Italian (it)"),
    ("ru", "Russian (ru)"),
    ("sk", "Slovak (sk)"),
    ("ro", "Romanian (ro)"),
    ("pl", "Polish (pl)"),
    ("cs", "Czech (cs)"),
]

_TARGET_LANGS = [opt for opt in _SOURCE_LANGS if opt[0] != "auto"]

SCHEMA = [
    {
        "key": "source_lang",
        "type": "choice",
        "title": "Source Language",
        "options": _SOURCE_LANGS,
        "default": "auto",
    },
    {
        "key": "target_lang",
        "type": "choice",
        "title": "Target Language",
        "options": _TARGET_LANGS,
        "default": "hu",
    },
    {
        "key": "text",
        "type": "entry",
        "title": "Text to Translate (default: {context})",
        "default": "{context}",
    },
    {
        "key": "copy_clipboard",
        "type": "bool",
        "title": "Also copy translated text to clipboard",
        "default": False,
    },
]


def format_subtitle(params: dict) -> str:
    sl = params.get("source_lang", "auto").upper()
    tl = params.get("target_lang", "hu").upper()
    copy_clip = " • Clipboard" if params.get("copy_clipboard") else ""
    return f"{sl} → {tl}{copy_clip}"


def run(params: dict, context: str = "") -> dict | bool:
    source_lang = params.get("source_lang", "auto").strip() or "auto"
    target_lang = params.get("target_lang", "hu").strip() or "hu"
    copy_clipboard = bool(params.get("copy_clipboard", False))

    raw_text = params.get("text", "{context}").strip()
    if raw_text == "{context}" or not raw_text:
        text_to_translate = context.strip()
    elif "{context}" in raw_text:
        text_to_translate = raw_text.replace("{context}", context).strip()
    else:
        text_to_translate = raw_text

    if not text_to_translate:
        print("[G-Flow] Translate skipped: empty text.")
        return False

    try:
        query = urllib.parse.urlencode({
            "client": "gtx",
            "sl": source_lang,
            "tl": target_lang,
            "dt": "t",
            "q": text_to_translate,
        })
        url = f"https://translate.googleapis.com/translate_a/single?{query}"
        req = urllib.request.Request(url, headers={"User-Agent": "G-Flow/1.0"})

        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        if not isinstance(data, list) or not data or not isinstance(data[0], list):
            print("[G-Flow] Translate error: unexpected API response.")
            return False

        translated = "".join(chunk[0] for chunk in data[0] if isinstance(chunk, list) and chunk and chunk[0]).strip()
        if not translated:
            return False

        if copy_clipboard:
            try:
                subprocess.run(["wl-copy"], input=translated, text=True, timeout=3)
            except FileNotFoundError:
                print("[G-Flow] 'wl-copy' not found. Install 'wl-clipboard'.")

        return {"context": translated}

    except Exception as e:
        print(f"[G-Flow] Translate error: {e}")
        return {"abort": True}