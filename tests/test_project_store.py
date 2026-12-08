from __future__ import annotations

import json
import os
from pathlib import Path

import pymupdf
import pytest

from epubarchiver import project_store
from epubarchiver.models import Chapter, PageHalf, Style, StyleStatus
from epubarchiver.project_store import ProjectFileError, load, migrate, new_project, save
from tests.conftest import make_page


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    folder = tmp_path / "Şükrü" / "Masaüstü"
    folder.mkdir(parents=True)
    return folder


def make_pdf(path: Path, text: str = "Merhaba") -> Path:
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), text)
    doc.save(path)
    doc.close()
    return path


def sample_project(pdf: Path):
    project = new_project(pdf, title="Kızıl Yükseliş", author="Pierce Brown")
    page = make_page(["“Şimdi gel,” dedi.", "— İstanbul’a gidiyoruz."], number=1)
    page.lines[0].words[0].style = Style.ITALIC
    page.lines[0].words[0].style_status = StyleStatus.APPROVED
    right = make_page(["ikinci yarı"], number=2)
    right.half = PageHalf.RIGHT
    project.pages = [right, page]
    project.chapters = [Chapter("BİRİNCİ BÖLÜM", "p0001-l001")]
    project.character_names = ["Darrow", "Çakal", "İkarus"]
    return project


def test_round_trip_with_turkish_spaced_path(workspace: Path) -> None:
    pdf = make_pdf(workspace / "kitap ı.pdf")
    project = sample_project(pdf)
    target = workspace / "kitap ı.epubproje.json"
    save(project, target)
    raw = target.read_text(encoding="utf-8")
    assert "“Şimdi" in raw and "\\u" not in raw
    assert json.loads(raw)["pdf_path"] == "kitap ı.pdf"
    result = load(target)
    assert result.pdf_found and result.hash_matches is True
    assert result.pdf_abspath == pdf.resolve()
    restored = result.project
    assert [p.number for p in restored.pages] == [1, 2]
    assert restored.pages[0].to_dict() == project.page_by_number(1).to_dict()
    assert restored.pages[1].half is PageHalf.RIGHT
    assert restored.metadata == project.metadata
    assert restored.chapters == project.chapters
    assert restored.settings == project.settings
    assert restored.character_names == ["Darrow", "Çakal", "İkarus"]


def test_backup_written_before_overwrite(workspace: Path) -> None:
    pdf = make_pdf(workspace / "k.pdf")
    project = sample_project(pdf)
    target = workspace / "k.epubproje.json"
    save(project, target)
    first = target.read_text(encoding="utf-8")
    project.metadata.title = "Yeni Başlık"
    save(project, target)
    assert (workspace / "k.epubproje.json.bak").read_text(encoding="utf-8") == first
    assert load(target).project.metadata.title == "Yeni Başlık"
    assert not list(workspace.glob("*.tmp"))


def test_failed_write_keeps_previous_file(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = make_pdf(workspace / "k.pdf")
    project = sample_project(pdf)
    target = workspace / "k.epubproje.json"
    save(project, target)
    before = target.read_text(encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise OSError("disk dolu")

    monkeypatch.setattr(project_store.os, "replace", boom)
    project.metadata.title = "Kayıp"
    with pytest.raises(OSError):
        save(project, target)
    assert target.read_text(encoding="utf-8") == before


def test_hash_mismatch_and_missing_pdf(workspace: Path) -> None:
    pdf = make_pdf(workspace / "k.pdf")
    target = workspace / "k.epubproje.json"
    save(sample_project(pdf), target)
    make_pdf(pdf, "Başka içerik")
    assert load(target).hash_matches is False
    pdf.unlink()
    result = load(target)
    assert not result.pdf_found and result.hash_matches is None


def test_pdf_on_other_folder_stays_relative(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "pdfler" / "a.pdf") if (tmp_path / "pdfler").mkdir() is None else None
    target = tmp_path / "projeler" / "a.epubproje.json"
    save(sample_project(pdf), target)
    assert json.loads(target.read_text(encoding="utf-8"))["pdf_path"] == "../pdfler/a.pdf"
    assert load(target).pdf_found


def test_corrupt_file_reports_backup(workspace: Path) -> None:
    pdf = make_pdf(workspace / "k.pdf")
    target = workspace / "k.epubproje.json"
    save(sample_project(pdf), target)
    save(sample_project(pdf), target)
    target.write_text("{ yarım", encoding="utf-8")
    with pytest.raises(ProjectFileError, match="Yedek"):
        load(target)
    target.write_text("[]", encoding="utf-8")
    with pytest.raises(ProjectFileError):
        load(target)
    target.write_text('{"schema_version": 1}', encoding="utf-8")
    with pytest.raises(ProjectFileError, match="bozuk"):
        load(target)


def test_save_as_other_folder_keeps_pdf_link(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "kitap.pdf")
    project = sample_project(pdf)
    first = tmp_path / "a" / "x.epubproje.json"
    second = tmp_path / "b" / "c" / "y.epubproje.json"
    save(project, first)
    save(project, second)
    assert Path(project.pdf_path).is_absolute()
    loaded = load(second)
    assert loaded.pdf_found
    assert Path(loaded.project.pdf_path).is_absolute()
    save(loaded.project, tmp_path / "z.epubproje.json")
    assert load(tmp_path / "z.epubproje.json").pdf_found


@pytest.mark.parametrize(
    "content",
    [
        '{"schema_version": "x", "pdf_path": "a", "pdf_sha256": "b"}',
        '{"schema_version": -1, "pdf_path": "a", "pdf_sha256": "b"}',
        '{"schema_version": 1, "pdf_path": "a", "pdf_sha256": "b", "settings": []}',
        '{"schema_version": 2, "pdf_path": "a", "pdf_sha256": "b", "character_names": "yanlis"}',
    ],
)
def test_malformed_files_raise_project_error(tmp_path: Path, content: str) -> None:
    target = tmp_path / "p.epubproje.json"
    target.write_text(content, encoding="utf-8")
    with pytest.raises(ProjectFileError):
        load(target)


def test_non_utf8_file_raises_project_error(tmp_path: Path) -> None:
    target = tmp_path / "p.epubproje.json"
    target.write_bytes('{"pdf_path": "ş"}'.encode("cp1254"))
    with pytest.raises(ProjectFileError, match="UTF-8"):
        load(target)
    with pytest.raises(ProjectFileError):
        load(tmp_path / "yok.epubproje.json")


def test_no_temp_files_left_after_save(workspace: Path) -> None:
    pdf = make_pdf(workspace / "k.pdf")
    target = workspace / "k.epubproje.json"
    save(sample_project(pdf), target)
    save(sample_project(pdf), target)
    assert not list(workspace.glob("*.tmp"))


def test_migration_from_v0() -> None:
    legacy = {
        "pdf_path": "a.pdf",
        "pdf_sha256": "x",
        "settings": {"psm": 4, "ocr_lang": "tur", "tesseract_cmd": "C:/t.exe", "dpi": 300},
        "pages": [{"number": 3, "width": 10, "height": 10, "lines": []}],
    }
    data = migrate(dict(legacy))
    assert data["schema_version"] == project_store.SCHEMA_VERSION == 3
    assert data["settings"]["ocr_options"] == {"psm": 4}
    assert data["settings"]["ocr_lang"] == "tr"
    assert "tesseract_cmd" not in data["settings"]
    assert data["pages"][0]["pdf_index"] == 2 and data["pages"][0]["half"] == "full"
    assert data["character_names"] == []
    project = project_store.project_from_dict(legacy)
    assert project.settings.ocr_options == {"psm": 4}
    assert project.character_names == []


def test_migration_from_v1(workspace: Path) -> None:
    pdf = make_pdf(workspace / "eski.pdf")
    v1_file = workspace / "eski.epubproje.json"
    v1_payload = {
        "schema_version": 1,
        "pdf_path": "eski.pdf",
        "pdf_sha256": project_store.pdf_sha256(pdf),
        "metadata": {"title": "Eski Proje", "author": "Yazar", "language": "tr", "uuid": "u1", "cover": None},
        "settings": {"dpi": 300, "ocr_lang": "tr", "ocr_engine": "tesseract", "ocr_options": {"psm": 4}},
        "pages": [],
        "chapters": [],
    }
    v1_file.write_text(json.dumps(v1_payload, ensure_ascii=False), encoding="utf-8")
    loaded = load(v1_file)
    assert loaded.pdf_found and loaded.hash_matches is True
    assert loaded.project.character_names == []
    loaded.project.character_names = ["Roque", "Quinn"]
    save(loaded.project, v1_file)
    raw = json.loads(v1_file.read_text(encoding="utf-8"))
    assert raw["schema_version"] == project_store.SCHEMA_VERSION == 3
    assert raw["character_names"] == ["Roque", "Quinn"]


def test_newer_schema_rejected() -> None:
    with pytest.raises(ProjectFileError, match="daha yeni"):
        migrate({"schema_version": project_store.SCHEMA_VERSION + 1})


def test_relative_path_across_drives_falls_back_to_absolute(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fail(*_args, **_kwargs):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(project_store.os.path, "relpath", fail)
    pdf = tmp_path / "a.pdf"
    assert project_store.relative_pdf_path(pdf, tmp_path / "p.json") == pdf.resolve().as_posix()
    assert os.path.isabs(project_store.relative_pdf_path(pdf, tmp_path / "p.json"))


def test_unrecognized_json_not_migrated_and_logs_full_path(
    workspace: Path, caplog: pytest.LogCaptureFixture
) -> None:
    bad = workspace / "Sabah Yıldızı.epubproje.json"
    bad.write_text('{"alakasiz": 123}', encoding="utf-8")
    with caplog.at_level("INFO", logger="epubarchiver.project_store"):
        with pytest.raises(ProjectFileError, match="pdf_path"):
            load(bad)
    messages = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "Proje şeması" not in messages
    assert str(bad.resolve()) in messages


def test_wrong_extension_rejected(workspace: Path) -> None:
    other = workspace / "terim_sozlugu.json"
    other.write_text('{"pdf_path": "a.pdf", "pdf_sha256": "abc"}', encoding="utf-8")
    with pytest.raises(ProjectFileError, match=project_store.PROJECT_SUFFIX):
        load(other)


def test_backup_corrupt_project_creates_bak(workspace: Path) -> None:
    corrupt = workspace / "bozuk.epubproje.json"
    corrupt.write_text("{}", encoding="utf-8")
    bak = project_store.backup_corrupt_project(corrupt)
    assert bak.is_file()
    assert bak.name.endswith(".bak")
    assert bak.read_text(encoding="utf-8") == "{}"
    assert not corrupt.exists()
