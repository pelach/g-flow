import html
import os
import re
from html.parser import HTMLParser
from pathlib import Path

MODE = "action"
CATEGORY = "text"
CATEGORY_TITLE = "Text & Data"
CATEGORY_ICON = "insert-text-symbolic"
TYPE = "text_transform"
LABEL = "Text & Data Transform"
DESCRIPTION = "Set, extract (Regex), replace, split, strip HTML, or save/append {context} text."

SCHEMA = [
    {
        "key": "operation",
        "type": "choice",
        "title": "Operation",
        "options": [
            ("set", "Set Text / Template (supports \\n)"),
            ("regex", "Extract Match (Regex)"),
            ("replace", "Find & Replace"),
            ("split_pick", "Split Text & Pick Nth Item"),
            ("strip_html", "Strip HTML Tags (Clean Text)"),
            ("trim", "Trim Whitespace"),
            ("upper", "Convert to UPPERCASE"),
            ("lower", "Convert to lowercase"),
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
        "title": "Text / Pattern / Separator / File Path",
        "default": "",
    },
    {
        "key": "arg2",
        "type": "entry",
        "title": "Replacement Text / Index / Append Separator",
        "default": "",
    },
]

_OP_NAMES = {
    "set": "Set Text",
    "regex": "Regex Extract",
    "replace": "Replace",
    "split_pick": "Split & Pick",
    "strip_html": "Strip HTML",
    "trim": "Trim",
    "upper": "Uppercase",
    "lower": "Lowercase",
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
        # Soronkénti felesleges szóközök és a 3-nál több egymás utáni üres sor tömörítése
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        cleaned = "\n".join(lines)
        return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _strip_html(raw_html: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    parser.close()
    return parser.get_text()


def format_subtitle(params: dict) -> str:
    op = params.get("operation", "regex")
    a1 = params.get("arg1", "").strip()
    a2 = params.get("arg2", "").strip()
    name = _OP_NAMES.get(op, op)

    if op in ("strip_html", "trim", "upper", "lower"):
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

        if op == "strip_html":
            return {"context": _strip_html(context)}

        if op == "trim":
            return {"context": context.strip()}

        if op == "upper":
            return {"context": context.upper()}

        if op == "lower":
            return {"context": context.lower()}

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
            target = Path(os.path.expanduser(a1.strip()))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(context, encoding="utf-8")
            return True

        if op == "save_if_missing":
            if not a1.strip():
                return False
            target = Path(os.path.expanduser(a1.strip()))
            if target.exists():
                print(f"[G-Flow] File already exists, skipping creation: {target}")
                return True
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(context, encoding="utf-8")
            return True

        if op == "append_file":
            if not a1.strip():
                return False
            target = Path(os.path.expanduser(a1.strip()))
            target.parent.mkdir(parents=True, exist_ok=True)
            prefix = a2.replace("\\n", "\n") if a2 else "\n"
            with open(target, "a", encoding="utf-8") as f:
                if target.exists() and target.stat().st_size > 0:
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