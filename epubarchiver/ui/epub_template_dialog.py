"""Advanced Mode dialog for editing custom EPUB chapter/part XHTML & CSS templates."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..epub_builder import CSS as DEFAULT_CSS
from ..epub_builder import section_xhtml
from ..epub_template import (
    PLACEHOLDERS,
    PRESET_CHOICES,
    EpubTemplate,
    export_template_file,
    get_preset,
    import_template_file,
    validate_template,
)
from ..models import Metadata, Project, Style
from ..text_flow import Block, Run, Section
from .i18n import localize_button_box


def _sample_sections(project: Project | None) -> list[tuple[str, Section, str]]:
    """Build lightweight preview sections: ``(label, Section, part_title)``."""
    samples: list[tuple[str, Section, str]] = []
    if project is not None and project.chapters:
        current_part = ""
        for ch in project.chapters[:30]:
            is_part = ch.level == 1 and "KISIM" in ch.title.upper()
            part_for_ch = "" if is_part else current_part
            if is_part:
                current_part = ch.title
            blocks: list[Block] = []
            # Grab first few body lines from the chapter's starting page for a quick preview
            start_page = next(
                (pg for pg in project.pages if any(ln.id == ch.start_line_id for ln in pg.lines)),
                None,
            )
            if start_page is not None:
                after = False
                collected: list[str] = []
                for ln in start_page.lines:
                    if ln.id == ch.start_line_id:
                        after = True
                        continue
                    if after and ln.words:
                        collected.append(ln.plain_text())
                        if len(collected) >= 6:
                            break
                if collected:
                    mid = max(1, len(collected) // 2)
                    blocks.append(Block("paragraph", [Run(" ".join(collected[:mid]))]))
                    if collected[mid:]:
                        blocks.append(Block("paragraph", [Run(" ".join(collected[mid:]))]))
            if not blocks:
                blocks = [
                    Block("paragraph", [Run("Karanlık koridorun ucunda soluk bir ışık belirdi. Adımlarını yavaşlattı.")]),
                    Block("gap"),
                    Block("paragraph", [Run("Ertesi sabah rüzgâr dinmişti; şehir yeni bir güne uyanıyordu.")]),
                ]
            title_lines = [[Run(part.strip())] for part in ch.title.split("—") if part.strip()] or [[Run(ch.title)]]
            sec = Section(title=ch.title, title_lines=title_lines, level=ch.level, blocks=blocks)
            samples.append((ch.title, sec, part_for_ch))
    if not samples:
        part_sec = Section(
            title="1. KISIM — BOYUNDURUK",
            title_lines=[[Run("1. KISIM")], [Run("BOYUNDURUK")]],
            level=1,
            blocks=[Block("paragraph", [Run("“Gökyüzü demirden, yer ise kızıldı.”", Style.ITALIC)])],
        )
        ch_sec = Section(
            title="3 — DEFNE",
            title_lines=[[Run("3")], [Run("DEFNE")]],
            level=2,
            blocks=[
                Block("paragraph", [Run("İlk paragraf burada başlar. Rüzgâr vadiden aşağı doğru uğulduyordu.")]),
                Block("gap"),
                Block("paragraph", [Run("Sahne geçişinden sonraki yeni paragraf girintisiz başlar.")]),
            ],
        )
        samples.append(("3 — DEFNE (örnek bölüm)", ch_sec, "1. KISIM — BOYUNDURUK"))
        samples.append(("1. KISIM — BOYUNDURUK (örnek kısım)", part_sec, ""))
    return samples


class EpubTemplateDialog(QDialog):
    def __init__(
        self,
        template: EpubTemplate,
        project: Project | None = None,
        *,
        is_default_for_new: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("EPUB Bölüm Şablonu (Gelişmiş)")
        self.resize(1040, 680)
        self._project = project
        self._metadata = project.metadata if project is not None else Metadata(title="Örnek Kitap", author="Örnek Yazar")
        self._scene_break_style = project.settings.scene_break_style if project is not None else "asterisks"
        self._samples = _sample_sections(project)
        self._preset_name = template.preset or "default"
        self._suppress_change = False

        root = QVBoxLayout(self)
        root.setSpacing(8)

        # Top bar: preset selector + import/export/reset
        top = QHBoxLayout()
        top.addWidget(QLabel("Hazır şablon:"))
        self.preset_combo = QComboBox()
        for key, label in PRESET_CHOICES:
            self.preset_combo.addItem(label, key)
        self.preset_combo.addItem("Özel", "custom")
        idx = self.preset_combo.findData(self._preset_name)
        self.preset_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        top.addWidget(self.preset_combo)

        self.import_btn = QPushButton("İçe Al…")
        self.import_btn.clicked.connect(self._import_file)
        self.export_btn = QPushButton("Dışa Aktar…")
        self.export_btn.clicked.connect(self._export_file)
        self.reset_btn = QPushButton("Varsayılana Sıfırla")
        self.reset_btn.clicked.connect(self._reset_default)
        top.addWidget(self.import_btn)
        top.addWidget(self.export_btn)
        top.addWidget(self.reset_btn)
        top.addStretch(1)
        root.addLayout(top)

        # Placeholder insertion row
        ph_row = QHBoxLayout()
        ph_row.addWidget(QLabel("Yer tutucu ekle:"))
        for token, tip in PLACEHOLDERS:
            btn = QPushButton(token)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _checked=False, t=token: self._insert_placeholder(t))
            ph_row.addWidget(btn)
        ph_row.addStretch(1)
        root.addLayout(ph_row)

        # Main splitter: left editors (tabs), right live preview
        splitter = QSplitter(Qt.Orientation.Horizontal)

        mono = QFont("Consolas", 10)
        mono.setStyleHint(QFont.StyleHint.Monospace)

        self.tabs = QTabWidget()
        self.xhtml_edit = QPlainTextEdit()
        self.xhtml_edit.setFont(mono)
        self.xhtml_edit.setPlaceholderText("Boş bırakılırsa varsayılan bölüm XHTML çıktısı kullanılır. Zorunlu: {{icerik}}")
        self.part_xhtml_edit = QPlainTextEdit()
        self.part_xhtml_edit.setFont(mono)
        self.part_xhtml_edit.setPlaceholderText("Boş bırakılırsa varsayılan kısım (level=1) çıktısı kullanılır.")
        self.css_edit = QPlainTextEdit()
        self.css_edit.setFont(mono)
        self.css_edit.setPlaceholderText("Boş bırakılırsa varsayılan EPUB CSS kullanılır.")

        self.tabs.addTab(self.xhtml_edit, "Bölüm XHTML")
        self.tabs.addTab(self.part_xhtml_edit, "Kısım XHTML")
        self.tabs.addTab(self.css_edit, "CSS")
        splitter.addWidget(self.tabs)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 0, 0, 0)
        prev_top = QHBoxLayout()
        prev_top.addWidget(QLabel("Canlı önizleme:"))
        self.section_combo = QComboBox()
        for label, _sec, _pt in self._samples:
            self.section_combo.addItem(label)
        self.section_combo.currentIndexChanged.connect(self._update_preview)
        prev_top.addWidget(self.section_combo, 1)
        rl.addLayout(prev_top)

        self.preview = QTextBrowser()
        self.preview.setOpenLinks(False)
        self.preview.setStyleSheet("background: #fbfaf6; color: #1f1f1f; border: 1px solid #555; border-radius: 4px;")
        rl.addWidget(self.preview, 1)

        disclaimer = QLabel("Önizleme yaklaşıktır; Kindle'da görünüm farklı olabilir.")
        disclaimer.setStyleSheet("color: #9a9aa6; font-size: 11px; font-style: italic;")
        rl.addWidget(disclaimer)

        splitter.addWidget(right)
        splitter.setSizes([540, 480])
        root.addWidget(splitter, 1)

        # Validation status label
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        # Bottom row: default-for-new checkbox + OK/Cancel
        bottom = QHBoxLayout()
        self.default_new_cb = QCheckBox("Bu şablonu yeni projelerde varsayılan yap")
        self.default_new_cb.setChecked(is_default_for_new)
        bottom.addWidget(self.default_new_cb)
        bottom.addStretch(1)
        self.buttons = localize_button_box(
            QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        bottom.addWidget(self.buttons)
        root.addLayout(bottom)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(150)
        self._preview_timer.timeout.connect(self._update_preview)

        self._load_template(template)
        for ed in (self.xhtml_edit, self.part_xhtml_edit, self.css_edit):
            ed.textChanged.connect(self._on_code_changed)
        self._update_preview()

    def _load_template(self, template: EpubTemplate) -> None:
        self._suppress_change = True
        try:
            self.xhtml_edit.setPlainText(template.xhtml)
            self.part_xhtml_edit.setPlainText(template.part_xhtml)
            self.css_edit.setPlainText(template.css)
            self._preset_name = template.preset or ("default" if template.is_default else "custom")
            idx = self.preset_combo.findData(self._preset_name)
            self.preset_combo.setCurrentIndex(idx if idx >= 0 else self.preset_combo.findData("custom"))
        finally:
            self._suppress_change = False

    def current_template(self) -> EpubTemplate:
        xhtml = self.xhtml_edit.toPlainText()
        part_xhtml = self.part_xhtml_edit.toPlainText()
        css = self.css_edit.toPlainText()
        preset = self._preset_name if (xhtml.strip() or part_xhtml.strip() or css.strip()) else "default"
        return EpubTemplate(xhtml=xhtml, part_xhtml=part_xhtml, css=css, preset=preset)

    @property
    def set_as_default_for_new(self) -> bool:
        return self.default_new_cb.isChecked()

    def _on_preset_selected(self, index: int) -> None:
        if self._suppress_change:
            return
        key = self.preset_combo.itemData(index)
        if not isinstance(key, str) or key == "custom":
            return
        self._load_template(get_preset(key))
        self._update_preview()

    def _on_code_changed(self) -> None:
        if self._suppress_change:
            return
        self._preset_name = "custom"
        custom_idx = self.preset_combo.findData("custom")
        if custom_idx >= 0 and self.preset_combo.currentIndex() != custom_idx:
            self._suppress_change = True
            self.preset_combo.setCurrentIndex(custom_idx)
            self._suppress_change = False
        self._preview_timer.start()

    def _insert_placeholder(self, token: str) -> None:
        cur_tab = self.tabs.currentWidget()
        target = self.part_xhtml_edit if cur_tab is self.part_xhtml_edit else self.xhtml_edit
        if cur_tab is self.css_edit:
            self.tabs.setCurrentWidget(self.xhtml_edit)
            target = self.xhtml_edit
        target.insertPlainText(token)
        target.setFocus()

    def _reset_default(self) -> None:
        self._load_template(get_preset("default"))
        self._update_preview()

    def _import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Şablon Dosyası Seç", "", "EPUB Şablonu (*.json);;Tüm dosyalar (*)")
        if not path:
            return
        try:
            tpl = import_template_file(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Şablon okunamadı", f"Dosya okunamadı:\n{exc}")
            return
        self._load_template(tpl)
        self._update_preview()

    def _export_file(self) -> None:
        tpl = self.current_template()
        errors = validate_template(tpl)
        if errors:
            QMessageBox.warning(self, "Şablon geçersiz", "\n".join(e.format() for e in errors))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Şablonu Dışa Aktar", "epub_sablon.json", "EPUB Şablonu (*.json)")
        if not path:
            return
        try:
            export_template_file(tpl, Path(path))
        except OSError as exc:
            QMessageBox.warning(self, "Kaydedilemedi", f"Şablon dosyası yazılamadı:\n{exc}")

    def _update_preview(self) -> None:
        tpl = self.current_template()
        errors = validate_template(tpl)
        if errors:
            self.status_label.setStyleSheet("color: #ff7b7b; font-size: 12px;")
            self.status_label.setText("Hata:\n" + "\n".join(e.format() for e in errors[:5]))
            return
        self.status_label.setStyleSheet("color: #7bd88f; font-size: 12px;")
        self.status_label.setText("Şablon geçerli (varsayılan çıktı kullanılacak)." if tpl.is_default else "Şablon geçerli.")

        idx = max(0, min(self.section_combo.currentIndex(), len(self._samples) - 1))
        _label, sec, part_title = self._samples[idx]
        xhtml = section_xhtml(
            sec,
            sec.title,
            scene_break_style=self._scene_break_style,
            template=None if tpl.is_default else tpl,
            metadata=self._metadata,
            part_title=part_title,
        )
        css_text = tpl.css if tpl.css.strip() else DEFAULT_CSS
        # Inline stylesheet for QTextBrowser rendering
        body_start = xhtml.find("<body>")
        body_end = xhtml.rfind("</body>")
        body_html = xhtml[body_start + 6 : body_end] if body_start >= 0 and body_end > body_start else xhtml
        preview_html = f"<html><head><style>{css_text}</style></head><body>{body_html}</body></html>"
        self.preview.setHtml(preview_html)

    def accept(self) -> None:
        tpl = self.current_template()
        errors = validate_template(tpl)
        if errors:
            self.status_label.setStyleSheet("color: #ff7b7b; font-size: 12px;")
            self.status_label.setText("Hata:\n" + "\n".join(e.format() for e in errors[:5]))
            QMessageBox.warning(
                self,
                "Şablon kaydedilemedi",
                "Şablonda düzeltilmesi gereken hatalar var:\n\n" + "\n".join(e.format() for e in errors[:8]),
            )
            return
        super().accept()
