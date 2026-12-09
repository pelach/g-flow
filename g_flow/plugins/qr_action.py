import os
import subprocess
import tempfile
from pathlib import Path

MODE = "action"
CATEGORY = "file"
CATEGORY_TITLE = "Files & Folders"
CATEGORY_ICON = "folder-open-symbolic"
TYPE = "qr_code_ops"
LABEL = "QR Code Generate / Scan"
DESCRIPTION = "Decode QR codes from images/PDFs/clipboard into {context}, or generate a QR PNG from {context}."

SCHEMA = [
    {
        "key": "operation",
        "type": "choice",
        "title": "Operation",
        "options": [
            ("decode", "Scan / Decode QR Code → Text ({context})"),
            ("encode", "Generate QR Code PNG from {context} Text"),
        ],
        "default": "decode",
    },
    {
        "key": "source",
        "type": "choice",
        "title": "Scan Source (for Decode mode)",
        "options": [
            ("auto", "Auto ({context} files, fallback to Clipboard)"),
            ("context", "Files from {context} only"),
            ("clipboard", "Wayland Clipboard Image"),
        ],
        "default": "auto",
    },
    {
        "key": "output_path",
        "type": "entry",
        "title": "Output PNG Path (for Generate mode, empty = /tmp)",
        "default": "",
    },
    {
        "key": "copy_clipboard",
        "type": "bool",
        "title": "Also copy decoded text (or generated PNG) to clipboard",
        "default": False,
    },
]

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif", ".pdf"}


def format_subtitle(params: dict) -> str:
    op = params.get("operation", "decode")
    if op == "encode":
        out = params.get("output_path", "").strip()
        return f"Generate QR → {out if out else '/tmp/gflow_qr_*.png'}"
    src = params.get("source", "auto")
    src_labels = {
        "auto": "Auto (Files / Clipboard)",
        "context": "{context} Files",
        "clipboard": "Clipboard",
    }
    return f"Decode QR • {src_labels.get(src, src)}"


def _parse_input_paths(context: str) -> list[Path]:
    paths: list[Path] = []
    for line in context.splitlines():
        clean = line.strip()
        if clean:
            p = Path(os.path.expanduser(clean))
            if p.exists() and p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                paths.append(p)
    return paths


def _pdf_to_images(pdf_path: Path, temp_files: list[Path]) -> list[Path]:
    try:
        tmp_dir = Path(tempfile.mkdtemp(prefix="gflow_qr_pdf_"))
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
        fd, tmp_name = tempfile.mkstemp(prefix="gflow_qr_clip_", suffix=ext)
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

def _zbar_scan(path: Path) -> str:
    res = subprocess.run(
        ["zbarimg", "--raw", "-q", str(path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode not in (0, 4):
        raise RuntimeError(res.stderr.strip() or "zbarimg failed")
    return res.stdout.strip()

def _decode_qr(img_path: Path) -> str:
    # 1. Gyors direkt próba az eredeti képen
    text = _zbar_scan(img_path)
    if text:
        return text

    # 2. Pillow előfeldolgozás: rácsos/pixeles előnézetek összeolvasztása (MinFilter) + invertálás
    try:
        from PIL import Image, ImageFilter, ImageOps

        with Image.open(img_path) as im:
            gray = im.convert("L")
            # A MinFilter(3) kiterjeszti a sötét pixeleket, így eltünteti a fekete kockák közti 1px-es rácsot
            merged = gray.filter(ImageFilter.MinFilter(3))
            variants = [merged, ImageOps.invert(gray)]

            for variant in variants:
                fd, tmp_name = tempfile.mkstemp(prefix="gflow_qr_prep_", suffix=".png")
                os.close(fd)
                tmp_path = Path(tmp_name)
                try:
                    variant.save(tmp_path, format="PNG")
                    text = _zbar_scan(tmp_path)
                    if text:
                        return text
                finally:
                    tmp_path.unlink(missing_ok=True)
    except Exception:
        pass

    # 3. Végső tartalék: OpenCV QRCodeDetector (ha telepítve van)
    try:
        import cv2

        img = cv2.imread(str(img_path))
        if img is not None:
            detector = cv2.QRCodeDetector()
            data, _, _ = detector.detectAndDecode(img)
            if data:
                return data.strip()
    except Exception:
        pass

    return ""


def _encode_qr(payload: str, out_setting: str, copy_clipboard: bool) -> dict | bool:
    text = payload.strip()
    if not text:
        # Ha üres a {context}, próbáljuk a vágólap szövegét lekérni
        try:
            clip = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True, timeout=3)
            if clip.returncode == 0:
                text = clip.stdout.strip()
        except Exception:
            pass

    if not text:
        print("[G-Flow] QR Generate: empty input text.")
        return False

    if out_setting:
        out_path = Path(os.path.expanduser(out_setting))
        if not out_path.suffix:
            out_path = out_path.with_suffix(".png")
        out_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        fd, tmp_name = tempfile.mkstemp(prefix="gflow_qr_", suffix=".png")
        os.close(fd)
        out_path = Path(tmp_name)

    try:
        res = subprocess.run(
            ["qrencode", "-o", str(out_path), "-s", "8", "-m", "2", text],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0:
            print(f"[G-Flow] qrencode error: {res.stderr}")
            return False

        if copy_clipboard:
            try:
                with open(out_path, "rb") as f:
                    subprocess.run(["wl-copy", "--type", "image/png"], input=f.read(), timeout=3)
            except Exception as e:
                print(f"[G-Flow] Failed to copy QR image to clipboard: {e}")

        return {"context": str(out_path)}
    except FileNotFoundError:
        print("[G-Flow] 'qrencode' not found. Install 'qrencode'.")
        return False


def run(params: dict, context: str = "") -> dict | bool:
    op = params.get("operation", "decode")
    copy_clipboard = bool(params.get("copy_clipboard", False))

    if op == "encode":
        out_setting = params.get("output_path", "").strip()
        return _encode_qr(context, out_setting, copy_clipboard)

    # --- Dekódolás mód ---
    source = params.get("source", "auto")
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
            print("[G-Flow] QR Decode: no valid image/PDF files or clipboard image found.")
            return False

        decoded_items: list[str] = []
        for img_path in images:
            data = _decode_qr(img_path)
            if data:
                decoded_items.append(data)

        result_text = "\n".join(decoded_items).strip()
        if not result_text:
            print("[G-Flow] QR Decode: no QR code detected.")
            return False

        if copy_clipboard:
            try:
                subprocess.run(["wl-copy"], input=result_text, text=True, timeout=3)
            except FileNotFoundError:
                print("[G-Flow] 'wl-copy' not found. Install 'wl-clipboard'.")

        return {"context": result_text}

    except FileNotFoundError:
        print("[G-Flow] 'zbarimg' not found. Install 'zbar-tools'.")
        return False
    except Exception as e:
        print(f"[G-Flow] QR error: {e}")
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