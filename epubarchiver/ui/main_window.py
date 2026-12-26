from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

import numpy as np

import pymupdf
from PyQt6.QtCore import QEventLoop, QThread, QTimer, Qt, QUrl, pyqtSlot
from PyQt6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QKeySequence,
    QPixmap,
    QUndoStack,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .. import project_store
from ..converter import NO_COVER, ConvertError, cover_page_of, failed_pages_message, open_or_create_project, title_from_filename
from ..image_processing import PDF_LOCK, pdf_sha256
from ..learning import (
    CorrectionRecord,
    TermSuggestion,
    append_corrections,
    dismiss_suggestion,
    find_term_suggestions,
    load_corrections,
    load_dismissed,
    now_iso,
)
from ..models import BBox, Chapter, LineRole, Page, PageHalf, PageStatus, Project, Source, SourceKind, StyleStatus, Word
from ..names import DEFAULT_SUSPICIOUS_CONF, SafeWordFilter, build_safe_word_filter, extract_character_names
from ..ocr.postprocess import TermSet, looks_like_proper_noun, merge_term_sets
from ..paths import APP_NAME, active_terms_path, corrections_log_path, dismissed_suggestions_path, log_dir, manual_pdf_path, user_terms_path
from ..pipeline import PageRef
from ..project_store import LoadResult, PROJECT_SUFFIX, ProjectFileError
from ..telemetry import ReportSummary, build_crash_report_zip, clear_pending_crash, crash_signature, load_telemetry_config
from ..text_editor_sync import WordEditRecord
from ..text_flow import TocComparison, is_generic_or_suspect_chapter
from ..training_export import TrainingExportResult, reviewed_pages
from ..turkish import count_word_stems, nfc, select_missing_initial
from ..updater import (
    RemoteRelease,
    mark_launch_fallback_notified,
    read_pending_launch_fallback,
)
from .bug_report_dialog import BugReportDialog
from .consent_dialog import TelemetryConsentDialog
from .i18n import localize_button_box, localize_message_box
from .find_replace_dialog import (
    FindReplaceDialog,
    WordMatch,
    collect_replacements,
    find_word_matches,
    replace_in_text,
    word_matches,
)
from .names_dialog import NamesDialog
from .page_view import MIN_ROI, PageView, gray_to_qimage, next_para_start
from ..epub_template import EpubTemplate
from .epub_template_dialog import EpubTemplateDialog
from .settings import SCENE_BREAK_CHOICES, AppSettings, SettingsDialog
from .simple_mode import ReviewStats, SimpleModeWidget
from .start_screen import RecentBookInfo, StartScreen
from .style_review_dialog import StyleReviewDialog, collect_pending_style_boxes
from .terms_dialog import TermsDialog
from .theme import ROLE_NAMES
from .undo_commands import (
    AddChapterCommand,
    DeleteChapterCommand,
    EditWordCommand,
    RenameChapterCommand,
    ReplaceAllCommand,
    SetChapterLevelCommand,
    SetLineRoleCommand,
    SetParaStartCommand,
    SetReviewedCommand,
    SetRoiBatchCommand,
    SetRoiCommand,
    StyleChange,
    StyleDecisionCommand,
)
from .update_dialog import UpdateDialog, restart_application
from .welcome_dialog import WelcomeDialog
from .workers import (
    AnalyzeWorker,
    BulkWorker,
    CorrectionWorker,
    ExportTrainingWorker,
    ExportWorker,
    Job,
    LoaderThread,
    NameCorrectionWorker,
    OpenPdfWorker,
    OpenProjectWorker,
    SaveWorker,
    StyleScanWorker,
    TelemetryMaintenanceWorker,
    TelemetrySendWorker,
    UpdateCheckWorker,
    UpdateDownloadWorker,
    abandon_thread,
    language_resources,
    pdf_page_refs,
    reload_terms,
    start_job,
    user_message,
)

log = logging.getLogger(__name__)

AUTOSAVE_MS = 120_000
CLOSE_WAIT_MS = 3_000
THREAD_WAIT_MS = 1_000
MAX_STARTUP_MODALS = 2
MANUAL_GITHUB_URL = "https://github.com/Ardasimsekcs/pdf-to-epub-tr/blob/main/KULLANIM.md"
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
    "• Çift tık bir kelimeye: kelimeyi elle düzenle (sağ tık › Kelimeyi Düzenle…).<br>"
    "• Ctrl+Tık bir satıra: paragraf başı döngüsü (otomatik → yeni paragraf → öncekiyle birleştir).<br>"
    "• Sağ tık bir satıra: satır rolünü değiştir (başlık, üstbilgi, sahne ayracı…). "
    "Rolü elle değiştirilen sayfa ★ gözden geçirildi sayılır; otomatik analiz ona dokunmaz. "
    "Aynı menüdeki “Sözlüğe Ekle” yanlış okunan bir adı terim sözlüğüne ekler.<br>"
    "• Ctrl+Z / Ctrl+Y: geri al / yinele. Ctrl+F / Ctrl+H: bul ve değiştir. F3 / Shift+F3: şüpheli kelimeler arasında gezin.<br>"
    "• Ctrl+tekerlek: yakınlaştır. PageUp/PageDown: sayfa değiştir. Ctrl+G: sayfaya git.<br><br>"
    "<b>Renkler</b><br>"
    "turuncu: bölüm başlığı · gri: üstbilgi/sayfa no · mor: sahne ayracı · camgöbeği: büyük ilk harf · "
    "kırmızı çerçeve: düşük güvenli kelime · sarı çerçeve: seçili/aranan kelime<br><br>"
    "<b>Sayfa listesi</b><br>○ taranmadı · ● tarandı · ★ gözden geçirildi · ⚠ taranamadı"
)


def _thread_running(thread: QThread) -> bool:
    try:
        return thread.isRunning()
    except RuntimeError:
        return False


def page_number_of_line(line_id: str) -> int | None:
    head = line_id.split("-", 1)[0]
    try:
        return int(head[1:]) if head.startswith("p") else None
    except ValueError:
        return None


def safe_filename(name: str, fallback: str = "kitap") -> str:
    cleaned = " ".join(_UNSAFE_FILENAME.sub(" ", name).split()).strip(" .")
    return cleaned or fallback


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
        buttons = localize_button_box(
            QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        )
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
        buttons = localize_button_box(
            QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        )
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
        try:
            with PDF_LOCK, pymupdf.open(self.pdf) as doc:
                page = doc[self.page.value() - 1]
                zoom = self._PREVIEW_HEIGHT / max(1.0, page.rect.height)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
                image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        except (RuntimeError, OSError, ValueError, IndexError) as exc:
            log.warning("Kapak önizlemesi hazırlanamadı: %s", exc)
            self.preview.setPixmap(QPixmap())
            self.preview.setText(f"Önizleme hazırlanamadı:\n{exc}")
            return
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
        self._threads: dict[QThread, Job] = {}
        self.loader: LoaderThread | None = None
        self._export_after_scan: tuple[Path, int | None] | None = None
        self._auto_scan_after_open = False
        self._auto_analyze_after_scan = False
        self._auto_style_scan_after_analyze = False
        self._style_scan_open_review = True
        self._style_scanned = False
        self._review_after_style_scan: list[object] | None = None
        self._pending_corrupt_pdf: tuple[Path, Path, str] | None = None
        self._toc_comparison: TocComparison | None = None
        self._last_scanned = 0
        self._closing = False
        self._items: dict[int, QListWidgetItem] = {}
        self._shown_angle = 0.0
        self._pending_simple_step: str | None = None
        self._editor_preview_target: int | None = None
        self._docks: list[QDockWidget] = []
        self.undo_stack = QUndoStack(self)
        self.find_dialog: FindReplaceDialog | None = None
        self.setAcceptDrops(True)

        self.start_screen = StartScreen(self)
        self.start_screen.pdf_pick_requested.connect(self.choose_pdf)
        self.start_screen.project_open_requested.connect(self._open_recent_book)
        self.start_screen.advanced_mode_requested.connect(lambda: self.set_ui_mode("advanced"))
        self.start_screen.manual_requested.connect(self.open_manual)

        self.simple_mode = SimpleModeWidget(self.undo_stack, lambda: language_resources()[0], self)
        self.simple_mode.text_editor.set_low_conf(self.settings.low_conf)
        self.simple_mode.pick_new_pdf_requested.connect(self.choose_pdf)
        self.simple_mode.advanced_mode_requested.connect(lambda: self.set_ui_mode("advanced"))
        self.simple_mode.start_scan_requested.connect(self._start_scan_from_simple_mode)
        self.simple_mode.cancel_scan_requested.connect(self.cancel_job)
        self.simple_mode.review_styles_requested.connect(self.review_styles)
        self.simple_mode.editor_opened.connect(self._on_simple_editor_opened)
        self.simple_mode.editor_back_requested.connect(self._on_editor_back)
        self.simple_mode.export_requested.connect(self._export_from_simple_mode)
        self.simple_mode.template_requested.connect(self.edit_epub_template)
        self.simple_mode.step_changed.connect(self._on_simple_step_changed)
        self.simple_mode.text_editor.page_image_needed.connect(self._request_editor_preview)
        self.simple_mode.text_editor.prefetch_pages_needed.connect(self._prefetch_editor_pages)
        self.simple_mode.text_editor.corrections_recorded.connect(self._on_editor_corrections)
        self.simple_mode.text_editor.model_changed.connect(self._on_undo_change)

        self.view = PageView(self)
        self.view.low_conf = self.settings.low_conf
        self._safe_word_filter: SafeWordFilter = SafeWordFilter()
        self.view.is_suspicious_word = self._is_word_suspicious
        self.central_stack = QStackedWidget(self)
        self.central_stack.addWidget(self.start_screen)
        self.central_stack.addWidget(self.simple_mode)
        self.central_stack.addWidget(self.view)
        self.setCentralWidget(self.central_stack)
        self.view.roi_drawn.connect(self._on_roi_drawn)
        self.view.para_start_clicked.connect(self._on_para_start)
        self.view.role_chosen.connect(self._on_role)
        self.view.term_requested.connect(self.edit_terms)
        self.view.word_edit_requested.connect(self.edit_word)
        self.view.hovered.connect(self._on_hover)

        self.page_jump = QSpinBox()
        self.page_jump.setRange(1, 1)
        self.page_jump.setEnabled(False)
        self.page_jump.setKeyboardTracking(False)
        self.page_jump.setToolTip("Sayfa numarası yazıp Enter'a basın (Ctrl+G)")
        self.page_jump.valueChanged.connect(self.go_to)
        jump_row = QHBoxLayout()
        jump_row.setContentsMargins(4, 4, 4, 2)
        jump_row.addWidget(QLabel("Sayfa:"))
        jump_row.addWidget(self.page_jump, 1)

        self.page_list = QListWidget()
        self.page_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.page_list.currentItemChanged.connect(self._on_current_item)
        pages_panel = QWidget()
        pages_layout = QVBoxLayout(pages_panel)
        pages_layout.setContentsMargins(0, 0, 0, 0)
        pages_layout.setSpacing(2)
        pages_layout.addLayout(jump_row)
        pages_layout.addWidget(self.page_list, 1)
        self.pages_dock = self._dock("Sayfalar", "sayfalar", pages_panel, Qt.DockWidgetArea.LeftDockWidgetArea)

        self.page_text = QPlainTextEdit()
        self.page_text.setReadOnly(True)
        self._dock("Sayfa metni", "sayfa_metni", self.page_text, Qt.DockWidgetArea.RightDockWidgetArea)

        self.chapter_list = QListWidget()
        self.chapter_list.itemClicked.connect(self._on_chapter)
        self.chapter_list.itemDoubleClicked.connect(self._rename_chapter_item)
        self.chapter_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.chapter_list.customContextMenuRequested.connect(self._on_chapter_context_menu)
        self.ch_add_btn = QPushButton("+ Ekle")
        self.ch_add_btn.setToolTip("Geçerli sayfayı bölüm başı olarak ekle")
        self.ch_add_btn.clicked.connect(self.add_chapter_at_current_page)
        self.ch_rename_btn = QPushButton("Ad")
        self.ch_rename_btn.setToolTip("Seçili bölümün başlık adını değiştir (çift tık)")
        self.ch_rename_btn.clicked.connect(self.rename_selected_chapter)
        self.ch_level_btn = QPushButton("Kısım/Bölüm")
        self.ch_level_btn.setToolTip("Seçili bölümün seviyesini Kısım (1) ↔ Bölüm (2) değiştir")
        self.ch_level_btn.clicked.connect(self.toggle_selected_chapter_level)
        self.ch_del_btn = QPushButton("Sil")
        self.ch_del_btn.setToolTip("Seçili bölümü listeden sil")
        self.ch_del_btn.clicked.connect(self.delete_selected_chapter)
        ch_bar = QHBoxLayout()
        ch_bar.setContentsMargins(4, 4, 4, 2)
        ch_bar.setSpacing(4)
        for btn in (self.ch_add_btn, self.ch_rename_btn, self.ch_level_btn, self.ch_del_btn):
            ch_bar.addWidget(btn)
        chapters_panel = QWidget()
        chapters_layout = QVBoxLayout(chapters_panel)
        chapters_layout.setContentsMargins(0, 0, 0, 0)
        chapters_layout.setSpacing(2)
        chapters_layout.addLayout(ch_bar)
        chapters_layout.addWidget(self.chapter_list, 1)
        self._dock("Bölümler", "bolumler", chapters_panel, Qt.DockWidgetArea.RightDockWidgetArea)

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.setVisible(False)
        self.cancel_button = QPushButton("İptal")
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self.cancel_job)
        self._active_suggestion: TermSuggestion | None = None
        self.suggestion_bar = QWidget()
        sug_layout = QHBoxLayout(self.suggestion_bar)
        sug_layout.setContentsMargins(6, 0, 6, 0)
        sug_layout.setSpacing(4)
        self.suggestion_label = QLabel()
        self.suggestion_global_check = QCheckBox("Tüm kitaplarda geçerli")
        self.suggestion_global_check.setChecked(False)
        self.suggestion_accept_btn = QPushButton("Sözlüğe Ekle")
        self.suggestion_accept_btn.clicked.connect(self._accept_term_suggestion)
        self.suggestion_dismiss_btn = QPushButton("×")
        self.suggestion_dismiss_btn.setFixedWidth(24)
        self.suggestion_dismiss_btn.setToolTip("Bu öneriyi bir daha gösterme")
        self.suggestion_dismiss_btn.clicked.connect(self._dismiss_term_suggestion)
        sug_layout.addWidget(self.suggestion_label)
        sug_layout.addWidget(self.suggestion_global_check)
        sug_layout.addWidget(self.suggestion_accept_btn)
        sug_layout.addWidget(self.suggestion_dismiss_btn)
        self.suggestion_bar.setVisible(False)
        self._pending_update: RemoteRelease | None = None
        self.update_bar = QWidget()
        upd_layout = QHBoxLayout(self.update_bar)
        upd_layout.setContentsMargins(6, 0, 6, 0)
        upd_layout.setSpacing(4)
        self.update_label = QLabel()
        self.update_action_btn = QPushButton("Güncelle")
        self.update_action_btn.clicked.connect(self._accept_pending_update)
        self.update_dismiss_btn = QPushButton("×")
        self.update_dismiss_btn.setFixedWidth(24)
        self.update_dismiss_btn.setToolTip("Güncelleme bildirimini kapat")
        self.update_dismiss_btn.clicked.connect(self._dismiss_pending_update)
        upd_layout.addWidget(self.update_label)
        upd_layout.addWidget(self.update_action_btn)
        upd_layout.addWidget(self.update_dismiss_btn)
        self.update_bar.setVisible(False)
        self.position_label = QLabel()
        self.statusBar().addPermanentWidget(self.update_bar)
        self.statusBar().addPermanentWidget(self.suggestion_bar)
        self.statusBar().addPermanentWidget(self.position_label)
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().addPermanentWidget(self.cancel_button)

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self.undo_stack.canUndoChanged.connect(self._update_undo_actions)
        self.undo_stack.canRedoChanged.connect(self._update_undo_actions)
        self.undo_stack.undoTextChanged.connect(self._update_undo_actions)
        self.undo_stack.redoTextChanged.connect(self._update_undo_actions)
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
        self._apply_ui_mode(self.settings.ui_mode)
        self.statusBar().showMessage("Başlamak için PDF Seç veya bir PDF dosyasını pencereye sürükleyin.")

    def _dock(self, title: str, name: str, widget: QWidget, area: Qt.DockWidgetArea) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        self._docks.append(dock)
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
        self.act_save = a("Kaydet", self.save_async, QKeySequence.StandardKey.Save)
        self.act_save_as = a("Farklı Kaydet…", self.save_as, "Ctrl+Shift+S")
        self.act_export = a("EPUB Dışa Aktar…", self.export, "Ctrl+E")
        self.act_quit = a("Çıkış", self.close, "Ctrl+Q")
        self.act_undo = a("Geri Al", self.undo, QKeySequence.StandardKey.Undo)
        self.act_redo = a("Yinele", self.redo)
        self.act_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.act_find_replace = a("Bul / Değiştir…", self.open_find_replace)
        self.act_find_replace.setShortcuts([QKeySequence("Ctrl+F"), QKeySequence("Ctrl+H")])
        self.act_next_suspicious = a("Sonraki Şüpheli Kelime", lambda: self.next_suspicious(1), "F3")
        self.act_prev_suspicious = a("Önceki Şüpheli Kelime", lambda: self.next_suspicious(-1), "Shift+F3")
        self.act_metadata = a("Kitap Bilgileri…", self.edit_metadata)
        self.act_cover = a("Kapak…", self.edit_cover)
        self.act_front = a("Ön Maddeyi EPUB'a Ekle", self.toggle_front_matter)
        self.act_front.setCheckable(True)
        self.act_front.setToolTip("İlk bölümden önceki sayfalar (iç kapak, künye, ithaf, listeler). Kapalıyken EPUB'a girmez.")
        self.act_epub_template = a("EPUB Şablonu…", self.edit_epub_template)
        self.act_epub_template.setToolTip("Bölüm ve kısım XHTML/CSS şablonunu özelleştirir (Gelişmiş Mod).")
        self.act_epub_template.setVisible(self.settings.ui_mode == "advanced")
        self.act_analyze = a("Bölümleri Yeniden Bul", self.analyze, "F5")
        self.act_terms = a("Terim Sözlüğü…", lambda: self.edit_terms())
        self.act_terms.setToolTip("Sürekli yanlış okunan adlar ve terimler; kaydedince kitaba hemen uygulanır.")
        self.act_names = a("Karakter Adları…", self.edit_character_names)
        self.act_names.setToolTip("Kitaba özel karakter adları; ön maddeden çıkarılabilir ve tek harf farklı OCR hatalarını düzeltir.")
        self.act_scan_selected = a("Seçili Sayfaları Tara", lambda: self.scan(self.selected_numbers(), False), "Ctrl+T")
        self.act_scan_all = a("Tümünü Tara", lambda: self.scan(None, False), "Ctrl+Shift+T")
        self.act_rescan = a("Seçili Sayfaları Yeniden Tara", lambda: self.scan(self.selected_numbers(), True))
        self.act_style_scan = a("İtalik ve Kalınları Tara (Stil Taraması)…", lambda: self.scan_styles())
        self.act_style_scan.setToolTip("Taranmış tüm sayfalarda italik ve kalın metin öbeklerini tarar ve inceleme penceresini açar.")
        self.act_style_review = a("Stilleri İncele", self.review_styles)
        self.act_style_review.setToolTip("Onay bekleyen italik ve kalın metin öbeklerini metin düzenleyicide inceler.")
        self.act_classic_style_review = a("Klasik Stil İnceleme Penceresi…", self.review_styles_classic)
        self.act_classic_style_review.setToolTip("Eski ayrı stil onay penceresini açar (yalnızca Gelişmiş Mod).")
        self.act_classic_style_review.setVisible(self.settings.ui_mode == "advanced")
        self.act_roi_all = a("Okuma Alanını Aynı Türdeki Tüm Sayfalara Uygula", self.apply_roi_to_all)
        self.act_roi_clear = a("Okuma Alanını Kaldır", self.clear_roi)
        self.act_reviewed = a("Gözden Geçirildi", self.toggle_reviewed, "Ctrl+R")
        self.act_reviewed.setCheckable(True)
        self.act_cancel = a("İptal", self.cancel_job, "Esc")
        self.act_prev = a("Önceki Sayfa", lambda: self.step(-1), "PgUp")
        self.act_next = a("Sonraki Sayfa", lambda: self.step(1), "PgDown")
        self.act_go_to_page = a("Sayfaya Git…", self.focus_page_jump, "Ctrl+G")
        self.act_fit = a("Sayfaya Sığdır", self.view.fit_page, "Ctrl+0")
        self.act_fit_width = a("Genişliğe Sığdır", self.view.fit_width, "Ctrl+9")
        self.act_zoom_in = a("Yakınlaştır", lambda: self.view.zoom(1.25), QKeySequence.StandardKey.ZoomIn)
        self.act_zoom_out = a("Uzaklaştır", lambda: self.view.zoom(0.8), QKeySequence.StandardKey.ZoomOut)
        self.act_advanced_mode = a("Gelişmiş Mod", self._toggle_ui_mode)
        self.act_advanced_mode.setCheckable(True)
        self.act_advanced_mode.setChecked(self.settings.ui_mode == "advanced")
        self.act_settings = a("Tercihler…", self.edit_settings)
        self.act_manual = a("Kullanım Kılavuzu", self.open_manual)
        self.act_help = a("Kullanım İpuçları", self.show_help, "F1")
        self.act_log = a("Günlük Klasörünü Aç", self.open_log_dir)
        self.act_update = a("Güncelleme Yükle…", self.open_update_dialog)
        self.act_export_training = a("Eğitim Verisi Dışa Aktar…", self.export_training_data)
        self.act_bug_report = a("Hata Bildir…", self.report_bug)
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

        edit_menu = bar.addMenu("&Düzen")
        edit_menu.addActions([self.act_undo, self.act_redo])
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_find_replace)
        edit_menu.addSeparator()
        edit_menu.addActions([self.act_next_suspicious, self.act_prev_suspicious])

        book = bar.addMenu("&Kitap")
        book.addActions([self.act_metadata, self.act_cover, self.act_front])
        self.scene_break_menu = book.addMenu("Sahne Geçişi Gösterimi")
        self._scene_break_group = QActionGroup(self)
        self._scene_break_group.setExclusive(True)
        self.scene_break_actions: dict[str, QAction] = {}
        for key, label in SCENE_BREAK_CHOICES:
            act = QAction(label, self)
            act.setCheckable(True)
            act.triggered.connect(lambda _checked=False, k=key: self.set_project_scene_break_style(k))
            self._scene_break_group.addAction(act)
            self.scene_break_menu.addAction(act)
            self.scene_break_actions[key] = act
        book.addAction(self.act_epub_template)
        book.addSeparator()
        book.addActions([self.act_terms, self.act_names])
        book.addSeparator()
        book.addAction(self.act_analyze)

        process = bar.addMenu("&İşlem")
        process.addActions([self.act_scan_selected, self.act_scan_all, self.act_rescan])
        process.addSeparator()
        process.addActions([self.act_style_scan, self.act_style_review, self.act_classic_style_review])
        process.addSeparator()
        process.addActions([self.act_roi_all, self.act_roi_clear, self.act_reviewed])
        process.addSeparator()
        process.addAction(self.act_cancel)

        view = bar.addMenu("&Görünüm")
        view.addAction(self.act_advanced_mode)
        view.addSeparator()
        view.addActions([self.act_prev, self.act_next, self.act_go_to_page])
        view.addSeparator()
        view.addActions([self.act_fit, self.act_fit_width, self.act_zoom_in, self.act_zoom_out])
        view.addSeparator()
        for dock in self.findChildren(QDockWidget):
            view.addAction(dock.toggleViewAction())

        settings = bar.addMenu("&Ayarlar")
        settings.addAction(self.act_settings)
        help_menu = bar.addMenu("&Yardım")
        help_menu.addActions([self.act_manual, self.act_help, self.act_log, self.act_update, self.act_export_training, self.act_bug_report])

    def _build_toolbar(self) -> None:
        self.toolbar = QToolBar("Araç Çubuğu", self)
        self.toolbar.setObjectName("arac_cubugu")
        self.toolbar.setMovable(False)
        self.toolbar.addAction(self.act_open_pdf)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.act_scan_all)
        self.toolbar.addAction(self.act_analyze)
        self.toolbar.addAction(self.act_style_review)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.act_export)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)

    def _update_style_badge(self) -> None:
        if self.project is None:
            self.act_style_review.setText("Stilleri İncele")
            return
        pending = len(collect_pending_style_boxes(self.project))
        self.act_style_review.setText(f"Stilleri İncele ({pending})" if pending else "Stilleri İncele")

    @property
    def busy(self) -> bool:
        return self.job is not None

    def _update_undo_actions(self, *_args: object) -> None:
        try:
            editable = self.project is not None and not self.busy
            undo_text = self.undo_stack.undoText()
            redo_text = self.undo_stack.redoText()
            self.act_undo.setText(f"Geri Al: {undo_text}" if undo_text else "Geri Al")
            self.act_redo.setText(f"Yinele: {redo_text}" if redo_text else "Yinele")
            self.act_undo.setEnabled(editable and self.undo_stack.canUndo())
            self.act_redo.setEnabled(editable and self.undo_stack.canRedo())
        except RuntimeError:
            pass

    def _update_actions(self) -> None:
        has_project = self.project is not None
        idle = not self.busy
        editable = has_project and idle
        for action in (
            self.act_save,
            self.act_save_as,
            self.act_export,
            self.act_find_replace,
            self.act_next_suspicious,
            self.act_prev_suspicious,
            self.act_metadata,
            self.act_cover,
            self.act_front,
            self.act_epub_template,
            self.act_names,
            self.act_analyze,
            self.act_scan_selected,
            self.act_scan_all,
            self.act_rescan,
            self.act_style_scan,
            self.act_style_review,
            self.act_classic_style_review,
            self.act_roi_all,
            self.act_roi_clear,
            self.act_reviewed,
            self.act_export_training,
        ):
            action.setEnabled(editable)
        self._update_undo_actions()
        if self.find_dialog is not None:
            self.find_dialog.set_editing_enabled(editable)
        can_nav = editable and bool(self.refs)
        for action in (self.act_prev, self.act_next, self.act_go_to_page):
            action.setEnabled(can_nav)
        self.page_jump.setEnabled(can_nav)
        self.page_list.setEnabled(idle)
        self.chapter_list.setEnabled(idle)
        for btn in (self.ch_add_btn, self.ch_rename_btn, self.ch_level_btn, self.ch_del_btn):
            btn.setEnabled(idle and self.project is not None)
        for action in (self.act_open_pdf, self.act_open_project, self.act_settings, self.act_terms, self.act_update):
            action.setEnabled(idle)
        self.act_cancel.setEnabled(self.busy)
        self.view.editable = editable
        if idle:
            page = self.current_page()
            self.act_reviewed.setChecked(page is not None and page.status is PageStatus.REVIEWED)
        self.act_front.setChecked(has_project and self.project is not None and self.project.settings.include_front_matter)
        self.scene_break_menu.setEnabled(has_project and not self.busy)
        active_sb = self.project.settings.scene_break_style if self.project is not None else self.settings.scene_break_style
        for key, act in self.scene_break_actions.items():
            act.setEnabled(has_project and not self.busy)
            act.setChecked(key == active_sb)
        self._update_style_badge()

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
            self.open_pdf_async(Path(path))

    def choose_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Proje seçin", self.settings.last_dir, f"EPUBArchiver projesi (*{PROJECT_SUFFIX})")
        if path:
            self.open_project_async(Path(path))

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        recent = [p for p in self.settings.recent_projects if Path(p).is_file()]
        if not recent:
            self.recent_menu.addAction("(boş)").setEnabled(False)
            return
        for path in recent:
            action = self.recent_menu.addAction(path)
            action.triggered.connect(lambda _=False, p=path: self.open_project_async(Path(p)))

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

    def _ask_recreate_corrupt_project(self, project_file: Path, reason: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Proje dosyası bozuk")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(
            f"Bu PDF'in yanındaki proje dosyası bozuk veya okunamadı:\n{project_file}\n\n"
            f"Ayrıntı: {reason}\n\n"
            "Yeni proje oluşturulsun mu? (Eski dosya .bak olarak saklanır.)"
        )
        recreate_btn = box.addButton("Yeni Proje Oluştur", QMessageBox.ButtonRole.AcceptRole)
        cancel_btn = box.addButton("Vazgeç", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(recreate_btn)
        box.exec()
        return box.clickedButton() is recreate_btn and cancel_btn is not None

    def open_pdf(self, pdf: Path) -> bool:
        """Open the project next to the PDF, or start one there."""
        if self.busy or not self._confirm_discard():
            return False
        pdf = pdf.resolve()
        project_file = pdf.with_name(pdf.stem.strip() + PROJECT_SUFFIX)
        try:
            project = open_or_create_project(pdf, project_file, "" if project_file.exists() else title_from_filename(pdf))
        except ProjectFileError as exc:
            if not self._ask_recreate_corrupt_project(project_file, str(exc)):
                return False
            try:
                project_store.backup_corrupt_project(project_file)
                project = open_or_create_project(pdf, project_file, title_from_filename(pdf))
            except (ConvertError, ProjectFileError, OSError) as retry_exc:
                self.error(user_message(retry_exc))
                return False
        except (ConvertError, OSError) as exc:
            self.error(user_message(exc))
            return False
        is_new = not project_file.exists()
        if is_new:
            project.settings.scene_break_style = self.settings.scene_break_style
            if self.settings.default_epub_template:
                project.settings.epub_template = dict(self.settings.default_epub_template)
        if not self.set_project(project, project_file, keep_dirty=is_new):
            return False
        if is_new:
            self.save()
        return True

    def open_pdf_async(self, pdf: Path) -> None:
        if self.busy or not self._confirm_discard():
            return
        pdf = pdf.resolve()
        project_file = pdf.with_name(pdf.stem.strip() + PROJECT_SUFFIX)
        worker = OpenPdfWorker(pdf, project_file)
        worker.finished.connect(self._on_pdf_opened, Qt.ConnectionType.QueuedConnection)
        worker.corrupt_project.connect(self._on_corrupt_project_for_pdf, Qt.ConnectionType.QueuedConnection)
        self._start(worker, f"PDF açılıyor: {pdf.name}…", determinate=False)

    @pyqtSlot(object, object, str)
    def _on_corrupt_project_for_pdf(self, pdf: object, project_file: object, reason: str) -> None:
        if isinstance(pdf, Path) and isinstance(project_file, Path):
            self._pending_corrupt_pdf = (pdf, project_file, reason)

    @pyqtSlot(object, object, object, bool)
    def _on_pdf_opened(self, project: object, project_file: object, refs: object, is_new: bool) -> None:
        assert isinstance(project, Project) and isinstance(project_file, Path) and isinstance(refs, dict)
        if is_new:
            project.settings.scene_break_style = self.settings.scene_break_style
            if self.settings.default_epub_template:
                project.settings.epub_template = dict(self.settings.default_epub_template)
        total = len(refs)
        scanned = sum(1 for p in project.pages if p.status is not PageStatus.NEW)
        should_auto_scan = self.is_simple_mode and total > 0 and (is_new or scanned == 0)
        self._auto_scan_after_open = should_auto_scan
        self.set_project(project, project_file, keep_dirty=False, refs=refs)
        if should_auto_scan:
            self.simple_mode.set_scan_running(0, total, "Tarama başlatılıyor…")

    def open_project_async(self, project_file: Path) -> None:
        if self.busy or not self._confirm_discard():
            return
        worker = OpenProjectWorker(project_file)
        worker.finished.connect(self._on_project_opened, Qt.ConnectionType.QueuedConnection)
        self._start(worker, f"Proje yükleniyor: {project_file.name}…", determinate=False)

    @pyqtSlot(object, object, object)
    def _on_project_opened(self, loaded: object, project_file: object, refs: object) -> None:
        assert isinstance(loaded, LoadResult) and isinstance(project_file, Path)
        self._apply_loaded_project(loaded, project_file, refs if isinstance(refs, dict) else None)

    def open_project(self, project_file: Path) -> bool:
        if self.busy or not self._confirm_discard():
            return False
        try:
            loaded = project_store.load(project_file)
        except ProjectFileError as exc:
            self.error(str(exc))
            return False
        return self._apply_loaded_project(loaded, project_file, None)

    def _apply_loaded_project(self, loaded: LoadResult, project_file: Path, refs: dict[int, PageRef] | None) -> bool:
        project = loaded.project
        keep_dirty = False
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
            keep_dirty = True
            refs = None
        elif loaded.hash_matches is False:
            answer = QMessageBox.question(
                self,
                "PDF değişmiş",
                "PDF dosyası proje oluşturulduktan sonra değişmiş. Sayfa sırası farklıysa taranmış metin yanlış sayfalara düşebilir.\n\nYine de açılsın mı?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return self.set_project(project, project_file, keep_dirty=keep_dirty, refs=refs)

    def set_project(
        self,
        project: Project,
        project_file: Path,
        keep_dirty: bool = False,
        refs: dict[int, PageRef] | None = None,
    ) -> bool:
        pdf = Path(project.pdf_path)
        if refs is None:
            try:
                refs = pdf_page_refs(pdf, project)
            except ConvertError as exc:
                self.error(str(exc))
                return False
        if self.loader is not None:
            self.loader.stop(THREAD_WAIT_MS)
            self.loader = None
        self.refs = refs
        self.project = project
        self.project_file = project_file
        self._refresh_safe_word_filter()
        self.failed = set()
        self.dirty = keep_dirty
        self.undo_stack.clear()
        self._toc_comparison = None
        self._style_scanned = False
        if self.find_dialog is not None:
            self.find_dialog.set_status("")
        self.loader = LoaderThread(pdf, project.pdf_sha256, project.settings.dpi, self._on_image, self._on_image_failed, self)
        self.settings.last_project = str(project_file)
        self.settings.last_dir = str(pdf.parent)
        self.settings.add_recent(str(project_file))
        self._fill_pages()
        self._fill_chapters()
        self.page_jump.blockSignals(True)
        self.page_jump.setRange(min(refs, default=1), max(refs, default=1))
        self.page_jump.setSuffix(f" / {len(refs)}")
        self.page_jump.blockSignals(False)
        self._update_title()
        self._update_actions()
        processed = sum(1 for p in project.pages if p.status is not PageStatus.NEW)
        self.statusBar().showMessage(f"{pdf.name}: {len(self.refs)} sayfa, {processed} taranmış.")
        start = self.settings.last_page(project.pdf_sha256)
        self.go_to(start if start in self.refs else min(self.refs, default=1))
        default_step = "review" if (processed >= len(self.refs) and self.refs) else "scan"
        self._sync_simple_mode(open_step=self._pending_simple_step or default_step)
        self._pending_simple_step = None
        if self.settings.ui_mode == "simple":
            self.central_stack.setCurrentWidget(self.simple_mode)
        return True

    @property
    def is_simple_mode(self) -> bool:
        return self.settings.ui_mode == "simple"

    @property
    def _scan_busy(self) -> bool:
        return isinstance(self.job, (BulkWorker, AnalyzeWorker, StyleScanWorker))

    @property
    def _is_text_editor_active(self) -> bool:
        return (
            self.central_stack.currentWidget() is self.simple_mode
            and self.simple_mode.stack.currentIndex() == SimpleModeWidget.PAGE_EDITOR
        )

    def _toggle_ui_mode(self) -> None:
        self.set_ui_mode("advanced" if self.act_advanced_mode.isChecked() else "simple")

    def set_ui_mode(self, mode: str) -> None:
        target = "advanced" if mode == "advanced" else "simple"
        if target == "simple" and self.settings.ui_mode == "advanced":
            self.settings.window_state = self.saveState()
        self.settings.ui_mode = target
        self._apply_ui_mode(target)

    def _apply_ui_mode(self, mode: str) -> None:
        advanced = mode == "advanced"
        self.act_advanced_mode.blockSignals(True)
        self.act_advanced_mode.setChecked(advanced)
        self.act_advanced_mode.blockSignals(False)
        self.act_classic_style_review.setVisible(advanced)
        self.act_epub_template.setVisible(advanced)
        if advanced:
            self.simple_mode.text_editor.commit_pending_edits()
            self.toolbar.setVisible(True)
            for dock in self._docks:
                dock.setVisible(True)
            if self.settings.window_state is not None:
                self.restoreState(self.settings.window_state)
            self.central_stack.setCurrentWidget(self.view)
        else:
            self.toolbar.setVisible(False)
            for dock in self._docks:
                dock.setVisible(False)
            self.simple_mode.stepper.setVisible(True)
            if self.project is None:
                self._refresh_start_screen()
                self.central_stack.setCurrentWidget(self.start_screen)
            else:
                self._sync_simple_mode()
                self.central_stack.setCurrentWidget(self.simple_mode)

    def _refresh_start_screen(self) -> None:
        summaries = self.settings.recent_summaries()
        books: list[RecentBookInfo] = []
        for raw_path in self.settings.recent_projects:
            p = Path(raw_path)
            if not p.is_file():
                continue
            info = summaries.get(str(p), {})
            title = info.get("title") or p.name.removesuffix(PROJECT_SUFFIX)
            step = info.get("step") or "scan"
            pending = info.get("pending") or ""
            books.append(RecentBookInfo(path=str(p), title=title, step=step, pending_text=pending))
        self.start_screen.set_recent_books(books)

    def _open_recent_book(self, path: str, target_step: str) -> None:
        self._pending_simple_step = target_step
        self.open_project_async(Path(path))

    def _compute_review_stats(self) -> ReviewStats:
        if self.project is None:
            return ReviewStats()
        pending_styles = len(collect_pending_style_boxes(self.project))
        chapters = len(self.project.chapters)
        suspect = sum(1 for ch in self.project.chapters if is_generic_or_suspect_chapter(ch.title))
        if self._toc_comparison is not None:
            suspect += len(self._toc_comparison.missing_entries)
        suspicious = len(self.suspicious_words())
        return ReviewStats(
            pending_styles=pending_styles,
            chapter_count=chapters,
            suspect_chapters=suspect,
            suspicious_words=suspicious,
        )

    def _update_recent_summary(self, step: str | None = None) -> None:
        if self.project is None or self.project_file is None:
            return
        title = self.project.metadata.title or Path(self.project.pdf_path).stem
        total = len(self.refs)
        scanned = sum(1 for p in self.project.pages if p.status is not PageStatus.NEW)
        stats = self._compute_review_stats()
        active_step = step or self.simple_mode.current_step
        if scanned < total:
            pending = f"{scanned}/{total} sayfa tarandı"
            if step is None:
                active_step = "scan"
        elif stats.pending_styles > 0:
            pending = f"{stats.pending_styles} italik onay bekliyor"
        elif stats.suspect_chapters > 0:
            pending = f"{stats.suspect_chapters} şüpheli bölüm başlığı"
        elif stats.suspicious_words > 0:
            pending = f"{stats.suspicious_words} şüpheli kelime"
        else:
            pending = "Aktarıma hazır"
        self.settings.set_recent_summary(str(self.project_file), title, active_step, pending)

    def _sync_simple_mode(self, *, open_step: str | None = None) -> None:
        if self.project is None:
            return
        title = self.project.metadata.title or Path(self.project.pdf_path).stem
        total = len(self.refs)
        scanned = sum(1 for p in self.project.pages if p.status is not PageStatus.NEW)
        self.simple_mode.update_scan_summary(title, scanned, total, busy=self._scan_busy)
        stats = self._compute_review_stats()
        self.simple_mode.update_review_cards(title, stats)
        default_epub = Path(self.project.pdf_path).with_name(safe_filename(title) + ".epub")
        self.simple_mode.set_export_defaults(title, self.project.metadata.author, default_epub)
        if self.simple_mode.stack.currentIndex() == SimpleModeWidget.PAGE_EDITOR:
            self.simple_mode.text_editor.load_project(self.project)
        if open_step is not None:
            self.simple_mode.show_step(open_step)
        elif scanned >= total and total > 0 and self.simple_mode.current_step == "scan":
            self.simple_mode.show_step("review")
        elif scanned < total and open_step is None and not self._scan_busy and self.simple_mode.current_step != "export":
            self.simple_mode.show_step("scan")
        self._update_recent_summary()

    def _start_scan_from_simple_mode(self) -> None:
        if self.project is None or self.busy:
            return
        total = len(self.refs)
        scanned = sum(1 for p in self.project.pages if p.status is not PageStatus.NEW)
        rescan = total > 0 and scanned >= total
        self.scan(None, rescan)

    def _on_simple_editor_opened(self) -> None:
        if self.project is not None:
            self.simple_mode.text_editor.load_project(self.project)

    def _on_editor_back(self) -> None:
        if not self.is_simple_mode:
            self._update_style_badge()
            if self.current is not None:
                self._refresh_current()
            self.central_stack.setCurrentWidget(self.view)

    def _on_simple_step_changed(self, step: str) -> None:
        if self.project is None:
            return
        if step == "review":
            title = self.project.metadata.title or Path(self.project.pdf_path).stem
            self.simple_mode.update_review_cards(title, self._compute_review_stats())
        self._update_recent_summary(step=step)

    def _request_editor_preview(self, page_number: int) -> None:
        if self.project is None or page_number not in self.refs or self.loader is None:
            return
        self._editor_preview_target = page_number
        page = self.project.page_by_number(page_number)
        cached = self.loader.get_cached(page_number)
        if cached is not None:
            self.simple_mode.text_editor.set_preview_page(page_number, cached[0], page)
            return
        scanned = page is not None and page.status is not PageStatus.NEW
        self.loader.request(page_number, self.refs[page_number], page.deskew_angle if scanned and page else None)

    def _prefetch_editor_pages(self, page_numbers: list[int]) -> None:
        if self.project is None or self.loader is None:
            return
        items = []
        for num in page_numbers:
            if num not in self.refs:
                continue
            page = self.project.page_by_number(num)
            scanned = page is not None and page.status is not PageStatus.NEW
            items.append((num, self.refs[num], page.deskew_angle if scanned and page else None))
        if items:
            self.loader.prefetch(items)

    def _on_editor_corrections(self, records: list) -> None:
        pairs = [
            (r.old_text, r.new_text, r.page_number, r.word_id)
            for r in records
            if isinstance(r, WordEditRecord)
        ]
        if pairs:
            self._record_manual_corrections(pairs)

    def _export_from_simple_mode(self, out_path: str, title: str, author: str) -> None:
        if self.project is None or self.project_file is None or self.busy:
            return
        if title and title != self.project.metadata.title:
            self.project.metadata.title = title
            self.mark_dirty()
        if author != self.project.metadata.author:
            self.project.metadata.author = author
            self.mark_dirty()
        processed = {p.number for p in self.project.pages if p.status is not PageStatus.NEW}
        if not processed:
            self.error("Önce kitabı tarayın.", "Taranmış sayfa yok")
            return
        if not self._confirm_styles_before_export():
            return
        self.simple_mode.set_export_busy(True)
        self._run_export(Path(out_path), cover_page_of(self.project.metadata))

    def dragEnterEvent(self, event: QDragEnterEvent | None) -> None:
        if event is None or self.busy:
            return
        mime = event.mimeData()
        if mime is not None and mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    local = url.toLocalFile().lower()
                    if local.endswith(".pdf") or local.endswith(PROJECT_SUFFIX):
                        event.acceptProposedAction()
                        return
        event.ignore()

    def dropEvent(self, event: QDropEvent | None) -> None:
        if event is None or self.busy:
            return
        mime = event.mimeData()
        if mime is not None and mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    p = Path(url.toLocalFile())
                    if p.suffix.lower() == ".pdf" or p.name.lower().endswith(PROJECT_SUFFIX):
                        event.acceptProposedAction()
                        open_path(self, p)
                        return
        event.ignore()

    def _item_text(self, number: int, mark_override: str | None = None) -> str:
        ref = self.refs[number]
        if mark_override is not None:
            mark = mark_override
        else:
            assert self.project is not None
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

    def _refresh_item(self, number: int, mark_override: str | None = None) -> None:
        item = self._items.get(number)
        if item is not None:
            item.setText(self._item_text(number, mark_override=mark_override))

    def _fill_chapters(self) -> None:
        self.chapter_list.clear()
        if self.project is None:
            return
        extra_ids = set(self._toc_comparison.extra_chapter_ids) if self._toc_comparison is not None else set()
        for idx, chapter in enumerate(self.project.chapters):
            number = page_number_of_line(chapter.start_line_id)
            indent = "    " * (chapter.level - 1)
            is_extra = chapter.start_line_id in extra_ids
            is_suspect = is_generic_or_suspect_chapter(chapter.title)
            prefix = "⚠ " if is_extra else ("? " if is_suspect else "")
            item = QListWidgetItem(f"{indent}{prefix}{chapter.title}   (s.{number})")
            item.setData(Qt.ItemDataRole.UserRole, number)
            item.setData(Qt.ItemDataRole.UserRole + 1, idx)
            if is_extra:
                item.setForeground(QColor("#f0c36d"))
                item.setToolTip("İçindekiler listesinde görünmüyor — fazla bulunmuş olabilir. Çift tıklayarak düzenleyebilirsiniz.")
            elif is_suspect:
                item.setForeground(QColor("#f5b041"))
                item.setToolTip("Jenerik veya şüpheli başlık — çift tıklayarak adını düzenleyebilirsiniz.")
            self.chapter_list.addItem(item)
        if self._toc_comparison is not None and self._toc_comparison.missing_entries:
            for entry in self._toc_comparison.missing_entries:
                ref = f"   (içindekiler s.{entry.page_ref})" if entry.page_ref is not None else ""
                item = QListWidgetItem(f"✗ [Eksik] {entry.title}{ref}")
                item.setData(Qt.ItemDataRole.UserRole, entry.source_page)
                item.setData(Qt.ItemDataRole.UserRole + 1, None)
                item.setForeground(QColor("#ff7b7b"))
                item.setToolTip("İçindekiler sayfasında var ancak kitapta bölüm başlığı olarak bulunamadı.")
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

    def focus_page_jump(self) -> None:
        if self.project is None or not self.refs:
            return
        self.pages_dock.show()
        self.pages_dock.raise_()
        self.page_jump.setFocus()
        self.page_jump.selectAll()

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
        self.page_jump.blockSignals(True)
        self.page_jump.setValue(number)
        self.page_jump.blockSignals(False)
        self.position_label.setText(f"Sayfa {number}/{len(self.refs)}")
        self.settings.set_last_page(self.project.pdf_sha256, number)
        self._update_actions()

    def _on_image(self, loader: LoaderThread, number: int, image: np.ndarray, angle: float) -> None:
        if self.busy or loader is not self.loader:
            return
        if number == self._editor_preview_target and self.project is not None:
            self.simple_mode.text_editor.set_preview_page(number, image, self.project.page_by_number(number))
        if number != self.current:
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

    def _selected_chapter_index(self) -> int | None:
        item = self.chapter_list.currentItem()
        if item is None:
            return None
        idx = item.data(Qt.ItemDataRole.UserRole + 1)
        return idx if isinstance(idx, int) else None

    def _rename_chapter_item(self, item: QListWidgetItem) -> None:
        idx = item.data(Qt.ItemDataRole.UserRole + 1)
        if isinstance(idx, int):
            self.rename_chapter(idx)

    def rename_selected_chapter(self) -> None:
        idx = self._selected_chapter_index()
        if idx is not None:
            self.rename_chapter(idx)

    def rename_chapter(self, index: int, new_title: str | None = None) -> bool:
        if self.project is None or self.busy or not 0 <= index < len(self.project.chapters):
            return False
        current_title = self.project.chapters[index].title
        if new_title is None:
            text, ok = QInputDialog.getText(self, "Bölüm Adını Değiştir", "Yeni başlık:", text=current_title)
            if not ok:
                return False
            new_title = text
        cleaned = nfc(new_title.strip())
        if not cleaned or cleaned == current_title:
            return False
        self.undo_stack.push(RenameChapterCommand(self.project, index, cleaned, on_change=self._on_undo_change))
        return True

    def toggle_selected_chapter_level(self) -> None:
        idx = self._selected_chapter_index()
        if idx is None or self.project is None or self.busy:
            return
        cur = self.project.chapters[idx].level
        self.set_chapter_level(idx, 2 if cur == 1 else 1)

    def set_chapter_level(self, index: int, new_level: int) -> bool:
        if self.project is None or self.busy or not 0 <= index < len(self.project.chapters):
            return False
        target = 1 if new_level <= 1 else 2
        if self.project.chapters[index].level == target:
            return False
        self.undo_stack.push(SetChapterLevelCommand(self.project, index, target, on_change=self._on_undo_change))
        return True

    def add_chapter_at_current_page(self, title: str | None = None, level: int = 2) -> bool:
        if self.project is None or self.busy:
            return False
        page = self.current_page()
        if page is None or not page.lines:
            QMessageBox.information(self, APP_NAME, "Bölüm eklemek için önce taranmış bir sayfaya gidin.")
            return False
        target_line = next(
            (ln for ln in page.lines if ln.words and ln.role in (LineRole.CHAPTER_TITLE, LineRole.BODY)),
            page.lines[0],
        )
        default_title = target_line.plain_text()[:60] if target_line.words else f"Bölüm (s.{page.number})"
        if title is None:
            text, ok = QInputDialog.getText(self, "Bölüm Ekle", f"Sayfa {page.number} için bölüm başlığı:", text=default_title)
            if not ok:
                return False
            title = text
        cleaned = nfc(title.strip())
        if not cleaned:
            return False
        ch = Chapter(title=cleaned, start_line_id=target_line.id, level=1 if level <= 1 else 2)
        self.undo_stack.push(AddChapterCommand(self.project, ch, on_change=self._on_undo_change))
        return True

    def delete_selected_chapter(self) -> None:
        idx = self._selected_chapter_index()
        if idx is not None:
            self.delete_chapter(idx)

    def delete_chapter(self, index: int) -> bool:
        if self.project is None or self.busy or not 0 <= index < len(self.project.chapters):
            return False
        self.undo_stack.push(DeleteChapterCommand(self.project, index, on_change=self._on_undo_change))
        return True

    def _on_chapter_context_menu(self, pos: object) -> None:
        if self.project is None or self.busy:
            return
        item = self.chapter_list.itemAt(pos)  # type: ignore[arg-type]
        idx = item.data(Qt.ItemDataRole.UserRole + 1) if item is not None else None
        menu = QMenu(self)
        if isinstance(idx, int) and 0 <= idx < len(self.project.chapters):
            ch = self.project.chapters[idx]
            menu.addAction("Başlık Adını Değiştir…", lambda i=idx: self.rename_chapter(i))
            if ch.level == 1:
                menu.addAction("Seviyeyi Bölüm (2) Yap", lambda i=idx: self.set_chapter_level(i, 2))
            else:
                menu.addAction("Seviyeyi Kısım (1) Yap", lambda i=idx: self.set_chapter_level(i, 1))
            menu.addSeparator()
            menu.addAction("Bölümü Sil", lambda i=idx: self.delete_chapter(i))
            menu.addSeparator()
        menu.addAction("Geçerli Sayfada Bölüm Ekle…", self.add_chapter_at_current_page)
        menu.exec(self.chapter_list.viewport().mapToGlobal(pos))  # type: ignore[arg-type]

    def _placeholder_page(self, number: int, size: tuple[int, int], angle: float = 0.0) -> Page:
        assert self.project is not None
        ref = self.refs[number]
        page = Page(number=number, pdf_index=ref.pdf_index, width=size[0], height=size[1], half=ref.half, deskew_angle=angle, status=PageStatus.NEW)
        self.project.upsert_page(page)
        return page

    def _on_undo_change(self, pages: set[int]) -> None:
        self.mark_dirty()
        in_text_editor = self._is_text_editor_active
        for number in pages:
            self._refresh_item(number)
        if not in_text_editor or not pages:
            self._fill_chapters()
        if self.current is not None and (not pages or self.current in pages):
            self._refresh_current()
        else:
            self._update_actions()
        if self.project is not None:
            if in_text_editor:
                if not self.simple_mode.text_editor._applying_own_push:
                    self.simple_mode.text_editor.refresh_current_section()
            else:
                title = self.project.metadata.title or Path(self.project.pdf_path).stem
                self.simple_mode.update_review_cards(title, self._compute_review_stats())
                self._update_recent_summary()

    def undo(self) -> None:
        if self.project is None or self.busy:
            return
        self.undo_stack.undo()

    def redo(self) -> None:
        if self.project is None or self.busy:
            return
        self.undo_stack.redo()

    def _on_roi_drawn(self, box: BBox) -> None:
        if self.project is None or self.current is None or self.busy:
            return
        page = self.current_page()
        if page is None:
            if self.view.image_size is None:
                return
            page = self._placeholder_page(self.current, self.view.image_size, self._shown_angle)
        if page.roi == box:
            return
        self.undo_stack.push(SetRoiCommand(self.project, page.number, box, on_change=self._on_undo_change))
        if page.status is PageStatus.NEW:
            self.statusBar().showMessage("Okuma alanı kaydedildi; sayfa taranınca kullanılacak.")
            return
        if page.status is PageStatus.REVIEWED:
            self.statusBar().showMessage("Okuma alanı kaydedildi. Sayfa gözden geçirildi işaretli olduğu için yeniden taranmaz.")
            return
        answer = QMessageBox.question(self, "Yeniden tara", "Bu sayfa yeni okuma alanıyla yeniden taransın mı?")
        if answer == QMessageBox.StandardButton.Yes:
            self.scan([self.current], True)

    def _page_pixel_sizes(self, numbers: list[int], fallback: tuple[int, int]) -> dict[int, tuple[int, int]]:
        """Expected rendered size of unprocessed pages so ``apply_roi_to_all`` never puts an
        out-of-bounds ROI on a smaller PDF page (for example a cover)."""
        assert self.project is not None
        sizes: dict[int, tuple[int, int]] = {}
        scale = self.project.settings.dpi / 72.0
        try:
            with PDF_LOCK, pymupdf.open(Path(self.project.pdf_path)) as doc:
                for number in numbers:
                    ref = self.refs[number]
                    rect = doc[ref.pdf_index].rect
                    w = max(1, round(rect.width * scale))
                    h = max(1, round(rect.height * scale))
                    if ref.half is not PageHalf.FULL:
                        w = max(1, w // 2)
                    sizes[number] = (w, h)
        except (RuntimeError, OSError, IndexError):
            for number in numbers:
                sizes.setdefault(number, fallback)
        return sizes

    def apply_roi_to_all(self) -> None:
        page = self.current_page()
        if self.project is None or page is None or page.roi is None:
            self.error("Önce bu sayfada fareyle sürükleyerek bir okuma alanı çizin.", "Okuma alanı yok")
            return
        roi = page.roi
        others = [n for n, ref in self.refs.items() if ref.half is page.half and n != page.number]
        own = [
            n
            for n in others
            if (p := self.project.page_by_number(n)) is not None and p.status is not PageStatus.REVIEWED and p.roi not in (None, roi)
        ]
        if own:
            answer = QMessageBox.question(self, "Okuma alanı", f"{len(own)} sayfanın kendi okuma alanı var. Onlarınki de değiştirilsin mi?")
            if answer != QMessageBox.StandardButton.Yes:
                others = [n for n in others if n not in own]
        missing = [n for n in others if self.project.page_by_number(n) is None]
        sizes = self._page_pixel_sizes(missing, (page.width, page.height)) if missing else {}
        roi_changes: list[tuple[int, BBox | None, BBox | None]] = []
        for number in others:
            existing = self.project.page_by_number(number)
            if existing is not None and existing.status is PageStatus.REVIEWED:
                continue
            width, height = (existing.width, existing.height) if existing is not None else sizes[number]
            x0 = max(0, min(roi.x0, width))
            y0 = max(0, min(roi.y0, height))
            x1 = max(0, min(roi.x1, width))
            y1 = max(0, min(roi.y1, height))
            if x1 - x0 < MIN_ROI or y1 - y0 < MIN_ROI:
                continue
            target = existing or self._placeholder_page(number, (width, height))
            new_box = BBox(x0, y0, x1, y1)
            if target.roi != new_box:
                roi_changes.append((number, target.roi, new_box))
        if roi_changes:
            self.undo_stack.push(SetRoiBatchCommand(self.project, roi_changes, on_change=self._on_undo_change))
        count = len(roi_changes)
        kind = _HALF_NAMES[page.half]
        QMessageBox.information(
            self,
            "Okuma alanı",
            f"Okuma alanı {count}{kind} sayfaya uygulandı.\n\nTaranmış sayfalar ancak yeniden taranınca etkilenir "
            "(İşlem › Seçili Sayfaları Yeniden Tara).",
        )

    def clear_roi(self) -> None:
        page = self.current_page()
        if self.project is None or self.busy or page is None or page.roi is None:
            return
        self.undo_stack.push(SetRoiCommand(self.project, page.number, None, on_change=self._on_undo_change))

    def _on_para_start(self, line_id: str) -> None:
        page = self.current_page()
        if self.project is None or page is None or self.busy:
            return
        for line in page.lines:
            if line.id == line_id:
                new_value = next_para_start(line.para_start)
                self.undo_stack.push(
                    SetParaStartCommand(self.project, page.number, line_id, new_value, on_change=self._on_undo_change)
                )
                names = {"auto": "otomatik", "forced_on": "yeni paragraf", "forced_off": "öncekiyle birleşir"}
                self.statusBar().showMessage(f"Paragraf başı: {names[new_value.value]}")
                return

    def _on_role(self, line_id: str, role: LineRole) -> None:
        page = self.current_page()
        if self.project is None or page is None or self.busy:
            return
        for line in page.lines:
            if line.id == line_id:
                if line.role is role and page.status is PageStatus.REVIEWED:
                    return
                self.undo_stack.push(
                    SetLineRoleCommand(self.project, page.number, line_id, role, on_change=self._on_undo_change)
                )
                self.statusBar().showMessage(
                    f"Satır rolü: {ROLE_NAMES[role]}. Sayfa ★ gözden geçirildi; bölüm listesi Kitap › Bölümleri Yeniden Bul ile güncellenir."
                )
                return

    def toggle_reviewed(self) -> None:
        page = self.current_page()
        if self.project is None or self.busy or page is None or page.status is PageStatus.NEW:
            self.act_reviewed.setChecked(page is not None and page.status is PageStatus.REVIEWED)
            return
        new_status = PageStatus.PROCESSED if page.status is PageStatus.REVIEWED else PageStatus.REVIEWED
        self.undo_stack.push(SetReviewedCommand(self.project, page.number, new_status, on_change=self._on_undo_change))

    def edit_word(self, word_id: str) -> bool:
        if self.project is None or self.current is None or self.busy:
            return False
        page = self.current_page()
        word = page.word_by_id(word_id) if page is not None else None
        if page is None or word is None:
            return False
        self.view.highlight_word(word_id)
        text, ok = QInputDialog.getText(self, "Kelimeyi Düzenle", "Kelime metni:", QLineEdit.EchoMode.Normal, word.text)
        if not ok:
            return False
        cleaned = nfc(text.strip())
        if not cleaned:
            self.error("Kelime metni boş olamaz.", "Geçersiz metin")
            return False
        if cleaned == word.text:
            return False
        old_text = word.text
        self.undo_stack.push(EditWordCommand(self.project, page.number, word.id, cleaned, on_change=self._on_undo_change))
        self._record_manual_corrections([(old_text, cleaned, page.number, word.id)])
        self.view.highlight_word(word.id)
        self.statusBar().showMessage(f"Kelime düzenlendi: “{old_text}” → “{cleaned}”")
        return True

    def _word_position(self, page_number: int, word_id: str) -> tuple[int, int, int] | None:
        if self.project is None:
            return None
        page = self.project.page_by_number(page_number)
        if page is None:
            return None
        for li, line in enumerate(page.lines):
            for wi, word in enumerate(line.words):
                if word.id == word_id:
                    return (page_number, li, wi)
        return None

    def _pick_match_index(
        self,
        matches: list[WordMatch],
        step: int,
        anchor_pos: tuple[int, int, int] | None = None,
    ) -> int:
        highlighted = self.view.highlighted_word_id
        if anchor_pos is None and highlighted is not None:
            for idx, match in enumerate(matches):
                if match.word.id == highlighted:
                    return (idx + step) % len(matches)
        pos = anchor_pos
        if pos is None and highlighted is not None and self.current is not None:
            pos = self._word_position(self.current, highlighted)
        if pos is not None:
            if step >= 0:
                for idx, match in enumerate(matches):
                    if match.position > pos:
                        return idx
                return 0
            for idx in range(len(matches) - 1, -1, -1):
                if matches[idx].position < pos:
                    return idx
            return len(matches) - 1
        cur = self.current or 0
        if step >= 0:
            for idx, match in enumerate(matches):
                if match.page_number >= cur:
                    return idx
            return 0
        for idx in range(len(matches) - 1, -1, -1):
            if matches[idx].page_number <= cur:
                return idx
        return len(matches) - 1

    def _is_word_suspicious(self, word: Word) -> bool:
        return self._safe_word_filter.is_suspicious(word, self.settings.low_conf)

    def _refresh_safe_word_filter(self) -> None:
        if self.project is None:
            self._safe_word_filter = SafeWordFilter()
        else:
            _, terms = language_resources()
            self._safe_word_filter = build_safe_word_filter(self.project, terms)
        self.simple_mode.text_editor.set_safe_word_filter(self._safe_word_filter)

    def suspicious_words(self) -> list[WordMatch]:
        if self.project is None:
            return []
        threshold = self.settings.low_conf
        skip_roles = (LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER, LineRole.ORNAMENT)
        items: list[WordMatch] = []
        for page in sorted(self.project.pages, key=lambda p: p.number):
            if page.status is PageStatus.NEW:
                continue
            for li, line in enumerate(page.lines):
                if line.role in skip_roles:
                    continue
                for wi, word in enumerate(line.words):
                    if self._safe_word_filter.is_suspicious(word, threshold):
                        items.append(WordMatch(page.number, li, wi, word))
        return items

    def next_suspicious(self, step: int = 1) -> tuple[int, Word] | None:
        if self.project is None or self.busy:
            return None
        items = self.suspicious_words()
        if not items:
            self.view.highlight_word(None)
            self.statusBar().showMessage("Şüpheli kelime bulunmadı.")
            return None
        index = self._pick_match_index(items, step)
        match = items[index]
        if self.current != match.page_number:
            self.go_to(match.page_number)
        self.view.highlight_word(match.word.id)
        hint = ""
        text = match.word.text
        if text and text[0].islower():
            wordlist, terms = language_resources()
            book_counts = count_word_stems(
                w.text
                for p in self.project.pages
                if p.status is not PageStatus.NEW
                for ln in p.lines
                for w in ln.words
            )
            _, cands = select_missing_initial(
                text,
                wordlist,
                list(self.project.character_names) + list(terms.names),
                book_counts=book_counts or None,
            )
            if cands:
                shown = cands[:4]
                examples = ", ".join(f"{ch}{text}" for ch in shown)
                suffix = "…" if len(cands) > 4 else ""
                hint = f" · olası ilk harf: {'/'.join(shown)}{suffix} ({examples})"
        self.statusBar().showMessage(f"Şüpheli {index + 1}/{len(items)}: “{match.word.text}” %{match.word.conf:.0f}{hint}")
        return match.page_number, match.word

    def open_find_replace(self, focus_replace: bool = False) -> FindReplaceDialog:
        if self.find_dialog is None:
            dialog = FindReplaceDialog(self)
            dialog.find_next_requested.connect(self.find_next)
            dialog.find_prev_requested.connect(self.find_prev)
            dialog.replace_requested.connect(self.replace_current)
            dialog.replace_all_requested.connect(self.replace_all)
            self.find_dialog = dialog
        self.find_dialog.set_editing_enabled(self.project is not None and not self.busy)
        self.find_dialog.show()
        self.find_dialog.raise_()
        self.find_dialog.activateWindow()
        if focus_replace:
            self.find_dialog.focus_replace()
        else:
            self.find_dialog.focus_find()
        return self.find_dialog

    def _find_options(
        self,
        query: str | None = None,
        replacement: str | None = None,
        case_sensitive: bool | None = None,
        whole_word: bool | None = None,
    ) -> tuple[str, str, bool, bool]:
        dlg = self.find_dialog
        q = query if query is not None else (dlg.query() if dlg is not None else "")
        r = replacement if replacement is not None else (dlg.replacement() if dlg is not None else "")
        cs = case_sensitive if case_sensitive is not None else (dlg.case_sensitive() if dlg is not None else False)
        ww = whole_word if whole_word is not None else (dlg.whole_word() if dlg is not None else False)
        return q, r, cs, ww

    def _set_find_status(self, message: str) -> None:
        if self.find_dialog is not None:
            self.find_dialog.set_status(message)
        self.statusBar().showMessage(message)

    def find_next(
        self,
        step: int = 1,
        *,
        query: str | None = None,
        case_sensitive: bool | None = None,
        whole_word: bool | None = None,
        anchor_pos: tuple[int, int, int] | None = None,
    ) -> tuple[int, Word] | None:
        if self.project is None or self.busy:
            return None
        q, _r, cs, ww = self._find_options(query=query, case_sensitive=case_sensitive, whole_word=whole_word)
        if not q:
            self._set_find_status("Aranacak metin girin.")
            return None
        matches = find_word_matches(self.project, q, case_sensitive=cs, whole_word=ww)
        if not matches:
            self.view.highlight_word(None)
            self._set_find_status(f"“{q}” bulunamadı.")
            return None
        index = self._pick_match_index(matches, step, anchor_pos=anchor_pos)
        match = matches[index]
        if self.current != match.page_number:
            self.go_to(match.page_number)
        self.view.highlight_word(match.word.id)
        self._set_find_status(f"Eşleşme {index + 1}/{len(matches)} (sayfa {match.page_number}): “{match.word.text}”")
        return match.page_number, match.word

    def find_prev(self) -> tuple[int, Word] | None:
        return self.find_next(-1)

    def replace_current(
        self,
        *,
        query: str | None = None,
        replacement: str | None = None,
        case_sensitive: bool | None = None,
        whole_word: bool | None = None,
    ) -> bool:
        if self.project is None or self.busy:
            return False
        q, r, cs, ww = self._find_options(query=query, replacement=replacement, case_sensitive=case_sensitive, whole_word=whole_word)
        if not q:
            self._set_find_status("Aranacak metin girin.")
            return False
        page = self.current_page()
        highlighted = self.view.highlighted_word_id
        word = page.word_by_id(highlighted) if page is not None and highlighted is not None else None
        if page is None or word is None or not word_matches(word.text, q, case_sensitive=cs, whole_word=ww):
            self.find_next(1, query=q, case_sensitive=cs, whole_word=ww)
            return False
        new_text, count = replace_in_text(word.text, q, r, case_sensitive=cs, whole_word=ww)
        if count and not new_text.strip():
            self._set_find_status("Kelime metni boş bırakılamaz.")
            return False
        anchor_pos = self._word_position(page.number, word.id)
        if count and new_text != word.text:
            old_text = word.text
            self.undo_stack.push(EditWordCommand(self.project, page.number, word.id, new_text, on_change=self._on_undo_change))
            self._record_manual_corrections([(old_text, new_text, page.number, word.id)])
        next_hit = self.find_next(1, query=q, case_sensitive=cs, whole_word=ww, anchor_pos=anchor_pos)
        if next_hit is None:
            self.view.highlight_word(word.id)
            self._set_find_status("Değiştirildi; başka eşleşme yok.")
        return True

    def replace_all(
        self,
        *,
        query: str | None = None,
        replacement: str | None = None,
        case_sensitive: bool | None = None,
        whole_word: bool | None = None,
    ) -> int:
        if self.project is None or self.busy:
            return 0
        q, r, cs, ww = self._find_options(query=query, replacement=replacement, case_sensitive=case_sensitive, whole_word=whole_word)
        if not q:
            self._set_find_status("Aranacak metin girin.")
            return 0
        changes = collect_replacements(self.project, q, r, case_sensitive=cs, whole_word=ww)
        if not changes:
            self._set_find_status(f"“{q}” için değiştirilecek eşleşme bulunamadı.")
            return 0
        self.undo_stack.push(ReplaceAllCommand(self.project, changes, on_change=self._on_undo_change))
        self._record_manual_corrections([(c.old_text, c.new_text, c.page_number, c.word_id) for c in changes])
        self._set_find_status(f"{len(changes)} kelime değiştirildi.")
        return len(changes)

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

    def save_async(self, quiet: bool = False, target: Path | None = None) -> None:
        destination = target or self.project_file
        if self.project is None or destination is None or self.busy:
            return
        snapshot = project_store.project_to_dict(self.project, destination)
        worker = SaveWorker(snapshot, destination, quiet=quiet)
        worker.finished.connect(self._on_saved, Qt.ConnectionType.QueuedConnection)
        message = "Otomatik kaydediliyor…" if quiet else f"Kaydediliyor: {destination.name}…"
        self._start(worker, message, determinate=False)

    @pyqtSlot(object, bool)
    def _on_saved(self, saved_path: object, _quiet: bool) -> None:
        assert isinstance(saved_path, Path)
        if saved_path != self.project_file:
            self.project_file = saved_path
            self.settings.last_project = str(saved_path)
            self.settings.add_recent(str(saved_path))
        self.dirty = False
        self._update_title()
        self.statusBar().showMessage(f"Kaydedildi: {saved_path.name}", 4000)

    def save_as(self) -> None:
        if self.project is None or self.project_file is None or self.busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Projeyi kaydet", str(self.project_file), f"EPUBArchiver projesi (*{PROJECT_SUFFIX})")
        if not path:
            return
        target = Path(path)
        if not target.name.lower().endswith(PROJECT_SUFFIX):
            target = target.with_name(target.name.removesuffix(".json") + PROJECT_SUFFIX)
        self.save_async(target=target)

    def _autosave(self) -> None:
        if self.dirty and not self.busy and self.project is not None:
            log.info("Otomatik kayıt")
            self.save_async(quiet=True)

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

    def set_project_scene_break_style(self, style: str) -> None:
        if self.project is None or self.project.settings.scene_break_style == style:
            return
        self.project.settings.scene_break_style = style
        self.mark_dirty()
        self._update_actions()
        label = dict(SCENE_BREAK_CHOICES).get(style, style)
        self.statusBar().showMessage(f"Bu kitap için sahne geçişi gösterimi: {label}")

    def edit_epub_template(self) -> None:
        if self.project is None or self.busy:
            return
        current = EpubTemplate.from_dict(self.project.settings.epub_template)
        is_app_default = bool(self.settings.default_epub_template) and (
            self.settings.default_epub_template == current.to_dict()
        )
        dialog = EpubTemplateDialog(current, self.project, is_default_for_new=is_app_default, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dialog.current_template()
        self.project.settings.epub_template = updated.to_dict()
        if dialog.set_as_default_for_new:
            self.settings.default_epub_template = updated.to_dict()
        self.mark_dirty()
        self.statusBar().showMessage(
            "Varsayılan EPUB şablonu seçildi." if updated.is_default else "Özel EPUB şablonu kaydedildi."
        )

    def edit_terms(self, wrong: str | None = None) -> None:
        if self.busy:
            return
        try:
            global_terms = TermSet.load(active_terms_path())
        except (OSError, ValueError) as exc:
            log.exception("Terim sözlüğü okunamadı")
            self.error(f"Terim sözlüğü okunamadı: {exc}\nBoş bir sözlükle devam ediliyor.")
            global_terms = TermSet()
        book_terms = TermSet.from_project_data(self.project.book_terms) if self.project is not None else None
        dialog = TermsDialog(global_terms, self, wrong=wrong, book_terms=book_terms)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            dialog.global_terms().save(user_terms_path())
        except OSError as exc:
            log.exception("Terim sözlüğü kaydedilemedi")
            self.error(user_message(exc))
            return
        if self.project is not None:
            new_book_data = dialog.book_terms().to_data()
            if new_book_data != self.project.book_terms:
                self.project.book_terms = new_book_data
                self.mark_dirty()
        reload_terms()
        if self.project is None or not any(p.status is not PageStatus.NEW for p in self.project.pages):
            self.statusBar().showMessage("Terim sözlüğü kaydedildi; sayfalar tarandıkça uygulanacak.")
            return
        worker = CorrectionWorker(self.project)
        worker.finished.connect(self._on_corrected, Qt.ConnectionType.QueuedConnection)
        self._start(worker, "Terim sözlüğü kitaba uygulanıyor…", determinate=False)

    @pyqtSlot(int)
    def _on_corrected(self, changed: int) -> None:
        if changed:
            self.mark_dirty()
            self.statusBar().showMessage(f"Terim sözlüğü kaydedildi ve uygulandı: {changed} satır düzeltildi.")
        else:
            self.statusBar().showMessage("Terim sözlüğü kaydedildi; kitapta düzeltilecek yer bulunmadı.")

    def _book_label(self) -> str:
        if self.project is None:
            return ""
        if self.project.metadata.title:
            return self.project.metadata.title
        return Path(self.project.pdf_path).name

    def _record_manual_corrections(
        self,
        edits: list[tuple[str, str, int, str]],
        *,
        log_path: Path | None = None,
        dismissed_path: Path | None = None,
    ) -> None:
        if not edits:
            return
        book = self._book_label()
        ts = now_iso()
        records = [
            CorrectionRecord(
                ocr_text=old,
                corrected_text=new,
                book=book,
                page=page_number,
                word_id=word_id,
                timestamp=ts,
            )
            for old, new, page_number, word_id in edits
            if old and new and old != new
        ]
        if not records:
            return
        try:
            append_corrections(records, path=log_path or corrections_log_path())
        except OSError:
            log.warning("Elle düzeltme kaydı yazılamadı", exc_info=True)
            return
        self._refresh_term_suggestion(log_path=log_path, dismissed_path=dismissed_path)

    def _refresh_term_suggestion(
        self,
        *,
        log_path: Path | None = None,
        dismissed_path: Path | None = None,
    ) -> None:
        try:
            global_terms = TermSet.load(active_terms_path())
        except (OSError, ValueError):
            global_terms = TermSet()
        if self.project is not None and self.project.book_terms:
            terms = merge_term_sets(TermSet.from_project_data(self.project.book_terms), global_terms)
        else:
            terms = global_terms
        all_records = load_corrections(log_path or corrections_log_path())
        dismissed = load_dismissed(dismissed_path or dismissed_suggestions_path())
        suggestions = find_term_suggestions(all_records, existing_terms=terms, dismissed=dismissed)
        if suggestions:
            self._show_term_suggestion(suggestions[0])
        else:
            self._clear_term_suggestion()

    def _show_term_suggestion(self, suggestion: TermSuggestion) -> None:
        self._active_suggestion = suggestion
        self.suggestion_label.setText(
            f"Sözlük önerisi: “{suggestion.wrong}” → “{suggestion.right}” ({suggestion.count}×, {suggestion.pages} sayfa)"
        )
        has_book = self.project is not None
        self.suggestion_global_check.setVisible(has_book)
        # Default to book dictionary (always unchecked for proper nouns or when a book is open)
        self.suggestion_global_check.setChecked(not has_book and not looks_like_proper_noun(suggestion.right))
        self.suggestion_bar.setVisible(True)

    def _clear_term_suggestion(self) -> None:
        self._active_suggestion = None
        self.suggestion_bar.setVisible(False)

    def _accept_term_suggestion(self) -> None:
        suggestion = self._active_suggestion
        if suggestion is None or self.busy:
            return
        add_to_global = self.project is None or self.suggestion_global_check.isChecked()
        if add_to_global:
            try:
                terms = TermSet.load(active_terms_path())
            except (OSError, ValueError):
                terms = TermSet()
            terms.add(suggestion.right, [suggestion.wrong])
            try:
                terms.save(user_terms_path())
            except OSError as exc:
                log.exception("Terim sözlüğü önerisi kaydedilemedi")
                self.error(user_message(exc))
                return
            reload_terms()
            scope_label = "Genel sözlüğe"
        else:
            assert self.project is not None
            book_terms = TermSet.from_project_data(self.project.book_terms)
            book_terms.add(suggestion.right, [suggestion.wrong])
            self.project.book_terms = book_terms.to_data()
            self.mark_dirty()
            scope_label = "Kitap sözlüğüne"
        self._clear_term_suggestion()
        if self.project is None or not any(p.status is not PageStatus.NEW for p in self.project.pages):
            self.statusBar().showMessage(f"{scope_label} eklendi: “{suggestion.wrong}” → “{suggestion.right}”")
            return
        worker = CorrectionWorker(self.project)
        worker.finished.connect(self._on_corrected, Qt.ConnectionType.QueuedConnection)
        self._start(worker, "Terim sözlüğü kitaba uygulanıyor…", determinate=False)

    def _dismiss_term_suggestion(self) -> None:
        suggestion = self._active_suggestion
        if suggestion is None:
            return
        try:
            dismiss_suggestion(suggestion.wrong, suggestion.right, path=dismissed_suggestions_path())
        except OSError:
            log.warning("Reddedilen öneri kaydedilemedi", exc_info=True)
        self._clear_term_suggestion()
        self._refresh_term_suggestion()

    def export_training_data(self) -> None:
        if self.project is None or self.busy:
            return
        pages = reviewed_pages(self.project)
        if not pages:
            QMessageBox.information(
                self,
                "Eğitim Verisi Dışa Aktar",
                "Gözden geçirildi (★) işaretli sayfa bulunamadı.\n\n"
                "Önce metnini doğruladığınız sayfaları İşlem › Gözden Geçirildi (Ctrl+R) ile işaretleyin.",
            )
            return
        pdf = self._pdf_path()
        if pdf is None or not pdf.is_file():
            self.error("Kaynak PDF dosyası bulunamadı.")
            return
        default_dir = str(self.project_file.parent) if self.project_file is not None else self.settings.last_dir
        default_name = f"{safe_filename(self.project.metadata.title or pdf.stem)}_egitim_verisi.zip"
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Eğitim Verisi Dışa Aktar",
            str(Path(default_dir) / default_name) if default_dir else default_name,
            "ZIP arşivi (*.zip)",
        )
        if not chosen:
            return
        output = Path(chosen)
        if output.suffix.lower() != ".zip":
            output = output.with_suffix(".zip")
        worker = ExportTrainingWorker(self.project, pdf, output)
        worker.progress.connect(self._on_training_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._on_training_exported, Qt.ConnectionType.QueuedConnection)
        self._start(worker, "Eğitim verisi hazırlanıyor…", determinate=True)

    @pyqtSlot(int, int)
    def _on_training_progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.statusBar().showMessage(f"Eğitim verisi dışa aktarılıyor: {done}/{total} sayfa")

    @pyqtSlot(object)
    def _on_training_exported(self, result: object) -> None:
        if result is None:
            self.statusBar().showMessage("Eğitim verisi dışa aktarımı iptal edildi.")
            return
        if not isinstance(result, TrainingExportResult):
            return
        self.statusBar().showMessage(
            f"Eğitim verisi kaydedildi: {result.page_count} sayfa, {result.line_count} satır → {result.path.name}"
        )
        if not self._closing:
            QMessageBox.information(
                self,
                "Eğitim Verisi Hazır",
                f"Eğitim verisi kaydedildi:\n{result.path}\n\n"
                f"{result.page_count} gözden geçirilmiş sayfa, {result.line_count} satır (.png + .gt.txt).\n"
                "PDF dosyası arşive eklenmedi.",
            )

    def edit_character_names(self) -> None:
        if self.project is None or self.busy:
            return
        project = self.project
        dialog = NamesDialog(
            project.character_names,
            self,
            extractor=lambda: extract_character_names(project, language_resources()[0], save=False),
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        previous = list(project.character_names)
        updated = dialog.names()
        project.character_names = updated
        if updated != previous:
            self.mark_dirty()
        if not updated or not any(p.status is not PageStatus.NEW for p in project.pages):
            self.statusBar().showMessage(
                f"Karakter adları kaydedildi ({len(updated)} ad); kitapta düzeltilecek kelime bulunmadı."
            )
            return
        suspicious_conf = min(DEFAULT_SUSPICIOUS_CONF, max(0.0, self.settings.low_conf - 1.0))
        worker = NameCorrectionWorker(project, suspicious_conf=suspicious_conf)
        worker.finished.connect(self._on_names_corrected, Qt.ConnectionType.QueuedConnection)
        self._start(worker, "Karakter adları kitaba uygulanıyor…", determinate=False)

    @pyqtSlot(int, int, int)
    def _on_names_corrected(self, name_count: int, pages_touched: int, total_corrected: int) -> None:
        if total_corrected > 0:
            self.mark_dirty()
            self.statusBar().showMessage(
                f"Karakter adları kaydedildi ({name_count} ad): "
                f"{pages_touched} sayfada {total_corrected} kelime düzeltildi ve şüpheli işaretlendi."
            )
        else:
            self.statusBar().showMessage(
                f"Karakter adları kaydedildi ({name_count} ad); kitapta düzeltilecek kelime bulunmadı."
            )

    def edit_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.view.low_conf = self.settings.low_conf
            self.simple_mode.text_editor.set_low_conf(self.settings.low_conf)
            self.view.refresh()

    def open_manual(self) -> bool:
        pdf = manual_pdf_path()
        if pdf is None:
            log.warning("Kullanım kılavuzu (KULLANIM.pdf) bulunamadı")
            self._show_manual_fallback(None)
            return False
        log.info("Kullanım kılavuzu açılıyor: %s", pdf)
        opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf)))
        if not opened:
            log.warning("Kullanım kılavuzu sistem görüntüleyicisiyle açılamadı: %s", pdf)
            self._show_manual_fallback(pdf)
        return opened

    def _show_manual_fallback(self, pdf: Path | None) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Kullanım Kılavuzu")
        box.setIcon(QMessageBox.Icon.Information)
        if pdf is not None:
            box.setText(
                "Kullanım kılavuzu otomatik açılamadı.\n\n"
                f"Dosya yolu:\n{pdf}\n\n"
                "Klasörü açıp dosyaya çift tıklayabilir veya kılavuzu GitHub üzerinden okuyabilirsiniz."
            )
        else:
            box.setText(
                "Kullanım kılavuzu (KULLANIM.pdf) bu kurulumda bulunamadı.\n\n"
                "Kılavuzu GitHub üzerinden okuyabilirsiniz."
            )
        folder_btn = box.addButton("Klasörü Aç", QMessageBox.ButtonRole.ActionRole) if pdf is not None else None
        github_btn = box.addButton("GitHub'da Oku (KULLANIM.md)", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Kapat", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if folder_btn is not None and clicked is folder_btn and pdf is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf.parent)))
        elif clicked is github_btn:
            QDesktopServices.openUrl(QUrl(MANUAL_GITHUB_URL))

    def show_help(self) -> None:
        QMessageBox.information(self, "Kullanım ipuçları", _HELP)

    def open_log_dir(self) -> None:
        log_dir().mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir())))

    def open_update_dialog(self) -> None:
        if self.busy:
            return
        dialog = UpdateDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.restart_requested:
            return
        self._finish_update_and_restart()

    def _finish_update_and_restart(self) -> None:
        if not self._confirm_discard():
            QMessageBox.information(
                self,
                "Güncelleme yüklendi",
                "Güncelleme kuruldu; uygulamayı bir sonraki açışınızda etkin olacak.",
            )
            return
        if restart_application():
            self.dirty = False
            self.close()
        else:
            QMessageBox.information(
                self,
                "Güncelleme yüklendi",
                "Güncelleme kuruldu ancak uygulama otomatik yeniden başlatılamadı. Lütfen kapatıp yeniden açın.",
            )

    def schedule_update_check(
        self,
        *,
        today: date | None = None,
        checker: Callable[[], RemoteRelease | None] | None = None,
    ) -> bool:
        """Check GitHub Releases in the background at most once per day when enabled."""
        if self._closing or not should_check_updates_today(self.settings, today=today):
            return False
        self.settings.last_update_check = (today or date.today()).isoformat()
        worker = UpdateCheckWorker(checker=checker)
        worker.available.connect(self._on_remote_update_available, Qt.ConnectionType.QueuedConnection)
        thread = start_job(worker, self)
        self._threads[thread] = worker
        thread.finished.connect(self._prune_threads, Qt.ConnectionType.QueuedConnection)
        return True

    @pyqtSlot(object)
    def _on_remote_update_available(self, release: object) -> None:
        if self._closing or not isinstance(release, RemoteRelease):
            return
        self._pending_update = release
        self.update_label.setText(f"Yeni sürüm: v{release.version}")
        if release.app_zip_url:
            self.update_action_btn.setText("Güncelle")
            self.update_action_btn.setToolTip(release.notes or f"v{release.version} sürümünü indir ve kur")
        else:
            self.update_action_btn.setText("İndirme Sayfası")
            self.update_action_btn.setToolTip("Bu sürüm için yeni kurulum programı gerekiyor")
        self.update_bar.setVisible(True)
        log.info("Yeni sürüm bildirimi durum çubuğunda gösterildi: v%s", release.version)

    def _dismiss_pending_update(self) -> None:
        self._pending_update = None
        self.update_bar.setVisible(False)

    def _accept_pending_update(self) -> None:
        release = self._pending_update
        if release is None or self.busy:
            return
        self._dismiss_pending_update()
        if release.app_zip_url:
            self._start_remote_update_download(release)
        elif release.full_download_url:
            QDesktopServices.openUrl(QUrl(release.full_download_url))

    def _start_remote_update_download(self, release: RemoteRelease) -> None:
        if self.busy:
            return
        worker = UpdateDownloadWorker(release)
        worker.installed.connect(self._on_remote_update_installed, Qt.ConnectionType.QueuedConnection)
        worker.runtime_mismatch.connect(self._on_remote_runtime_mismatch, Qt.ConnectionType.QueuedConnection)
        self._start(worker, f"Güncelleme indiriliyor ve doğrulanıyor (v{release.version})…", determinate=False)

    @pyqtSlot(object)
    def _on_remote_update_installed(self, _result: object) -> None:
        if not self._closing:
            QTimer.singleShot(0, self._finish_update_and_restart)

    @pyqtSlot(str, str)
    def _on_remote_runtime_mismatch(self, message: str, download_url: str) -> None:
        if self._closing:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Tam kurulum paketi gerekli")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"Bu güncelleme için yeni kurulum programı gerekiyor.\n\n{message}")
        open_btn = box.addButton("İndirme Sayfasını Aç", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        localize_message_box(box)
        box.exec()
        if box.clickedButton() is open_btn and download_url:
            QDesktopServices.openUrl(QUrl(download_url))

    def report_bug(self) -> None:
        pixmap_item = getattr(self.view, "_pixmap_item", None)
        page_image = pixmap_item.pixmap() if pixmap_item is not None else None
        initial_dir = Path(self.settings.last_dir) if self.settings.last_dir else None
        dialog = BugReportDialog(
            project=self.project,
            active_page=self.current,
            page_image=page_image,
            initial_dir=initial_dir,
            install_id=self.settings.install_id,
            parent=self,
        )
        dialog.exec()
        if dialog.pending_upload is not None:
            zip_path, summary = dialog.pending_upload
            self._start_telemetry_send(zip_path, summary)

    def _start_telemetry_send(self, zip_path: Path, summary: ReportSummary) -> None:
        worker = TelemetrySendWorker(zip_path, summary)
        worker.completed.connect(self._on_telemetry_sent, Qt.ConnectionType.QueuedConnection)
        thread = start_job(worker, self)
        self._threads[thread] = worker
        thread.finished.connect(self._prune_threads, Qt.ConnectionType.QueuedConnection)
        self.statusBar().showMessage("Rapor arka planda gönderiliyor…")

    @pyqtSlot(bool, bool, str)
    def _on_telemetry_sent(self, sent: bool, queued: bool, detail: str) -> None:
        if self._closing:
            return
        if sent:
            self.statusBar().showMessage("Rapor başarıyla gönderildi. Teşekkürler!")
        elif queued:
            self.statusBar().showMessage("İnternet bağlantısı yok; rapor sıraya alındı ve sonra tekrar gönderilecek.")
        else:
            log.info("Rapor gönderilemedi: %s", detail)

    def run_startup_telemetry(
        self,
        *,
        logs_dir: Path | None = None,
        app_dir: Path | None = None,
    ) -> None:
        """Startup prompt sequence: launch fallback → (real) crash → consent → welcome (at most 2 modals),
        followed by background queue and weekly correction flush."""
        if self._closing:
            return
        modals_shown = 0

        fallback = read_pending_launch_fallback(
            app_dir=app_dir,
            logs_dir=logs_dir,
            seen_versions=self.settings.notified_broken_versions,
        )
        if fallback is not None:
            mark_launch_fallback_notified(app_dir=app_dir)
            self.settings.add_notified_broken_version(fallback.failed_version)
            modals_shown += 1
            box = QMessageBox(self)
            box.setWindowTitle("Güncelleme açılamadı")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(
                f"Güncelleme ({fallback.failed_version}) açılamadı, önceki sürüm kullanılıyor. "
                "Lütfen geliştiriciye bildirin."
            )
            ok_btn = box.addButton("Tamam", QMessageBox.ButtonRole.AcceptRole)
            report_btn = box.addButton("Hata Bildir…", QMessageBox.ButtonRole.ActionRole)
            box.setDefaultButton(ok_btn)
            box.exec()
            if box.clickedButton() is report_btn:
                self.report_bug()

        sig = crash_signature(logs_dir)
        if sig and sig != self.settings.last_crash_sig:
            self.settings.last_crash_sig = sig
            if load_telemetry_config() is not None and modals_shown < MAX_STARTUP_MODALS:
                modals_shown += 1
                box = QMessageBox(self)
                box.setWindowTitle("Önceki oturumda çökme algılandı")
                box.setIcon(QMessageBox.Icon.Question)
                box.setText(
                    "EPUBArchiver son kullanımda beklenmedik şekilde kapandı.\n\n"
                    "Kişisel yolları maskelenmiş çökme günlüğü geliştiriciye gönderilsin mi?"
                )
                yes_btn = box.addButton("Evet, Gönder", QMessageBox.ButtonRole.YesRole)
                no_btn = box.addButton("Hayır", QMessageBox.ButtonRole.NoRole)
                box.setDefaultButton(no_btn)
                box.exec()
                if box.clickedButton() is yes_btn:
                    import tempfile

                    tmp_dir = Path(tempfile.mkdtemp(prefix="epubarchiver_crash_"))
                    zip_path = tmp_dir / "cokme_raporu.zip"
                    try:
                        build_crash_report_zip(zip_path, logs_dir=logs_dir)
                        summary = ReportSummary(
                            report_type="çökme",
                            install_id=self.settings.install_id,
                            pdf_kind="yok",
                            issue_type="Çökme / donma",
                            description="Otomatik çökme raporu (crash.log)",
                        )
                        self._start_telemetry_send(zip_path, summary)
                    except OSError:
                        log.warning("Çökme raporu paketi oluşturulamadı", exc_info=True)
            clear_pending_crash(logs_dir)

        if not self.settings.telemetry_consent_asked and modals_shown < MAX_STARTUP_MODALS:
            modals_shown += 1
            dlg = TelemetryConsentDialog(self)
            dlg.exec()
            self.settings.telemetry_consent = dlg.consent_granted
            self.settings.telemetry_consent_asked = True

        if not self.settings.welcome_shown and modals_shown < MAX_STARTUP_MODALS:
            modals_shown += 1
            welcome = WelcomeDialog(on_open_manual=self.open_manual, parent=self)
            welcome.exec()
            if welcome.dont_show_again:
                self.settings.welcome_shown = True

        if not self.settings.telemetry_consent:
            return
        worker = TelemetryMaintenanceWorker(
            consent_granted=True,
            install_id=self.settings.install_id,
            last_corrections_sent=self.settings.last_corrections_sent,
            last_corrections_lines=self.settings.last_corrections_lines,
        )
        worker.completed.connect(self._on_telemetry_maintenance, Qt.ConnectionType.QueuedConnection)
        thread = start_job(worker, self)
        self._threads[thread] = worker
        thread.finished.connect(self._prune_threads, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot(int, int, str, int)
    def _on_telemetry_maintenance(self, flushed: int, _remaining: int, sent_iso: str, sent_lines: int) -> None:
        if sent_iso:
            self.settings.last_corrections_sent = sent_iso
            self.settings.last_corrections_lines = sent_lines
        if flushed and not self._closing:
            self.statusBar().showMessage(f"Sırada bekleyen {flushed} rapor gönderildi.", 5000)

    def _start(self, job: Job, message: str, determinate: bool) -> None:
        self.job = job
        job.failed.connect(self._on_job_failed, Qt.ConnectionType.QueuedConnection)
        job.done.connect(self._on_job_done, Qt.ConnectionType.QueuedConnection)
        self.progress.setRange(0, 0 if not determinate else 1)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.cancel_button.setVisible(isinstance(job, (BulkWorker, StyleScanWorker, ExportTrainingWorker)))
        self.cancel_button.setEnabled(True)
        self.statusBar().showMessage(message)
        self._update_actions()
        thread = start_job(job, self)
        self.job_thread = thread
        self._threads[thread] = job
        thread.finished.connect(self._prune_threads, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot()
    def _prune_threads(self) -> None:
        self._threads = {t: j for t, j in self._threads.items() if _thread_running(t)}

    def scan(self, numbers: list[int] | None, rescan: bool) -> None:
        if self.project is None or self.project_file is None or self.busy:
            return
        if numbers is not None and not numbers:
            return
        worker = BulkWorker(self.project, self.project_file, numbers, rescan, self.settings.workers)
        worker.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._on_scan_finished, Qt.ConnectionType.QueuedConnection)
        self._start(worker, "Taranıyor…", determinate=True)
        total = len(numbers) if numbers is not None else len(self.refs)
        scanned = 0 if rescan else sum(1 for p in self.project.pages if p.status is not PageStatus.NEW)
        pending_count = total if (numbers is not None or rescan) else max(0, total - scanned)
        self.simple_mode.set_scan_running(0, pending_count, "Tarama başlatılıyor…")

    @pyqtSlot(int, int, int)
    def _on_progress(self, done: int, total: int, number: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(f"{done}/{total}")
        self.statusBar().showMessage(f"Taranıyor: {done}/{total} (sayfa {number})")
        self.failed.discard(number)
        self._refresh_item(number, mark_override=_STATUS_MARKS[PageStatus.PROCESSED])
        self.simple_mode.set_scan_running(done, total, f"Sayfalar taranıyor: {done} / {total}")

    @pyqtSlot(int, list, bool, bool)
    def _on_scan_finished(self, scanned: int, failed: list[int], cancelled: bool, saved: bool) -> None:
        if saved:
            self.dirty = False
        self.failed.update(failed)
        for number in failed:
            self._refresh_item(number)
        if cancelled:
            self._export_after_scan = None
            self._auto_analyze_after_scan = False
            self._auto_style_scan_after_analyze = False
            self.statusBar().showMessage(f"İptal edildi; {scanned} sayfa tarandı ve kaydedildi.")
        elif scanned == 0 and not failed:
            self.statusBar().showMessage("Taranacak sayfa yoktu: taranmış sayfalar yalnız yeniden taramada, ★ gözden geçirilmişler hiç taranmaz.")
        else:
            self.statusBar().showMessage(f"{scanned} sayfa tarandı.")
            if self._export_after_scan is None:
                self._auto_analyze_after_scan = True
                self._auto_style_scan_after_analyze = self.settings.auto_style_scan
                self._last_scanned = scanned
        if failed and not self._closing:
            self.error(failed_pages_message(failed, exported=False), "Bazı sayfalar taranamadı")

    @pyqtSlot(str)
    def _on_job_failed(self, message: str) -> None:
        self._export_after_scan = None
        self._auto_scan_after_open = False
        self._auto_analyze_after_scan = False
        self._auto_style_scan_after_analyze = False
        self._review_after_style_scan = None
        self._last_scanned = 0
        if isinstance(self.job, SaveWorker) and self.job.quiet:
            self.statusBar().showMessage(f"Otomatik kayıt başarısız: {message}")
            return
        if self.project is not None and isinstance(
            self.job,
            (BulkWorker, AnalyzeWorker, CorrectionWorker, NameCorrectionWorker, ExportWorker, StyleScanWorker),
        ):
            self.mark_dirty()
        if not self._closing:
            self.error(message)

    @pyqtSlot()
    def _on_job_done(self) -> None:
        finished_job = self.job
        self.job = None
        self.job_thread = None
        self.progress.setVisible(False)
        self.cancel_button.setVisible(False)
        self._update_title()
        self._update_actions()
        if self.current is not None:
            if isinstance(finished_job, BulkWorker):
                self.show_page(self.current)
            elif isinstance(finished_job, (AnalyzeWorker, CorrectionWorker, NameCorrectionWorker, ExportWorker, StyleScanWorker)):
                self._refresh_current()
        if self._closing:
            self._export_after_scan = None
            self._auto_scan_after_open = False
            self._auto_analyze_after_scan = False
            self._review_after_style_scan = None
            self._pending_corrupt_pdf = None
            return
        corrupt_pdf, self._pending_corrupt_pdf = self._pending_corrupt_pdf, None
        if corrupt_pdf is not None:
            self._auto_scan_after_open = False
            pdf_path, proj_path, reason = corrupt_pdf
            if self._ask_recreate_corrupt_project(proj_path, reason):
                try:
                    project_store.backup_corrupt_project(proj_path)
                except OSError as exc:
                    self.error(user_message(exc))
                    return
                self.open_pdf_async(pdf_path)
            return
        if self._auto_scan_after_open and isinstance(finished_job, OpenPdfWorker):
            self._auto_scan_after_open = False
            if self.project is not None and self.project_file is not None and self.is_simple_mode:
                self.scan(None, False)
                return
        pending, self._export_after_scan = self._export_after_scan, None
        if pending is not None:
            self._run_export(*pending)
            return
        pending_styles, self._review_after_style_scan = self._review_after_style_scan, None
        if pending_styles is not None:
            self._open_style_review(pending_styles)
            return
        if self._auto_analyze_after_scan:
            self._auto_analyze_after_scan = False
            if self.project is not None and self.project_file is not None:
                self.simple_mode.set_scan_running(0, 0, "Bölüm başlıkları bulunuyor…")
                self._start_analyze(silent=True)
            return
        if self._auto_style_scan_after_analyze and isinstance(finished_job, AnalyzeWorker):
            self._auto_style_scan_after_analyze = False
            if self.project is not None and any(
                p.status is not PageStatus.NEW and p.source_kind is SourceKind.SCANNED
                for p in self.project.pages
            ):
                self.simple_mode.set_scan_running(0, 0, "İtalik ve kalın yazılar taranıyor…")
                self.scan_styles(open_review=False)
                return
        if isinstance(finished_job, (BulkWorker, AnalyzeWorker, StyleScanWorker)) and self.project is not None:
            total = len(self.refs)
            scanned = sum(1 for p in self.project.pages if p.status is not PageStatus.NEW)
            next_step = "review" if (scanned >= total and total > 0) else None
            self._sync_simple_mode(open_step=next_step)
        elif isinstance(finished_job, (OpenPdfWorker, OpenProjectWorker)) and self.project is not None:
            self._sync_simple_mode()
        elif isinstance(finished_job, ExportWorker):
            self.simple_mode.set_export_busy(False)

    def cancel_job(self) -> None:
        if isinstance(self.job, (BulkWorker, StyleScanWorker, ExportTrainingWorker)):
            self.job.cancel()
            self.cancel_button.setEnabled(False)
            self.statusBar().showMessage("İptal ediliyor; süren işlem bitince durulacak…")

    def scan_styles(self, *, overwrite_decided: bool = False, open_review: bool = True) -> None:
        if self.project is None or self.busy:
            return
        if not any(p.status is not PageStatus.NEW for p in self.project.pages):
            self.error("Önce sayfaları tarayın.", "Taranmış sayfa yok")
            return
        self._style_scan_open_review = open_review
        log.info("Stil taraması başladı (otomatik=%s)", not open_review)
        worker = StyleScanWorker(
            self.project,
            overwrite_decided=overwrite_decided,
            auto_approve=self.settings.auto_approve_styles,
        )
        worker.progress.connect(self._on_style_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._on_style_scan_finished, Qt.ConnectionType.QueuedConnection)
        self._start(worker, "Stiller taranıyor…", determinate=True)

    @pyqtSlot(int, int, int)
    def _on_style_progress(self, done: int, total: int, number: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(f"{done}/{total}")
        self.statusBar().showMessage(f"Stiller taranıyor: {done}/{total} (sayfa {number})")
        self.simple_mode.set_scan_running(done, total, f"İtalik ve kalın yazılar taranıyor: {done} / {total}")

    @pyqtSlot(list, bool)
    def _on_style_scan_finished(self, boxes: list, cancelled: bool) -> None:
        if boxes:
            self.mark_dirty()
        pending = [b for b in boxes if getattr(b, "status", StyleStatus.PENDING) is StyleStatus.PENDING]
        if cancelled:
            self._review_after_style_scan = None
            log.info("Stil taraması iptal edildi (%d bekleyen öbek)", len(pending))
            self.statusBar().showMessage(f"Stil taraması iptal edildi ({len(pending)} bekleyen öbek bulundu).")
            self._update_style_badge()
            return
        self._style_scanned = True
        log.info("Stil taraması tamamlandı: %d bekleyen öbek", len(pending))
        self._review_after_style_scan = pending if self._style_scan_open_review else None
        self._update_style_badge()
        if pending and not self._style_scan_open_review:
            self.statusBar().showMessage(
                f"Stil taraması tamamlandı: {len(pending)} italik/kalın onay bekliyor — araç çubuğundaki “Stilleri İncele” düğmesine tıklayın."
            )
        else:
            self.statusBar().showMessage(f"Stil taraması tamamlandı: {len(pending)} bekleyen öbek bulundu.")

    def review_styles(self) -> None:
        if self.project is None or self.busy:
            return
        boxes = collect_pending_style_boxes(self.project)
        self._open_style_review(boxes)

    def _open_style_review(self, boxes: list) -> None:
        if self.project is None:
            return
        if not boxes:
            QMessageBox.information(self, "Stil inceleme", "Onay bekleyen italik veya kalın metin öbeği bulunmadı.")
            self.statusBar().showMessage("Onay bekleyen stil öbeği yok.")
            return
        self.simple_mode.stepper.setVisible(self.is_simple_mode)
        self.central_stack.setCurrentWidget(self.simple_mode)
        self.simple_mode.open_editor_for_styles()
        self.statusBar().showMessage(
            f"{len(boxes)} bekleyen stil öbeği metin düzenleyicide açıldı (Ctrl+Enter onayla, Ctrl+Del reddet, F4 sonraki)."
        )

    def review_styles_classic(self) -> None:
        if self.project is None or self.busy:
            return
        boxes = collect_pending_style_boxes(self.project)
        self._open_classic_style_review(boxes)

    def _open_classic_style_review(self, boxes: list) -> None:
        if self.project is None:
            return
        if not boxes:
            QMessageBox.information(self, "Stil inceleme", "Onay bekleyen italik veya kalın metin öbeği bulunmadı.")
            self.statusBar().showMessage("Onay bekleyen stil öbeği yok.")
            return
        before: dict[tuple[int, str], tuple[object, StyleStatus]] = {}
        for box in boxes:
            page = self.project.page_by_number(box.page_number)
            if page is None:
                continue
            for wid in box.word_ids:
                word = page.word_by_id(wid)
                if word is not None:
                    before[(box.page_number, wid)] = (word.style, word.style_status)
        dialog = StyleReviewDialog(self.project, boxes, refs=self.refs, parent=self)
        dialog.exec()
        if dialog.modified:
            changes: list[StyleChange] = []
            for (pnum, wid), (old_st, old_stat) in before.items():
                page = self.project.page_by_number(pnum)
                word = page.word_by_id(wid) if page is not None else None
                if word is not None and (word.style is not old_st or word.style_status is not old_stat):
                    changes.append(StyleChange(pnum, wid, old_st, old_stat, word.style, word.style_status))  # type: ignore[arg-type]
            if changes:
                self.undo_stack.push(
                    StyleDecisionCommand(
                        self.project,
                        changes,
                        description=f"Stil inceleme ({len(changes)} kelime)",
                        already_applied=True,
                        on_change=self._on_undo_change,
                    )
                )
            else:
                self.mark_dirty()
                self._refresh_current()
        self._update_style_badge()
        if self.project is not None:
            title = self.project.metadata.title or Path(self.project.pdf_path).stem
            self.simple_mode.update_review_cards(title, self._compute_review_stats())
            self._update_recent_summary()
        self.statusBar().showMessage(
            f"Stil incelemesi: {dialog.approved_count} onaylandı, {dialog.rejected_count} reddedildi, {dialog.skipped_count} atlandı."
        )

    def _start_analyze(self, silent: bool = False) -> None:
        if self.project is None or self.project_file is None or self.busy:
            return
        worker = AnalyzeWorker(self.project, self.project_file, silent=silent)
        worker.finished.connect(self._on_analyzed, Qt.ConnectionType.QueuedConnection)
        self._start(worker, "Bölümler aranıyor…", determinate=False)

    def analyze(self) -> None:
        if self.project is None or self.project_file is None or self.busy:
            return
        if not any(p.status is not PageStatus.NEW for p in self.project.pages):
            self.error("Önce sayfaları tarayın.", "Taranmış sayfa yok")
            return
        self._start_analyze(silent=False)

    @pyqtSlot(str, bool, object)
    def _on_analyzed(self, report: str, silent: bool, toc_comparison: object = None) -> None:
        self.dirty = False
        self._toc_comparison = toc_comparison if isinstance(toc_comparison, TocComparison) else None
        self._refresh_safe_word_filter()
        self._fill_chapters()
        assert self.project is not None
        count = len(self.project.chapters)
        toc_warn = self._toc_comparison.warning if self._toc_comparison is not None else None
        warn_suffix = f" · ⚠ {toc_warn}" if toc_warn else ""
        if silent:
            scanned, self._last_scanned = self._last_scanned, 0
            prefix = f"{scanned} sayfa tarandı · " if scanned else ""
            self.statusBar().showMessage(f"{prefix}{count} bölüm bulundu.{warn_suffix}")
        else:
            self.statusBar().showMessage(f"{count} bölüm bulundu.{warn_suffix}")
            if not self._closing:
                summary = f"{count} bölüm bulundu."
                if toc_warn:
                    summary += f"\n\n⚠ {toc_warn}."
                self._show_report("Bölümler", summary, report)

    def _show_report(self, title: str, text: str, report: str, folder: Path | None = None) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setDetailedText(report)
        box.setIcon(QMessageBox.Icon.Information)
        open_button = box.addButton("Klasörü Aç", QMessageBox.ButtonRole.ActionRole) if folder else None
        box.addButton(QMessageBox.StandardButton.Ok)
        localize_message_box(box)
        box.exec()
        if open_button is not None and box.clickedButton() is open_button and folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _confirm_styles_before_export(self) -> bool:
        if self.project is None:
            return False
        pending_styles = collect_pending_style_boxes(self.project)
        has_scanned = any(
            p.status is not PageStatus.NEW and p.source_kind is SourceKind.SCANNED
            for p in self.project.pages
        )
        any_style_decision = any(
            w.style_status is not StyleStatus.NONE
            for p in self.project.pages
            if p.status is not PageStatus.NEW and p.source_kind is SourceKind.SCANNED
            for ln in p.lines
            for w in ln.words
        )
        if pending_styles:
            box = QMessageBox(self)
            box.setWindowTitle("Onay bekleyen stiller")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(
                f"Kitapta {len(pending_styles)} italik/kalın onay bekliyor.\n\n"
                "Onaylanmayan stiller EPUB'a düz metin olarak yazılır."
            )
            review_btn = box.addButton("Şimdi İncele", QMessageBox.ButtonRole.AcceptRole)
            export_anyway = box.addButton("İncelemeden Aktar", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("Vazgeç", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(review_btn)
            box.exec()
            if box.clickedButton() is review_btn:
                self._open_style_review(pending_styles)
                return False
            if box.clickedButton() is not export_anyway:
                return False
        elif has_scanned and not self._style_scanned and not any_style_decision:
            box = QMessageBox(self)
            box.setWindowTitle("Stil taraması yapılmadı")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(
                "Taranmış sayfalarda henüz italik/kalın stil taraması yapılmadı.\n\n"
                "Stiller taranıp onaylanmadan EPUB'a aktarılmaz. Önce stil taraması yapılsın mı?"
            )
            scan_btn = box.addButton("Stilleri Tara", QMessageBox.ButtonRole.AcceptRole)
            export_anyway = box.addButton("İncelemeden Aktar", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("Vazgeç", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(scan_btn)
            box.exec()
            if box.clickedButton() is scan_btn:
                self.scan_styles(open_review=True)
                return False
            if box.clickedButton() is not export_anyway:
                return False
        return True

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
            localize_message_box(box)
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
        if not self._confirm_styles_before_export():
            return
        self._run_export(output, cover)

    def _run_export(self, output: Path, cover: int | None) -> None:
        if self.project is None or self.project_file is None:
            return
        log.info("EPUB dışa aktarma başladı: %s", output)
        worker = ExportWorker(self.project, self.project_file, output, cover)
        worker.finished.connect(self._on_exported, Qt.ConnectionType.QueuedConnection)
        self._start(worker, "EPUB hazırlanıyor…", determinate=False)

    @pyqtSlot(str, str)
    def _on_exported(self, path: str, report: str) -> None:
        log.info("EPUB kaydedildi: %s", path)
        self.dirty = False
        self._fill_chapters()
        assert self.project is not None
        self.statusBar().showMessage(f"EPUB kaydedildi: {path}")
        self._update_recent_summary(step="export")
        if self.is_simple_mode:
            self.simple_mode.show_export_done(Path(path))
            return
        text = f"EPUB kaydedildi:\n{path}\n\n{len(self.project.chapters)} bölüm."
        if self.failed:
            text += "\n\n" + failed_pages_message(sorted(self.failed))
        if not self._closing:
            self._show_report("EPUB hazır", text, report, Path(path).parent)

    def _wait_until_idle(self, timeout_ms: int = CLOSE_WAIT_MS) -> bool:
        """Run the event loop until the job reports ``done`` or ``timeout_ms`` elapses."""
        if not self.busy:
            return True
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(50)
        timer.timeout.connect(lambda: loop.quit() if not self.busy else None)
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        timer.start()
        deadline.start(timeout_ms)
        loop.exec()
        timer.stop()
        deadline.stop()
        return not self.busy

    def _stop_threads(self, timeout_ms: int = THREAD_WAIT_MS) -> None:
        for thread, job in list(self._threads.items()):
            if not _thread_running(thread):
                continue
            try:
                thread.finished.disconnect(self._prune_threads)
            except (TypeError, RuntimeError):
                pass
            try:
                thread.quit()
                if not thread.wait(timeout_ms):
                    log.warning("Arka plan iş parçacığı %d ms içinde bitmedi; kapatılıyor", timeout_ms)
                    abandon_thread(thread, job)
            except RuntimeError:
                pass
        self._threads.clear()

    def restore_last(self) -> None:
        if self.is_simple_mode:
            self._refresh_start_screen()
            self.central_stack.setCurrentWidget(self.start_screen)
            return
        last = self.settings.last_project
        if last and Path(last).is_file():
            self.open_project_async(Path(last))

    def closeEvent(self, event: QCloseEvent | None) -> None:
        if event is None:
            return
        self.simple_mode.text_editor.commit_pending_edits()
        self._update_recent_summary()
        timed_out = False
        if self.busy:
            answer = QMessageBox.question(self, "İş sürüyor", "Bir işlem sürüyor. Durdurup çıkılsın mı? Taranan sayfalar kaydedilir.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._closing = True
            self.cancel_job()
            self._export_after_scan = None
            self._auto_scan_after_open = False
            self._auto_analyze_after_scan = False
            self._review_after_style_scan = None
            self.statusBar().showMessage("Süren iş durduruluyor…")
            self.setEnabled(False)
            finished = self._wait_until_idle(CLOSE_WAIT_MS)
            self.setEnabled(True)
            if not finished and self.job is not None:
                timed_out = True
                log.warning("İş %d ms içinde bitmedi; pencere kapatılıyor", CLOSE_WAIT_MS)
                try:
                    self.job.disconnect(self)
                except (TypeError, RuntimeError):
                    pass
                self.job = None
                self.job_thread = None
        if not timed_out and not self._confirm_discard():
            self._closing = False
            event.ignore()
            return
        self._closing = True
        self.settings.geometry = self.saveGeometry()
        if self.settings.ui_mode == "advanced":
            self.settings.window_state = self.saveState()
        if self.loader is not None:
            self.loader.stop(THREAD_WAIT_MS)
            self.loader = None
        if self.find_dialog is not None:
            self.find_dialog.close()
        self._stop_threads(THREAD_WAIT_MS)
        event.accept()


def open_path(window: MainWindow, path: Path) -> None:
    if path.name.lower().endswith(PROJECT_SUFFIX):
        window.open_project_async(path)
    elif path.suffix.lower() == ".pdf":
        window.open_pdf_async(path)
    else:
        window.error(f"Açılamayan dosya türü: {path.name}")


def should_check_updates_today(settings: AppSettings, today: date | None = None) -> bool:
    if not settings.auto_update_check:
        return False
    stamp = (today or date.today()).isoformat()
    return settings.last_update_check != stamp


__all__ = ["MainWindow", "open_path", "page_number_of_line", "should_check_updates_today"]
