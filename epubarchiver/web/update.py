"""The "Güncelleme" screen: a newer version from the internet or from a file.

Everything runs in the loop's thread."""

from __future__ import annotations

import re
import sys
import webbrowser
from datetime import date
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..jobs import UpdateCheckWorker, UpdateDownloadWorker
from ..startup import should_check_updates_today
from ..updater import (
    RELEASES_PAGE_URL,
    RemoteRelease,
    RuntimeMismatchError,
    UpdateError,
    inspect_update,
    install_update,
    restart_application,
)
from ..version import APP_VERSION

if TYPE_CHECKING:
    from .book import BookShell

ACTIONS = frozenset("install later load_file".split())
"""What the page may call."""


def _plain(notes: str) -> str:
    return re.sub(r"^#+\s*|\*\*|`", "", notes, flags=re.MULTILINE)


class UpdateScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell) -> None:
        self.shell = shell
        self._release: RemoteRelease | None = None
        self._file: tuple[Path, str] | None = None
        """The update was chosen as this file, with its SHA-256 if the user gave one."""
        self._phase = "none"
        self.offered = ""
        """The version told on the start screen."""

    def check_today(self) -> None:
        """When the program opens; says nothing unless there is something new."""
        if should_check_updates_today(self.shell.settings):
            self.shell.settings.last_update_check = date.today().isoformat()
            self._ask_internet()

    def _ask_internet(self) -> None:
        job = UpdateCheckWorker()
        job.available.connect(self._found)
        job.done.connect(self._checked)
        self.shell.start_background(job)

    def _found(self, release: RemoteRelease) -> None:
        if self._phase == "installed" or self._file is not None:
            return
        self._release, self._phase, self.offered = release, "ready", release.version
        self.shell.refresh()

    def open(self) -> None:
        if self._phase == "none":
            self._phase = "checking"
            self._ask_internet()
        self.shell.refresh()

    def _checked(self) -> None:
        if self._phase == "checking":
            self._phase = "none"
            self.shell.refresh()

    def state(self) -> dict[str, object]:
        release = self._release
        return {
            "phase": self._phase,
            "current": APP_VERSION,
            "version": release.version if release is not None else "",
            "notes": _plain(release.notes) if release is not None else "",
            "by_hand": release is not None and self._file is None and not release.app_zip_url,
        }

    def install(self) -> None:
        release = self._release
        if release is None:
            return
        if self._file is None and not release.app_zip_url:
            webbrowser.open(release.full_download_url)
            return
        installer: Any = None
        if self._file is not None:
            path, sha256 = self._file
            installer = lambda _release, app_dir: install_update(path, app_dir=app_dir, expected_sha256=sha256 or None)  # noqa: E731
        job = UpdateDownloadWorker(release, installer=installer)
        job.installed.connect(lambda _result: self._installed())
        job.runtime_mismatch.connect(lambda _message, url: self._needs_installer(url))
        self.shell.start_work(job, f"Sürüm {release.version} kuruluyor…")

    def _installed(self) -> None:
        self._release, self._file, self._phase, self.offered = None, None, "installed", ""
        self.shell.when_idle(partial(self.shell.if_saved, self._restart, self.shell.refresh))

    def _restart(self) -> None:
        options = [a for a in sys.argv[1:] if a.startswith("--")]
        book = [str(self.shell.project_file)] if self.shell.project_file is not None else []
        if restart_application(options + book):
            self.shell.leave_program()
        else:
            self.shell.error("Güncelleme kuruldu ama program kendiliğinden yeniden açılamadı. Kapatıp yeniden aç.", "Yeniden aç")

    def _needs_installer(self, url: str) -> None:
        self.shell.ask(
            "Kurulum programı gerekli",
            "Bu sürüm küçük güncellemeyle kurulamıyor. İndirme sayfasından yeni kurulum programını indirip çalıştır; "
            "kitapların ve ayarların korunur.",
            [("no", "Kapat"), ("web", "İndirme sayfasını aç")],
            lambda key: webbrowser.open(url) if key == "web" else None,
            cancel="no",
            primary="web",
        )

    def later(self) -> None:
        self.offered = ""
        if self._phase == "ready":
            self._release, self._file, self._phase = None, None, "none"
        self.shell.back()

    def load_file(self, sha256: str) -> None:
        def load(path: Path) -> None:
            if self.shell.screen != "update" or self.shell.busy:
                return
            try:
                info = inspect_update(path, expected_sha256=sha256.strip() or None)
            except RuntimeMismatchError:
                self._needs_installer(RELEASES_PAGE_URL)
                return
            except (UpdateError, OSError) as exc:
                self.shell.error(str(exc), "Bu dosya kurulamaz")
                return
            self._file = (path, sha256.strip())
            self._release = RemoteRelease(info.app_version, info.changelog, RELEASES_PAGE_URL)
            self._phase = "ready"
            self.shell.refresh()

        self.shell.choose_file("Güncelleme paketi (*.zip)", load)
