"""WebView2 kurulu değilmiş gibi başlatır, çıkan mesajı okur ve "Hayır" der.

python deneme/yok_dene.py [WebDeneme.exe]   (verilmezse kaynak koddan)
"""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

u = ctypes.windll.user32
BASLIK = "EPUBArchiver web denemesi"


def metinler(ust: int) -> list[str]:
    bulunan: list[str] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def al(h, _):
        b = ctypes.create_unicode_buffer(1000)
        u.GetWindowTextW(h, b, 1000)
        bulunan.append(b.value)
        return True

    u.EnumChildWindows(ust, al, 0)
    return [m for m in bulunan if m]


bos = tempfile.mkdtemp(prefix="bos-webview2-")
komut = [sys.argv[1]] if len(sys.argv) > 1 else [sys.executable, str(Path(__file__).with_name("web_deneme.py"))]
surec = subprocess.Popen(komut, env={**os.environ, "WEBVIEW2_BROWSER_EXECUTABLE_FOLDER": bos})
u.FindWindowW.restype = wintypes.HWND
son = time.monotonic() + 40
pencere = None
while time.monotonic() < son and not pencere and surec.poll() is None:
    time.sleep(0.2)
    pencere = u.FindWindowW("#32770", BASLIK)
if pencere:
    print("MESAJ:", " | ".join(metinler(pencere)).replace("\n", " "))
    u.PostMessageW(wintypes.HWND(pencere), 0x0111, 7, 0)  # Hayır
    kod = surec.wait(15)
    print("çıkış kodu:", kod, "->", "GEÇTİ" if kod == 2 else "KALDI")
else:
    print("KALDI: mesaj penceresi çıkmadı")
    surec.kill()
os.rmdir(bos)
