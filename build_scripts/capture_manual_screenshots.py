"""KULLANIM.md ve KULLANIM.pdf için sentetik örnek PDF ile gerçek pencereden ekran görüntüleri üretir.

Kullanım (birkaç saniye bir pencere açılıp kapanır; kullanıcının ayarlarına ve verisine dokunmaz):
    .venv\\Scripts\\python build_scripts\\capture_manual_screenshots.py
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pymupdf

from epubarchiver.models import Style, StyleStatus
from epubarchiver.settings import AppSettings
from epubarchiver.web.app import run

OUT_DIR = ROOT / "docs" / "img" / "kilavuz"
SIZE = (1180, 760)
WAIT_S = 20


class MemoryStore(dict[str, Any]):
    def value(self, key: str, default: Any = None) -> Any:
        return self.get(key, default)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802
        self[key] = value


def _create_synthetic_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    reg = fonts_dir / "georgia.ttf"
    ita = fonts_dir / "georgiai.ttf"
    bold = fonts_dir / "georgiab.ttf"
    f_reg = str(reg) if reg.is_file() else None
    f_ita = str(ita) if ita.is_file() else None
    f_bold = str(bold) if bold.is_file() else None

    cover = doc.new_page(width=420, height=620)
    cover.draw_rect(cover.rect, color=None, fill=(0.21, 0.26, 0.39))
    cover.insert_text((95, 250), "Örnek Roman", fontsize=38, fontname="f_bold", fontfile=f_bold, color=(1, 1, 1))
    cover.insert_text((155, 300), "Örnek Yazar", fontsize=18, fontname="f_reg", fontfile=f_reg, color=(1, 1, 1))

    page = doc.new_page(width=420, height=620)
    page.insert_text((160, 42), "ÖRNEK ROMAN  |  1", fontsize=9, fontname="f_reg", fontfile=f_reg)
    page.insert_text((155, 118), "1. BÖLÜM", fontsize=18, fontname="f_bold", fontfile=f_bold)
    page.insert_text((116, 145), "YAĞMURLU SABAH", fontsize=17, fontname="f_bold", fontfile=f_bold)

    lines = [
        ("Şehir sabahın erken saatlerinde ince bir sisle örtülüydü.", False, False),
        ("Defne pencerenin kenarında durup uzaktaki ışıklara baktı.", False, False),
        ("— Bugün uzun bir yolculuk olacak, diye fısıldadı.", True, False),
        ("* * *", False, True),
        ("Masadaki eski defteri çantasına koydu ve kapıyı açtı.", False, False),
        ("Dışarıda serin bir sonbahar rüzgârı esiyordu.", False, False),
    ]
    y = 186
    for text, is_italic, centered in lines:
        page.insert_text(
            (195 if centered else 48, y),
            text,
            fontsize=11.5,
            fontname="f_ita" if is_italic else "f_reg",
            fontfile=f_ita if is_italic else f_reg,
        )
        y += 26

    chapters = [
        ("2. BÖLÜM", "İSTASYON", ["İstasyon kalabalıktı ama tren henüz gelmemişti.", "Defne saatine baktı ve boş bir sıraya oturdu.",
                                   "Yanındaki yaşlı adam gazetesini katlayıp gülümsedi."]),
        ("3. BÖLÜM", "UZUN YOL", ["Tren tepelerin arasından ağır ağır geçiyordu.", "Kuzey, pencereden dışarıyı seyrediyordu.",
                                   "İkisi de uzun süre konuşmadı."]),
    ]
    for number, (heading, name, body) in enumerate(chapters, 2):
        page = doc.new_page(width=420, height=620)
        page.insert_text((160, 42), f"ÖRNEK ROMAN  |  {number}", fontsize=9, fontname="f_reg", fontfile=f_reg)
        page.insert_text((155, 118), heading, fontsize=18, fontname="f_bold", fontfile=f_bold)
        page.insert_text((150, 145), name, fontsize=17, fontname="f_bold", fontfile=f_bold)
        for row, text in enumerate(body):
            page.insert_text((48, 186 + 26 * row), text, fontsize=11.5, fontname="f_reg", fontfile=f_reg)
    doc.save(path)
    doc.close()
    return path


class Camera:
    """Drives the window from its own thread, the way the user would."""

    def __init__(self, view: Any, shell: Any, pdf: Path) -> None:
        self.view, self.shell, self.pdf = view, shell, pdf
        self.saved: list[Path] = []

    def wait(self, condition: str) -> None:
        end = time.monotonic() + WAIT_S
        while not self.view.evaluate_js(condition):
            if time.monotonic() > end:
                raise TimeoutError(condition)
            time.sleep(0.05)

    def devtools(self, method: str, parameters: dict[str, object]) -> str:
        """Asked in the window's thread, which must stay free until the answer comes."""
        from System import Action

        webview = self.view.native.browser.webview
        tasks: list[Any] = []

        def ask() -> None:
            tasks.append(webview.CoreWebView2.CallDevToolsProtocolMethodAsync(method, json.dumps(parameters)))

        self.view.native.Invoke(Action(ask))
        end = time.monotonic() + WAIT_S
        while not tasks[0].IsCompleted:
            if time.monotonic() > end:
                raise TimeoutError(method)
            time.sleep(0.02)
        return str(tasks[0].Result)

    def shoot(self, name: str) -> None:
        self.view.evaluate_js("document.activeElement?.blur(); el('notice').hidden = true;")
        time.sleep(0.5)
        target = OUT_DIR / f"{name}.png"
        target.write_bytes(base64.b64decode(json.loads(self.devtools("Page.captureScreenshot", {"format": "png"}))["data"]))
        self.saved.append(target)

    def go(self, screen: str) -> None:
        self.view.evaluate_js(f"goTo('{screen}')")
        self.wait(f"shown.screen === '{screen}'")

    def in_loop(self, function: Callable[[], object]) -> None:
        done = threading.Event()
        self.shell.loop.post(function)
        self.shell.loop.post(done.set)
        if not done.wait(WAIT_S):
            raise TimeoutError("loop")

    def leave_things_to_check(self) -> None:
        """What a scanned book has: a phrase to approve and a word that was read badly."""
        project = self.shell.project
        project.metadata.title, project.metadata.author = "Örnek Roman", "Örnek Yazar"
        words = [word for page in project.pages for line in page.lines for word in line.words]
        for word in words:
            if word.style is Style.ITALIC:
                word.style_status = StyleStatus.PENDING
        next(word for word in words if word.text == "sisle").conf = 41.0
        self.shell.check.reload()
        self.shell.show_text()

    def all(self) -> None:
        self.wait("shown && shown.screen === 'welcome'")
        width, height = SIZE
        self.devtools("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1.5, "mobile": False})
        self.shoot("karsilama")
        self.view.evaluate_js("el('deny').click()")
        self.wait("shown.screen === 'start'")
        self.shell.loop.post(self.shell.open_pdf, self.pdf)
        self.wait("shown.screen === 'check' && !shown.busy")
        self.in_loop(self.leave_things_to_check)
        self.wait("shown.waiting === 2")
        self.view.evaluate_js("act('step')")
        self.wait("el('ask-place').textContent !== ''")
        self.shoot("kontrol_et")
        self.view.evaluate_js("act('open_scene_break')")
        self.wait("el('scene-dialog').open && el('sb-preview').srcdoc !== ''")
        self.view.evaluate_js("act('edit_scene_break', 'text', '~ * ~', '')")
        self.wait("el('sb-preview').srcdoc.includes('~ * ~')")
        self.view.evaluate_js("el('sb-text').value = '~ * ~'")
        self.devtools("Emulation.clearDeviceMetricsOverride", {})
        self.shoot("sahne_gecisi")
        self.devtools("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1.5, "mobile": False})
        self.view.evaluate_js("act('close_scene_break')")
        self.wait("!el('scene-dialog').open")
        for screen, name in [("chapters", "bolumler"), ("layout", "sayfa_duzeni"), ("export", "aktar"), ("report", "hata_bildir"), ("settings", "ayarlar")]:
            self.go(screen)
            self.shoot(name)
        self.go("terms")
        self.view.evaluate_js("el('term-right').value = 'Kuzey'; el('term-wrong').value = 'Kuzcy'; el('term-save').click()")
        self.wait("!shown.busy && shown.terms.length === 1")
        self.view.evaluate_js("el('new-name').value = 'Defne'; el('add-name').click()")
        self.wait("!shown.busy && shown.names.length === 1")
        self.shoot("sozluk")
        self.go("find")
        self.view.evaluate_js("el('find-text').value = 'Defne'; el('find-text').dispatchEvent(new Event('input'))")
        self.wait("el('results').children.length > 1")
        self.shoot("bul")
        self.in_loop(self.shell.save)
        self.wait("!shown.busy")
        self.shell.loop.post(self.shell.go_home)
        self.wait("shown.screen === 'start'")
        self.shoot("baslangic")
        self.view.evaluate_js("document.querySelector('#books .book-more').click()")
        self.wait("el('page-menu').matches(':popover-open')")
        self.shoot("kitap_menusu")


def capture_all() -> list[Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    errors: list[BaseException] = []
    with tempfile.TemporaryDirectory(prefix="epubarchiver_manual_shots_", ignore_cleanup_errors=True) as tmp:
        os.environ["LOCALAPPDATA"] = tmp
        os.environ["EPUBARCHIVER_TELEMETRY_CONFIG"] = ""
        pdf = _create_synthetic_pdf(Path(tmp) / "Örnek Roman.pdf")
        settings = AppSettings(MemoryStore())
        settings.theme, settings.auto_update_check = "acik", False
        settings.window = (SIZE[0], SIZE[1], False)

        def ready(view: Any, shell: Any) -> None:
            camera = Camera(view, shell, pdf)
            try:
                camera.all()
            except BaseException as exc:  # the window has to close whatever happens
                errors.append(exc)
            saved.extend(camera.saved)
            shell.dirty = False
            shell.loop.post(shell._close)

        run(settings, None, ready)
    if errors:
        raise errors[0]
    return saved


if __name__ == "__main__":
    for path in capture_all():
        print(f"Üretildi: {path.relative_to(ROOT)} ({path.stat().st_size:,} bayt)")
