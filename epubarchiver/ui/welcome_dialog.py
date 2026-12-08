from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

_QUICKSTART_HTML = (
    "<h3>EPUBArchiver'a Hoş Geldiniz</h3>"
    "<p>Taranmış Türkçe roman PDF'lerini 4 kolay adımda Kindle ve telefon uyumlu EPUB'a dönüştürebilirsiniz:</p>"
    "<ol>"
    "<li><b>PDF Seç:</b> Başlangıç ekranındaki <i>PDF Seç</i> düğmesine tıklayın veya PDF dosyanızı pencereye sürükleyip bırakın.</li>"
    "<li><b>Tara:</b> <i>Kitabı Tara</i> deyin; sayfalar okunur, bölümler ve italik/kalın yazılar otomatik bulunur.</li>"
    "<li><b>Kontrol Et:</b> İsterseniz italikleri onaylayın ve <i>Metni Düzenle</i> ile kitabı bölüm bölüm, yanında PDF sayfası görünürken doğrudan düzeltin; isterseniz <i>Atla ve Aktar</i> deyin.</li>"
    "<li><b>EPUB'a Aktar:</b> <i>EPUB Oluştur</i> ile kitabınızı kaydedip Kindle'a veya telefonunuza gönderin.</li>"
    "</ol>"
    "<p style='color:#9a9aa6; font-size:12px;'><i>İpucu:</i> Daha ayrıntılı araçlar (okuma alanı, satır rolleri) için sağ üstteki <b>Gelişmiş ↗</b> bağlantısını kullanabilirsiniz.</p>"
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
