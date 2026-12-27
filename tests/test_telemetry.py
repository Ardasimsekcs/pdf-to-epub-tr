from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from epubarchiver import startup, updater
from epubarchiver.settings import AppSettings
from test_web import Store
from epubarchiver.telemetry import (
    HTTP_TIMEOUT_SECONDS,
    ReportSummary,
    TelemetryConfig,
    build_corrections_report_zip,
    build_crash_report_zip,
    crash_signature,
    enqueue_report,
    flush_queue,
    list_queued_reports,
    load_telemetry_config,
    send_report,
    should_send_weekly_corrections,
)


def _make_valid_zip(path: Path, name: str = "aciklama.txt", content: str = "test") -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, content.encode("utf-8"))
    return path


def test_load_telemetry_config_requires_https_and_secret(tmp_path: Path) -> None:
    http_cfg = tmp_path / "http.json"
    http_cfg.write_text(json.dumps({"endpoint": "http://example.com/exec", "secret": "abc"}), encoding="utf-8")
    assert load_telemetry_config(http_cfg) is None

    no_secret = tmp_path / "nosecret.json"
    no_secret.write_text(json.dumps({"endpoint": "https://script.google.com/exec", "secret": ""}), encoding="utf-8")
    assert load_telemetry_config(no_secret) is None

    valid = tmp_path / "valid.json"
    valid.write_text(json.dumps({"endpoint": "https://script.google.com/macros/s/abc/exec", "secret": "s3cr3t"}), encoding="utf-8")
    cfg = load_telemetry_config(valid)
    assert cfg == TelemetryConfig(endpoint="https://script.google.com/macros/s/abc/exec", secret="s3cr3t")


def test_summary_masks_personal_paths() -> None:
    summary = ReportSummary(
        report_type="hata",
        install_id="inst12345678",
        pdf_kind="tarama",
        publisher="Martı",
        issue_type="Bölüm tespiti",
        description=r"C:\Users\Ahmet\Desktop\kitap.pdf dosyasında hata",
    )
    data = summary.to_dict()
    assert "Ahmet" not in data["description"]
    assert "<kullanıcı>" in data["description"]


def test_send_report_uses_https_and_10s_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    zip_path = _make_valid_zip(tmp_path / "rapor.zip")
    cfg = TelemetryConfig(endpoint="https://script.google.com/macros/s/test/exec", secret="gizli123")
    summary = ReportSummary(report_type="hata", install_id="inst12345678", description="Deneme")

    captured: dict[str, object] = {}

    class _FakeResp(io.BytesIO):
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_args: object) -> None:
            pass

    def _fake_urlopen(req: object, timeout: float = 0.0) -> _FakeResp:
        captured["timeout"] = timeout
        captured["url"] = req.full_url  # type: ignore[attr-defined]
        captured["body"] = json.loads(req.data.decode("utf-8"))  # type: ignore[attr-defined]
        return _FakeResp(b'{"ok": true, "id": "drive-file-1"}')

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    ok, detail = send_report(zip_path, summary, config=cfg)
    assert ok is True
    assert detail == "drive-file-1"
    assert captured["timeout"] == HTTP_TIMEOUT_SECONDS == 10.0
    assert captured["url"] == cfg.endpoint
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["secret"] == "gizli123"
    assert body["summary"]["install_id"] == "inst12345678"

    # Reject non-ZIP files
    bad_file = tmp_path / "bad.zip"
    bad_file.write_bytes(b"NOT_A_ZIP")
    ok_bad, err_bad = send_report(bad_file, summary, config=cfg)
    assert ok_bad is False
    assert err_bad == "invalid_zip"


def test_offline_queue_respects_consent_and_flushes(tmp_path: Path) -> None:
    queue_dir = tmp_path / "kuyruk"
    zip_path = _make_valid_zip(tmp_path / "r1.zip")
    summary = ReportSummary(report_type="hata", install_id="inst12345678", description="Offline")
    enqueue_report(zip_path, summary, queue_dir=queue_dir)
    assert len(list_queued_reports(queue_dir)) == 1

    cfg = TelemetryConfig(endpoint="https://script.google.com/exec", secret="abc")
    called = 0

    def _sender(_zp: Path, _sm: ReportSummary, _c: TelemetryConfig) -> tuple[bool, str]:
        nonlocal called
        called += 1
        return True, "ok"

    # Consent False -> never calls sender
    sent, remaining = flush_queue(consent_granted=False, config=cfg, queue_dir=queue_dir, sender=_sender)
    assert (sent, remaining, called) == (0, 1, 0)

    # Consent True -> sends and clears queue
    sent, remaining = flush_queue(consent_granted=True, config=cfg, queue_dir=queue_dir, sender=_sender)
    assert (sent, remaining, called) == (1, 0, 1)
    assert list_queued_reports(queue_dir) == []


def test_crash_signature_and_sanitized_crash_zip(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    assert crash_signature(logs_dir) is None

    (logs_dir / "crash.log").write_text(
        r"Fatal Python error in C:\Users\Mehmet\AppData\Local\EPUBArchiver\app.py",
        encoding="utf-8",
    )
    sig = crash_signature(logs_dir)
    assert sig is not None and len(sig) == 64

    out = build_crash_report_zip(tmp_path / "crash.zip", logs_dir=logs_dir)
    with zipfile.ZipFile(out, "r") as zf:
        crash_txt = zf.read("crash.log").decode("utf-8")
        assert "Mehmet" not in crash_txt
        assert "<kullanıcı>" in crash_txt


def test_weekly_corrections_schedule_and_zip(tmp_path: Path) -> None:
    log_path = tmp_path / "duzeltmeler.jsonl"
    log_path.write_text(
        json.dumps({"ocr_text": "Rogue", "corrected_text": "Roque", "book": r"C:\Users\Ayse\kitap.pdf", "page": 1}) + "\n",
        encoding="utf-8",
    )
    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    recent = (now - timedelta(days=3)).isoformat()
    old = (now - timedelta(days=8)).isoformat()

    assert should_send_weekly_corrections(recent, 0, log_path=log_path, now=now) is False
    assert should_send_weekly_corrections(old, 1, log_path=log_path, now=now) is False
    assert should_send_weekly_corrections(old, 0, log_path=log_path, now=now) is True

    out, new_cnt, total_cnt = build_corrections_report_zip(tmp_path / "corr.zip", since_line=0, log_path=log_path)
    assert (new_cnt, total_cnt) == (1, 1)
    with zipfile.ZipFile(out, "r") as zf:
        content = zf.read("duzeltmeler.jsonl").decode("utf-8")
        assert "Ayse" not in content
        assert "<kullanıcı>" in content


def test_apps_script_security_guards_present() -> None:
    root = Path(__file__).resolve().parent.parent
    code = (root / "tools" / "rapor_toplama" / "Code.gs").read_text(encoding="utf-8")
    assert "LockService.getScriptLock()" in code
    assert 'return "\'" + text;' in code
    assert "DAILY_LIMIT_PER_INSTALL = 20" in code
    assert "MAX_ZIP_BYTES = 20 * 1024 * 1024" in code
    assert "Utilities.unzip" in code
    assert "SHARED_SECRET" in code


def test_normal_startup_and_shutdown_does_not_trigger_crash(tmp_path: Path) -> None:
    from epubarchiver.watchdog import disable_crash_log, enable_crash_log

    handle = enable_crash_log(tmp_path)
    try:
        assert crash_signature(tmp_path) is None
    finally:
        disable_crash_log(handle)
    assert crash_signature(tmp_path) is None
    assert not (tmp_path / "crash.log").exists()

    # Legacy v0.4.0 crash.log containing only startup headers must not trigger a crash warning
    (tmp_path / "crash.log").write_text(
        "\n=== 2026-12-08 22:10:00 başlatıldı\n\n=== 2026-12-08 22:45:00 başlatıldı\n",
        encoding="utf-8",
    )
    assert crash_signature(tmp_path) is None


def test_real_crash_detected_once_and_hang_log_separate(tmp_path: Path) -> None:
    from epubarchiver.telemetry import clear_pending_crash
    from epubarchiver.watchdog import disable_crash_log, enable_crash_log, write_hang_dump

    (tmp_path / "crash.log").write_text(
        "Windows fatal exception: access violation\nCurrent thread 0x00001234 (most recent call first):\n",
        encoding="utf-8",
    )
    handle = enable_crash_log(tmp_path)
    try:
        sig = crash_signature(tmp_path)
        assert sig is not None
        out = build_crash_report_zip(tmp_path / "crash.zip", logs_dir=tmp_path)
        with zipfile.ZipFile(out, "r") as zf:
            assert "access violation" in zf.read("crash.log").decode("utf-8")
        clear_pending_crash(tmp_path)
        assert crash_signature(tmp_path) is None
    finally:
        disable_crash_log(handle)

    hang_file = write_hang_dump(tmp_path, 9.5, "--- MainThread\n  File x.py")
    assert hang_file.name == "hang.log"
    assert hang_file.is_file()
    assert crash_signature(tmp_path) is None


def test_startup_asks_at_most_two_things_and_the_rest_next_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    logs, app_dir = tmp_path / "logs", tmp_path / "app"
    logs.mkdir()
    app_dir.mkdir()
    updater.record_launch_fallback("9.9.9", "ModuleNotFoundError", app_dir=app_dir, fallback_version="0.6.2")
    crash = "Fatal Python error: Segmentation fault\n\nThread 0x1 (most recent call first):\n"
    (logs / "crash.log").write_text(crash, encoding="utf-8")
    config = TelemetryConfig(endpoint="https://ornek.invalid", secret="x")
    monkeypatch.setattr(startup, "load_telemetry_config", lambda: config)
    settings = AppSettings(Store())

    def seen() -> list[startup.Notice]:
        notices = []
        for notice in startup.startup_notices(settings, logs_dir=logs, app_dir=app_dir):
            notices.append(notice)
            if isinstance(notice, startup.AskConsent):
                settings.telemetry_consent_asked = True
            if isinstance(notice, startup.Welcome):
                settings.welcome_shown = True
        return notices

    assert seen() == [startup.UpdateFellBack("9.9.9"), startup.Crashed()]
    assert seen() == [startup.AskConsent(), startup.Welcome()]
    assert seen() == [] and not settings.telemetry_consent

