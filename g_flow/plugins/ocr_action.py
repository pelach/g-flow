import os
import subprocess
import tempfile
from pathlib import Path

MODE = "action"
CATEGORY = "file"
CATEGORY_TITLE = "Files & Folders"
CATEGORY_ICON = "folder-open-symbolic"
TYPE = "ocr_extract"
LABEL = "OCR Text Recognition"
DESCRIPTION = "Extract text from image/PDF files in {context} or from the Wayland clipboard using Tesseract."

_LANG_NAMES = {
    "hun": "Hungarian (hun)",
    "eng": "English (eng)",
    "deu": "German (deu)",
    "fra": "French (fra)",
    "spa": "Spanish (spa)",
    "ita": "Italian (ita)",
    "rus": "Russian (rus)",
    "slk": "Slovak (slk)",
    "ron": "Romanian (ron)",
    "pol": "Polish (pol)",
    "ces": "Czech (ces)",
}


def _detect_tesseract_langs() -> list[tuple[str, str]]:
    """Lekérdezi a telepített Tesseract nyelveket a SCHEMA legördülőhöz."""
    try:
        res = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        raw_output = f"{res.stdout}\n{res.stderr}"
        installed = []
        for line in raw_output.splitlines():
            code = line.strip()
            if not code or code.startswith("List of available languages") or code == "osd":
                continue
            if code not in installed:
                installed.append(code)

        if not installed:
            return [("eng", "No language data found (install tesseract-ocr-hun)")]

        options: list[tuple[str, str]] = []
        if "hun" in installed and "eng" in installed:
            options.append(("hun+eng", "Hungarian + English (hun+eng)"))

        for code in installed:
            label = _LANG_NAMES.get(code, code.upper())
            options.append((code, label))

        return options
    except FileNotFoundError:
        return [("eng", "Tesseract not installed (install tesseract-ocr)")]
    except Exception:
        return [("hun+eng", "hun+eng (default)")]


_LANG_OPTIONS = _detect_tesseract_langs()

SCHEMA = [
    {
        "key": "source",
        "type": "choice",
        "title": "Image / PDF Source",
        "options": [
            ("auto", "Auto ({context} files, fallback to Clipboard)"),
            ("context", "Files from {context} only"),
            ("clipboard", "Wayland Clipboard Image"),
        ],
        "default": "auto",
    },
    {
        "key": "lang",
        "type": "choice",
        "title": "OCR Language",
        "options": _LANG_OPTIONS,
        "default": _LANG_OPTIONS[0][0],
    },
    {
        "key": "psm",
        "type": "choice",
        "title": "Page Segmentation Mode",
        "options": [
            ("3", "Automatic page segmentation (Default)"),
            ("6", "Assume a single uniform block of text (Screenshots)"),
            ("11", "Sparse text (UI elements / scattered labels)"),
        ],
        "default": "6",
    },
    {
        "key": "invert_dark",
        "type": "bool",
        "title": "Auto-invert dark mode screenshots (improves accuracy)",
        "default": True,
    },
    {
        "key": "copy_clipboard",
        "type": "bool",
        "title": "Also copy extracted text to clipboard",
        "default": False,
    },
]

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif", ".pdf"}


def format_subtitle(params: dict) -> str:
    src = params.get("source", "auto")
    lang = params.get("lang", _LANG_OPTIONS[0][0])
    src_labels = {
        "auto": "Auto (Files / Clipboard)",
        "context": "{context} Files",
        "clipboard": "Clipboard",
    }
    return f"OCR ({lang}) • {src_labels.get(src, src)}"


def _parse_input_paths(context: str) -> list[Path]:
    paths = []
    for line in context.splitlines():
        clean = line.strip()
        if clean:
            p = Path(os.path.expanduser(clean))
            if p.exists() and p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                paths.append(p)
    return paths


def _pdf_to_images(pdf_path: Path, temp_files: list[Path]) -> list[Path]:
    """PDF oldalainak renderelése PNG képekké pdftoppm segítségével."""
    try:
        tmp_dir = Path(tempfile.mkdtemp(prefix="gflow_ocr_pdf_"))
        prefix = tmp_dir / "page"
        res = subprocess.run(
            ["pdftoppm", "-png", "-r", "200", str(pdf_path), str(prefix)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        pages = sorted(tmp_dir.glob("page-*.png"))
        temp_files.extend(pages)
        temp_files.append(tmp_dir)
        if res.returncode != 0:
            print(f"[G-Flow] pdftoppm error ({pdf_path.name}): {res.stderr}")
            return []
        return pages
    except FileNotFoundError:
        print("[G-Flow] 'pdftoppm' not found. Install 'poppler-utils'.")
        return []
    except Exception as e:
        print(f"[G-Flow] PDF render error ({pdf_path.name}): {e}")
        return []


def _grab_clipboard_image() -> Path | None:
    try:
        types_res = subprocess.run(
            ["wl-paste", "--list-types"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if types_res.returncode != 0:
            return None

        mime_types = [t.strip() for t in types_res.stdout.splitlines()]
        target_mime = next(
            (m for m in ("image/png", "image/jpeg", "image/webp", "image/bmp") if m in mime_types),
            None,
        )
        if not target_mime:
            return None

        ext = "." + target_mime.split("/")[-1].replace("jpeg", "jpg")
        fd, tmp_name = tempfile.mkstemp(prefix="gflow_ocr_clip_", suffix=ext)
        with os.fdopen(fd, "wb") as f:
            img_res = subprocess.run(
                ["wl-paste", "--type", target_mime],
                stdout=f,
                stderr=subprocess.PIPE,
                timeout=5,
            )
        if img_res.returncode != 0 or os.path.getsize(tmp_name) == 0:
            Path(tmp_name).unlink(missing_ok=True)
            return None

        return Path(tmp_name)
    except FileNotFoundError:
        print("[G-Flow] 'wl-paste' not found. Install 'wl-clipboard'.")
        return None
    except Exception as e:
        print(f"[G-Flow] Clipboard read error: {e}")
        return None


def _preprocess_if_dark(img_path: Path) -> Path | None:
    try:
        from PIL import Image, ImageOps, ImageStat

        with Image.open(img_path) as im:
            gray = im.convert("L")
            mean_luma = ImageStat.Stat(gray).mean[0]
            if mean_luma < 110:
                inverted = ImageOps.invert(im.convert("RGB"))
                fd, tmp_name = tempfile.mkstemp(prefix="gflow_ocr_inv_", suffix=".png")
                os.close(fd)
                inverted.save(tmp_name, format="PNG")
                return Path(tmp_name)
    except Exception:
        pass
    return None


def _run_tesseract(img_path: Path, lang: str, psm: str) -> str:
    cmd = ["tesseract", str(img_path), "stdout", "-l", lang, "--psm", psm]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Tesseract failed")
    return res.stdout.strip()


def run(params: dict, context: str = "") -> dict | bool:
    source = params.get("source", "auto")
    lang = params.get("lang", _LANG_OPTIONS[0][0])
    psm = str(params.get("psm", "6"))
    invert_dark = bool(params.get("invert_dark", True))
    copy_clipboard = bool(params.get("copy_clipboard", False))

    temp_files: list[Path] = []
    images: list[Path] = []

    try:
        if source in ("auto", "context"):
            for path in _parse_input_paths(context):
                if path.suffix.lower() == ".pdf":
                    images.extend(_pdf_to_images(path, temp_files))
                else:
                    images.append(path)

        if not images and source in ("auto", "clipboard"):
            clip_img = _grab_clipboard_image()
            if clip_img:
                images = [clip_img]
                temp_files.append(clip_img)

        if not images:
            print("[G-Flow] OCR: no valid image/PDF files or clipboard image found.")
            return False

        extracted_blocks: list[str] = []
        for img_path in images:
            target_path = img_path
            if invert_dark:
                inv_path = _preprocess_if_dark(img_path)
                if inv_path:
                    target_path = inv_path
                    temp_files.append(inv_path)

            text = _run_tesseract(target_path, lang, psm)
            if text:
                extracted_blocks.append(text)

        full_text = "\n\n".join(extracted_blocks).strip()
        if not full_text:
            print("[G-Flow] OCR: no text recognized.")
            return False

        if copy_clipboard:
            try:
                subprocess.run(["wl-copy"], input=full_text, text=True, timeout=3)
            except FileNotFoundError:
                print("[G-Flow] 'wl-copy' not found. Install 'wl-clipboard'.")

        return {"context": full_text}

    except FileNotFoundError:
        print("[G-Flow] 'tesseract' not found. Install 'tesseract-ocr' and 'tesseract-ocr-hun'.")
        return False
    except Exception as e:
        print(f"[G-Flow] OCR error: {e}")
        return False
    finally:
        for tmp in temp_files:
            if tmp.is_dir():
                try:
                    tmp.rmdir()
                except OSError:
                    pass
            else:
                tmp.unlink(missing_ok=True)