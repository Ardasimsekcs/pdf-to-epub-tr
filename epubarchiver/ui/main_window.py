from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path

import numpy as np

import pymupdf
from PyQt6.QtCore import QEventLoop, QThread, QTimer, Qt, QUrl
from PyQt6.QtGui import QAction, QCloseEvent, QDesktopServices, QImage, QKeySequence, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import project_store
from ..converter import NO_COVER, ConvertError, cover_page_of, failed_pages_message, numbered_refs, open_or_create_project, title_from_filename
from ..image_processing import PDF_LOCK, pdf_sha256
from ..models import BBox, LineRole, Page, PageHalf, PageStatus, Project
from ..ocr.postprocess import TermSet
from ..paths import APP_NAME, active_terms_path, log_dir, user_terms_path
from ..pipeline import PageRef
from ..project_store import PROJECT_SUFFIX, ProjectFileError
from .page_view import PageView, gray_to_qimage, next_para_start
from .settings import AppSettings, SettingsDialog
from .terms_dialog import TermsDialog
from .theme import ROLE_NAMES
from .workers import AnalyzeWorker, BulkWorker, CorrectionWorker, ExportWorker, Job, LoaderThread, reload_terms, start_job, user_message

log = logging.getLogger(__name__)

AUTOSAVE_MS = 120_000
_UNSAFE_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_HALF_NAMES = {PageHalf.FULL: "", PageHalf.LEFT: " sol", PageHalf.RIGHT: " sağ"}
_STATUS_MARKS = {None: "○", PageStatus.NEW: "○", PageStatus.PROCESSED: "●", PageStatus.REVIEWED: "★"}
_ROLE_TAGS = {
    LineRole.BODY: "",
    LineRole.HEADER: "[üstbilgi] ",
    LineRole.FOOTER: "[altbilgi] ",
    LineRole.PAGE_NUMBER: "[sayfa no] ",
    LineRole.CHAPTER_TITLE: "[BAŞLIK] ",
    LineRole.SCENE_BREAK: "[sahne] ",
    LineRole.DROPCAP: "[ilk harf] ",
    LineRole.ORNAMENT: "[süs] ",
}
_HELP = (
    "<b>Sayfa üzerinde</b><br>"
    "• Sürükle: okuma alanı (ROI) çiz — yalnız bu alandaki metin okunur.<br>"
    "• Ctrl+Tık bir satıra: paragraf başı döngüsü (otomatik → yeni paragraf → öncekiyle birleştir).<br>"
    "• Sağ tık bir satıra: satır rolünü değiştir (başlık, üstbilgi, sahne ayracı…). "
    "Rolü elle değiştirilen sayfa ★ gözden geçirildi sayılır; otomatik analiz ona dokunmaz. "
    "Aynı menüdeki “Sözlüğe Ekle” yanlış okunan bir adı terim sözlüğüne ekler.<br>"
    "• Ctrl+tekerlek: yakınlaştır. PageUp/PageDown: sayfa değiştir.<br><br>"
    "<b>Renkler</b><br>"
    "turuncu: bölüm başlığı · gri: üstbilgi/sayfa no · mor: sahne ayracı · camgöbeği: büyük ilk harf · "
    "kırmızı çerçeve: düşük güvenli kelime<br><br>"
    "<b>Sayfa listesi</b><br>○ taranmadı · ● tarandı · ★ gözden geçirildi · ⚠ taranamadı"
)


def page_number_of_line(line_id: str) -> int | None:
    head = line_id.split("-", 1)[0]
    try:
        return int(head[1:]) if head.startswith("p") else None
    except ValueError:
        return None


def safe_filename(name: str, fallback: str = "kitap") -> str:
    cleaned = " ".join(_UNSAFE_FILENAME.sub(" ", name).split()).strip(" .")
    return cleaned or fallback


def pdf_page_refs(pdf: Path, project: Project) -> dict[int, PageRef]:
    """Page refs of the PDF; a damaged or password-protected file is a ConvertError."""
    try:
        with PDF_LOCK, pymupdf.open(pdf) as doc:
            if doc.needs_pass:
                raise ConvertError(f"PDF parola korumalı: {pdf.name}. Parolasız bir kopyasını açın.")
            if doc.page_count == 0:
                raise ConvertError(f"PDF'te sayfa yok: {pdf.name}")
            return dict(numbered_refs(doc, project, None))
    except ConvertError:
        raise
    except (RuntimeError, ValueError) as exc:
        raise ConvertError(f"PDF açılamadı ({pdf.name}): {exc}") from exc


class MetadataDialog(QDialog):
    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Kitap bilgileri")
        form = QFormLayout(self)
        self.title = QLineEdit(project.metadata.title)
        self.author = QLineEdit(project.metadata.author)
        self.title.setMinimumWidth(360)
        form.addRow("Kitap adı:", self.title)
        form.addRow("Yazar:", self.author)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class CoverDialog(QDialog):
    _PREVIEW_HEIGHT = 320

    def __init__(self, pdf: Path, current: int | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Kapak")
        self.pdf = pdf
        with PDF_LOCK, pymupdf.open(pdf) as doc:
            count = doc.page_count
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.page = QSpinBox()
        self.page.setRange(1, max(1, count))
        self.page.setValue(current or 1)
        self.none = QCheckBox("Kapak olmasın")
        self.none.setChecked(current is None)
        form.addRow("Kapak olacak PDF sayfası:", self.page)
        form.addRow(self.none)
        layout.addLayout(form)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(self._PREVIEW_HEIGHT)
        layout.addWidget(self.preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.page.valueChanged.connect(self._update_preview)
        self.none.toggled.connect(self._update_preview)
        self._update_preview()

    def _update_preview(self) -> None:
        self.page.setEnabled(not self.none.isChecked())
        if self.none.isChecked():
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Kapak yok")
            return
        with PDF_LOCK, pymupdf.open(self.pdf) as doc:
            page = doc[self.page.value() - 1]
            zoom = self._PREVIEW_HEIGHT / max(1.0, page.rect.height)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
            image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        self.preview.setPixmap(QPixmap.fromImage(image))

    def chosen(self) -> int | None:
        return None if self.none.isChecked() else self.page.value()


class MainWindow(QMainWindow):
    def __init__(self, settings: AppSettings | None = None) -> None:
        super().__init__()
        self.settings = settings or AppSettings()
        self.project: Project | None = None
        self.project_file: Path | None = None
        self.refs: dict[int, PageRef] = {}
        self.current: int | None = None
        self.failed: set[int] = set()
        self.dirty = False
        self.job: Job | None = None
        self.job_thread: QThread | None = None
        self.loader: LoaderThread | None = None
        self._export_after_scan: tuple[Path, int | None] | None = None
        self._items: dict[int, QListWidgetItem] = {}
        self._shown_angle = 0.0

        self.view = PageView(self)
        self.view.low_conf = self.settings.low_conf
        self.setCentralWidget(self.view)
        self.view.roi_drawn.connect(self._on_roi_drawn)
        self.view.para_start_clicked.connect(self._on_para_start)
        self.view.role_chosen.connect(self._on_role)
        self.view.term_requested.connect(self.edit_terms)
        self.view.hovered.connect(self._on_hover)

        self.page_list = QListWidget()
        self.page_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.page_list.currentItemChanged.connect(self._on_current_item)
        self._dock("Sayfalar", "sayfalar", self.page_list, Qt.DockWidgetArea.LeftDockWidgetArea)

        self.page_text = QPlainTextEdit()
        self.page_text.setReadOnly(True)
        self._dock("Sayfa metni", "sayfa_metni", self.page_text, Qt.DockWidgetArea.RightDockWidgetArea)

        self.chapter_list = QListWidget()
        self.chapter_list.itemClicked.connect(self._on_chapter)
        self._dock("Bölümler", "bolumler", self.chapter_list, Qt.DockWidgetArea.RightDockWidgetArea)

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.setVisible(False)
        self.cancel_button = QPushButton("İptal")
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self.cancel_job)
        self.position_label = QLabel()
        self.statusBar().addPermanentWidget(self.position_label)
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().addPermanentWidget(self.cancel_button)

        self._build_actions()
        self._build_menus()
        self._update_actions()
        self._update_title()

        self.autosave = QTimer(self)
        self.autosave.setInterval(AUTOSAVE_MS)
        self.autosave.timeout.connect(self._autosave)
        self.autosave.start()

        if self.settings.geometry is not None:
            self.restoreGeometry(self.settings.geometry)
        else:
            self.resize(1400, 900)
        if self.settings.window_state is not None:
            self.restoreState(self.settings.window_state)
        self.statusBar().showMessage("Başlamak için Dosya › PDF Aç.")

    def _dock(self, title: str, name: str, widget: QWidget, area: Qt.DockWidgetArea) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock

    def _action(self, text: str, slot: Callable[[], object], shortcut: QKeySequence | QKeySequence.StandardKey | str | None = None) -> QAction:
        action = QAction(text, self)
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(slot)
        return action

    def _build_actions(self) -> None:
        a = self._action
        self.act_open_pdf = a("PDF Aç…", self.choose_pdf, QKeySequence.StandardKey.Open)
        self.act_open_project = a("Proje Aç…", self.choose_project, "Ctrl+Shift+O")
        self.act_save = a("Kaydet", self.save, QKeySequence.StandardKey.Save)
        self.act_save_as = a("Farklı Kaydet…", self.save_as, "Ctrl+Shift+S")
        self.act_export = a("EPUB Dışa Aktar…", self.export, "Ctrl+E")
        self.act_quit = a("Çıkış", self.close, "Ctrl+Q")
        self.act_metadata = a("Kitap Bilgileri…", self.edit_metadata)
        self.act_cover = a("Kapak…", self.edit_cover)
        self.act_front = a("Ön Maddeyi EPUB'a Ekle", self.toggle_front_matter)
        self.act_front.setCheckable(True)
        self.act_front.setToolTip("İlk bölümden önceki sayfalar (iç kapak, künye, ithaf, listeler). Kapalıyken EPUB'a girmez.")
        self.act_analyze = a("Bölümleri Yeniden Bul", self.analyze, "F5")
        self.act_terms = a("Terim Sözlüğü…", lambda: self.edit_terms())
        self.act_terms.setToolTip("Sürekli yanlış okunan adlar ve terimler; kaydedince kitaba hemen uygulanır.")
        self.act_scan_selected = a("Seçili Sayfaları Tara", lambda: self.scan(self.selected_numbers(), False), "Ctrl+T")
        self.act_scan_all = a("Tümünü Tara", lambda: self.scan(None, False), "Ctrl+Shift+T")
        self.act_rescan = a("Seçili Sayfaları Yeniden Tara", lambda: self.scan(self.selected_numbers(), True))
        self.act_roi_all = a("Okuma Alanını Aynı Türdeki Tüm Sayfalara Uygula", self.apply_roi_to_all)
        self.act_roi_clear = a("Okuma Alanını Kaldır", self.clear_roi)
        self.act_reviewed = a("Gözden Geçirildi", self.toggle_reviewed, "Ctrl+R")
        self.act_reviewed.setCheckable(True)
        self.act_cancel = a("İptal", self.cancel_job, "Esc")
        self.act_prev = a("Önceki Sayfa", lambda: self.step(-1), "PgUp")
        self.act_next = a("Sonraki Sayfa", lambda: self.step(1), "PgDown")
        self.act_fit = a("Sayfaya Sığdır", self.view.fit_page, "Ctrl+0")
        self.act_fit_width = a("Genişliğe Sığdır", self.view.fit_width, "Ctrl+9")
        self.act_zoom_in = a("Yakınlaştır", lambda: self.view.zoom(1.25), QKeySequence.StandardKey.ZoomIn)
        self.act_zoom_out = a("Uzaklaştır", lambda: self.view.zoom(0.8), QKeySequence.StandardKey.ZoomOut)
        self.act_settings = a("Tercihler…", self.edit_settings)
        self.act_help = a("Kullanım İpuçları", self.show_help, "F1")
        self.act_log = a("Günlük Klasörünü Aç", self.open_log_dir)
        for action in (self.act_prev, self.act_next):
            self.addAction(action)

    def _build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&Dosya")
        file_menu.addActions([self.act_open_pdf, self.act_open_project])
        self.recent_menu = file_menu.addMenu("Son Açılanlar")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        file_menu.addSeparator()
        file_menu.addActions([self.act_save, self.act_save_as])
        file_menu.addSeparator()
        file_menu.addAction(self.act_export)
        file_menu.addSeparator()
        file_menu.addAction(self.act_quit)

        book = bar.addMenu("&Kitap")
        book.addActions([self.act_metadata, self.act_cover, self.act_front])
        book.addSeparator()
        book.addAction(self.act_terms)
        book.addSeparator()
        book.addAction(self.act_analyze)

        process = bar.addMenu("&İşlem")
        process.addActions([self.act_scan_selected, self.act_scan_all, self.act_rescan])
        process.addSeparator()
        process.addActions([self.act_roi_all, self.act_roi_clear, self.act_reviewed])
        process.addSeparator()
        process.addAction(self.act_cancel)

        view = bar.addMenu("&Görünüm")
        view.addActions([self.act_prev, self.act_next])
        view.addSeparator()
        view.addActions([self.act_fit, self.act_fit_width, self.act_zoom_in, self.act_zoom_out])
        view.addSeparator()
        for dock in self.findChildren(QDockWidget):
            view.addAction(dock.toggleViewAction())

        settings = bar.addMenu("&Ayarlar")
        settings.addAction(self.act_settings)
        help_menu = bar.addMenu("&Yardım")
        help_menu.addActions([self.act_help, self.act_log])

    @property
    def busy(self) -> bool:
        return self.job is not None

    def _update_actions(self) -> None:
        has_project = self.project is not None
        idle = not self.busy
        editable = has_project and idle
        for action in (self.act_save, self.act_save_as, self.act_export, self.act_metadata, self.act_cover, self.act_front, self.act_analyze,
                       self.act_scan_selected, self.act_scan_all, self.act_rescan, self.act_roi_all, self.act_roi_clear, self.act_reviewed):
            action.setEnabled(editable)
        for action in (self.act_open_pdf, self.act_open_project, self.act_settings, self.act_terms):
            action.setEnabled(idle)
        self.act_cancel.setEnabled(self.busy)
        self.view.editable = editable
        page = self.current_page()
        self.act_reviewed.setChecked(page is not None and page.status is PageStatus.REVIEWED)
        self.act_front.setChecked(has_project and self.project is not None and self.project.settings.include_front_matter)

    def _update_title(self) -> None:
        if self.project is None:
            self.setWindowTitle(APP_NAME)
            return
        name = self.project.metadata.title or Path(self.project.pdf_path).stem
        self.setWindowTitle(f"{'*' if self.dirty else ''}{name} — {APP_NAME}")

    def mark_dirty(self) -> None:
        self.dirty = True
        self._update_title()

    def error(self, text: str, title: str = "Hata") -> None:
        QMessageBox.warning(self, title, text)

    def choose_pdf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "PDF seçin", self.settings.last_dir, "PDF (*.pdf)")
        if path:
            self.open_pdf(Path(path))

    def choose_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Proje seçin", self.settings.last_dir, f"EPUBArchiver projesi (*{PROJECT_SUFFIX})")
        if path:
            self.open_project(Path(path))

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        recent = [p for p in self.settings.recent_projects if Path(p).is_file()]
        if not recent:
            self.recent_menu.addAction("(boş)").setEnabled(False)
            return
        for path in recent:
            action = self.recent_menu.addAction(path)
            action.triggered.connect(lambda _=False, p=path: self.open_project(Path(p)))

    def _confirm_discard(self) -> bool:
        if not self.dirty or self.project is None:
            return True
        answer = QMessageBox.question(
            self,
            "Kaydedilmemiş değişiklikler",
            "Projede kaydedilmemiş değişiklikler var. Kaydedilsin mi?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return True

    def open_pdf(self, pdf: Path) -> bool:
        """Open the project next to the PDF, or start one there."""
        if self.busy or not self._confirm_discard():
            return False
        pdf = pdf.resolve()
        project_file = pdf.with_name(pdf.stem.strip() + PROJECT_SUFFIX)
        try:
            project = open_or_create_project(pdf, project_file, "" if project_file.exists() else title_from_filename(pdf))
        except (ConvertError, ProjectFileError, OSError) as exc:
            self.error(user_message(exc))
            return False
        is_new = not project_file.exists()
        if not self.set_project(project, project_file, keep_dirty=is_new):
            return False
        if is_new:
            self.save()
        return True

    def open_project(self, project_file: Path) -> bool:
        if self.busy or not self._confirm_discard():
            return False
        try:
            loaded = project_store.load(project_file)
        except ProjectFileError as exc:
            self.error(str(exc))
            return False
        project = loaded.project
        if not loaded.pdf_found:
            QMessageBox.information(self, "PDF bulunamadı", f"Projenin PDF'i bulunamadı:\n{loaded.pdf_abspath}\n\nLütfen PDF'in yeni yerini gösterin.")
            path, _ = QFileDialog.getOpenFileName(self, "PDF'i bulun", str(project_file.parent), "PDF (*.pdf)")
            if not path:
                return False
            if pdf_sha256(Path(path)) != project.pdf_sha256:
                answer = QMessageBox.question(self, "Farklı PDF", "Seçilen PDF bu projenin PDF'i değil gibi görünüyor. Yine de kullanılsın mı?")
                if answer != QMessageBox.StandardButton.Yes:
                    return False
            project.pdf_path = Path(path).resolve().as_posix()
            project.pdf_sha256 = pdf_sha256(Path(path))
            self.dirty = True
        elif loaded.hash_matches is False:
            answer = QMessageBox.question(
                self,
                "PDF değişmiş",
                "PDF dosyası proje oluşturulduktan sonra değişmiş. Sayfa sırası farklıysa taranmış metin yanlış sayfalara düşebilir.\n\nYine de açılsın mı?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return self.set_project(project, project_file, keep_dirty=self.dirty)

    def set_project(self, project: Project, project_file: Path, keep_dirty: bool = False) -> bool:
        pdf = Path(project.pdf_path)
        try:
            refs = pdf_page_refs(pdf, project)
        except ConvertError as exc:
            self.error(str(exc))
            return False
        if self.loader is not None:
            self.loader.stop()
            self.loader = None
        self.refs = refs
        self.project = project
        self.project_file = project_file
        self.failed = set()
        self.dirty = keep_dirty
        self.loader = LoaderThread(pdf, project.pdf_sha256, project.settings.dpi, self._on_image, self._on_image_failed, self)
        self.settings.last_project = str(project_file)
        self.settings.last_dir = str(pdf.parent)
        self.settings.add_recent(str(project_file))
        self._fill_pages()
        self._fill_chapters()
        self._update_title()
        self._update_actions()
        processed = sum(1 for p in project.pages if p.status is not PageStatus.NEW)
        self.statusBar().showMessage(f"{pdf.name}: {len(self.refs)} sayfa, {processed} taranmış.")
        start = self.settings.last_page(project.pdf_sha256)
        self.go_to(start if start in self.refs else min(self.refs, default=1))
        return True

    def _item_text(self, number: int) -> str:
        assert self.project is not None
        ref = self.refs[number]
        page = self.project.page_by_number(number)
        mark = "⚠" if number in self.failed else _STATUS_MARKS[page.status if page else None]
        return f"{mark}  {number:4d}   s.{ref.pdf_index + 1}{_HALF_NAMES[ref.half]}"

    def _fill_pages(self) -> None:
        self.page_list.blockSignals(True)
        self.page_list.clear()
        self._items = {}
        for number in sorted(self.refs):
            item = QListWidgetItem(self._item_text(number))
            item.setData(Qt.ItemDataRole.UserRole, number)
            self.page_list.addItem(item)
            self._items[number] = item
        self.page_list.blockSignals(False)

    def _refresh_item(self, number: int) -> None:
        item = self._items.get(number)
        if item is not None:
            item.setText(self._item_text(number))

    def _fill_chapters(self) -> None:
        self.chapter_list.clear()
        if self.project is None:
            return
        for chapter in self.project.chapters:
            number = page_number_of_line(chapter.start_line_id)
            indent = "    " * (chapter.level - 1)
            item = QListWidgetItem(f"{indent}{chapter.title}   (s.{number})")
            item.setData(Qt.ItemDataRole.UserRole, number)
            self.chapter_list.addItem(item)

    def selected_numbers(self) -> list[int]:
        numbers = sorted(int(item.data(Qt.ItemDataRole.UserRole)) for item in self.page_list.selectedItems())
        if not numbers and self.current is not None:
            numbers = [self.current]
        return numbers

    def current_page(self) -> Page | None:
        if self.project is None or self.current is None:
            return None
        return self.project.page_by_number(self.current)

    def go_to(self, number: int) -> None:
        item = self._items.get(number)
        if item is not None:
            self.page_list.setCurrentItem(item)
            self.page_list.scrollToItem(item)

    def step(self, delta: int) -> None:
        if self.current is None:
            return
        numbers = sorted(self.refs)
        index = numbers.index(self.current) + delta
        if 0 <= index < len(numbers):
            self.go_to(numbers[index])

    def _on_current_item(self, item: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if item is not None:
            self.show_page(int(item.data(Qt.ItemDataRole.UserRole)))

    def show_page(self, number: int) -> None:
        if self.project is None or number not in self.refs:
            return
        self.current = number
        page = self.project.page_by_number(number)
        self.view.set_page(page, None if page else self.view.image_size)
        self.view.set_message("Yükleniyor…")
        if self.loader is not None:
            scanned = page is not None and page.status is not PageStatus.NEW
            self.loader.request(number, self.refs[number], page.deskew_angle if scanned and page else None)
        self._show_text(page)
        self.position_label.setText(f"Sayfa {number}/{len(self.refs)}")
        self.settings.set_last_page(self.project.pdf_sha256, number)
        self._update_actions()

    def _on_image(self, loader: LoaderThread, number: int, image: np.ndarray, angle: float) -> None:
        if loader is not self.loader or number != self.current:
            return
        self._shown_angle = angle
        self.view.set_image(gray_to_qimage(image))

    def _on_image_failed(self, loader: LoaderThread, number: int, message: str) -> None:
        if loader is self.loader and number == self.current:
            self.view.set_message("Görüntü yüklenemedi")
            self.statusBar().showMessage(message)

    def _show_text(self, page: Page | None) -> None:
        if page is None:
            self.page_text.setPlainText("Bu sayfa henüz taranmadı.\n\nİşlem › Seçili Sayfaları Tara (Ctrl+T)")
            return
        if not page.lines:
            self.page_text.setPlainText("(Sayfada metin bulunmadı.)")
            return
        rows = []
        for line in page.lines:
            mark = {"forced_on": "¶ ", "forced_off": "↤ "}.get(line.para_start.value, "")
            rows.append(f"{_ROLE_TAGS[line.role]}{mark}{line.plain_text()}")
        self.page_text.setPlainText("\n".join(rows))

    def _refresh_current(self) -> None:
        self.view.page = self.current_page()
        self.view.refresh()
        self._show_text(self.view.page)
        if self.current is not None:
            self._refresh_item(self.current)
        self._update_actions()

    def _on_hover(self, text: str) -> None:
        if text:
            self.statusBar().showMessage(text)

    def _on_chapter(self, item: QListWidgetItem) -> None:
        number = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(number, int):
            self.go_to(number)

    def _placeholder_page(self, number: int, size: tuple[int, int], angle: float = 0.0) -> Page:
        assert self.project is not None
        ref = self.refs[number]
        page = Page(number=number, pdf_index=ref.pdf_index, width=size[0], height=size[1], half=ref.half, deskew_angle=angle, status=PageStatus.NEW)
        self.project.upsert_page(page)
        return page

    def _on_roi_drawn(self, box: BBox) -> None:
        if self.project is None or self.current is None or self.busy:
            return
        page = self.current_page()
        if page is None:
            if self.view.image_size is None:
                return
            page = self._placeholder_page(self.current, self.view.image_size, self._shown_angle)
        page.roi = box
        self.mark_dirty()
        self._refresh_current()
        if page.status is PageStatus.NEW:
            self.statusBar().showMessage("Okuma alanı kaydedildi; sayfa taranınca kullanılacak.")
            return
        if page.status is PageStatus.REVIEWED:
            self.statusBar().showMessage("Okuma alanı kaydedildi. Sayfa gözden geçirildi işaretli olduğu için yeniden taranmaz.")
            return
        answer = QMessageBox.question(self, "Yeniden tara", "Bu sayfa yeni okuma alanıyla yeniden taransın mı?")
        if answer == QMessageBox.StandardButton.Yes:
            self.scan([self.current], True)

    def apply_roi_to_all(self) -> None:
        page = self.current_page()
        if self.project is None or page is None or page.roi is None:
            self.error("Önce bu sayfada fareyle sürükleyerek bir okuma alanı çizin.", "Okuma alanı yok")
            return
        roi = page.roi
        others = [n for n, ref in self.refs.items() if ref.half is page.half and n != page.number]
        own = [n for n in others if (p := self.project.page_by_number(n)) is not None and p.roi not in (None, roi)]
        if own:
            answer = QMessageBox.question(self, "Okuma alanı", f"{len(own)} sayfanın kendi okuma alanı var. Onlarınki de değiştirilsin mi?")
            if answer != QMessageBox.StandardButton.Yes:
                others = [n for n in others if n not in own]
        count = 0
        for number in others:
            target = self.project.page_by_number(number) or self._placeholder_page(number, (page.width, page.height))
            if target.status is PageStatus.REVIEWED:
                continue
            target.roi = BBox(min(roi.x0, target.width - 1), min(roi.y0, target.height - 1), min(roi.x1, target.width), min(roi.y1, target.height))
            count += 1
        self.mark_dirty()
        kind = {PageHalf.FULL: "", PageHalf.LEFT: " sol", PageHalf.RIGHT: " sağ"}[page.half]
        QMessageBox.information(
            self,
            "Okuma alanı",
            f"Okuma alanı {count}{kind} sayfaya uygulandı.\n\nTaranmış sayfalar ancak yeniden taranınca etkilenir "
            "(İşlem › Seçili Sayfaları Yeniden Tara).",
        )

    def clear_roi(self) -> None:
        page = self.current_page()
        if page is None or page.roi is None:
            return
        page.roi = None
        self.mark_dirty()
        self._refresh_current()

    def _on_para_start(self, line_id: str) -> None:
        page = self.current_page()
        if page is None or self.busy:
            return
        for line in page.lines:
            if line.id == line_id:
                line.para_start = next_para_start(line.para_start)
                names = {"auto": "otomatik", "forced_on": "yeni paragraf", "forced_off": "öncekiyle birleşir"}
                self.statusBar().showMessage(f"Paragraf başı: {names[line.para_start.value]}")
                break
        self.mark_dirty()
        self._refresh_current()

    def _on_role(self, line_id: str, role: LineRole) -> None:
        page = self.current_page()
        if page is None or self.busy:
            return
        for line in page.lines:
            if line.id == line_id:
                line.role = role
        page.status = PageStatus.REVIEWED
        self.mark_dirty()
        self._refresh_current()
        self.statusBar().showMessage(
            f"Satır rolü: {ROLE_NAMES[role]}. Sayfa ★ gözden geçirildi; bölüm listesi Kitap › Bölümleri Yeniden Bul ile güncellenir."
        )

    def toggle_reviewed(self) -> None:
        page = self.current_page()
        if page is None or page.status is PageStatus.NEW:
            self.act_reviewed.setChecked(False)
            return
        page.status = PageStatus.PROCESSED if page.status is PageStatus.REVIEWED else PageStatus.REVIEWED
        self.mark_dirty()
        self._refresh_current()

    def save(self, quiet: bool = False) -> bool:
        if self.project is None or self.project_file is None or self.busy:
            return False
        try:
            project_store.save(self.project, self.project_file)
        except OSError as exc:
            log.exception("Proje kaydedilemedi")
            if quiet:
                self.statusBar().showMessage(f"Otomatik kayıt başarısız: {exc}")
            else:
                self.error(user_message(exc))
            return False
        self.dirty = False
        self._update_title()
        self.statusBar().showMessage(f"Kaydedildi: {self.project_file.name}", 4000)
        return True

    def save_as(self) -> bool:
        if self.project is None or self.project_file is None:
            return False
        path, _ = QFileDialog.getSaveFileName(self, "Projeyi kaydet", str(self.project_file), f"EPUBArchiver projesi (*{PROJECT_SUFFIX})")
        if not path:
            return False
        target = Path(path)
        if not target.name.endswith(PROJECT_SUFFIX):
            target = target.with_name(target.name.removesuffix(".json") + PROJECT_SUFFIX)
        self.project_file = target
        self.settings.last_project = str(target)
        self.settings.add_recent(str(target))
        return self.save()

    def _autosave(self) -> None:
        if self.dirty and not self.busy and self.project is not None:
            log.info("Otomatik kayıt")
            self.save(quiet=True)

    def edit_metadata(self) -> None:
        if self.project is None:
            return
        dialog = MetadataDialog(self.project, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.project.metadata.title = dialog.title.text().strip()
            self.project.metadata.author = dialog.author.text().strip()
            self.mark_dirty()

    def edit_cover(self) -> None:
        if self.project is None:
            return
        try:
            dialog = CoverDialog(Path(self.project.pdf_path), cover_page_of(self.project.metadata), self)
        except (RuntimeError, OSError) as exc:
            self.error(user_message(exc))
            return
        if dialog.exec() == QDialog.DialogCode.Accepted:
            chosen = dialog.chosen()
            self.project.metadata.cover = NO_COVER if chosen is None else str(chosen)
            self.mark_dirty()

    def toggle_front_matter(self) -> None:
        if self.project is None:
            return
        self.project.settings.include_front_matter = self.act_front.isChecked()
        self.mark_dirty()
        state = "eklenecek" if self.project.settings.include_front_matter else "eklenmeyecek"
        self.statusBar().showMessage(f"İlk bölümden önceki sayfalar EPUB'a {state}.")

    def edit_terms(self, wrong: str | None = None) -> None:
        if self.busy:
            return
        try:
            terms = TermSet.load(active_terms_path())
        except (OSError, ValueError) as exc:
            log.exception("Terim sözlüğü okunamadı")
            self.error(f"Terim sözlüğü okunamadı: {exc}\nBoş bir sözlükle devam ediliyor.")
            terms = TermSet()
        dialog = TermsDialog(terms, self, wrong=wrong)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            dialog.terms().save(user_terms_path())
        except OSError as exc:
            log.exception("Terim sözlüğü kaydedilemedi")
            self.error(user_message(exc))
            return
        reload_terms()
        if self.project is None or not any(p.status is not PageStatus.NEW for p in self.project.pages):
            self.statusBar().showMessage("Terim sözlüğü kaydedildi; sayfalar tarandıkça uygulanacak.")
            return
        worker = CorrectionWorker(self.project)
        worker.finished.connect(self._on_corrected)
        self._start(worker, "Terim sözlüğü kitaba uygulanıyor…", determinate=False)

    def _on_corrected(self, changed: int) -> None:
        if changed:
            self.mark_dirty()
            self.statusBar().showMessage(f"Terim sözlüğü kaydedildi ve uygulandı: {changed} satır düzeltildi.")
        else:
            self.statusBar().showMessage("Terim sözlüğü kaydedildi; kitapta düzeltilecek yer bulunmadı.")

    def edit_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.view.low_conf = self.settings.low_conf
            self.view.refresh()

    def show_help(self) -> None:
        QMessageBox.information(self, "Kullanım ipuçları", _HELP)

    def open_log_dir(self) -> None:
        log_dir().mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir())))

    def _start(self, job: Job, message: str, determinate: bool) -> None:
        self.job = job
        job.failed.connect(self._on_job_failed)
        job.done.connect(self._on_job_done)
        self.progress.setRange(0, 0 if not determinate else 1)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.cancel_button.setVisible(isinstance(job, BulkWorker))
        self.cancel_button.setEnabled(True)
        self.statusBar().showMessage(message)
        self._update_actions()
        self.job_thread = start_job(job, self)

    def scan(self, numbers: list[int] | None, rescan: bool) -> None:
        if self.project is None or self.project_file is None or self.busy:
            return
        if numbers is not None and not numbers:
            return
        worker = BulkWorker(self.project, self.project_file, numbers, rescan, self.settings.workers)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_scan_finished)
        self._start(worker, "Taranıyor…", determinate=True)

    def _on_progress(self, done: int, total: int, number: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(f"{done}/{total}")
        self.statusBar().showMessage(f"Taranıyor: {done}/{total} (sayfa {number})")
        self.failed.discard(number)
        self._refresh_item(number)
        if number == self.current:
            self.show_page(number)

    def _on_scan_finished(self, scanned: int, failed: list[int], cancelled: bool) -> None:
        self.dirty = False
        self.failed.update(failed)
        for number in failed:
            self._refresh_item(number)
        if cancelled:
            self._export_after_scan = None
            self.statusBar().showMessage(f"İptal edildi; {scanned} sayfa tarandı ve kaydedildi.")
        elif scanned == 0 and not failed:
            self.statusBar().showMessage("Taranacak sayfa yoktu: taranmış sayfalar yalnız yeniden taramada, ★ gözden geçirilmişler hiç taranmaz.")
        else:
            self.statusBar().showMessage(f"{scanned} sayfa tarandı.")
        if failed:
            self.error(failed_pages_message(failed, exported=False), "Bazı sayfalar taranamadı")

    def _on_job_failed(self, message: str) -> None:
        self._export_after_scan = None
        self.mark_dirty()
        self.error(message)

    def _on_job_done(self) -> None:
        self.job = None
        self.job_thread = None
        self.progress.setVisible(False)
        self.cancel_button.setVisible(False)
        self._update_title()
        self._update_actions()
        if self.current is not None:
            self.show_page(self.current)
        pending, self._export_after_scan = self._export_after_scan, None
        if pending is not None:
            self._run_export(*pending)

    def cancel_job(self) -> None:
        if isinstance(self.job, BulkWorker):
            self.job.cancel()
            self.cancel_button.setEnabled(False)
            self.statusBar().showMessage("İptal ediliyor; süren sayfalar bitince durulacak…")

    def analyze(self) -> None:
        if self.project is None or self.project_file is None or self.busy:
            return
        if not any(p.status is not PageStatus.NEW for p in self.project.pages):
            self.error("Önce sayfaları tarayın.", "Taranmış sayfa yok")
            return
        worker = AnalyzeWorker(self.project, self.project_file)
        worker.finished.connect(self._on_analyzed)
        self._start(worker, "Bölümler aranıyor…", determinate=False)

    def _on_analyzed(self, report: str) -> None:
        self.dirty = False
        self._fill_chapters()
        assert self.project is not None
        self.statusBar().showMessage(f"{len(self.project.chapters)} bölüm bulundu.")
        self._show_report("Bölümler", f"{len(self.project.chapters)} bölüm bulundu.", report)

    def _show_report(self, title: str, text: str, report: str, folder: Path | None = None) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setDetailedText(report)
        box.setIcon(QMessageBox.Icon.Information)
        open_button = box.addButton("Klasörü Aç", QMessageBox.ButtonRole.ActionRole) if folder else None
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if open_button is not None and box.clickedButton() is open_button and folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def export(self) -> None:
        if self.project is None or self.project_file is None or self.busy:
            return
        name = safe_filename(self.project.metadata.title or Path(self.project.pdf_path).stem) + ".epub"
        start = str(Path(self.project.pdf_path).with_name(name))
        path, _ = QFileDialog.getSaveFileName(self, "EPUB olarak kaydet", start, "EPUB (*.epub)")
        if not path:
            return
        output = Path(path) if path.lower().endswith(".epub") else Path(path + ".epub")
        cover = cover_page_of(self.project.metadata)
        processed = {p.number for p in self.project.pages if p.status is not PageStatus.NEW}
        missing = [n for n in self.refs if n not in processed]
        if missing:
            box = QMessageBox(self)
            box.setWindowTitle("Taranmamış sayfalar")
            box.setText(f"{len(missing)} sayfa henüz taranmadı.")
            box.setInformativeText("Önce hepsi taransın mı? Tarama bitince EPUB kendiliğinden kaydedilir.")
            scan_first = box.addButton("Tara ve Aktar", QMessageBox.ButtonRole.AcceptRole)
            only = box.addButton("Yalnız Taranmışları Aktar", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(scan_first)
            box.exec()
            if box.clickedButton() is scan_first:
                self._export_after_scan = (output, cover)
                self.scan(None, False)
                return
            if box.clickedButton() is not only:
                return
            if not processed:
                self.error("Hiç taranmış sayfa yok.")
                return
        self._run_export(output, cover)

    def _run_export(self, output: Path, cover: int | None) -> None:
        if self.project is None or self.project_file is None:
            return
        log.info("EPUB dışa aktarma başladı: %s", output)
        worker = ExportWorker(self.project, self.project_file, output, cover)
        worker.finished.connect(self._on_exported)
        self._start(worker, "EPUB hazırlanıyor…", determinate=False)

    def _on_exported(self, path: str, report: str) -> None:
        log.info("EPUB kaydedildi: %s", path)
        self.dirty = False
        self._fill_chapters()
        assert self.project is not None
        self.statusBar().showMessage(f"EPUB kaydedildi: {path}")
        text = f"EPUB kaydedildi:\n{path}\n\n{len(self.project.chapters)} bölüm."
        if self.failed:
            text += "\n\n" + failed_pages_message(sorted(self.failed))
        self._show_report("EPUB hazır", text, report, Path(path).parent)

    def _wait_until_idle(self) -> None:
        """Run the event loop until the job has reported ``done``, so its last signals
        (and the project save they follow) are handled before the window goes away."""
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(50)
        timer.timeout.connect(lambda: loop.quit() if not self.busy else None)
        timer.start()
        loop.exec()
        timer.stop()

    def restore_last(self) -> None:
        last = self.settings.last_project
        if last and Path(last).is_file():
            self.open_project(Path(last))

    def closeEvent(self, event: QCloseEvent | None) -> None:
        if event is None:
            return
        if self.busy:
            answer = QMessageBox.question(self, "İş sürüyor", "Bir işlem sürüyor. Durdurup çıkılsın mı? Taranan sayfalar kaydedilir.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.cancel_job()
            self._export_after_scan = None
            self.statusBar().showMessage("Süren iş bitiriliyor…")
            self.setEnabled(False)
            self._wait_until_idle()
            self.setEnabled(True)
        if not self._confirm_discard():
            event.ignore()
            return
        self.settings.geometry = self.saveGeometry()
        self.settings.window_state = self.saveState()
        if self.loader is not None:
            self.loader.stop()
            self.loader = None
        event.accept()


def open_path(window: MainWindow, path: Path) -> None:
    if path.name.endswith(PROJECT_SUFFIX):
        window.open_project(path)
    elif path.suffix.lower() == ".pdf":
        window.open_pdf(path)
    else:
        window.error(f"Açılamayan dosya türü: {path.name}")


__all__ = ["MainWindow", "open_path", "page_number_of_line"]
