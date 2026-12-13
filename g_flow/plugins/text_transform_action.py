import base64
import html
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, urlparse

MODE = "action"
CATEGORY = "text"
CATEGORY_TITLE = "Text & Data"
CATEGORY_ICON = "insert-text-symbolic"
TYPE = "text_transform"
LABEL = "Text & Data Transform"
DESCRIPTION = "Extract (JSON/Regex), transform, filter, encode, or save/append {context} text."

_NO_ARG_OPS = ("strip_html", "trim", "upper", "lower", "url_encode", "base64_encode", "base64_decode")
_TWO_ARG_OPS = ("replace", "split_pick", "append_file", "set_var", "json_get")

SCHEMA = [
    {
        "key": "operation",
        "type": "choice",
        "title": "Operation",
        "options": [
            ("set", "Set Text / Template (supports \\n)"),
            ("json_get", "Extract JSON Value (Dot Path)"),
            ("regex", "Extract Match (Regex)"),
            ("url_part", "Extract URL Component (host / path / query)"),
            ("replace", "Find & Replace"),
            ("split_pick", "Split Text & Pick Nth Item"),
            ("filter_lines", "Filter Lines (Keep Matching)"),
            ("count", "Count (lines / words / chars)"),
            ("strip_html", "Strip HTML Tags (Clean Text)"),
            ("trim", "Trim Whitespace"),
            ("upper", "Convert to UPPERCASE"),
            ("lower", "Convert to lowercase"),
            ("url_encode", "URL Encode Text"),
            ("base64_encode", "Base64 Encode"),
            ("base64_decode", "Base64 Decode"),
            ("save_file", "Save {context} to File (Overwrite)"),
            ("save_if_missing", "Save {context} to File (Only If Not Exists)"),
            ("append_file", "Append {context} to File"),
            ("set_var", "Save {context} to Variable"),
            ("get_var", "Load Variable into {context}"),
        ],
        "default": "regex",
    },
    {
        "key": "arg1",
        "type": "entry",
        "title": "Text / Pattern / Path",
        "default": "",
        "visible_when": (
            "operation",
            [
                "set", "json_get", "regex", "url_part", "replace", "split_pick",
                "filter_lines", "count", "save_file", "save_if_missing",
                "append_file", "set_var", "get_var",
            ],
        ),
        "dynamic_titles": (
            "operation",
            {
                "set": "Text / Template (use \\n for newlines)",
                "json_get": "JSON Key Path (e.g. current_weather.temperature or items.0.title)",
                "regex": "Regular Expression Pattern",
                "url_part": "Component (host, path, scheme, query, or query param name)",
                "replace": "Find Text",
                "split_pick": "Item Separator (e.g. , or \\n)",
                "filter_lines": "Keep Lines Matching (text or regex)",
                "count": "What to Count (lines, words, or chars)",
                "save_file": "Destination File Path",
                "save_if_missing": "Destination File Path",
                "append_file": "Destination File Path",
                "set_var": "Variable Name (used as {var:name})",
                "get_var": "Variable Name to Load",
            },
        ),
    },
    {
        "key": "arg2",
        "type": "entry",
        "title": "Replacement / Index / Fallback",
        "default": "",
        "visible_when": ("operation", list(_TWO_ARG_OPS)),
        "dynamic_titles": (
            "operation",
            {
                "replace": "Replace With (leave empty to remove)",
                "split_pick": "Item Index (0 = first, -1 = last)",
                "append_file": "Separator Before Appended Text (default: \\n)",
                "set_var": "Value to Store (leave empty for {context})",
                "json_get": "Fallback Value If Key Not Found (optional)",
            },
        ),
    },
]

_OP_NAMES = {
    "set": "Set Text",
    "json_get": "JSON Extract",
    "regex": "Regex Extract",
    "url_part": "URL Part",
    "replace": "Replace",
    "split_pick": "Split & Pick",
    "filter_lines": "Filter Lines",
    "count": "Count",
    "strip_html": "Strip HTML",
    "trim": "Trim",
    "upper": "Uppercase",
    "lower": "Lowercase",
    "url_encode": "URL Encode",
    "base64_encode": "Base64 Encode",
    "base64_decode": "Base64 Decode",
    "save_file": "Save to File",
    "save_if_missing": "Save (If New)",
    "append_file": "Append to File",
    "set_var": "Save Variable",
    "get_var": "Load Variable",
}


class _HTMLTextExtractor(HTMLParser):
    """Kinyeri az olvasható szöveget a HTML-ből, a script/style blokkokat pedig teljesen kihagyja."""

    _SKIP_TAGS = {"script", "style", "noscript", "head", "svg", "canvas"}
    _BLOCK_TAGS = {
        "p", "div", "br", "li", "tr", "td", "th",
        "h1", "h2", "h3", "h4", "h5", "h6",
        "article", "section", "header", "footer", "blockquote", "pre",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0 and data:
            self._chunks.append(data)

    def get_text(self) -> str:
        raw = html.unescape("".join(self._chunks))
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        cleaned = "\n".join(lines)
        return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _strip_html(raw_html: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    parser.close()
    return parser.get_text()


def _extract_json_path(raw_json: str, path: str, fallback: str | None = None) -> tuple[bool, str]:
    data = json.loads(raw_json)
    # Támogatja a "data.items[0].name" és a "data.items.0.name" szintaxist is
    tokens = [t for t in re.split(r"\.|\[|\]", path.strip()) if t != ""]
    cur = data
    for tok in tokens:
        if isinstance(cur, dict) and tok in cur:
            cur = cur[tok]
        elif isinstance(cur, list):
            try:
                cur = cur[int(tok)]
            except (ValueError, IndexError):
                return (True, fallback) if fallback else (False, "")
        else:
            return (True, fallback) if fallback else (False, "")

    if cur is None:
        return True, ""
    if isinstance(cur, (dict, list)):
        return True, json.dumps(cur, ensure_ascii=False)
    return True, str(cur)


def _extract_url_part(raw_url: str, part: str) -> str:
    parsed = urlparse(raw_url.strip())
    key = (part or "host").strip()
    low = key.lower()
    if low in ("host", "domain", "hostname"):
        return parsed.hostname or ""
    if low == "path":
        return parsed.path or ""
    if low == "scheme":
        return parsed.scheme or ""
    if low == "query":
        return parsed.query or ""
    if low == "fragment":
        return parsed.fragment or ""
    # Bármilyen más név esetén query paraméterként keressük (pl. ?v=... vagy ?id=...)
    qs = parse_qs(parsed.query)
    vals = qs.get(key) or qs.get(low)
    return vals[0] if vals else ""


def format_subtitle(params: dict) -> str:
    op = params.get("operation", "regex")
    a1 = params.get("arg1", "").strip()
    a2 = params.get("arg2", "").strip()
    name = _OP_NAMES.get(op, op)

    if op in _NO_ARG_OPS:
        return name
    if op == "replace":
        return f"{name}: '{a1}' → '{a2}'"
    if op == "split_pick":
        return f"{name} by '{a1}' [#{a2 or '0'}]"
    return f"{name}: {a1}" if a1 else name


def run(params: dict, context: str = "") -> dict | bool:
    op = params.get("operation", "regex")
    a1 = params.get("arg1", "")
    a2 = params.get("arg2", "")

    try:
        if op == "set_var":
            var_name = a1.strip()
            if not var_name:
                return False
            val = a2 if a2 else context
            return {"set_var": (var_name, val)}

        if op == "get_var":
            return {"context": a1}

        if op == "set":
            return {"context": a1.replace("\\n", "\n")}

        if op == "json_get":
            if not a1.strip():
                return False
            ok, extracted = _extract_json_path(context, a1, fallback=a2 if a2 != "" else None)
            if not ok:
                print(f"[G-Flow] JSON path '{a1}' not found.")
                return {"abort": True}
            return {"context": extracted}

        if op == "url_part":
            return {"context": _extract_url_part(context, a1)}

        if op == "filter_lines":
            needle = a1.strip()
            if not needle:
                return {"context": context}
            lines = context.splitlines()
            try:
                rx = re.compile(needle, re.IGNORECASE)
                matched = [ln for ln in lines if rx.search(ln)]
            except re.error:
                matched = [ln for ln in lines if needle.lower() in ln.lower()]
            return {"context": "\n".join(matched)}

        if op == "count":
            mode = (a1 or "lines").strip().lower()
            if mode.startswith("word"):
                return {"context": str(len(context.split()))}
            if mode.startswith("char"):
                return {"context": str(len(context))}
            non_empty = [ln for ln in context.splitlines() if ln.strip()]
            return {"context": str(len(non_empty))}

        if op == "strip_html":
            return {"context": _strip_html(context)}

        if op == "trim":
            return {"context": context.strip()}

        if op == "upper":
            return {"context": context.upper()}

        if op == "lower":
            return {"context": context.lower()}

        if op == "url_encode":
            return {"context": quote_plus(context.strip())}

        if op == "base64_encode":
            encoded = base64.b64encode(context.encode("utf-8")).decode("ascii")
            return {"context": encoded}

        if op == "base64_decode":
            decoded = base64.b64decode(context.strip()).decode("utf-8", errors="replace")
            return {"context": decoded}

        if op == "replace":
            return {"context": context.replace(a1, a2)}

        if op == "regex":
            if not a1:
                return False
            m = re.search(a1, context, flags=re.DOTALL)
            if not m:
                print(f"[G-Flow] Regex '{a1}' did not match.")
                return {"abort": True}
            extracted = m.group(1) if m.lastindex else m.group(0)
            return {"context": extracted.strip()}

        if op == "split_pick":
            sep = a1.replace("\\n", "\n").replace("\\t", "\t") or "\n"
            parts = [p for p in context.split(sep) if p.strip()]
            if not parts:
                return {"abort": True}
            try:
                idx = int(a2.strip()) if a2.strip() else 0
            except ValueError:
                idx = 0
            if idx < -len(parts) or idx >= len(parts):
                return {"abort": True}
            return {"context": parts[idx].strip()}

        if op == "save_file":
            if not a1.strip():
                return False
            target = Path(os.path.expandvars(os.path.expanduser(a1.strip())))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(context, encoding="utf-8")
            return True

        if op == "save_if_missing":
            if not a1.strip():
                return False
            target = Path(os.path.expandvars(os.path.expanduser(a1.strip())))
            if target.exists():
                print(f"[G-Flow] File already exists, skipping creation: {target}")
                return True
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(context, encoding="utf-8")
            return True

        if op == "append_file":
            if not a1.strip():
                return False
            target = Path(os.path.expandvars(os.path.expanduser(a1.strip())))
            target.parent.mkdir(parents=True, exist_ok=True)
            prefix = a2.replace("\\n", "\n") if a2 else "\n"
            has_content = target.exists() and target.stat().st_size > 0
            with open(target, "a", encoding="utf-8") as f:
                if has_content:
                    f.write(prefix)
                f.write(context)
            return True

    except Exception as e:
        print(f"[G-Flow] Text transform '{op}' error: {e}")
        return {"abort": True}

    return False


def get_output_values(params: dict) -> list[str]:
    if params.get("operation") == "set":
        val = (params.get("arg1") or "").strip()
        if val and "{" not in val:
            return [val]
    return []