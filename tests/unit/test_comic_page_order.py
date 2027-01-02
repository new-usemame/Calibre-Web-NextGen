# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Mixed-depth comic archives keep natural page order when converted."""

import io
import os
import subprocess
import sys
import types
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = str(Path(__file__).resolve().parents[2] / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from cps.services import comic_page_order  # noqa: E402


def _make_cbz(path: Path, entries: dict[str, bytes]) -> bytes:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path.read_bytes()


def _mixed_entries() -> dict[str, bytes]:
    return {
        "Chapter 10/Page01.png": b"ch10-p1",
        "Chapter 2/Page01.png": b"ch2-p1",
        "Chapter 1/Page02.png": b"ch1-p2",
        "Chapter 1/Page01.png": b"ch1-p1",
        "z_cover.png": b"z-cover",
        "cover.png": b"cover",
        "ComicInfo.xml": b"<ComicInfo><Title>Saga</Title></ComicInfo>",
        "__MACOSX/._cover.png": b"junk-mac",
        ".hidden.png": b"junk-hidden",
        "Chapter 1/.DS_Store": b"junk-ds",
    }


def _page_payloads(cbz_path: Path) -> list[bytes]:
    with zipfile.ZipFile(cbz_path, "r") as zf:
        return [zf.read(n) for n in sorted(zf.namelist()) if n != "ComicInfo.xml"]


def test_mixed_depth_cbz_orders_pages_naturally_and_keeps_original(tmp_path):
    cbz = tmp_path / "My Manga Vol 1.cbz"
    original_bytes = _make_cbz(cbz, _mixed_entries())
    temp = tmp_path / "tmp"
    temp.mkdir()

    with comic_page_order.prepared_comic_input(cbz, temp_parent=temp) as prepared:
        prepared_path = Path(prepared)
        temp_folder = prepared_path.parent
        assert prepared_path != cbz
        assert prepared_path.name == cbz.name
        assert temp_folder.parent == temp

        with zipfile.ZipFile(prepared_path, "r") as zf:
            infos = zf.infolist()
            assert all(info.compress_type == zipfile.ZIP_STORED for info in infos)
            assert all("/" not in info.filename for info in infos)
            assert zf.read("ComicInfo.xml") == b"<ComicInfo><Title>Saga</Title></ComicInfo>"
            page_names = [info.filename for info in infos if info.filename != "ComicInfo.xml"]
            assert page_names == sorted(page_names)
            assert [zf.read(name) for name in page_names] == [
                b"cover", b"z-cover", b"ch1-p1", b"ch1-p2", b"ch2-p1", b"ch10-p1",
            ]

    assert not temp_folder.exists()
    assert cbz.read_bytes() == original_bytes


def test_same_depth_cbz_returns_original_path_untouched(tmp_path):
    cbz = tmp_path / "FlatChapters.cbz"
    original_bytes = _make_cbz(cbz, {
        "ComicInfo.xml": b"<ComicInfo/>",
        "__MACOSX/cover.png": b"junk",
        ".hidden.png": b"junk",
        "Chapter 1/Page01.png": b"ch1-p1",
        "Chapter 2/Page01.png": b"ch2-p1",
        "Chapter 10/Page01.png": b"ch10-p1",
    })
    temp = tmp_path / "tmp"
    temp.mkdir()

    with comic_page_order.prepared_comic_input(cbz, temp_parent=temp) as prepared:
        assert prepared == str(cbz)
        assert list(temp.iterdir()) == []

    assert cbz.read_bytes() == original_bytes


def test_cb7_mixed_depth_repacks_in_order_and_cleans_up(tmp_path):
    py7zr = pytest.importorskip("py7zr")
    src = tmp_path / "src"
    (src / "Chapter 2").mkdir(parents=True)
    (src / "Chapter 10").mkdir(parents=True)
    (src / "cover.png").write_bytes(b"cover")
    (src / "Chapter 2" / "Page01.png").write_bytes(b"ch2-p1")
    (src / "Chapter 10" / "Page01.png").write_bytes(b"ch10-p1")
    (src / "ComicInfo.xml").write_bytes(b"<ComicInfo/>")

    cb7 = tmp_path / "SevenZip Comic.cb7"
    with py7zr.SevenZipFile(cb7, "w") as archive:
        archive.write(src / "Chapter 10" / "Page01.png", "Chapter 10/Page01.png")
        archive.write(src / "Chapter 2" / "Page01.png", "Chapter 2/Page01.png")
        archive.write(src / "cover.png", "cover.png")
        archive.write(src / "ComicInfo.xml", "ComicInfo.xml")
    original_bytes = cb7.read_bytes()
    temp = tmp_path / "tmp"
    temp.mkdir()

    with comic_page_order.prepared_comic_input(cb7, temp_parent=temp) as prepared:
        prepared_path = Path(prepared)
        assert prepared_path.name == "SevenZip Comic.cbz"
        assert _page_payloads(prepared_path) == [b"cover", b"ch2-p1", b"ch10-p1"]
        with zipfile.ZipFile(prepared_path, "r") as zf:
            assert zf.read("ComicInfo.xml") == b"<ComicInfo/>"

    assert list(temp.iterdir()) == []
    assert cb7.read_bytes() == original_bytes


def test_task_convert_uses_ordered_cbz_and_cleans_temp_on_success_and_failure(monkeypatch, tmp_path):
    # Break the cps.helper <-> cps.tasks.convert cycle in a fresh worker.
    import cps.helper  # noqa: F401
    from cps.tasks import convert as convert_mod

    cbz = tmp_path / "Album.cbz"
    original_bytes = _make_cbz(cbz, _mixed_entries())
    temp = tmp_path / "temp"
    temp.mkdir()
    seen = []

    monkeypatch.setattr(convert_mod, "get_temp_dir", lambda: str(temp))
    monkeypatch.setattr(convert_mod, "config", types.SimpleNamespace(
        config_embed_metadata=False, config_calibre="", config_converterpath="/usr/bin/ebook-convert"))

    for rc in (0, 1):
        def fake_open(command, *_a, _rc=rc, **_kw):
            inp = Path(command[1])
            seen.append((inp.name, _page_payloads(inp), inp != cbz))
            return types.SimpleNamespace(
                returncode=_rc, stdout=io.BytesIO(b""), stderr=io.BytesIO(b""),
                wait=lambda timeout=None: _rc, poll=lambda: _rc)

        monkeypatch.setattr(convert_mod, "process_open", fake_open)
        task = convert_mod.TaskConvert(str(cbz)[:-4], 1, "msg", {}, None)
        status, _ = task._convert_calibre(str(cbz)[:-4], ".cbz", ".epub", False)
        assert status == rc
        assert list(temp.iterdir()) == []

    assert len(seen) == 2
    assert all(name == "Album.cbz" and is_tmp and payloads == [
        b"cover", b"z-cover", b"ch1-p1", b"ch1-p2", b"ch2-p1", b"ch10-p1",
    ] for name, payloads, is_tmp in seen)
    assert cbz.read_bytes() == original_bytes


def test_scripts_convert_with_ordered_cbz_and_clean_up_on_failure(monkeypatch, tmp_path):
    import convert_library
    import ingest_processor

    def first_page(command, **_kw):
        Path(command[-1]).write_bytes(_page_payloads(Path(command[1]))[0])

    monkeypatch.setattr(comic_page_order.subprocess, "run", first_page)

    cbz = tmp_path / "Book.cbz"
    original_bytes = _make_cbz(cbz, _mixed_entries())
    tmp_conv = tmp_path / "conv"
    tmp_conv.mkdir()

    # 1. ingest_processor.convert_book on failure
    nbp = object.__new__(ingest_processor.NewBookProcessor)
    nbp.filepath, nbp.filename, nbp.original_filename = str(cbz), cbz.name, cbz.name
    nbp.input_format, nbp.target_format = "cbz", "epub"
    nbp.tmp_conversion_dir = str(tmp_conv) + os.sep
    nbp.calibre_env = os.environ.copy()
    nbp.cwa_settings = {"auto_backup_conversions": False}
    nbp.backup = lambda *a, **k: None

    ingest_seen = []

    def fail_convert(cmd, **_kw):
        ingest_seen.append((Path(cmd[1]).name, _page_payloads(Path(cmd[1]))))
        assert Path(cmd[cmd.index("--cover") + 1]).read_bytes() == b"cover"
        raise subprocess.CalledProcessError(1, cmd, stderr="boom")

    monkeypatch.setattr(ingest_processor, "_run_converter_streaming", fail_convert)
    ok, _ = nbp.convert_book()
    assert not ok
    assert ingest_seen == [("Book.cbz", [b"cover", b"z-cover", b"ch1-p1", b"ch1-p2", b"ch2-p1", b"ch10-p1"])]
    assert not list(tmp_conv.glob("comic-*"))

    # 2. convert_library.convert_to_kepub on failure (intermediate ebook-convert)
    converter = convert_library.LibraryConverter.__new__(convert_library.LibraryConverter)
    converter.current_book, converter.to_convert = 1, [str(cbz)]
    converter.tmp_conversion_dir = str(tmp_conv) + os.sep
    converter.target_format = "kepub"
    converter.calibre_env = os.environ.copy()
    converter.cwa_settings = {"auto_backup_conversions": False}

    lib_seen = []

    def fail_stream(args, env=None):
        lib_seen.append((Path(args[1]).name, _page_payloads(Path(args[1]))))
        assert Path(args[args.index("--cover") + 1]).read_bytes() == b"cover"
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(converter, "_run_streaming", fail_stream)
    ok, _ = converter.convert_to_kepub(str(cbz), ".cbz")
    assert not ok
    assert lib_seen == [("Book.cbz", [b"cover", b"z-cover", b"ch1-p1", b"ch1-p2", b"ch2-p1", b"ch10-p1"])]
    assert not list(tmp_conv.glob("comic-*"))
    assert cbz.read_bytes() == original_bytes
