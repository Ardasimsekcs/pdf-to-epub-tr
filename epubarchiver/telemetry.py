from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import platform
import shutil
import tempfile
import urllib.error
import urllib.request
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import epubarchiver
from .bug_report import sanitize_personal_paths
from .models import PageStatus, Project, SourceKind
from .paths import corrections_log_path, log_dir, telemetry_config_path, telemetry_queue_dir

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
HTTP_TIMEOUT_SECONDS = 10.0
WEEKLY_INTERVAL_DAYS = 7
ISSUE_TYPES: tuple[str, ...] = (
    "Bölüm tespiti",
    "OCR hatası",
    "Üstbilgi / sayfa numarası",
    "Stil (italik / kalın)",
    "Çökme / donma",
    "EPUB / Kindle görünümü",
    "Diğer",
)


@dataclass(frozen=True)
class TelemetryConfig:
    endpoint: str
    secret: str


@dataclass(frozen=True)
class ReportSummary:
    report_type: str  # "hata" | "çökme" | "düzeltme"
    install_id: str
    pdf_kind: str = "yok"  # "tarama" | "dijital" | "karma" | "yok"
    publisher: str = ""
    issue_type: str = ""
    description: str = ""
    app_version: str = ""
    windows_version: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "type": self.report_type,
            "app_version": sanitize_personal_paths(self.app_version or epubarchiver.__version__),
            "windows_version": sanitize_personal_paths(self.windows_version or windows_version_label()),
            "install_id": self.install_id,
            "pdf_kind": self.pdf_kind,
            "publisher": sanitize_personal_paths(self.publisher.strip()),
            "issue_type": sanitize_personal_paths(self.issue_type.strip()),
            "description": sanitize_personal_paths(self.description.strip()),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReportSummary:
        return cls(
            report_type=str(data.get("type", "hata")),
            install_id=str(data.get("install_id", "")),
            pdf_kind=str(data.get("pdf_kind", "yok")),
            publisher=str(data.get("publisher", "")),
            issue_type=str(data.get("issue_type", "")),
            description=str(data.get("description", "")),
            app_version=str(data.get("app_version", epubarchiver.__version__)),
            windows_version=str(data.get("windows_version", "")),
        )


def windows_version_label() -> str:
    rel = platform.release()
    ver = platform.version()
    return f"Windows {rel} ({ver})" if platform.system() == "Windows" else f"{platform.system()} {rel}"


def detect_pdf_kind(project: Project | None) -> str:
    if project is None or not project.pages:
        return "yok"
    kinds = {p.source_kind for p in project.pages if p.status is not PageStatus.NEW}
    if not kinds:
        return "yok"
    if kinds == {SourceKind.SCANNED}:
        return "tarama"
    if kinds == {SourceKind.DIGITAL}:
        return "dijital"
    return "karma"


def load_telemetry_config(path: Path | None = None) -> TelemetryConfig | None:
    cfg_path = path if path is not None else telemetry_config_path()
    if cfg_path is None or not cfg_path.is_file():
        return None
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        log.warning("Telemetri yapılandırması okunamadı: %s", cfg_path)
        return None
    if not isinstance(data, dict):
        return None
    endpoint = str(data.get("endpoint", "")).strip()
    secret = str(data.get("secret", "")).strip()
    if not endpoint.lower().startswith("https://") or not secret:
        log.warning("Telemetri yapılandırması geçersiz (HTTPS endpoint ve secret zorunlu).")
        return None
    return TelemetryConfig(endpoint=endpoint, secret=secret)


def send_report(
    zip_path: Path,
    summary: ReportSummary,
    *,
    config: TelemetryConfig | None = None,
    timeout: float = HTTP_TIMEOUT_SECONDS,
) -> tuple[bool, str]:
    """Upload a report ZIP + JSON summary over HTTPS with a 10s timeout."""
    cfg = config if config is not None else load_telemetry_config()
    if cfg is None:
        return False, "not_configured"
    if not cfg.endpoint.lower().startswith("https://"):
        return False, "https_required"
    if not zip_path.is_file():
        return False, "zip_not_found"
    raw_bytes = zip_path.read_bytes()
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        return False, "zip_too_large"
    if not raw_bytes.startswith(b"PK\x03\x04"):
        return False, "invalid_zip"

    body = json.dumps(
        {
            "secret": cfg.secret,
            "filename": zip_path.name,
            "summary": summary.to_dict(),
            "zip_base64": base64.b64encode(raw_bytes).decode("ascii"),
        },
        ensure_ascii=False,
    ).encode("utf-8")

    request = urllib.request.Request(
        cfg.endpoint,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": f"EPUBArchiver/{epubarchiver.__version__}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            resp_text = response.read().decode("utf-8", errors="replace").strip()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.info("Rapor gönderilemedi (ağ/zaman aşımı): %s", exc)
        return False, f"network_error: {exc}"

    try:
        parsed = json.loads(resp_text)
    except json.JSONDecodeError:
        return False, "invalid_server_response"
    if isinstance(parsed, dict) and parsed.get("ok") is True:
        return True, str(parsed.get("id", "ok"))
    err = parsed.get("error", "server_rejected") if isinstance(parsed, dict) else "server_rejected"
    return False, str(err)


def enqueue_report(
    zip_path: Path,
    summary: ReportSummary,
    *,
    queue_dir: Path | None = None,
) -> Path:
    """Copy a report ZIP and its JSON metadata into the offline retry queue."""
    target_dir = queue_dir or telemetry_queue_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    token = f"{stamp}_{uuid.uuid4().hex[:8]}"
    queued_zip = target_dir / f"{token}.zip"
    queued_meta = target_dir / f"{token}.json"
    shutil.copy2(zip_path, queued_zip)
    meta_payload = json.dumps(
        {
            "filename": zip_path.name,
            "summary": summary.to_dict(),
            "queued_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        ensure_ascii=False,
        indent=2,
    )
    fd, tmp_name = tempfile.mkstemp(prefix=queued_meta.name + ".", suffix=".tmp", dir=target_dir)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(meta_payload + "\n")
        os.replace(tmp, queued_meta)
    finally:
        tmp.unlink(missing_ok=True)
    return queued_zip


def list_queued_reports(queue_dir: Path | None = None) -> list[tuple[Path, Path]]:
    target_dir = queue_dir or telemetry_queue_dir()
    if not target_dir.is_dir():
        return []
    items: list[tuple[Path, Path]] = []
    for meta in sorted(target_dir.glob("*.json")):
        zip_file = meta.with_suffix(".zip")
        if zip_file.is_file():
            items.append((zip_file, meta))
    return items


def flush_queue(
    *,
    consent_granted: bool,
    config: TelemetryConfig | None = None,
    queue_dir: Path | None = None,
    sender: Callable[[Path, ReportSummary, TelemetryConfig], tuple[bool, str]] | None = None,
) -> tuple[int, int]:
    """Attempt to upload queued reports. Does nothing when consent is not granted."""
    if not consent_granted:
        return 0, len(list_queued_reports(queue_dir))
    cfg = config if config is not None else load_telemetry_config()
    if cfg is None:
        return 0, len(list_queued_reports(queue_dir))
    send_fn = sender or (lambda zp, sm, c: send_report(zp, sm, config=c))
    items = list_queued_reports(queue_dir)
    sent = 0
    remaining = 0
    for zip_file, meta_file in items:
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            summary = ReportSummary.from_dict(meta.get("summary", {}))
        except (OSError, json.JSONDecodeError, ValueError):
            zip_file.unlink(missing_ok=True)
            meta_file.unlink(missing_ok=True)
            continue
        ok, err = send_fn(zip_file, summary, cfg)
        if ok:
            zip_file.unlink(missing_ok=True)
            meta_file.unlink(missing_ok=True)
            sent += 1
        else:
            remaining += 1
            if err.startswith("network_error"):
                remaining += len(items) - (sent + remaining)
                break
    return sent, remaining


def _has_real_crash_content(text: str) -> bool:
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("===") and "başlatıldı" in line:
            continue
        return True
    return False


def _active_crash_file(logs_dir: Path | None = None) -> Path | None:
    ldir = logs_dir or log_dir()
    for name in ("crash_pending.log", "crash.log"):
        candidate = ldir / name
        if not candidate.is_file():
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _has_real_crash_content(text):
            return candidate
    return None


def crash_signature(logs_dir: Path | None = None) -> str | None:
    """Return a stable SHA-256 fingerprint of real crash content, or None."""
    crash_file = _active_crash_file(logs_dir)
    if crash_file is None:
        return None
    try:
        text = crash_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    filtered = "\n".join(
        line
        for line in text.splitlines()
        if line.strip() and not (line.strip().startswith("===") and "başlatıldı" in line)
    )
    if not filtered:
        return None
    return hashlib.sha256(filtered.encode("utf-8")).hexdigest()


def clear_pending_crash(logs_dir: Path | None = None) -> None:
    """Archive/clear pending crash log after the user has been prompted once."""
    ldir = logs_dir or log_dir()
    pending = ldir / "crash_pending.log"
    if pending.is_file():
        archive = ldir / "crash_last.log"
        try:
            os.replace(pending, archive)
        except OSError:
            pending.unlink(missing_ok=True)


def build_crash_report_zip(output_zip: Path, *, logs_dir: Path | None = None) -> Path:
    """Package sanitized crash log and recent ``app.log`` into a small ZIP."""
    ldir = logs_dir or log_dir()
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=output_zip.name + ".", suffix=".tmp", dir=output_zip.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            crash_file = _active_crash_file(ldir) or (ldir / "crash.log")
            if crash_file.is_file():
                text = sanitize_personal_paths(crash_file.read_text(encoding="utf-8", errors="replace"))
                zf.writestr("crash.log", text.encode("utf-8"))
            app_log = ldir / "app.log"
            if app_log.is_file():
                raw = app_log.read_bytes()[-512 * 1024 :]
                text = sanitize_personal_paths(raw.decode("utf-8", errors="replace"))
                zf.writestr("app.log", text.encode("utf-8"))
            meta = {
                "type": "çökme",
                "app_version": epubarchiver.__version__,
                "windows_version": windows_version_label(),
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            zf.writestr("rapor.json", (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        os.replace(tmp, output_zip)
    finally:
        tmp.unlink(missing_ok=True)
    return output_zip


def should_send_weekly_corrections(
    last_sent_iso: str,
    last_sent_lines: int,
    *,
    log_path: Path | None = None,
    now: datetime | None = None,
) -> bool:
    """True when at least 7 days have elapsed and ``duzeltmeler.jsonl`` has unsent lines."""
    target = log_path or corrections_log_path()
    if not target.is_file():
        return False
    try:
        lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return False
    if len(lines) <= last_sent_lines:
        return False
    if not last_sent_iso:
        return True
    try:
        prev = datetime.fromisoformat(last_sent_iso)
    except ValueError:
        return True
    current = now or datetime.now(timezone.utc)
    if prev.tzinfo is None:
        prev = prev.replace(tzinfo=timezone.utc)
    return current - prev >= timedelta(days=WEEKLY_INTERVAL_DAYS)


def build_corrections_report_zip(
    output_zip: Path,
    *,
    since_line: int = 0,
    log_path: Path | None = None,
) -> tuple[Path, int, int]:
    """Package new sanitized lines from ``duzeltmeler.jsonl`` into a ZIP.
    Returns ``(zip_path, new_line_count, total_line_count)``."""
    target = log_path or corrections_log_path()
    all_lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if ln.strip()] if target.is_file() else []
    new_lines = all_lines[since_line:]
    if not new_lines:
        raise ValueError("Gönderilecek yeni düzeltme kaydı yok.")
    sanitized = [sanitize_personal_paths(ln) for ln in new_lines]
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=output_zip.name + ".", suffix=".tmp", dir=output_zip.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("duzeltmeler.jsonl", ("\n".join(sanitized) + "\n").encode("utf-8"))
            meta = {
                "type": "düzeltme",
                "app_version": epubarchiver.__version__,
                "new_records": len(sanitized),
                "total_records": len(all_lines),
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            zf.writestr("ozet.json", (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        os.replace(tmp, output_zip)
    finally:
        tmp.unlink(missing_ok=True)
    return output_zip, len(sanitized), len(all_lines)
