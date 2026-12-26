"""What the user is told or asked when the program opens, and in which order."""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .settings import AppSettings
from .telemetry import ReportSummary, build_crash_report_zip, clear_pending_crash, crash_signature, load_telemetry_config
from .updater import mark_launch_fallback_notified, read_pending_launch_fallback

log = logging.getLogger(__name__)

MAX_STARTUP_NOTICES = 2


@dataclass(frozen=True)
class UpdateFellBack:
    failed_version: str


@dataclass(frozen=True)
class Crashed:
    pass


@dataclass(frozen=True)
class AskConsent:
    pass


@dataclass(frozen=True)
class Welcome:
    pass


Notice = UpdateFellBack | Crashed | AskConsent | Welcome


def startup_notices(settings: AppSettings, logs_dir: Path | None = None, app_dir: Path | None = None) -> Iterator[Notice]:
    """Failed update → crash → consent → welcome, at most two per start; the rest wait for
    the next one. Show each notice and store its answer before taking the next."""
    shown = 0
    fallback = read_pending_launch_fallback(
        app_dir=app_dir, logs_dir=logs_dir, seen_versions=settings.notified_broken_versions
    )
    if fallback is not None:
        mark_launch_fallback_notified(app_dir=app_dir)
        settings.add_notified_broken_version(fallback.failed_version)
        shown += 1
        yield UpdateFellBack(fallback.failed_version)

    signature = crash_signature(logs_dir)
    if signature and signature != settings.last_crash_sig:
        settings.last_crash_sig = signature
        if load_telemetry_config() is not None and shown < MAX_STARTUP_NOTICES:
            shown += 1
            yield Crashed()
        clear_pending_crash(logs_dir)

    if not settings.telemetry_consent_asked and shown < MAX_STARTUP_NOTICES:
        shown += 1
        yield AskConsent()

    if not settings.welcome_shown and shown < MAX_STARTUP_NOTICES:
        yield Welcome()


def crash_report(install_id: str, logs_dir: Path | None = None) -> tuple[Path, ReportSummary] | None:
    zip_path = Path(tempfile.mkdtemp(prefix="epubarchiver_crash_")) / "cokme_raporu.zip"
    try:
        build_crash_report_zip(zip_path, logs_dir=logs_dir)
    except OSError:
        log.warning("Çökme raporu paketi oluşturulamadı", exc_info=True)
        return None
    return zip_path, ReportSummary(
        report_type="çökme",
        install_id=install_id,
        pdf_kind="yok",
        issue_type="Çökme / donma",
        description="Otomatik çökme raporu (crash.log)",
    )


def should_check_updates_today(settings: AppSettings, today: date | None = None) -> bool:
    if not settings.auto_update_check:
        return False
    stamp = (today or date.today()).isoformat()
    return settings.last_update_check != stamp
