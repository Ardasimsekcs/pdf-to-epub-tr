from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class TelemetryConsentDialog(QDialog):
    """First-run consent prompt explaining what anonymous reports contain.

    The default focused button is strictly ``Hayır, Gönderme`` so pressing Enter
    never grants consent accidentally.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Anonim Rapor Gönderimi İzni")
        self.resize(520, 320)
        self.consent_granted = False

        body = QLabel(
            "<b>EPUBArchiver'ı geliştirmemize yardımcı olmak ister misiniz?</b><br><br>"
            "İzin verirseniz uygulama yalnızca şu anonim bilgileri gönderebilir:<br>"
            "• <b>Hata ve çökme raporları:</b> siz onayladığınızda hata açıklaması ve günlükler<br>"
            "• <b>Kelime düzeltmeleri:</b> haftada bir, elle düzelttiğiniz OCR kelimeleri "
            "(Türkçe OCR doğruluğunu artırmak için)<br>"
            "• <b>Teknik özet:</b> uygulama sürümü, Windows sürümü ve rastgele kurulum kimliği<br><br>"
            "<b>Asla gönderilmeyenler:</b> PDF dosyalarınız, Windows kullanıcı adınız ve "
            "kişisel klasör yollarınız hiçbir zaman gönderilmez.<br><br>"
            "Bu tercihi istediğiniz zaman <i>Ayarlar › Tercihler…</i> menüsünden değiştirebilirsiniz. "
            "İzin vermezseniz hiçbir veri gönderilmez."
        )
        body.setWordWrap(True)

        self.allow_button = QPushButton("İzin Ver")
        self.allow_button.setAutoDefault(False)
        self.allow_button.setDefault(False)
        self.allow_button.clicked.connect(self._on_allow)

        self.deny_button = QPushButton("Hayır, Gönderme")
        self.deny_button.setAutoDefault(True)
        self.deny_button.setDefault(True)
        self.deny_button.clicked.connect(self._on_deny)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.allow_button)
        buttons.addWidget(self.deny_button)

        layout = QVBoxLayout(self)
        layout.addWidget(body, 1)
        layout.addLayout(buttons)

        self.deny_button.setFocus()

    def _on_allow(self) -> None:
        self.consent_granted = True
        self.accept()

    def _on_deny(self) -> None:
        self.consent_granted = False
        self.reject()
