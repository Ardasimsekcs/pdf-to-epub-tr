from __future__ import annotations

from html import escape
import logging
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QUrl
from PyQt6.QtGui import QDesktopServices, QImage, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import epubarchiver
from ..bug_report import BugReportResult, create_bug_report, default_report_filename
from ..models import Project
from ..paths import log_dir
from ..telemetry import ISSUE_TYPES, ReportSummary, detect_pdf_kind, load_telemetry_config
from .i18n import localize_message_box
from ..text_flow import find_toc_pages

log = logging.getLogger(__name__)


def _default_save_dir(initial_dir: Path | None) -> Path:
    if initial_dir is not None and initial_dir.is_dir():
        return initial_dir
    desktop = Path.home() / "Desktop"
    return desktop if desktop.is_dir() else Path.home()


def _png_bytes(image: QImage | QPixmap | None) -> bytes | None:
    if image is None or image.isNull():
        return None
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    return bytes(buf.data()) if image.save(buf, "PNG") else None


class BugReportDialog(QDialog):
    """Collects user notes and saves a diagnostic ``.zip`` without ever attaching the PDF."""

    def __init__(
        self,
        *,
        project: Project | None = None,
        active_page: int | None = None,
        page_image: QImage | QPixmap | None = None,
        logs_dir: Path | None = None,
        cache_dir: Path | None = None,
        initial_dir: Path | None = None,
        install_id: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Hata Bildir")
        self.resize(580, 520)
        self._project = project
        self._active_page = active_page
        self._page_image = page_image
        self._logs_dir = logs_dir
        self._cache_dir = cache_dir
        self._initial_dir = initial_dir
        self._install_id = install_id
        self.saved_result: BugReportResult | None = None
        self.pending_upload: tuple[Path, ReportSummary] | None = None

        intro = QLabel(
            "Karşılaştığınız sorunu aşağıya kısaca anlatın. Raporu doğrudan gönderebilir "
            "veya .zip dosyası olarak kaydedip elle paylaşabilirsiniz."
        )
        intro.setWordWrap(True)

        meta_form = QFormLayout()
        self.issue_type_combo = QComboBox()
        self.issue_type_combo.addItems(ISSUE_TYPES)
        self.publisher_edit = QLineEdit()
        self.publisher_edit.setPlaceholderText("İsteğe bağlı (örn: Martı, Pegasus, İthaki…)")
        meta_form.addRow("Sorun türü:", self.issue_type_combo)
        meta_form.addRow("Yayınevi:", self.publisher_edit)

        desc_label = QLabel("Hata açıklaması:")
        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText(
            "Ne yaparken hangi sorunla karşılaştınız? Örn: 42. sayfayı tararken program kapandı…"
        )
        self.description_edit.setMinimumHeight(130)

        self.summary_label = QLabel(self._build_summary_html())
        self.summary_label.setWordWrap(True)

        self.privacy_label = QLabel("<b>Gizlilik notu:</b> PDF dosyasının kendisi pakete eklenmez.")
        self.privacy_label.setWordWrap(True)

        self.include_image_check = QCheckBox("Mevcut sayfa ve komşu sayfaların görüntülerini ekle (önceki / mevcut / sonraki)")
        self.include_image_check.setChecked(True)
        if page_image is None and (project is None or active_page is None):
            self.include_image_check.setToolTip("Şu an açık bir sayfa görüntüsü yok; varsa pakete eklenir.")

        detected_toc = [p.number for p in find_toc_pages(project.pages)] if project is not None else []
        self.include_toc_check = QCheckBox("İçindekiler sayfasını da ekle (sayfa no):")
        self.include_toc_check.setChecked(bool(detected_toc))
        self.include_toc_check.setEnabled(project is not None and bool(project.pages))
        self.toc_pages_edit = QLineEdit(", ".join(str(n) for n in detected_toc))
        self.toc_pages_edit.setPlaceholderText("Örn: 3 veya 3, 4")
        self.toc_pages_edit.setMaximumWidth(140)
        self.toc_pages_edit.setEnabled(self.include_toc_check.isChecked())
        self.include_toc_check.toggled.connect(self.toc_pages_edit.setEnabled)

        toc_row = QHBoxLayout()
        toc_row.addWidget(self.include_toc_check)
        toc_row.addWidget(self.toc_pages_edit)
        toc_row.addStretch(1)

        self.send_button = QPushButton("Gönder")
        self.send_button.setDefault(True)
        self.send_button.clicked.connect(self._on_send_clicked)

        self.save_button = QPushButton("Rapor Paketi Kaydet…")
        self.save_button.clicked.connect(self._on_save_clicked)

        self.cancel_button = QPushButton("Vazgeç")
        self.cancel_button.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.send_button)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(meta_form)
        layout.addWidget(desc_label)
        layout.addWidget(self.description_edit, 1)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.privacy_label)
        layout.addWidget(self.include_image_check)
        layout.addLayout(toc_row)
        layout.addLayout(buttons)

    def _build_summary_html(self) -> str:
        log_root = self._logs_dir or log_dir()
        logs_found: list[str] = []
        if (log_root / "app.log").is_file():
            logs_found.append("app.log")
        if (log_root / "crash.log").is_file():
            logs_found.append("crash.log")
        logs_text = ", ".join(logs_found) if logs_found else "yok"

        pdf_name = (
            escape(Path(self._project.pdf_path.replace("\\", "/")).name)
            if (self._project and self._project.pdf_path)
            else "açık değil"
        )
        page_text = "yok"
        if self._active_page is not None:
            page_obj = self._project.page_by_number(self._active_page) if self._project else None
            if page_obj is not None:
                page_text = f"Sayfa {self._active_page} ({len(page_obj.lines)} satır, {page_obj.status.value})"
            else:
                page_text = f"Sayfa {self._active_page}"

        version = getattr(epubarchiver, "__version__", "0.0.0")
        return (
            "<b>Pakete eklenecek bilgiler:</b><br>"
            f"• Uygulama (v{version}), Windows, Python ve PyQt sürümleri<br>"
            f"• Açıklamanız (<code>aciklama.txt</code>)<br>"
            f"• Açık PDF adı (yalnız dosya adı): {pdf_name}<br>"
            f"• Aktif sayfa özeti: {page_text}<br>"
            f"• Günlük dosyaları ve son hata izi: {logs_text}<br>"
            "• İsteğe bağlı sayfa görüntüleri (mevcut, önceki/sonraki komşu ve içindekiler)"
        )

    def _selected_toc_pages(self) -> list[int]:
        if not self.include_toc_check.isChecked():
            return []
        nums: list[int] = []
        for token in self.toc_pages_edit.text().replace(";", ",").split(","):
            part = token.strip()
            if part.isdigit() and int(part) > 0:
                nums.append(int(part))
        return nums

    def save_report(
        self,
        target: Path,
        *,
        include_images_override: bool | None = None,
    ) -> BugReportResult:
        if not target.name.lower().endswith(".zip"):
            target = target.with_name(target.name + ".zip")
        inc_img = self.include_image_check.isChecked() if include_images_override is None else include_images_override
        toc_pages = self._selected_toc_pages() if inc_img else []
        result = create_bug_report(
            target,
            self.description_edit.toPlainText().strip(),
            project=self._project,
            active_page=self._active_page,
            page_image=_png_bytes(self._page_image),
            include_page_image=inc_img,
            include_neighbor_pages=inc_img,
            toc_pages=toc_pages,
            logs_dir=self._logs_dir,
            cache_dir=self._cache_dir,
        )
        self.saved_result = result
        return result

    def _on_send_clicked(self) -> None:
        if load_telemetry_config() is None:
            QMessageBox.information(
                self,
                "Gönderim yapılandırılmamış",
                "Otomatik rapor gönderimi bu kurulumda yapılandırılmamış.\n\n"
                "“Rapor Paketi Kaydet…” düğmesiyle .zip dosyasını kaydedip elle paylaşabilirsiniz.",
            )
            return
        include_images = self.include_image_check.isChecked() or bool(self._selected_toc_pages())
        if include_images:
            answer = QMessageBox.question(
                self,
                "Sayfa görüntüleri onayı",
                "Seçtiğiniz sayfa görüntüleri de rapora eklenip gönderilsin mi?\n\n"
                "“Hayır” derseniz yalnızca açıklamanız ve maskelenmiş günlükler gönderilir.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                return
            include_images = answer == QMessageBox.StandardButton.Yes

        import tempfile

        tmp_dir = Path(tempfile.mkdtemp(prefix="epubarchiver_send_"))
        target = tmp_dir / default_report_filename()
        try:
            self.save_report(target, include_images_override=include_images)
        except OSError as exc:
            log.exception("Gönderilecek hata raporu hazırlanamadı")
            QMessageBox.warning(self, "Hata raporu hazırlanamadı", f"Rapor paketi oluşturulamadı:\n{exc}")
            return

        summary = ReportSummary(
            report_type="hata",
            install_id=self._install_id,
            pdf_kind=detect_pdf_kind(self._project),
            publisher=self.publisher_edit.text().strip(),
            issue_type=self.issue_type_combo.currentText(),
            description=self.description_edit.toPlainText().strip(),
        )
        self.pending_upload = (target, summary)
        self.accept()

    def _on_save_clicked(self) -> None:
        start = _default_save_dir(self._initial_dir) / default_report_filename()
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Hata Raporu Paketini Kaydet",
            str(start),
            "ZIP Arşivi (*.zip)",
        )
        if not path:
            return
        try:
            result = self.save_report(Path(path))
        except OSError as exc:
            log.exception("Hata raporu paketi kaydedilemedi")
            QMessageBox.warning(self, "Hata raporu kaydedilemedi", f"Dosya yazılamadı:\n{exc}")
            return
        self._show_saved_dialog(result)
        self.accept()

    def _show_saved_dialog(self, result: BugReportResult) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Hata raporu hazır")
        box.setIcon(QMessageBox.Icon.Information)
        files_text = ", ".join(result.included_files)
        box.setText(
            f"Hata raporu paketi kaydedildi:\n{result.path}\n\n"
            f"Eklenen dosyalar: {files_text}"
        )
        open_button = box.addButton("Klasörü Aç", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        localize_message_box(box)
        box.exec()
        if box.clickedButton() is open_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.path.parent)))
