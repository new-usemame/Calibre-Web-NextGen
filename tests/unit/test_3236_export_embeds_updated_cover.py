# SPDX-License-Identifier: GPL-3.0-or-later
"""Metadata export must deliver the current library cover (#3236).

Older Calibre builds skip embedding that cover when calibredb export is
run with --dont-save-cover. The helper therefore lets Calibre write the
sidecar JPEG and deletes it after a successful export.
"""
from pathlib import Path
from types import SimpleNamespace
import hashlib
import os
import shutil
import subprocess
import time
import zipfile

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def export_env(monkeypatch, tmp_path):
    from cps import embed_helper

    monkeypatch.setattr(embed_helper, "config", SimpleNamespace(
        config_calibre_split=False, config_binariesdir="/calibre",
        get_book_path=lambda: str(tmp_path / "library")))
    monkeypatch.setattr(embed_helper, "get_temp_dir", lambda: str(tmp_path))
    monkeypatch.setenv("CWA_METADATA_LOCK_DIR", str(tmp_path))
    monkeypatch.setenv("CWA_EMBED_TIMEOUT", "5")
    monkeypatch.setattr(embed_helper.content_server, "library_target",
                        lambda: SimpleNamespace(args=[], stdin=None))
    from cps.services import calibre_user_plugins
    monkeypatch.setattr(calibre_user_plugins, "apply_to_env", lambda _: None)
    return embed_helper


class _ExportProcess:
    def __init__(self, command, *args, write_cover=True, book_format="epub", **kwargs):
        self.command = command
        self.returncode = 0
        self.destination = Path(command[command.index("--to-dir") + 1])
        self.name = command[command.index("--template") + 1]
        self.book_format = book_format
        self.write_cover = write_cover

    def communicate(self, timeout=None):
        book = self.destination / (self.name + "." + self.book_format)
        book.write_bytes(b"exported-book")
        if self.write_cover:
            (self.destination / (self.name + ".jpg")).write_bytes(b"sidecar-cover")
        return b"", b""


def test_export_omits_dont_save_cover_and_deletes_sidecar(export_env, monkeypatch, tmp_path):
    seen = {}

    def process_open(command, *args, **kwargs):
        seen["command"] = command
        return _ExportProcess(command)

    monkeypatch.setattr(export_env, "process_open", process_open)
    directory, name = export_env._do_calibre_export_blocking(1, "epub")

    assert "--dont-save-cover" not in seen["command"]
    assert "--dont-write-opf" in seen["command"]
    assert directory == str(tmp_path)
    assert (tmp_path / (name + ".epub")).read_bytes() == b"exported-book"
    assert not (tmp_path / (name + ".jpg")).exists()


def test_export_cleans_sidecar_inside_template_directory(export_env, monkeypatch, tmp_path):
    def process_open(command, *args, **kwargs):
        proc = _ExportProcess(command, write_cover=False)

        def communicate(timeout=None):
            export_dir = proc.destination / proc.name
            export_dir.mkdir()
            (export_dir / "Title.epub").write_bytes(b"exported-book")
            (export_dir / "Title.jpg").write_bytes(b"sidecar-cover")
            return b"", b""

        proc.communicate = communicate
        return proc

    monkeypatch.setattr(export_env, "process_open", process_open)
    directory, name = export_env._do_calibre_export_blocking(1, "epub")

    assert name == "Title"
    assert (Path(directory) / "Title.epub").read_bytes() == b"exported-book"
    assert not (Path(directory) / "Title.jpg").exists()


def test_jpeg_export_keeps_the_book_file(export_env, monkeypatch, tmp_path):
    def process_open(command, *args, **kwargs):
        return _ExportProcess(command, book_format="jpg", write_cover=False)

    monkeypatch.setattr(export_env, "process_open", process_open)
    directory, name = export_env._do_calibre_export_blocking(1, "jpg")

    assert (Path(directory) / (name + ".jpg")).read_bytes() == b"exported-book"


def test_sidecar_cleanup_failure_still_returns_the_book(export_env, monkeypatch, tmp_path):
    def process_open(command, *args, **kwargs):
        return _ExportProcess(command)

    real_remove = os.remove

    def flaky_remove(path):
        if str(path).endswith(".jpg"):
            raise OSError("permission denied")
        return real_remove(path)

    monkeypatch.setattr(export_env, "process_open", process_open)
    monkeypatch.setattr(export_env.os, "remove", flaky_remove)
    directory, name = export_env._do_calibre_export_blocking(1, "epub")

    assert (Path(directory) / (name + ".epub")).read_bytes() == b"exported-book"
    assert (tmp_path / (name + ".jpg")).exists()


def test_failed_export_does_not_claim_a_cover_or_book(export_env, monkeypatch, tmp_path):
    monkeypatch.setattr(export_env, "process_open", lambda *a, **kw: SimpleNamespace(
        returncode=1, communicate=lambda **_: (b"", b"export failed")))
    assert export_env._do_calibre_export_blocking(1, "epub") == (None, None)
    assert list(tmp_path.glob("*.jpg")) == []
    assert list(tmp_path.glob("*.epub")) == []


def _run_calibredb(args):
    """Retry when another Calibre process briefly holds the library lock."""
    last = None
    for _ in range(8):
        last = subprocess.run(args, check=False, capture_output=True, text=True)
        if last.returncode == 0:
            return last
        combined = (last.stdout or "") + (last.stderr or "")
        if "Another calibre program" not in combined:
            break
        time.sleep(0.4)
    raise subprocess.CalledProcessError(
        last.returncode, args, output=last.stdout, stderr=last.stderr)


def _calibre_bin(name):
    found = shutil.which(name)
    if found:
        return found
    mac = Path("/Applications/calibre.app/Contents/MacOS") / name
    return str(mac) if mac.is_file() else None


def _write_jpeg(path, color):
    from PIL import Image
    Image.new("RGB", (60, 90), color).save(path, "JPEG", quality=90)


def _epub_cover_bytes(epub_path, dest_dir):
    dest_dir.mkdir(exist_ok=True)
    cover_path = dest_dir / "cover.jpg"
    ebook_meta = _calibre_bin("ebook-meta")
    subprocess.run([ebook_meta, str(epub_path), "--get-cover", str(cover_path)],
                   check=True, stdout=subprocess.DEVNULL)
    return cover_path.read_bytes()


@pytest.mark.requires_calibre
def test_real_export_embeds_updated_library_cover(monkeypatch, tmp_path):
    calibredb = _calibre_bin("calibredb")
    ebook_convert = _calibre_bin("ebook-convert")
    ebook_meta = _calibre_bin("ebook-meta")
    if not (calibredb and ebook_convert and ebook_meta):
        pytest.skip("Calibre tools not installed")

    from cps import embed_helper

    cover_a = tmp_path / "cover_a.jpg"
    cover_b = tmp_path / "cover_b.jpg"
    _write_jpeg(cover_a, (200, 30, 30))
    _write_jpeg(cover_b, (30, 40, 200))

    html = tmp_path / "book.html"
    html.write_text("<html><head><title>Cover Test</title></head>"
                    "<body><p>Hello cover test.</p></body></html>")
    source_epub = tmp_path / "book.epub"
    subprocess.run([ebook_convert, str(html), str(source_epub), "--cover", str(cover_a),
                    "--title", "Cover Test", "--authors", "Tester"],
                   check=True, stdout=subprocess.DEVNULL)

    library = tmp_path / "library"
    library.mkdir()
    _run_calibredb([calibredb, "add", "--with-library", str(library), str(source_epub)])
    _run_calibredb([calibredb, "set_metadata", "--with-library", str(library), "1",
                    "--field", "cover:%s" % cover_b])

    library_epub = next(library.rglob("*.epub"))
    library_cover = next(library.rglob("cover.jpg"))
    original_cover = _epub_cover_bytes(library_epub, tmp_path / "before")
    assert original_cover == cover_a.read_bytes()
    assert library_cover.read_bytes() == cover_b.read_bytes()
    library_epub_hash = hashlib.sha256(library_epub.read_bytes()).hexdigest()

    export_dir = tmp_path / "export"
    export_dir.mkdir()
    monkeypatch.setattr(embed_helper, "config", SimpleNamespace(
        config_calibre_split=False,
        config_binariesdir=str(Path(calibredb).parent),
        get_book_path=lambda: str(library)))
    monkeypatch.setattr(embed_helper, "get_temp_dir", lambda: str(export_dir))
    monkeypatch.setenv("CWA_METADATA_LOCK_DIR", str(tmp_path))
    monkeypatch.setattr(embed_helper.content_server, "library_target",
                        lambda: SimpleNamespace(args=[], stdin=None))
    from cps.services import calibre_user_plugins
    monkeypatch.setattr(calibre_user_plugins, "apply_to_env", lambda _: None)

    directory, name = embed_helper._do_calibre_export_blocking(1, "epub")
    assert directory and name
    exported = Path(directory) / (name + ".epub")
    assert exported.is_file()
    assert _epub_cover_bytes(exported, tmp_path / "after") == cover_b.read_bytes()
    leftovers = [path.name for path in Path(directory).iterdir()
                 if path.suffix.lower() in {".jpg", ".jpeg", ".opf"}]
    assert leftovers == []
    assert hashlib.sha256(library_epub.read_bytes()).hexdigest() == library_epub_hash
    assert library_cover.read_bytes() == cover_b.read_bytes()
    with zipfile.ZipFile(exported) as archive:
        assert archive.testzip() is None
