"""Aşama 2 denemesi: pywebview penceresinde PDF sayfası gösterir. Yayına girmez.

Çalıştırma:  python deneme/web_deneme.py [kitap.pdf]
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import pymupdf
import webview
from webview.dom import DOMEventHandler

from epubarchiver.converter import pdf_sha256
from epubarchiver.image_processing import PDF_LOCK, PageImageCache
from epubarchiver.pipeline import PageRef, display_image, page_refs

log = logging.getLogger("web_deneme")

BASLIK = "EPUBArchiver web denemesi"
INDIRME = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
DPI = 300
ONBELLEK = Path(tempfile.gettempdir()) / "epubarchiver-web-deneme"


def arayuz_klasoru() -> Path:
    kok = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return kok / "arayuz"


def webview2_surumu() -> str | None:
    """Microsoft'un yükleyicisine sorar. pywebview yalnız kayıt defterine bakar ve
    bulamazsa eski Internet Explorer motoruna düşer."""
    import clr
    from webview.util import interop_dll_path

    clr.AddReference(interop_dll_path("Microsoft.Web.WebView2.Core.dll"))
    os.environ["Path"] += ";" + interop_dll_path("win-x64")
    from Microsoft.Web.WebView2.Core import CoreWebView2Environment

    try:
        surum = str(CoreWebView2Environment.GetAvailableBrowserVersionString())
        from webview.platforms import winforms

        if not winforms.is_chromium:
            log.warning("pywebview %s motorunu seçti", winforms.renderer)
            return None
        return surum or None
    except Exception as exc:
        log.warning("WebView2 bulunamadı: %s", exc)
        return None


def webview2_eksik_mesaji() -> None:
    metin = (
        "EPUBArchiver'ın açılması için Microsoft WebView2 gerekiyor; bu bilgisayarda bulunamadı.\n\n"
        "Microsoft'un indirme sayfası açılsın mı? Kurduktan sonra programı yeniden aç."
    )
    evet = 6
    if ctypes.windll.user32.MessageBoxW(None, metin, BASLIK, 0x04 | 0x30 | 0x10000) == evet:
        webbrowser.open(INDIRME)


class Kitap:
    """PDF sayfalarını JPEG olarak hazırlar; komşu sayfaları arayüz önceden ister."""

    def __init__(self, pdf: Path) -> None:
        with PDF_LOCK:
            self.doc = pymupdf.open(pdf)
            self.refs: list[PageRef] = page_refs(self.doc, True)
        self.cache = PageImageCache(pdf_sha256(pdf), ONBELLEK)
        self.ad = pdf.stem
        self._kilit = threading.Lock()

    def sayfa(self, no: int) -> str:
        """Sayfanın JPEG dosyasının adresi. Görüntü köprüden metin olarak geçirilmez:
        WebView2 o metinleri bırakmıyor, bellek her sayfada yaklaşık 2 MB büyüyordu."""
        yol = self.cache.directory / f"{no:04d}_ekran.jpg"
        with self._kilit:
            if not yol.is_file():
                goruntu = display_image(self.doc, self.refs[no - 1], DPI, self.cache)
                _, jpg = cv2.imencode(".jpg", goruntu, [cv2.IMWRITE_JPEG_QUALITY, 85])
                gecici = yol.with_suffix(".tmp")
                gecici.write_bytes(jpg.tobytes())
                gecici.replace(yol)
        return yol.as_uri()

    def kapat(self) -> None:
        with self._kilit, PDF_LOCK:
            self.doc.close()
            pymupdf.TOOLS.store_shrink(100)  # yoksa kapanan kitabın 256 MB'a varan deposu bellekte kalır


class Api:
    def __init__(self) -> None:
        self._kitap: Kitap | None = None
        self._pencere: webview.Window | None = None

    def pdf_sec(self) -> dict[str, object] | None:
        secilen = self._pencere.create_file_dialog(webview.FileDialog.OPEN, file_types=("PDF (*.pdf)",))
        return self._ac(Path(secilen[0])) if secilen else None

    def sayfa(self, no: int) -> str:
        return self._kitap.sayfa(int(no))

    def _ac(self, yol: Path) -> dict[str, object]:
        if yol.suffix.lower() != ".pdf":
            return {"hata": f"Bu bir PDF değil: {yol.name}"}
        try:
            yeni = Kitap(yol)
        except (RuntimeError, OSError, ValueError) as exc:
            log.exception("PDF açılamadı")
            return {"hata": f"PDF açılamadı: {yol.name} ({exc})"}
        eski, self._kitap = self._kitap, yeni
        if eski is not None:
            eski.kapat()
        return {"ad": yeni.ad, "sayfa": len(yeni.refs)}

    def _ac_ve_goster(self, yol: Path) -> None:
        self._pencere.run_js(f"kitapAcildi({_js(self._ac(yol))})")

    def _birakildi(self, olay: dict) -> None:
        dosyalar = olay.get("dataTransfer", {}).get("files", [])
        yol = next((d.get("pywebviewFullPath") for d in dosyalar), None)
        if not dosyalar:
            return
        if yol and Path(yol).is_file():
            self._ac_ve_goster(Path(yol))
        else:  # pywebview, adında %20 gibi bir dizi geçen dosyanın yolunu bozuyor
            self._pencere.run_js(f"kitapAcildi({_js({'hata': 'Bu dosya sürüklenerek açılamadı. “PDF seç” düğmesini kullan.'})})")


def _js(deger: object) -> str:
    return json.dumps(deger)


def calistir(pdf: Path | None = None, olcum=None) -> int:
    logging.basicConfig(level=logging.INFO)
    surum = webview2_surumu()
    if surum is None:
        webview2_eksik_mesaji()
        return 2
    log.info("WebView2 %s", surum)
    api = Api()
    pencere = webview.create_window(
        BASLIK, (arayuz_klasoru() / "index.html").as_uri(), js_api=api, width=1100, height=800, background_color="#eaedf4"
    )
    api._pencere = pencere

    def baslat() -> None:
        pencere.events.loaded.wait()
        pencere.dom.document.events.drop += DOMEventHandler(api._birakildi, True, True)
        if pdf is not None:
            api._ac_ve_goster(pdf)
        if olcum is not None:
            olcum(pencere, api)

    webview.start(baslat, gui="edgechromium")
    return 0


if __name__ == "__main__":
    if "--olc" in sys.argv:
        from olc import ana

        sys.exit(ana([a for a in sys.argv[1:] if a != "--olc"]))
    sys.exit(calistir(Path(sys.argv[1]) if len(sys.argv) > 1 else None))
