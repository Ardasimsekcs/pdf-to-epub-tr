from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

_QUICKSTART_HTML = (
    "<h3>EPUBArchiver'a Hoş Geldiniz</h3>"
    "<p>Taranmış Türkçe roman PDF'lerini birkaç adımda Kindle ve telefon uyumlu EPUB'a dönüştürebilirsiniz:</p>"
    "<ol>"
    "<li><b>PDF Aç:</b> Araç çubuğundan <i>PDF Aç</i> ile kitabınızı seçin.</li>"
    "<li><b>Tümünü Tara:</b> Sayfalar taranır, bölümler ve italik/kalın metinler otomatik bulunur.</li>"
    "<li><b>Stilleri İncele:</b> Araç çubuğundaki <i>Stilleri İncele</i> düğmesiyle italik ve kalın öbekleri onaylayın.</li>"
    "<li><b>Bölümleri Kontrol Et:</b> Sağdaki <i>Bölümler</i> listesinden başlıkları gözden geçirin.</li>"
    "<li><b>EPUB Dışa Aktar:</b> <i>EPUB Dışa Aktar</i> ile kitabınızı kaydedin ve Kindle'a gönderin.</li>"
    "</ol>"
)


class WelcomeDialog(QDialog):
    """First-run quick-start dialog with manual shortcut and 'don't show again' option."""

    def __init__(
        self,
        on_open_manual: Callable[[], object] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("EPUBArchiver — Hızlı Başlangıç")
        self.setMinimumWidth(480)
        self._on_open_manual = on_open_manual

        layout = QVBoxLayout(self)
        body = QLabel(_QUICKSTART_HTML)
        body.setWordWrap(True)
        layout.addWidget(body)

        self.dont_show_check = QCheckBox("Bu pencereyi bir daha gösterme")
        self.dont_show_check.setChecked(True)
        layout.addWidget(self.dont_show_check)

        buttons = QHBoxLayout()
        self.manual_button = QPushButton("Kullanım Kılavuzunu Aç (PDF)")
        self.manual_button.clicked.connect(self._open_manual)
        self.start_button = QPushButton("Başla")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self.accept)
        buttons.addWidget(self.manual_button)
        buttons.addStretch(1)
        buttons.addWidget(self.start_button)
        layout.addLayout(buttons)

    @property
    def dont_show_again(self) -> bool:
        return self.dont_show_check.isChecked()

    def _open_manual(self) -> None:
        if self._on_open_manual is not None:
            self._on_open_manual()
