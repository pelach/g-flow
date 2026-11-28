import os
import subprocess
from pathlib import Path

MODE = "action"
CATEGORY = "file"
CATEGORY_TITLE = "Files & Folders"
CATEGORY_ICON = "folder-open-symbolic"
TYPE = "image_pdf_ops"
LABEL = "Image & PDF Tools"
DESCRIPTION = "Resize/convert images or merge PDFs from {context} file paths (one per line)."

SCHEMA = [
    {
        "key": "operation",
        "type": "choice",
        "title": "Operation",
        "options": [
            ("img_resize", "Resize Images (Keep Aspect Ratio)"),
            ("img_to_jpg", "Convert Images to JPG"),
            ("img_to_png", "Convert Images to PNG"),
            ("img_to_webp", "Convert Images to WebP"),
            ("pdf_merge", "Merge PDFs into Single File"),
        ],
        "default": "img_resize",
    },
    {
        "key": "max_size",
        "type": "entry",
        "title": "Max Width/Height in px (e.g. 1920) or Output PDF Name",
        "default": "1920",
    },
    {
        "key": "quality",
        "type": "int",
        "title": "JPEG / WebP Quality (1-100)",
        "min": 10,
        "max": 100,
        "default": 85,
    },
    {
        "key": "overwrite",
        "type": "bool",
        "title": "Overwrite Original Image (off = create _resized / converted copy)",
        "default": False,
    },
]


def format_subtitle(params: dict) -> str:
    op = params.get("operation", "img_resize")
    val = params.get("max_size", "").strip()
    labels = {
        "img_resize": f"Resize Images (max {val or '1920'}px)",
        "img_to_jpg": "Convert Images → JPG",
        "img_to_png": "Convert Images → PNG",
        "img_to_webp": "Convert Images → WebP",
        "pdf_merge": f"Merge PDFs → {val or 'merged.pdf'}",
    }
    return labels.get(op, op)


def _parse_paths(context: str) -> list[Path]:
    paths = []
    for line in context.splitlines():
        clean = line.strip()
        if clean:
            p = Path(os.path.expanduser(clean))
            if p.exists() and p.is_file():
                paths.append(p)
    return paths


def run(params: dict, context: str = "") -> dict | bool:
    op = params.get("operation", "img_resize")
    arg = params.get("max_size", "").strip()
    quality = int(params.get("quality", 85))
    overwrite = bool(params.get("overwrite", False))

    files = _parse_paths(context)
    if not files:
        print("[GNOME Flow] Image & PDF Tools: no valid files in {context}.")
        return False

    # --- PDF összefűzés ---
    if op == "pdf_merge":
        pdfs = [f for f in files if f.suffix.lower() == ".pdf"]
        if len(pdfs) < 2:
            print("[GNOME Flow] PDF Merge needs at least 2 PDF files.")
            return False

        out_name = arg or "merged.pdf"
        if not out_name.lower().endswith(".pdf"):
            out_name += ".pdf"

        out_path = Path(os.path.expanduser(out_name))
        if not out_path.is_absolute():
            out_path = pdfs[0].parent / out_name

        # Ütközés elkerülése (merged_1.pdf)
        if out_path.exists():
            stem, idx = out_path.stem, 1
            while (out_path.parent / f"{stem}_{idx}.pdf").exists():
                idx += 1
            out_path = out_path.parent / f"{stem}_{idx}.pdf"

        try:
            cmd = ["pdfunite", *[str(p) for p in pdfs], str(out_path)]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                print(f"[GNOME Flow] pdfunite error: {res.stderr}")
                return False
            return {"context": str(out_path)}
        except FileNotFoundError:
            print("[GNOME Flow] 'pdfunite' not found. Install 'poppler-utils'.")
            return False

    # --- Képátméretezés és formátumkonverzió (Pillow) ---
    try:
        from PIL import Image
    except ImportError:
        print("[GNOME Flow] Pillow not installed. Install 'python3-pil'.")
        return False

    img_exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
    images = [f for f in files if f.suffix.lower() in img_exts]
    if not images:
        return False

    try:
        max_px = int(arg) if arg.isdigit() else 1920
    except ValueError:
        max_px = 1920

    outputs: list[str] = []
    for img_path in images:
        try:
            with Image.open(img_path) as im:
                if op == "img_resize":
                    im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
                    target = img_path if overwrite else img_path.with_name(f"{img_path.stem}_resized{img_path.suffix}")
                    save_kwargs = {"quality": quality} if target.suffix.lower() in (".jpg", ".jpeg", ".webp") else {}
                    im.save(target, **save_kwargs)
                    outputs.append(str(target))

                elif op in ("img_to_jpg", "img_to_png", "img_to_webp"):
                    ext_map = {"img_to_jpg": ".jpg", "img_to_png": ".png", "img_to_webp": ".webp"}
                    new_ext = ext_map[op]
                    target = img_path.with_suffix(new_ext)
                    if target == img_path and not overwrite:
                        target = img_path.with_name(f"{img_path.stem}_conv{new_ext}")

                    if new_ext == ".jpg" and im.mode in ("RGBA", "LA", "P"):
                        bg = Image.new("RGB", im.size, (255, 255, 255))
                        if im.mode == "P":
                            im = im.convert("RGBA")
                        bg.paste(im, mask=im.split()[-1] if "A" in im.mode else None)
                        im = bg
                    elif new_ext == ".jpg" and im.mode != "RGB":
                        im = im.convert("RGB")

                    save_kwargs = {"quality": quality} if new_ext in (".jpg", ".webp") else {}
                    im.save(target, **save_kwargs)
                    if overwrite and target != img_path:
                        img_path.unlink(missing_ok=True)
                    outputs.append(str(target))
        except Exception as e:
            print(f"[GNOME Flow] Image error ({img_path.name}): {e}")

    if not outputs:
        return False
    return {"context": "\n".join(outputs)}