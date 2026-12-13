import json
import os
import subprocess
import sys
from pathlib import Path

MODE = "action"
CATEGORY = "system"
CATEGORY_TITLE = "System & Notify"
CATEGORY_ICON = "preferences-system-symbolic"
TYPE = "show_result"
LABEL = "Show Result Dialog"
DESCRIPTION = "Display text or {context} in a scrollable Libadwaita window with Copy and Save buttons."

SCHEMA = [
    {
        "key": "title",
        "type": "entry",
        "title": "Window Title",
        "default": "G-Flow Result",
    },
    {
        "key": "content",
        "type": "entry",
        "title": "Text to Display (leave empty for {context})",
        "default": "",
    },
    {
        "key": "monospace",
        "type": "bool",
        "title": "Use Monospace Font (for JSON / logs / code)",
        "default": False,
    },
    {
        "key": "wait_for_close",
        "type": "bool",
        "title": "Wait Until Window Is Closed",
        "default": False,
    },
]


def format_subtitle(params: dict) -> str:
    title = (params.get("title") or "G-Flow Result").strip()
    raw = (params.get("content") or "").strip()
    if not raw or raw == "{context}":
        return f"{title} ({{context}})"
    preview = raw.replace("\n", " ")
    if len(preview) > 36:
        preview = preview[:33] + "..."
    return f"{title}: {preview}"


def _launch_viewer_app(title: str, text: str, monospace: bool):
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Gtk, Adw, Gdk, Gio

    class ResultViewerApp(Adw.Application):
        def __init__(self):
            super().__init__(
                application_id="io.github.pelach.gflow.ResultViewer",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )

        def do_activate(self):
            win = Adw.ApplicationWindow(
                application=self,
                title=title,
                default_width=640,
                default_height=460,
            )

            toolbar = Adw.ToolbarView()
            header = Adw.HeaderBar()

            toast_overlay = Adw.ToastOverlay()

            # Másolás gomb
            copy_btn = Gtk.Button(label="Copy")
            copy_btn.set_icon_name("edit-copy-symbolic")
            copy_btn.set_tooltip_text("Copy result to clipboard")

            # Mentés gomb
            save_btn = Gtk.Button(icon_name="document-save-as-symbolic", tooltip_text="Save to file...")
            save_btn.add_css_class("flat")

            header.pack_start(copy_btn)
            header.pack_end(save_btn)
            toolbar.add_top_bar(header)

            # Görgethető szövegmező
            text_view = Gtk.TextView(
                editable=False,
                cursor_visible=False,
                wrap_mode=Gtk.WrapMode.WORD_CHAR,
                monospace=monospace,
                top_margin=16,
                bottom_margin=16,
                left_margin=18,
                right_margin=18,
            )
            text_view.get_buffer().set_text(text)

            scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
            scroll.set_child(text_view)
            toolbar.set_content(scroll)

            toast_overlay.set_child(toolbar)
            win.set_content(toast_overlay)

            def _get_current_text() -> str:
                buf = text_view.get_buffer()
                return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

            def _on_copy(_btn):
                current = _get_current_text()
                try:
                    display = Gdk.Display.get_default()
                    if display:
                        display.get_clipboard().set(current)
                except Exception:
                    pass
                try:
                    subprocess.run(["wl-copy"], input=current, text=True, check=False)
                except Exception:
                    pass
                toast_overlay.add_toast(Adw.Toast(title="Copied to clipboard", timeout=2))

            def _on_save(_btn):
                dialog = Gtk.FileDialog(title="Save Result", initial_name="result.txt")

                def _on_save_finish(dlg, res):
                    try:
                        gfile = dlg.save_finish(res)
                        if gfile and gfile.get_path():
                            Path(gfile.get_path()).write_text(_get_current_text(), encoding="utf-8")
                            toast_overlay.add_toast(
                                Adw.Toast(title=f"Saved: {os.path.basename(gfile.get_path())}", timeout=2)
                            )
                    except Exception:
                        pass

                dialog.save(win, None, _on_save_finish)

            copy_btn.connect("clicked", _on_copy)
            save_btn.connect("clicked", _on_save)

            # Esc billentyűre záródjon be gyorsan
            key_ctrl = Gtk.EventControllerKey()
            key_ctrl.connect(
                "key-pressed",
                lambda _c, keyval, _kc, _st: (win.close(), True)[1] if keyval == Gdk.KEY_Escape else False,
            )
            win.add_controller(key_ctrl)

            win.present()

    app = ResultViewerApp()
    app.run(None)


def run(params: dict, context: str = "") -> dict | bool:
    title = (params.get("title") or "G-Flow Result").strip()
    raw_content = params.get("content", "")
    text = raw_content if raw_content != "" else context
    monospace = bool(params.get("monospace", False))
    wait_for_close = bool(params.get("wait_for_close", False))

    payload = json.dumps({
        "title": title,
        "text": str(text),
        "monospace": monospace,
    })

    cmd = [sys.executable, __file__, "--show"]
    env = os.environ.copy()
    env["GFLOW_RESULT_PAYLOAD"] = payload

    try:
        if wait_for_close:
            subprocess.run(cmd, env=env, check=False)
        else:
            subprocess.Popen(
                cmd,
                env=env,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return {"context": str(text)}
    except Exception as e:
        print(f"[G-Flow] Show Result error: {e}")
        return False


if __name__ == "__main__":
    if "--show" in sys.argv:
        raw = os.environ.get("GFLOW_RESULT_PAYLOAD", "{}")
        data = json.loads(raw)
        _launch_viewer_app(
            title=data.get("title", "G-Flow Result"),
            text=data.get("text", ""),
            monospace=bool(data.get("monospace", False)),
        )