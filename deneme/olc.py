"""Aşama 2 ölçütlerini gerçek pencerede ölçer: python deneme/web_deneme.py --olc kitap.pdf sonuc.json"""
from __future__ import annotations

import atexit
import ctypes
import json
import os
import statistics
import subprocess
import threading
import time
from pathlib import Path

import cv2
import numpy as np

IS_SAYISI = 1000  # ölçüt 200; ucuz olduğu için daha çoğu


def bellek_mb(kok: int) -> dict[str, float]:
    """Süreç ve alt süreçlerinin (WebView2 dahil) özel belleği."""
    betik = (
        "$a=Get-CimInstance Win32_Process|select ProcessId,ParentProcessId;"
        f"$s=@({kok});do{{$n=$s.Count;$s=@($s+($a|?{{$s -contains $_.ParentProcessId}}|%{{$_.ProcessId}})|sort -Unique)}}while($s.Count -gt $n);"
        "Get-Process -Id $s -EA SilentlyContinue|?{$_.ProcessName -notin 'powershell','conhost'}|%{\"$($_.ProcessName) $($_.PrivateMemorySize64) $($_.WorkingSet64)\"}"
    )
    cikti = subprocess.run(["powershell", "-NoProfile", "-Command", betik], capture_output=True, text=True, timeout=60).stdout
    satirlar = [s.split() for s in cikti.splitlines() if s.strip()]
    return {
        "ozel": round(sum(int(s[1]) for s in satirlar) / 2**20),
        "calisma_kumesi": round(sum(int(s[2]) for s in satirlar) / 2**20),
        "surec": len(satirlar),
    }


def ozet(ms: list[float]) -> dict[str, float]:
    s = sorted(ms)
    return {"ortanca": round(statistics.median(s)), "yuzde95": round(s[int(len(s) * 0.95) - 1]), "en_cok": round(s[-1]), "adet": len(s)}


class Olcum:
    def __init__(self, pdf: Path, cikti: Path) -> None:
        self.pdf, self.cikti, self.sonuc = pdf, cikti, {}

    def js(self, govde: str, sure: float = 30):
        """Eşzamansız JS gövdesini çalıştırır, sonucunu bekler."""
        bitti, kutu = threading.Event(), []
        self.p.evaluate_js(
            f"(async()=>{{try{{return JSON.stringify({{d:await (async()=>{{{govde}}})()}})}}catch(e){{return JSON.stringify({{h:String(e)}})}}}})()",
            lambda v: (kutu.append(v), bitti.set()),
        )
        if not bitti.wait(sure):
            raise TimeoutError(govde[:80])
        v = json.loads(kutu[0]) if isinstance(kutu[0], str) else kutu[0]
        if v.get("h"):
            raise RuntimeError(v["h"])
        return v.get("d")

    def cdp(self, metot: str, veri: dict) -> None:
        from System import Func, Object

        form = self.p.native
        form.Invoke(Func[Object](lambda: form.browser.webview.CoreWebView2.CallDevToolsProtocolMethodAsync(metot, json.dumps(veri))))

    def adim(self, ad: str, is_) -> None:
        t = time.monotonic()
        try:
            self.sonuc[ad] = is_()
        except Exception as exc:
            self.sonuc[ad] = {"HATA": f"{type(exc).__name__}: {exc}"}
        print(ad, f"({time.monotonic() - t:.1f} sn)", json.dumps(self.sonuc[ad], ensure_ascii=True), flush=True)

    def __call__(self, pencere, api) -> None:
        self.p, self.api = pencere, api
        self.js("window.kare=()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        for ad, is_ in (
            ("motor", self.motor), ("acilis_turkce_yol", self.acilis), ("surukle_birak", self.surukle),
            ("gecis", self.gecis), ("bellek", lambda: bellek_mb(os.getpid())), ("tuslar", self.tuslar),
            ("arka_plan", self.arka_plan),
        ):
            self.adim(ad, is_)
        self.cikti.write_text(json.dumps(self.sonuc, ensure_ascii=False, indent=1), encoding="utf-8")
        # Kapanış denemesi: iş sürerken pencere kapanınca süreç bitmeli.
        threading.Thread(target=self.surekli, daemon=True).start()
        time.sleep(0.5)
        self.t0 = time.monotonic()
        self.p.destroy()

    def surekli(self) -> None:
        try:
            while True:
                self.p.evaluate_js("1")
                time.sleep(0.01)
        except Exception:
            return

    def motor(self):
        import webview

        return {"renderer": webview.renderer, "surum": self.js("return navigator.userAgent")}

    def acilis(self):
        t = time.monotonic()
        self.api._ac_ve_goster(self.pdf)
        self.js("while(!resim.naturalWidth)await new Promise(r=>setTimeout(r,20));await kare()")
        return {"yol": str(self.pdf), "sayfa": self.js("return toplam"), "ad": self.js("return el('ad').textContent"), "sn": round(time.monotonic() - t, 1)}

    def surukle(self):
        """Gerçek sürüklemeyi tarayıcı motorunun kendi olay komutuyla taklit eder."""
        sonuc = {}
        alinan = []
        asil = self.api._ac_ve_goster
        self.api._ac_ve_goster = lambda yol: (alinan.append(str(yol)), asil(yol))
        try:
            for etiket, dosya in (("turkce", self.pdf), ("yuzde_isaretli", self.pdf.with_name("yüzde %20 deneme.pdf"))):
                alinan.clear()
                veri = {"items": [], "files": [str(dosya)], "dragOperationsMask": 1}
                for tur in ("dragEnter", "dragOver", "drop"):
                    self.cdp("Input.dispatchDragEvent", {"type": tur, "x": 300, "y": 300, "data": veri})
                    time.sleep(0.3)
                son = time.monotonic() + 8
                while not alinan and time.monotonic() < son:
                    time.sleep(0.05)
                time.sleep(1)
                sonuc[etiket] = {"gelen": list(alinan), "dogru": alinan == [str(dosya)], "hata_yazisi": self.js("return el('hata').textContent")}
        finally:
            self.api._ac_ve_goster = asil
        asil(self.pdf)
        self.js("while(toplam<2||!hazir.has(2))await new Promise(r=>setTimeout(r,20));await kare()")
        return sonuc

    def gecis(self):
        hazir = self.js(
            "const s=[];for(let i=0;i<20;i++){await yukle(no+1);await kare();const t=performance.now();await goster(no+1);await kare();s.push(performance.now()-t)}return s", 60)
        art = self.js(
            "let son=performance.now(),bosluk=0,dur=false;const say=()=>{const t=performance.now();bosluk=Math.max(bosluk,t-son);son=t;if(!dur)requestAnimationFrame(say)};requestAnimationFrame(say);"
            "const s=[];for(let i=0;i<50;i++){const t=performance.now();await goster(no+1);await kare();s.push(performance.now()-t)}dur=true;return {s,bosluk}", 90)
        geri = self.js(
            "const s=[];for(let i=0;i<50;i++){const t=performance.now();await goster(no-1);await kare();s.push(performance.now()-t)}return s", 90)
        return {"hazir_komsu": ozet(hazir), "art_arda_50_ilk_kez": ozet(art["s"]), "art_arda_50_geri": ozet(geri), "en_uzun_ekran_boslugu_ms": round(art["bosluk"])}

    def tuslar(self):
        """Tuşları işletim sistemi üzerinden gönderir; yalnız deneme penceresi öndeyken."""
        u = ctypes.windll.user32
        hwnd = self.p.native.Handle.ToInt32()
        self.js("window.isaret=1;window.oran=devicePixelRatio;window.gelen=[];addEventListener('keydown',e=>gelen.push((e.ctrlKey?'C-':'')+e.key+(e.defaultPrevented?'*':'')))")
        u.SetForegroundWindow(hwnd)
        time.sleep(0.4)
        from System import Func, Object

        self.p.native.Invoke(Func[Object](lambda: self.p.native.browser.webview.Focus()))
        time.sleep(0.2)
        atlanan = []

        def bas(vk: int, ctrl: bool, ad: str) -> None:
            if u.GetForegroundWindow() != hwnd:
                atlanan.append(ad)
                return
            uzatilmis = 1 if vk in (0x21, 0x22) else 0
            if ctrl:
                u.keybd_event(0x11, 0, 0, 0)
            u.keybd_event(vk, 0, uzatilmis, 0)
            u.keybd_event(vk, 0, uzatilmis | 2, 0)
            if ctrl:
                u.keybd_event(0x11, 0, 2, 0)
            time.sleep(0.35)

        once = self.js("return no")
        for vk, ctrl, ad in ((0x74, False, "F5"), (0x46, True, "Ctrl+F"), (0x52, True, "Ctrl+R"), (0x50, True, "Ctrl+P"), (0xBB, True, "Ctrl++")):
            bas(vk, ctrl, ad)
        bas(0x22, True, "Ctrl+PgDn")
        time.sleep(0.5)
        ileri = self.js("return no")
        bas(0x21, True, "Ctrl+PgUp")
        time.sleep(0.5)
        genislik = self.js("return resim.clientWidth")
        # Pencere öne alınamadıysa tuşlar motorun kendi olay komutuyla sayfaya verilir.
        cdp_no = None
        if atlanan:
            for tus, vk, ctrl in (("F5", 116, 0), ("f", 70, 2), ("r", 82, 2), ("p", 80, 2), ("+", 187, 2), ("PageDown", 34, 2)):
                for tur in ("rawKeyDown", "keyUp"):
                    self.cdp("Input.dispatchKeyEvent", {"type": tur, "key": tus, "windowsVirtualKeyCode": vk, "modifiers": ctrl})
                time.sleep(0.3)
            cdp_no = self.js("return no")
        self.cdp("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": 400, "y": 400, "deltaX": 0, "deltaY": -120, "modifiers": 2})
        time.sleep(0.5)
        return {
            "gonderilemeyen": atlanan, "motor_olayi_ctrl_pgdn": cdp_no, "sayfaya_gelen": self.js("return gelen"),
            "sayfa_yenilenmedi": self.js("return window.isaret===1"), "arayuz_buyumedi": self.js("return devicePixelRatio===oran"),
            "ctrl_pgdn": [once, ileri], "ctrl_pgup": self.js("return no"),
            "ctrl_tekerlek_sayfayi_buyuttu": [genislik, self.js("return resim.clientWidth")], "onde_pencere": u.GetForegroundWindow() == hwnd,
        }

    def arka_plan(self):
        """200 kısa iş: başla, ilerleme yaz, bit. OpenCV yükü bu sırada bütün çekirdekleri doldurur."""
        dur = threading.Event()

        def yuk() -> None:
            a = np.random.rand(1500, 1500)
            while not dur.is_set():
                a = cv2.GaussianBlur(a, (31, 31), 5)

        threading.Thread(target=yuk, daemon=True).start()
        sureler, takilan = [], []
        try:
            time.sleep(1)
            self.js("window.biten=0;window.ilerleme=0")
            for i in range(IS_SAYISI):
                bitti = threading.Event()

                def is_() -> None:
                    for _ in range(3):
                        cv2.GaussianBlur(np.zeros((400, 400), np.uint8), (5, 5), 0)
                        self.p.evaluate_js("++ilerleme")
                    self.p.evaluate_js("++biten")
                    bitti.set()

                t = time.monotonic()
                threading.Thread(target=is_, daemon=True).start()
                if not bitti.wait(8):
                    takilan.append(i)
                    if len(takilan) == 3:
                        break
                sureler.append((time.monotonic() - t) * 1000)
            return {"is": len(sureler), "takilan": takilan, "sure_ms": ozet(sureler), "js_biten": self.js("return biten"), "js_ilerleme": self.js("return ilerleme")}
        finally:
            dur.set()


def ana(argv: list[str]) -> int:
    from web_deneme import calistir

    olcum = Olcum(Path(argv[0]), Path(argv[1]))
    kod = calistir(None, olcum)
    print("pencere kapandi", round(time.monotonic() - olcum.t0, 1), flush=True)
    atexit.register(lambda: print("surec bitiyor", round(time.monotonic() - olcum.t0, 1), flush=True))
    return kod
