"""Which job follows which, and what the user is asked, compared with a recording made before
the chain moved out of the window. Re-record only on purpose: ZINCIR_KAYDET=1."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

import pymupdf  # noqa: E402
from PyQt6.QtCore import QSettings  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox  # noqa: E402

from epubarchiver import jobs, project_store, telemetry, updater  # noqa: E402
from epubarchiver.converter import open_or_create_project  # noqa: E402
from epubarchiver.models import Page, PageStatus, SourceKind  # noqa: E402
from epubarchiver.ui import main_window  # noqa: E402
from epubarchiver.ui.main_window import MainWindow  # noqa: E402
from epubarchiver.ui.settings import AppSettings  # noqa: E402

EXPECTED = Path(__file__).parent / "data" / "zincir_beklenen.json"
Yes, No = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


class _Box:
    status = main_window.StyleStatus.PENDING


class Player:
    """A real window whose heavy jobs are replaced by a scripted result."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch, mode: str, **settings: object) -> None:
        self.folder, self.mp, self.log = folder, monkeypatch, []
        folder.mkdir(parents=True)
        self.app = QApplication.instance() or QApplication([])
        store = AppSettings(QSettings(str(folder / "s.ini"), QSettings.Format.IniFormat))
        store.ui_mode = mode
        for name, value in settings.items():
            setattr(store, name, value)
        self.scan_result: object = "all"
        self.source = SourceKind.SCANNED
        self.fail: str | None = None
        self.style_cancelled = False
        self.boxes: list[object] = [_Box()]
        self.recreate = False
        self.answers: list[object] = []
        self.on_job: Callable[[str], None] = lambda name: None
        player = self

        def bulk(job: jobs.BulkWorker) -> None:
            player.maybe_fail("BulkWorker")
            if player.scan_result == "none":
                return job.finished.emit(0, [], False, False)
            numbers = [1] if player.scan_result == "cancel" else [1, 2] if player.scan_result == "one_failed" else [1, 2, 3]
            for n in numbers:
                job.progress.emit(n, 3, n)
                job.project.upsert_page(
                    Page(number=n, pdf_index=n - 1, width=400, height=600, status=PageStatus.PROCESSED, source_kind=player.source)
                )
            failed = [3] if player.scan_result == "one_failed" else []
            job.finished.emit(len(numbers), failed, player.scan_result == "cancel", True)

        def analyze(job: jobs.AnalyzeWorker) -> None:
            player.maybe_fail("AnalyzeWorker")
            job.finished.emit("rapor", job.silent, None)

        def styles(job: jobs.StyleScanWorker) -> None:
            player.maybe_fail("StyleScanWorker")
            job.finished.emit(player.boxes, player.style_cancelled)

        def export(job: jobs.ExportWorker) -> None:
            player.maybe_fail("ExportWorker")
            job.finished.emit(str(job.output), "rapor")

        monkeypatch.setattr(jobs.BulkWorker, "work", bulk)
        monkeypatch.setattr(jobs.AnalyzeWorker, "work", analyze)
        monkeypatch.setattr(jobs.StyleScanWorker, "work", styles)
        monkeypatch.setattr(jobs.ExportWorker, "work", export)

        def ask(kind: str) -> Callable[..., object]:
            def show(_parent: object, title: str, text: str = "", *rest: object, **_k: object) -> object:
                player.note(f"{kind}: {title}", text)
                if title == "Kaydedilmemiş değişiklikler":
                    return QMessageBox.StandardButton.Discard
                return player.answers.pop(0) if kind == "soru" else QMessageBox.StandardButton.Ok

            return show

        for name, kind in (("question", "soru"), ("information", "bilgi"), ("warning", "uyarı"), ("critical", "hata")):
            monkeypatch.setattr(QMessageBox, name, ask(kind))
        win = self.win = MainWindow(store)
        for name in ("_start", "_open_style_review", "_show_report", "_sync_simple_mode", "error", "_ask_recreate_corrupt_project"):
            self.spy(name)
        self.pdf = folder / "kitap.pdf"
        with pymupdf.open() as doc:
            for _ in range(3):
                doc.new_page(width=400, height=600)
            doc.save(self.pdf)
        self.project_file = folder / "kitap.epubproje.json"
        assert win.project is None

    def maybe_fail(self, name: str) -> None:
        if self.fail == name:
            raise jobs.ConvertError(f"{name} bozuldu")

    def note(self, *parts: object) -> None:
        text = " | ".join(str(p) for p in parts)
        self.log.append(text.replace(str(self.folder), "<klasör>").replace(self.folder.as_posix(), "<klasör>"))

    def spy(self, name: str) -> None:
        asil = getattr(self.win, name)

        def call(*args: object, **kwargs: object) -> object:
            if name == "_start":
                self.note("iş:", type(args[0]).__name__, args[1])
                self.on_job(type(args[0]).__name__)
            elif name == "_open_style_review":
                return self.note("stil inceleme:", len(args[0]))  # type: ignore[arg-type]
            elif name == "_show_report":
                return self.note("rapor:", *args[:2])
            elif name == "_ask_recreate_corrupt_project":
                self.note("bozuk proje sorusu", args[0])
                return self.recreate
            elif name == "error":
                return self.note("hata:", *args)
            else:
                self.note("adım:", kwargs.get("open_step"))
            return asil(*args, **kwargs)

        self.mp.setattr(self.win, name, call)

    def settle(self) -> None:
        deadline = time.monotonic() + 15
        quiet = 0
        while quiet < 3:
            assert time.monotonic() < deadline, self.log
            self.app.processEvents()
            quiet = 0 if self.win._jobs or self.win.busy else quiet + 1
            time.sleep(0.001)
        win = self.win
        self.note("durum:", win.statusBar().currentMessage(), f"kaydedilmemiş={win.dirty}")

    def do(self, title: str, action: Callable[[], object]) -> None:
        self.note(f"— {title}")
        action()
        self.settle()

    def finish(self) -> list[str]:
        self.win.dirty = False
        self.win.close()
        self.win.deleteLater()
        self.app.processEvents()
        return self.log


def _click(player: Player, wanted: str) -> None:
    """Answers the custom message boxes by button text."""

    def run(box: QMessageBox) -> int:
        player.note(f"kutu: {box.windowTitle()}", box.text())
        button = next(b for b in box.buttons() if b.text() == wanted)
        player.mp.setattr(QMessageBox, "clickedButton", lambda _self: button)
        return 0

    player.mp.setattr(QMessageBox, "exec", run)


def _scan_all(p: Player) -> None:
    p.win.scan(None, False)


def _play(tmp: Path, mp: pytest.MonkeyPatch) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}

    def case(name: str, mode: str = "simple", **settings: object) -> Player:
        p = Player(tmp / f"d{len(result)}", mp, mode, **settings)
        result[name] = p.log
        return p

    p = case("basit: yeni PDF")
    p.do("aç", lambda: p.win.open_pdf_async(p.pdf))
    p.do("yeniden aç", lambda: p.win.open_pdf_async(p.pdf))
    p.do("projeyi aç", lambda: p.win.open_project_async(p.project_file))
    p.do("inceleme adımıyla aç", lambda: p.win._open_recent_book(str(p.project_file), "export"))
    p.finish()

    p = case("basit: otomatik stil kapalı", auto_style_scan=False)
    p.do("aç", lambda: p.win.open_pdf_async(p.pdf))
    p.finish()

    p = case("basit: metinli PDF")
    p.source = SourceKind.DIGITAL
    p.do("aç", lambda: p.win.open_pdf_async(p.pdf))
    p.finish()

    for outcome in ("cancel", "one_failed", "none"):
        p = case(f"basit: tarama {outcome}")
        p.scan_result = outcome
        p.do("aç", lambda: p.win.open_pdf_async(p.pdf))  # noqa: B023
        p.scan_result = "all"
        p.do("yeniden tara", lambda: _scan_all(p))  # noqa: B023
        p.finish()

    for broken in ("BulkWorker", "AnalyzeWorker", "StyleScanWorker"):
        p = case(f"basit: hata {broken}")
        p.fail = broken
        p.do("aç", lambda: p.win.open_pdf_async(p.pdf))  # noqa: B023
        p.fail = None
        p.do("bölümleri bul", p.win.analyze)
        p.do("yeniden tara", lambda: _scan_all(p))  # noqa: B023
        p.finish()

    p = case("basit: otomatik stil iptal")
    p.style_cancelled = True
    p.do("aç", lambda: p.win.open_pdf_async(p.pdf))
    p.finish()

    p = case("gelişmiş: elle işler", mode="advanced")
    p.do("taramadan bölüm", p.win.analyze)
    p.do("aç", lambda: p.win.open_pdf_async(p.pdf))
    p.do("taramadan bölüm bul", p.win.analyze)
    p.do("taramadan stil", p.win.scan_styles)
    p.do("tara", lambda: _scan_all(p))
    p.do("bölümleri bul", p.win.analyze)
    p.do("stil tara", p.win.scan_styles)
    p.boxes = []
    p.do("stil tara, sonuç yok", p.win.scan_styles)
    p.style_cancelled = True
    p.do("stil iptal", p.win.scan_styles)
    p.fail = "StyleScanWorker"
    p.do("stil hata", p.win.scan_styles)
    p.fail = None
    p.do("kaydet", p.win.save_async)
    p.finish()

    for outcome in ("all", "one_failed", "cancel", "BulkWorker", "ExportWorker"):
        for mode in ("advanced", "simple"):
            p = case(f"Tara ve Aktar ({mode}): {outcome}", mode="advanced")
            p.do("aç", lambda: p.win.open_pdf_async(p.pdf))  # noqa: B023
            if mode == "simple":
                p.win.set_ui_mode("simple")
            if outcome.endswith("Worker"):
                p.fail = outcome
            else:
                p.scan_result = outcome
            _click(p, "Tara ve Aktar")
            mp.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(p.folder / "cikti"), ""))  # noqa: B023
            p.do("aktar", p.win.export)
            p.fail, p.scan_result = None, "all"
            p.do("sonra tara", lambda: p.win.scan(None, True))  # noqa: B023
            p.finish()

    for accept in (False, True):
        p = case(f"bozuk proje: {'yeniden oluştur' if accept else 'vazgeç'}")
        p.project_file.write_text("{bozuk", encoding="utf-8")
        p.recreate = accept
        p.do("aç", lambda: p.win.open_pdf_async(p.pdf))  # noqa: B023
        p.note("yedek:", sorted(x.name for x in p.folder.glob("*.bak*")))
        p.finish()

    for stage in ("OpenPdfWorker", "BulkWorker", "AnalyzeWorker", "StyleScanWorker"):
        p = case(f"kapatma: {stage} sürerken")
        p.answers = [No, Yes]

        def close_now(name: str, p: Player = p, stage: str = stage) -> None:
            if name == stage:
                p.on_job = lambda _n: None
                main_window.QTimer.singleShot(0, lambda: (p.note("kapandı mı", p.win.close()), p.note("kapandı mı", p.win.close())))

        asil = getattr(jobs, stage).work
        mp.setattr(getattr(jobs, stage), "work", lambda job, asil=asil: (time.sleep(0.15), asil(job))[1])
        p.on_job = close_now
        p.do("aç", lambda: p.win.open_pdf_async(p.pdf))  # noqa: B023
        mp.setattr(getattr(jobs, stage), "work", asil)
        p.finish()

    # what is asked while opening a project
    def moved(p: Player, other: bool) -> Path:
        project = open_or_create_project(p.pdf, p.project_file, "Kitap")
        project_store.save(project, p.project_file)
        target = p.folder / "yeni yer" / "kitap.pdf"
        target.parent.mkdir()
        p.pdf.replace(target)
        if other:
            with pymupdf.open() as doc:
                doc.new_page(width=300, height=300)
                doc.save(target)
        return target

    for name, other, answers, chosen in (
        ("vazgeç", False, [], False),
        ("aynı PDF", False, [], True),
        ("başka PDF, hayır", True, [No], True),
        ("başka PDF, evet", True, [Yes], True),
    ):
        for background in (True, False):
            p = case(f"taşınmış PDF: {name} ({'arka plan' if background else 'doğrudan'})")
            target = moved(p, other)
            p.answers = list(answers)
            mp.setattr(QFileDialog, "getOpenFileName", lambda *a, t=target, c=chosen, **k: (str(t) if c else "", ""))
            p.do("aç", lambda: (p.win.open_project_async if background else p.win.open_project)(p.project_file))  # noqa: B023
            p.note("açık:", p.win.project is not None and p.win.project.pdf_path)
            p.finish()

    for answer in (No, Yes):
        p = case(f"değişmiş PDF: {answer.name}")
        project_store.save(open_or_create_project(p.pdf, p.project_file, "Kitap"), p.project_file)
        with pymupdf.open() as doc:
            doc.new_page(width=300, height=300)
            doc.save(p.pdf)
        p.answers = [answer]
        p.do("aç", lambda: p.win.open_project_async(p.project_file))  # noqa: B023
        p.note("açık:", p.win.project is not None)
        p.finish()

    for background in (True, False):
        p = case(
            f"yeni kitap varsayılanları ({'arka plan' if background else 'doğrudan'})",
            mode="advanced",
            scene_break_style="asterism",
            default_epub_template={"font": "Deneme"},
        )
        p.do("aç", lambda: (p.win.open_pdf_async if background else p.win.open_pdf)(p.pdf))  # noqa: B023
        assert p.win.project is not None
        p.note(p.win.project.settings.scene_break_style, p.win.project.settings.epub_template, "dosya:", p.project_file.exists())
        p.finish()

    p = case("farklı kaydet", mode="advanced")
    p.do("aç", lambda: p.win.open_pdf_async(p.pdf))
    for typed in ("baska", "ikinci.json", "ucuncu.epubproje.json", ""):
        mp.setattr(QFileDialog, "getSaveFileName", lambda *a, t=typed, **k: (str(p.folder / t) if t else "", ""))  # noqa: B023
        p.win.dirty = True
        p.do(f"ad: {typed}", p.win.save_as)
        p.note("dosya:", p.win.project_file)
    p.do("otomatik kayıt, değişiklik var", p.win._autosave)
    p.do("otomatik kayıt, değişiklik yok", p.win._autosave)
    p.finish()

    # start-up prompts
    for fallback, crash, asked, configured in (
        (0, 0, 0, 1), (1, 0, 0, 1), (0, 1, 0, 1), (1, 1, 0, 1), (1, 1, 1, 1), (0, 1, 1, 0), (1, 1, 0, 0), (0, 0, 1, 1),
    ):
        p = case(f"açılış: eski sürüm={fallback} çökme={crash} izin soruldu={asked} sunucu={configured}", mode="advanced")
        _click(p, "Tamam")

        def boxes(box: QMessageBox, p: Player = p) -> int:
            p.note(f"kutu: {box.windowTitle()}", box.text(), box.defaultButton().text())  # type: ignore[union-attr]
            mp.setattr(QMessageBox, "clickedButton", lambda self: self.buttons()[0])
            return 0

        mp.setattr(QMessageBox, "exec", boxes)
        mp.setattr(QDialog, "exec", lambda self, p=p: (p.note("pencere:", type(self).__name__), 0)[1])
        logs, app_dir = p.folder / "logs", p.folder / "app"
        logs.mkdir()
        app_dir.mkdir()
        if fallback:
            updater.record_launch_fallback("9.9.9", "ModuleNotFoundError", app_dir=app_dir, fallback_version="0.6.2")
        if crash:
            (logs / "crash.log").write_text("Fatal Python error: Segmentation fault\n\nThread 0x1 (most recent call first):\n", encoding="utf-8")
        config = telemetry.TelemetryConfig(endpoint="https://ornek.invalid", secret="x") if configured else None
        for module in (main_window, telemetry, sys.modules.get("epubarchiver.startup")):
            if hasattr(module, "load_telemetry_config"):
                mp.setattr(module, "load_telemetry_config", lambda c=config: c)
        mp.setattr(p.win, "_start_telemetry_send", lambda z, s, p=p: p.note("gönder:", z.name, z.is_file(), s.report_type, s.description))
        mp.setattr(p.win, "report_bug", lambda p=p: p.note("hata bildir"))
        mp.setattr(p.win, "_launch", lambda job, p=p: p.note("arka plan:", type(job).__name__))
        p.win.settings.telemetry_consent_asked = bool(asked)
        p.win.settings.telemetry_consent = bool(asked)
        p.win.settings.welcome_shown = False
        for n in (1, 2, 3):
            p.note(f"— {n}. açılış")
            p.win.run_startup_telemetry(logs_dir=logs, app_dir=app_dir)
            st = p.win.settings
            p.note("ayar:", st.telemetry_consent, st.telemetry_consent_asked, st.welcome_shown, st.notified_broken_versions, bool(st.last_crash_sig))
        p.finish()
    return result


def test_jobs_follow_each_other_as_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _play(tmp_path, monkeypatch)
    if os.environ.get("ZINCIR_KAYDET"):
        EXPECTED.write_text(json.dumps(seen, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        pytest.skip("kayıt yenilendi")
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    assert list(seen) == list(expected)
    for name in expected:
        assert seen[name] == expected[name], name
