"""BeatFrame desktop shell: launches localhost FastAPI server + pywebview 6 (WebView2) window."""

from __future__ import annotations

import json
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn
import webview

from beatframe.api.server import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
UI_DIST = REPO_ROOT / "ui" / "dist"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _enable_file_drop(window: webview.Window) -> None:
    """Pass files dropped on the window to the UI with their full paths.

    A page never sees the path of a dropped file; pywebview adds it to drop events handled in
    Python. ui/src/media/fileDrop.ts waits for the ``beatframe:dropped`` event sent here.
    """

    def on_drop(event: dict[str, Any]) -> None:
        files = (event.get("dataTransfer") or {}).get("files") or []
        paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
        if files:
            detail = json.dumps(paths)
            window.run_js(
                f"window.dispatchEvent(new CustomEvent('beatframe:dropped', {{detail: {detail}}}))"
            )

    window.events.loaded += lambda: window.dom.document.on("drop", on_drop)


class DesktopBridge:
    """Native Windows file/folder dialogs exposed to the React UI via window.pywebview.api."""

    def pick_folder(self) -> str | None:
        win = webview.active_window()
        if not win:
            return None
        res = win.create_file_dialog(webview.FileDialog.FOLDER)
        return str(res[0]) if res else None

    def pick_images(self) -> list[str]:
        win = webview.active_window()
        if not win:
            return []
        res = win.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=True,
            file_types=(
                "Photos (*.jpg;*.jpeg;*.png;*.webp;*.tif;*.tiff;*.bmp;*.heic)",
                "All files (*.*)",
            ),
        )
        return [str(r) for r in res] if res else []

    def pick_audio(self) -> str | None:
        win = webview.active_window()
        if not win:
            return None
        res = win.create_file_dialog(
            webview.FileDialog.OPEN,
            file_types=("Audio Files (*.mp3;*.wav;*.flac;*.m4a;*.aac;*.ogg)", "All files (*.*)"),
        )
        return str(res[0]) if res else None

    def pick_save_mp4(self) -> str | None:
        win = webview.active_window()
        if not win:
            return None
        res = win.create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename="beatframe_output.mp4",
            file_types=("MP4 Video (*.mp4)",),
        )
        return str(res) if res else None

    def pick_save_project(self, name: str = "My BeatFrame Video") -> str | None:
        """Choose where to save the ``<name>.beatframe`` project file."""
        win = webview.active_window()
        if not win:
            return None
        safe = "".join(c for c in name if c not in '<>:"/\\|?*').strip() or "BeatFrame Project"
        res = win.create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename=f"{safe}.beatframe",
            file_types=("BeatFrame project (*.beatframe)",),
        )
        if not res:
            return None
        return str(res[0] if isinstance(res, (list, tuple)) else res)

    def pick_open_project(self) -> str | None:
        """Pick a ``.beatframe`` project file."""
        win = webview.active_window()
        if not win:
            return None
        res = win.create_file_dialog(
            webview.FileDialog.OPEN,
            file_types=("BeatFrame project (*.beatframe)", "All files (*.*)"),
        )
        return str(res[0]) if res else None

    def set_fullscreen(self, on: bool) -> bool:
        """Full-screen preview: WebView2 alone only fills the window, so resize the window too."""
        win = webview.active_window()
        if not win:
            return False
        if bool(on) != self._fullscreen:
            win.toggle_fullscreen()
            self._fullscreen = bool(on)
        return self._fullscreen

    _fullscreen = False


def main() -> None:
    port = _find_free_port()
    token = secrets.token_urlsafe(24)
    api_app = create_app(session_token=None, ui_dist_dir=UI_DIST if UI_DIST.exists() else None)

    server = uvicorn.Server(
        uvicorn.Config(api_app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    # Wait briefly for uvicorn socket
    for _ in range(40):
        if server.started:
            break
        time.sleep(0.05)

    url = (
        f"http://127.0.0.1:{port}/?token={token}" if UI_DIST.exists() else "http://127.0.0.1:5173/"
    )
    window = webview.create_window(
        "BeatFrame Studio",
        url,
        width=1440,
        height=900,
        min_size=(1100, 720),
        js_api=DesktopBridge(),
    )
    if window:
        _enable_file_drop(window)
    webview.start(gui="edgechromium")
    server.should_exit = True


if __name__ == "__main__":
    main()
