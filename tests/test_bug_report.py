from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np

import epubarchiver
from epubarchiver.bug_report import (
    create_bug_report,
    default_report_filename,
    extract_last_traceback,
    read_log_tail,
)
from epubarchiver.image_processing import PageImageCache
from epubarchiver.models import BBox, PageHalf, PageStatus, Project
from conftest import make_page


def _make_project(pdf_path: Path, page_number: int = 12) -> Project:
    page = make_page(["Birinci satır metni", "İkinci satır örneği"], number=page_number)
    page.pdf_index = page_number - 1
    page.status = PageStatus.PROCESSED
    page.roi = BBox(10, 20, 900, 1200)
    return Project(
        pdf_path=str(pdf_path),
        pdf_sha256="deadbeef" * 8,
        pages=[page],
    )


def test_create_bug_report_complete_and_no_pdf_leaked(tmp_path: Path) -> None:
    secret_dir = tmp_path / "Şükrü Gizli Klasör"
    secret_dir.mkdir()
    pdf_file = secret_dir / "Özel Romanım.pdf"
    pdf_sentinel = b"%PDF-1.7\n%GIZLI_KITAP_ICERIGI_ASLA_EKLENMEZ\n"
    pdf_file.write_bytes(pdf_sentinel)

    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    (logs_dir / "app.log").write_text(
        "2026-12-06 10:00:00,000 INFO app: Başladı\n"
        "2026-12-06 10:01:00,000 ERROR app: Beklenmeyen hata:\n"
        "Traceback (most recent call last):\n"
        '  File "epubarchiver/pipeline.py", line 42, in process\n'
        "    raise ValueError('Türkçe hata mesajı')\n"
        "ValueError: Türkçe hata mesajı\n"
        "2026-12-06 10:02:00,000 INFO app: Devam etti\n",
        encoding="utf-8",
    )
    (logs_dir / "crash.log").write_text(
        "=== 2026-12-06 09:50:00 başlatıldı\n",
        encoding="utf-8",
    )

    project = _make_project(pdf_file, page_number=12)
    img = np.full((120, 80), 210, dtype=np.uint8)
    img[20:40, 10:70] = 30

    description = "12. sayfada Şükrü’nün adı yanlış okunuyor ve ğüşiöç karakterleri bozuldu."
    out_zip = tmp_path / "Çıktı Klasörü" / "hata_raporu_ğüş.zip"
    result = create_bug_report(
        out_zip,
        description,
        project=project,
        active_page=12,
        page_image=img,
        include_page_image=True,
        logs_dir=logs_dir,
    )

    assert result.path == out_zip
    assert out_zip.is_file()
    assert result.has_page_image is True
    assert result.has_traceback is True
    assert result.size_bytes == out_zip.stat().st_size
    assert not list(out_zip.parent.glob("*.tmp"))

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        assert set(names) == {
            "rapor.json",
            "aciklama.txt",
            "logs/app.log",
            "logs/crash.log",
            "sayfa.png",
        }

        # Strict privacy guarantee: no PDF file or PDF contents anywhere in archive.
        for name in names:
            assert not name.lower().endswith(".pdf")
            raw = zf.read(name)
            assert b"%PDF-" not in raw
            assert b"GIZLI_KITAP_ICERIGI_ASLA_EKLENMEZ" not in raw

        rapor_raw = zf.read("rapor.json").decode("utf-8")
        assert "Şükrü Gizli Klasör" not in rapor_raw
        rapor = json.loads(rapor_raw)
        assert rapor["app_version"] == epubarchiver.__version__
        assert rapor["pdf_filename"] == "Özel Romanım.pdf"
        assert rapor["active_page"] == 12
        assert rapor["page_summary"]["number"] == 12
        assert rapor["page_summary"]["line_count"] == 2
        assert rapor["page_summary"]["word_count"] == 6
        assert rapor["page_summary"]["status"] == "processed"
        assert rapor["page_summary"]["has_roi"] is True
        assert rapor["project_summary"]["processed_pages"] == 1
        assert rapor["python_version"]
        assert rapor["windows_version"]["platform"]
        if sys.platform == "win32":
            assert "major" in rapor["windows_version"]
            assert "build" in rapor["windows_version"]
        assert "ValueError: Türkçe hata mesajı" in rapor["last_traceback"]
        assert "2026-12-06 10:02:00" not in rapor["last_traceback"]

        assert zf.read("aciklama.txt").decode("utf-8") == description
        assert "Başladı" in zf.read("logs/app.log").decode("utf-8")
        assert "başlatıldı" in zf.read("logs/crash.log").decode("utf-8")

        png_bytes = zf.read("sayfa.png")
        assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        decoded = cv2.imdecode(np.frombuffer(png_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        assert decoded is not None
        assert decoded.shape == (120, 80)


def test_create_bug_report_uses_page_cache_and_respects_flag(tmp_path: Path) -> None:
    pdf_file = tmp_path / "kitap.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    project = _make_project(pdf_file, page_number=5)
    page = project.page_by_number(5)
    assert page is not None

    cache_root = tmp_path / "cache"
    cache = PageImageCache(project.pdf_sha256, root=cache_root)
    cached_img = np.full((64, 48), 180, dtype=np.uint8)
    cache.put(page.pdf_index, PageHalf.FULL, project.settings.dpi, cached_img, stage="render")

    with_img = tmp_path / "with_img.zip"
    res1 = create_bug_report(
        with_img,
        "Önbellekten görüntü",
        project=project,
        active_page=5,
        page_image=None,
        include_page_image=True,
        logs_dir=tmp_path / "bos_log",
        cache_dir=cache_root,
    )
    assert res1.has_page_image is True
    with zipfile.ZipFile(with_img, "r") as zf:
        assert "sayfa.png" in zf.namelist()

    without_img = tmp_path / "without_img.zip"
    res2 = create_bug_report(
        without_img,
        "Görüntüsüz rapor",
        project=project,
        active_page=5,
        page_image=cached_img,
        include_page_image=False,
        logs_dir=tmp_path / "bos_log",
        cache_dir=cache_root,
    )
    assert res2.has_page_image is False
    with zipfile.ZipFile(without_img, "r") as zf:
        assert "sayfa.png" not in zf.namelist()


def test_log_tail_and_crash_traceback_extraction(tmp_path: Path) -> None:
    big_log = tmp_path / "app.log"
    lines = [f"2026-12-06 10:00:{i % 60:02d},000 INFO test: satır {i} ğüşiöç\n" for i in range(400)]
    big_log.write_text("".join(lines), encoding="utf-8")

    tail = read_log_tail(big_log, max_bytes=1024)
    assert tail is not None
    assert "önceki kısımlar kırpıldı" in tail
    assert "satır 399 ğüşiöç" in tail

    crash_text = (
        "=== 2026-12-06 11:00:00 başlatıldı\n"
        "Windows fatal exception: access violation\n"
        '  File "epubarchiver/ui/main_window.py", line 100\n'
    )
    tb = extract_last_traceback(crash_text)
    assert tb is not None
    assert "Windows fatal exception: access violation" in tb

    assert default_report_filename().startswith("EPUBArchiver-hata-raporu-")
    assert default_report_filename().endswith(".zip")


def test_bug_report_masks_windows_username_and_personal_paths(tmp_path: Path) -> None:
    from epubarchiver.bug_report import sanitize_personal_paths

    assert (
        sanitize_personal_paths(r"C:\Users\Şükrü\Masaüstü\kitap.pdf ve D:/Users/TestUser/belge.json")
        == r"C:\Users\<kullanıcı>\Masaüstü\kitap.pdf ve D:/Users/<kullanıcı>/belge.json"
    )

    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    (logs_dir / "app.log").write_text(
        "2026-12-07 09:00:00,000 ERROR Hata:\n"
        "Traceback (most recent call last):\n"
        '  File "C:\\Users\\GizliKullanici\\Desktop\\kitap.pdf", line 1\n'
        "OSError: C:/Users/GizliKullanici/Belgeler/a.epub\n",
        encoding="utf-8",
    )
    (logs_dir / "crash.log").write_text(
        "Fatal Python error: C:\\Users\\GizliKullanici\\AppData\\Local\\EPUBArchiver\n",
        encoding="utf-8",
    )
    out = tmp_path / "masked.zip"
    create_bug_report(
        out,
        r"Dosya C:\Users\GizliKullanici\Belgeler\roman.pdf açılırken bozuldu",
        logs_dir=logs_dir,
        include_page_image=False,
    )
    with zipfile.ZipFile(out, "r") as zf:
        for member in ("rapor.json", "aciklama.txt", "logs/app.log", "logs/crash.log"):
            content = zf.read(member).decode("utf-8")
            assert "GizliKullanici" not in content
            assert "<kullanıcı>" in content


def test_bug_report_includes_launch_fallback_error(tmp_path: Path) -> None:
    from epubarchiver.updater import mark_launch_fallback_notified, record_launch_fallback

    app_dir = tmp_path / "app"
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    record_launch_fallback(
        "0.6.0",
        "Traceback (most recent call last):\n"
        '  File "C:\\Users\\GizliKullanici\\AppData\\Local\\EPUBArchiver\\app\\0.6.0\\epubarchiver\\epub_template.py", line 9\n'
        "ModuleNotFoundError: No module named 'xml.etree'\n",
        app_dir=app_dir,
        fallback_version="0.5.1",
    )
    mark_launch_fallback_notified(app_dir=app_dir)

    out = tmp_path / "fallback_report.zip"
    result = create_bug_report(
        out,
        "Güncelleme açılmadı.",
        logs_dir=logs_dir,
        app_dir=app_dir,
        include_page_image=False,
    )
    assert result.has_traceback is True
    with zipfile.ZipFile(out, "r") as zf:
        assert "logs/launch_fallback.txt" in zf.namelist()
        fallback_txt = zf.read("logs/launch_fallback.txt").decode("utf-8")
        assert "ModuleNotFoundError: No module named 'xml.etree'" in fallback_txt
        assert "GizliKullanici" not in fallback_txt
        assert "<kullanıcı>" in fallback_txt

        rapor = json.loads(zf.read("rapor.json").decode("utf-8"))
        assert rapor["launch_fallback"]["failed_version"] == "0.6.0"
        assert rapor["launch_fallback"]["fallback_version"] == "0.5.1"
        assert "xml.etree" in rapor["launch_fallback"]["error"]
        assert "GizliKullanici" not in rapor["launch_fallback"]["error"]
        assert "xml.etree" in rapor["last_traceback"]
