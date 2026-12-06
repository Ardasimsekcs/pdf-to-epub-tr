"""Uygulama içi güncelleme yükleme penceresi (Yardım › Güncelleme Yükle…)."""
from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtWidgets import (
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

from ..updater import (
    InstallResult,
    RuntimeMismatchError,
    UpdateError,
    UpdateInfo,
    inspect_update,
    install_update,
    read_sha256_file,
    sidecar_sha256_path,
)
from ..version import APP_VERSION, RUNTIME_VERSION

log = logging.getLogger(__name__)

_CREATE_NO_WINDOW = 0x08000000
_DETACHED_PROCESS = 0x00000008

_STYLE_NEUTRAL = ""
_STYLE_OK = "color: #6bd98a; font-weight: bold;"
_STYLE_WARN = "color: #f0c36d; font-weight: bold;"
_STYLE_ERROR = "color: #ff7b7b; font-weight: bold;"


def restart_application(
    args: list[str] | None = None,
    *,
    executable: str | None = None,
    script: Path | None = None,
    starter: Callable[[str, list[str]], bool] | None = None,
) -> bool:
    """Uygulamanın yeni bir örneğini bağımsız süreç olarak başlatır."""
    extra = list(args or [])
    program = executable or sys.executable
    if getattr(sys, "frozen", False):
        cmd_args = extra
    else:
        entry = script or Path(sys.argv[0]).resolve()
        cmd_args = [str(entry), *extra]

    if starter is not None:
        return bool(starter(program, cmd_args))

    flags = (_CREATE_NO_WINDOW | _DETACHED_PROCESS) if sys.platform == "win32" else 0
    try:
        subprocess.Popen([program, *cmd_args], creationflags=flags, close_fds=True)
    except OSError:
        log.exception("Uygulama yeniden başlatılamadı: %s %s", program, cmd_args)
        return False
    return True


class UpdateDialog(QDialog):
    """Küçük güncelleme paketini (`app-X.Y.Z.zip`) doğrular, değişiklik notlarını gösterir ve kurar."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        app_dir: Path | None = None,
        current_app_version: str = APP_VERSION,
        current_runtime_version: str = RUNTIME_VERSION,
    ) -> None:
        super().__init__(parent)
        self._app_dir = app_dir
        self._current_app_version = current_app_version
        self._current_runtime_version = current_runtime_version
        self.inspected_info: UpdateInfo | None = None
        self.install_result: InstallResult | None = None
        self.restart_requested = False
        self.runtime_mismatch = False

        self.setWindowTitle("Güncelleme Yükle")
        self.resize(640, 480)

        self.version_label = QLabel(
            f"Mevcut sürüm: <b>{current_app_version}</b> (çalışma ortamı: {current_runtime_version})"
        )

        self.zip_edit = QLineEdit()
        self.zip_edit.setPlaceholderText("app-X.Y.Z.zip dosyasını seçin…")
        self.browse_zip_button = QPushButton("Gözat…")
        self.browse_zip_button.clicked.connect(self._choose_zip)
        zip_row = QHBoxLayout()
        zip_row.addWidget(self.zip_edit, 1)
        zip_row.addWidget(self.browse_zip_button)

        self.sha_edit = QLineEdit()
        self.sha_edit.setPlaceholderText("İsteğe bağlı — yanındaki .sha256 dosyası otomatik okunur")
        self.browse_sha_button = QPushButton(".sha256 Seç…")
        self.browse_sha_button.clicked.connect(self._choose_sha256)
        self.verify_button = QPushButton("Doğrula")
        self.verify_button.clicked.connect(self.verify)
        sha_row = QHBoxLayout()
        sha_row.addWidget(self.sha_edit, 1)
        sha_row.addWidget(self.browse_sha_button)
        sha_row.addWidget(self.verify_button)

        form = QFormLayout()
        form.addRow("Güncelleme paketi:", zip_row)
        form.addRow("SHA-256:", sha_row)

        self.status_label = QLabel("Bir güncelleme paketi (.zip) seçin.")
        self.status_label.setWordWrap(True)

        changelog_title = QLabel("Yeni sürümdeki değişiklikler:")
        self.changelog_view = QPlainTextEdit()
        self.changelog_view.setReadOnly(True)
        self.changelog_view.setPlaceholderText("Paket doğrulandığında yalnızca yeni sürümün değişiklik notları burada gösterilir.")

        self.install_button = QPushButton("Yükle ve Yeniden Başlat")
        self.install_button.setEnabled(False)
        self.install_button.clicked.connect(self.install_and_accept)
        self.cancel_button = QPushButton("Vazgeç")
        self.cancel_button.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.install_button)
        buttons.addWidget(self.cancel_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.version_label)
        layout.addLayout(form)
        layout.addWidget(self.status_label)
        layout.addWidget(changelog_title)
        layout.addWidget(self.changelog_view, 1)
        layout.addLayout(buttons)

        self.zip_edit.editingFinished.connect(self.verify)
        self.sha_edit.editingFinished.connect(self.verify)

    def _choose_zip(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Güncelleme paketi seçin", "", "Güncelleme paketi (*.zip)")
        if path:
            self.set_zip_path(Path(path))

    def _choose_sha256(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "SHA-256 dosyası seçin", "", "SHA-256 (*.sha256 *.txt);;Tüm dosyalar (*)")
        if not path:
            return
        try:
            digest = read_sha256_file(Path(path))
        except UpdateError as exc:
            self._set_status(str(exc), _STYLE_ERROR)
            return
        self.sha_edit.setText(digest)
        self.verify()

    def set_zip_path(self, path: Path) -> None:
        self.zip_edit.setText(str(path))
        sidecar = sidecar_sha256_path(path)
        if sidecar.is_file():
            try:
                self.sha_edit.setText(read_sha256_file(sidecar))
            except UpdateError:
                self.sha_edit.clear()
        else:
            self.sha_edit.clear()
        self.verify()

    def _set_status(self, text: str, style: str) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(style)

    def verify(self) -> UpdateInfo | None:
        raw_zip = self.zip_edit.text().strip()
        self.inspected_info = None
        self.runtime_mismatch = False
        self.install_button.setEnabled(False)
        if not raw_zip:
            self._set_status("Bir güncelleme paketi (.zip) seçin.", _STYLE_NEUTRAL)
            self.changelog_view.clear()
            return None

        expected = self.sha_edit.text().strip() or None
        try:
            info = inspect_update(
                Path(raw_zip),
                expected_sha256=expected,
                current_app_version=self._current_app_version,
                current_runtime_version=self._current_runtime_version,
                check_runtime=True,
            )
        except RuntimeMismatchError as exc:
            self.runtime_mismatch = True
            self._set_status(f"Tam paket gerekli: {exc}", _STYLE_ERROR)
            notes = exc.info.changelog if exc.info is not None else ""
            self.changelog_view.setPlainText(notes or "Bu sürüm için değişiklik notu bulunamadı.")
            return None
        except UpdateError as exc:
            self._set_status(str(exc), _STYLE_ERROR)
            self.changelog_view.clear()
            return None

        self.inspected_info = info
        if info.sha256_verified:
            source = "dosyadan" if info.sha256_source == "file" else "girilen değerle"
            self._set_status(
                f"Sürüm {info.app_version} yüklenmeye hazır · SHA-256 doğrulandı ({source}).",
                _STYLE_OK,
            )
        else:
            self._set_status(
                f"Sürüm {info.app_version} yüklenmeye hazır · SHA-256 dosyası bulunamadı (isteğe bağlı doğrulama yapılmadı).",
                _STYLE_WARN,
            )
        self.changelog_view.setPlainText(info.changelog or "Bu sürüm için değişiklik notu bulunamadı.")
        self.install_button.setEnabled(True)
        return info

    def install_and_accept(self) -> None:
        info = self.verify()
        if info is None:
            return
        expected = self.sha_edit.text().strip() or None
        try:
            result = install_update(
                info.zip_path,
                app_dir=self._app_dir,
                expected_sha256=expected,
                current_app_version=self._current_app_version,
                current_runtime_version=self._current_runtime_version,
            )
        except (UpdateError, OSError) as exc:
            log.exception("Güncelleme kurulamadı")
            QMessageBox.warning(self, "Güncelleme hatası", str(exc))
            return
        self.install_result = result
        self.restart_requested = True
        self.accept()


__all__ = ["UpdateDialog", "restart_application"]
