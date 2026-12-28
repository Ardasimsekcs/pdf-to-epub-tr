from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from epubarchiver import book_removal
from epubarchiver.book_removal import (
    RecycleOutcome,
    delete_book_files,
    files_to_delete,
    send_to_recycle_bin,
)

SHA_A = "a" * 64
SHA_B = "b" * 64


def _make_book_files(
    folder: Path,
    stem: str,
    sha: str = SHA_A,
    *,
    with_pdf: bool = True,
    with_bak: bool = True,
    with_epub: bool = True,
    corrupt_json: bool = False,
) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    pdf = folder / f"{stem}.pdf"
    if with_pdf:
        pdf.write_bytes(b"%PDF-1.4")
    proj = folder / f"{stem}.epubproje.json"
    if corrupt_json:
        proj.write_text("{bozuk", encoding="utf-8")
    else:
        proj.write_text(
            json.dumps({"schema_version": 3, "pdf_path": pdf.name, "pdf_sha256": sha}, ensure_ascii=False),
            encoding="utf-8",
        )
    bak = folder / f"{stem}.epubproje.json.bak"
    if with_bak:
        bak.write_text("{}", encoding="utf-8")
    epub = folder / f"{stem}.epub"
    if with_epub:
        epub.write_bytes(b"epub")
    return {"pdf": pdf, "proj": proj, "bak": bak, "epub": epub}


def _make_cache(cache_base: Path, name: str) -> Path:
    folder = cache_base / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "0001.png").write_bytes(b"png")
    return folder


def _fake_recycle_ok(called: list[list[Path]]):
    def recycler(paths: Any) -> RecycleOutcome:
        batch = [Path(p) for p in paths]
        called.append(batch)
        for p in batch:
            p.unlink()
        return RecycleOutcome(code=0, aborted=False)

    return recycler


def test_deletes_project_bak_and_cache_while_keeping_pdf_epub_and_neighbors(tmp_path: Path) -> None:
    folder = tmp_path / "Şükrü Masaüstü" / "Kitaplık"
    files = _make_book_files(folder, "Kızıl Yükseliş", SHA_A)
    neighbor = folder / "Kızıl Yükseliş.epubproje.json.tmp"
    neighbor.write_text("keep", encoding="utf-8")
    note = folder / "notlar.txt"
    note.write_text("keep", encoding="utf-8")

    cache_base = tmp_path / "cache"
    cache_a = _make_cache(cache_base, SHA_A)
    cache_b = _make_cache(cache_base, SHA_B)

    other = _make_book_files(tmp_path / "baska", "Altın Oğul", SHA_B)
    called: list[list[Path]] = []

    res = delete_book_files(
        files["proj"],
        [other["proj"]],
        cache_base=cache_base,
        recycler=_fake_recycle_ok(called),
    )

    assert res.status == "deleted" and res.cache_deleted and res.remaining == ()
    assert called == [[files["proj"]], [files["bak"]]]  # two separate calls: project first, then .bak
    assert not files["proj"].exists() and not files["bak"].exists()
    assert files["pdf"].is_file() and files["epub"].is_file() and neighbor.is_file() and note.is_file()
    assert not cache_a.exists() and cache_b.is_dir()


def test_refuses_non_project_files_directories_and_wildcards(tmp_path: Path) -> None:
    pdf = tmp_path / "kitap.pdf"
    pdf.write_bytes(b"%PDF")
    epub = tmp_path / "kitap.epub"
    epub.write_bytes(b"epub")
    folder = tmp_path / "klasor.epubproje.json"
    folder.mkdir()

    called: list[list[Path]] = []
    for bad in (pdf, epub, folder, tmp_path / "*.epubproje.json", tmp_path / "a?.epubproje.json"):
        res = delete_book_files(bad, [], cache_base=tmp_path / "cache", recycler=_fake_recycle_ok(called))
        assert res.status == "failed"
    assert called == []
    assert pdf.is_file() and epub.is_file() and folder.is_dir()


def test_locked_file_aborted_warning_and_zero_code_still_exists(tmp_path: Path) -> None:
    files = _make_book_files(tmp_path / "k", "Kitap", SHA_A)
    cache_base = tmp_path / "cache"
    cache_a = _make_cache(cache_base, SHA_A)

    # Locked project file: .bak is NEVER sent to recycler and stays untouched
    called: list[list[Path]] = []

    def fail_locked(paths: Any) -> RecycleOutcome:
        called.append([Path(p) for p in paths])
        return RecycleOutcome(code=32, aborted=False)

    locked = delete_book_files(
        files["proj"],
        [],
        cache_base=cache_base,
        recycler=fail_locked,
    )
    assert locked.status == "failed" and "kullanılıyor" in locked.error and not locked.cache_deleted
    assert called == [[files["proj"]]]
    assert files["proj"].is_file() and files["bak"].is_file() and cache_a.is_dir()

    # User cancelled Windows permanent-delete warning on project -> .bak untouched
    called.clear()

    def abort_proj(paths: Any) -> RecycleOutcome:
        called.append([Path(p) for p in paths])
        return RecycleOutcome(code=0, aborted=True)

    aborted = delete_book_files(
        files["proj"],
        [],
        cache_base=cache_base,
        recycler=abort_proj,
    )
    assert aborted.status == "aborted" and not aborted.cache_deleted
    assert called == [[files["proj"]]]
    assert files["proj"].is_file() and files["bak"].is_file() and cache_a.is_dir()

    # Shell returned 0 but file did not actually go away
    phantom = delete_book_files(
        files["proj"],
        [],
        cache_base=cache_base,
        recycler=lambda _paths: RecycleOutcome(code=0, aborted=False),
    )
    assert phantom.status == "failed" and not phantom.cache_deleted
    assert files["proj"].is_file() and cache_a.is_dir()


def test_partial_delete_project_gone_but_bak_fails_or_aborts(tmp_path: Path) -> None:
    cache_base = tmp_path / "cache"
    for bak_outcome in (RecycleOutcome(code=32, aborted=False), RecycleOutcome(code=0, aborted=True)):
        sub = tmp_path / ("fail" if bak_outcome.code else "abort")
        files = _make_book_files(sub, "Kitap", SHA_A)
        cache_a = _make_cache(cache_base, SHA_A)
        calls: list[list[Path]] = []

        def recycle_step(paths: Any, outcome: RecycleOutcome = bak_outcome) -> RecycleOutcome:
            batch = [Path(p) for p in paths]
            calls.append(batch)
            if batch == [files["proj"]]:
                files["proj"].unlink()
                return RecycleOutcome(code=0, aborted=False)
            return outcome

        res = delete_book_files(files["proj"], [], cache_base=cache_base, recycler=recycle_step)
        assert calls == [[files["proj"]], [files["bak"]]]
        assert res.status == "partial" and res.remaining == (files["bak"],) and res.cache_deleted
        assert not files["proj"].exists() and files["bak"].is_file() and not cache_a.exists()


def test_already_gone_skips_recycler_and_keeps_bak_and_cache(tmp_path: Path) -> None:
    files = _make_book_files(tmp_path / "k", "Kitap", SHA_A)
    cache_base = tmp_path / "cache"
    cache_a = _make_cache(cache_base, SHA_A)
    files["proj"].unlink()

    called: list[list[Path]] = []
    res = delete_book_files(files["proj"], [], cache_base=cache_base, recycler=_fake_recycle_ok(called))
    assert res.status == "already_gone" and not res.cache_deleted
    assert called == [] and files["bak"].is_file() and cache_a.is_dir()


@pytest.mark.parametrize(
    "bad_sha",
    ["", "..", "../kurban", "A" * 64, "a" * 63, "g" * 64, "a" * 31 + "/b" + "a" * 31],
)
def test_bad_sha_never_deletes_any_cache_directory(tmp_path: Path, bad_sha: str) -> None:
    cache_base = tmp_path / "cache"
    victim = tmp_path / "kurban"
    victim.mkdir()
    _make_cache(cache_base, SHA_A)
    files = _make_book_files(tmp_path / "k", "Kitap", bad_sha)
    called: list[list[Path]] = []

    res = delete_book_files(files["proj"], [], cache_base=cache_base, recycler=_fake_recycle_ok(called))
    assert res.status == "deleted" and not res.cache_deleted
    assert victim.is_dir() and (cache_base / SHA_A).is_dir()


def test_cache_kept_when_shared_unreadable_other_corrupt_or_missing_pdf(tmp_path: Path) -> None:
    cache_base = tmp_path / "cache"
    cache_a = _make_cache(cache_base, SHA_A)

    # 1) Shared sha with another recent book
    b1 = _make_book_files(tmp_path / "b1", "Bir", SHA_A)
    b2 = _make_book_files(tmp_path / "b2", "Iki", SHA_A)
    res = delete_book_files(b1["proj"], [b2["proj"]], cache_base=cache_base, recycler=_fake_recycle_ok([]))
    assert res.status == "deleted" and not res.cache_deleted and cache_a.is_dir()

    # 2) Other recent book is missing (e.g. unplugged USB) or unreadable/corrupt
    b3 = _make_book_files(tmp_path / "b3", "Uc", SHA_A)
    missing_usb = tmp_path / "usb" / "YOK.epubproje.json"
    res2 = delete_book_files(b3["proj"], [missing_usb], cache_base=cache_base, recycler=_fake_recycle_ok([]))
    assert res2.status == "deleted" and not res2.cache_deleted and cache_a.is_dir()

    b4 = _make_book_files(tmp_path / "b4", "Dort", SHA_A)
    corrupt_other = _make_book_files(tmp_path / "bozuk_diger", "Bozuk", SHA_B, corrupt_json=True)
    res3 = delete_book_files(b4["proj"], [corrupt_other["proj"]], cache_base=cache_base, recycler=_fake_recycle_ok([]))
    assert res3.status == "deleted" and not res3.cache_deleted and cache_a.is_dir()

    # 3) PDF missing -> cache stays
    b5 = _make_book_files(tmp_path / "b5", "Bes", SHA_A, with_pdf=False)
    res4 = delete_book_files(b5["proj"], [], cache_base=cache_base, recycler=_fake_recycle_ok([]))
    assert res4.status == "deleted" and not res4.cache_deleted and cache_a.is_dir()

    # 4) Target project JSON is corrupt -> project deleted, cache stays
    b6 = _make_book_files(tmp_path / "b6", "Alti", SHA_A, corrupt_json=True)
    res5 = delete_book_files(b6["proj"], [], cache_base=cache_base, recycler=_fake_recycle_ok([]))
    assert res5.status == "deleted" and not res5.cache_deleted and cache_a.is_dir()

    # 5) Pathological JSON in another book (deep nesting, >4300-digit int) never crashes
    #    deletion and conservatively preserves cache
    for idx, payload in enumerate(("[" * 2500 + "]" * 2500, '{"big": ' + ("9" * 5000) + "}")):
        evil_other = tmp_path / f"evil_{idx}" / "Bozuk.epubproje.json"
        evil_other.parent.mkdir(parents=True, exist_ok=True)
        evil_other.write_text(payload, encoding="utf-8")
        target = _make_book_files(tmp_path / f"ok_{idx}", "Saglam", SHA_A)
        res_evil = delete_book_files(target["proj"], [evil_other], cache_base=cache_base, recycler=_fake_recycle_ok([]))
        assert res_evil.status == "deleted" and not res_evil.cache_deleted and cache_a.is_dir()

    # 6) Pathological JSON / pdf_path in the target project itself never crashes and keeps cache
    self_payloads = [
        "[" * 2500 + "]" * 2500,
        '{"big": ' + ("9" * 5000) + "}",
        json.dumps({"pdf_sha256": SHA_A, "pdf_path": "a\x00b.pdf"}),
        json.dumps({"pdf_sha256": SHA_A, "pdf_path": "x" * 20000}),
    ]
    for idx, payload in enumerate(self_payloads):
        self_evil = tmp_path / f"self_evil_{idx}" / "Hedef.epubproje.json"
        self_evil.parent.mkdir(parents=True, exist_ok=True)
        self_evil.write_text(payload, encoding="utf-8")
        res_self = delete_book_files(self_evil, [], cache_base=cache_base, recycler=_fake_recycle_ok([]))
        assert res_self.status == "deleted" and not res_self.cache_deleted and cache_a.is_dir()


def test_cache_junction_and_rmtree_failure_are_safe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_base = tmp_path / "cache"
    cache_a = _make_cache(cache_base, SHA_A)

    # Junction check refuses to delete cache
    b1 = _make_book_files(tmp_path / "j", "Junc", SHA_A)
    monkeypatch.setattr(book_removal, "_is_junction", lambda p: p == cache_a)
    res = delete_book_files(b1["proj"], [], cache_base=cache_base, recycler=_fake_recycle_ok([]))
    assert res.status == "deleted" and not res.cache_deleted and cache_a.is_dir()

    # rmtree OSError only logs and still reports deleted
    monkeypatch.setattr(book_removal, "_is_junction", lambda _p: False)
    monkeypatch.setattr(book_removal.shutil, "rmtree", lambda _p: (_ for _ in ()).throw(PermissionError("kilitli")))
    b2 = _make_book_files(tmp_path / "r", "Rmtree", SHA_A)
    res2 = delete_book_files(b2["proj"], [], cache_base=cache_base, recycler=_fake_recycle_ok([]))
    assert res2.status == "deleted" and not res2.cache_deleted and cache_a.is_dir()


def test_long_path_does_not_crash_or_unlink(tmp_path: Path) -> None:
    # Build a path > 260 chars and verify delete_book_files handles it gracefully without unlinking
    deep = tmp_path
    for i in range(10):
        deep = deep / f"cok_uzun_klasor_adi_{i:02d}_0123456789"
    long_proj = deep / "uzun_kitap.epubproje.json"
    assert len(str(long_proj)) > 260
    # Whether the OS allows creating it or not, calling delete_book_files never crashes
    res = delete_book_files(
        long_proj,
        [],
        cache_base=tmp_path / "cache",
        recycler=lambda _paths: RecycleOutcome(code=206, aborted=False),
    )
    assert res.status in ("already_gone", "failed")


def test_send_to_recycle_bin_uses_expected_flags_and_double_nul(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, Any] = {}

    def fake_op(ptr: Any) -> int:
        op = ptr._obj
        captured["hwnd"] = op.hwnd
        captured["wFunc"] = op.wFunc
        captured["fFlags"] = op.fFlags
        # Read double-NUL-terminated wchar buffer from pFrom address
        addr = op.pFrom
        raw: list[str] = []
        offset = 0
        while True:
            ch = book_removal.ctypes.c_wchar.from_address(addr + offset).value
            raw.append(ch)
            offset += book_removal.ctypes.sizeof(book_removal.ctypes.c_wchar)
            if len(raw) >= 2 and raw[-1] == "\x00" and raw[-2] == "\x00":
                break
        captured["pFrom"] = "".join(raw)
        op.fAnyOperationsAborted = True
        return 0

    fake_shell32 = SimpleNamespace(SHFileOperationW=SimpleNamespace(__call__=fake_op))

    class FakeFn:
        argtypes: Any = None
        restype: Any = None

        def __call__(self, ptr: Any) -> int:
            return fake_op(ptr)

    fake_shell32 = SimpleNamespace(SHFileOperationW=FakeFn())
    monkeypatch.setattr(book_removal.ctypes, "windll", SimpleNamespace(shell32=fake_shell32))

    p1 = tmp_path / "a.epubproje.json"
    p2 = tmp_path / "a.epubproje.json.bak"
    out = send_to_recycle_bin([p1, p2], hwnd=12345)

    assert out == RecycleOutcome(code=0, aborted=True)
    assert captured["hwnd"] == 12345
    assert captured["wFunc"] == 0x0003  # FO_DELETE
    assert captured["fFlags"] == 0x4040  # FOF_ALLOWUNDO | FOF_WANTNUKEWARNING (no FOF_NOCONFIRMATION)
    assert not (captured["fFlags"] & 0x0010)  # no FOF_NOCONFIRMATION
    assert not (captured["fFlags"] & 0x0004)  # no FOF_SILENT
    assert not (captured["fFlags"] & 0x0400)  # no FOF_NOERRORUI
    assert captured["pFrom"] == f"{p1.resolve()}\x00{p2.resolve()}\x00\x00"
    assert files_to_delete(p1) == []
