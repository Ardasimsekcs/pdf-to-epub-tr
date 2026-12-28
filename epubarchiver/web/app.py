"""The window of the web interface: pywebview with Microsoft's WebView2."""

from __future__ import annotations

import ctypes
import logging
import os
import webbrowser
import winreg
from pathlib import Path
from typing import Any

from ..paths import APP_NAME, resource_path
from ..settings import AppSettings
from ..watchdog import HangWatchdog
from .book import BookApi, BookShell

log = logging.getLogger(__name__)

STATIC = Path(__file__).with_name("static")
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
NO_WEBVIEW2 = 2
MIN_SIZE = (760, 560)
_MB_YESNO_WARNING_FOREGROUND = 0x04 | 0x30 | 0x10000
_IDYES = 6


def webview2_version() -> str | None:
    """Asks Microsoft's own loader: pywebview only looks in the registry and silently falls
    back to the old Internet Explorer engine, which cannot show this interface."""
    import clr
    from webview.util import interop_dll_path

    clr.AddReference(interop_dll_path("Microsoft.Web.WebView2.Core.dll"))
    os.environ["Path"] += ";" + interop_dll_path("win-x64")
    from Microsoft.Web.WebView2.Core import CoreWebView2Environment

    try:
        version = str(CoreWebView2Environment.GetAvailableBrowserVersionString())
        from webview.platforms import winforms
    except Exception as exc:  # .NET exceptions have no common Python base
        log.warning("WebView2 bulunamadı: %s", exc)
        return None
    if not winforms.is_chromium:
        log.warning("pywebview %s motorunu seçti", winforms.renderer)
        return None
    return version or None


def _offer_webview2() -> None:
    text = (
        "EPUBArchiver'ın açılması için Microsoft WebView2 gerekiyor; bu bilgisayarda bulunamadı.\n\n"
        "Microsoft'un indirme sayfası açılsın mı? Kurduktan sonra programı yeniden aç."
    )
    if ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, _MB_YESNO_WARNING_FOREGROUND) == _IDYES:
        webbrowser.open(WEBVIEW2_URL)


GROUNDS = {"gece": ("#eaedf4", "#111620"), "murdum": ("#f1ebf1", "#1c131c"), "grafit": ("#ebedee", "#141618")}
"""``--ground`` of style.css, for the empty window before the page is drawn."""


def _is_dark(theme: str) -> bool:
    if theme != "windows":
        return theme == "koyu"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


class WebWindow:
    """``shell.Window`` on top of a pywebview window."""

    def __init__(self) -> None:
        self.view: Any = None
        self.hwnd: int | None = None

    def run_js(self, script: str) -> Any:
        return self.view.run_js(script)

    def pick_file(self, directory: str, file_type: str) -> str | None:
        import webview

        chosen = self.view.create_file_dialog(webview.FileDialog.OPEN, directory=directory, file_types=(file_type,))
        return chosen[0] if chosen else None

    def pick_target(self, directory: str, name: str, file_type: str) -> str | None:
        import webview

        chosen = self.view.create_file_dialog(
            webview.FileDialog.SAVE, directory=directory, save_filename=name, file_types=(file_type,)
        )
        return chosen[0] if chosen else None

    def set_title(self, title: str) -> None:
        self.view.set_title(title)

    def close(self) -> None:
        self.view.destroy()

    def on_window_thread(self, function: Any) -> None:
        from System import Action

        self.view.native.BeginInvoke(Action(function))


class WindowPlace:
    """The size to open with next time: the one before the window was maximized or minimized."""

    def __init__(self, width: int, height: int, maximized: bool) -> None:
        self.width, self.height, self.maximized = width, height, maximized

    def maximize(self) -> None:
        self.maximized = True

    def restore(self) -> None:
        self.maximized = False

    def resize(self, width: int, height: int) -> None:
        # pywebview rounds down when Windows enlarges the picture: a pixel less with every start
        same = abs(width - self.width) <= 1 and abs(height - self.height) <= 1
        # a minimized window reports the size of its title bar
        if not (self.maximized or same) and width >= MIN_SIZE[0] and height >= MIN_SIZE[1]:
            self.width, self.height = width, height


def run(settings: AppSettings, target: Path | None = None, on_ready: Any = None) -> int:
    version = webview2_version()
    if version is None:
        _offer_webview2()
        return NO_WEBVIEW2
    log.info("WebView2 %s", version)
    import webview
    from webview.dom import DOMEventHandler

    settings.apply_tesseract_path()
    watchdog = HangWatchdog()
    window = WebWindow()
    # through both threads: a beat is missed when either the loop or the window is stuck
    shell = BookShell(settings, window, on_tick=lambda: window.on_window_thread(watchdog.beat))
    width, height, maximized = settings.window
    window.view = webview.create_window(
        APP_NAME,
        (STATIC / "index.html").as_uri(),
        js_api=BookApi(shell),
        width=max(width, MIN_SIZE[0]),
        height=max(height, MIN_SIZE[1]),
        maximized=maximized,
        min_size=MIN_SIZE,
        background_color=GROUNDS[settings.colour][_is_dark(settings.theme)],
    )
    place = WindowPlace(width, height, maximized)
    window.view.events.maximized += place.maximize
    window.view.events.restored += place.restore
    window.view.events.resized += place.resize
    window.view.events.closing += shell.may_close_now

    def dropped(event: dict[str, Any]) -> None:
        files = event.get("dataTransfer", {}).get("files", [])
        if not files:
            return
        path = next((f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")), "")
        if Path(path).is_file():
            shell.loop.post(shell.open_dropped, Path(path))
        else:  # pywebview damages the path of a file whose name contains something like %20
            shell.loop.post(shell.error, "Bu dosya sürüklenerek açılamadı. “PDF seç” düğmesini kullan.")

    def capture_hwnd() -> None:
        try:
            window.hwnd = int(window.view.native.Handle.ToInt64())
        except Exception:
            log.debug("Pencere tutamacı alınamadı", exc_info=True)

    def started() -> None:
        window.view.events.loaded.wait()
        window.on_window_thread(capture_hwnd)
        window.view.dom.document.events.drop += DOMEventHandler(dropped, True, True)
        shell.loop.start()
        shell.loop.post(shell.open, target)
        if on_ready is not None:
            on_ready(window.view, shell)

    webview.start(started, gui="edgechromium", icon=str(resource_path("icon", "icon.ico")))
    shell.loop.stop()
    watchdog.stop()
    settings.window = (place.width, place.height, place.maximized)
    return 0
