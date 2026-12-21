# SPDX-License-Identifier: GPL-3.0-or-later
"""An exported EPUB can still address the library's exact page (#324)."""
import shutil
import sqlite3
import subprocess
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest

from cps import config, constants, helper
from cps.progress_syncing.models import BookFormatChecksum, ensure_checksum_table
from cps.services.epub_fingerprint import text_fingerprint
from cps.services.koreader_position import file_digest
from tests.unit.test_share_place_web_gates import browser, cfi_of, resume, save
from tests.unit.share_place_span_world import (
    EPUB_FIXTURE, LibraryWorld, _now, after_now, span_location, span_rows, sw,  # noqa: F401
)

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def disk(monkeypatch):
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "1")
    monkeypatch.setattr(LibraryWorld, "on_disk", True)


def rewrite(path, change):
    with zipfile.ZipFile(path) as z:
        files = {name: z.read(name) for name in z.namelist()}
    opf = next(name for name in files if name.endswith(".opf"))
    if change == "order":
        files[opf] = files[opf].replace(b'idref="item3"', b'idref="swap"').replace(
            b'idref="item4"', b'idref="item3"').replace(b'idref="swap"', b'idref="item4"')
    elif change == "text":
        files[span_rows()[100]["source"]] += b"\n"
    elif change == "css":
        files["OEBPS/0.css"] += b"\np { white-space: pre-wrap }\n"
    else:
        files[opf] += b"\n"
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)


def download(sw, tmp_path, monkeypatch, embed):
    from cps.web import web
    binary = Path(shutil.which("calibredb") or "/Applications/calibre.app/Contents/MacOS/calibredb")
    monkeypatch.setattr(config, "config_calibre_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(config, "config_unicode_filename", False, raising=False)
    monkeypatch.setattr(config, "config_calibre_split", False, raising=False)
    monkeypatch.setattr(config, "config_embed_metadata", embed, raising=False)
    monkeypatch.setattr(config, "config_binariesdir", str(binary.parent), raising=False)
    monkeypatch.setenv("CWA_METADATA_LOCK_DIR", str(tmp_path))
    if embed:
        if binary.is_file():
            subprocess.run([str(binary), "add", "--with-library", str(sw.root), EPUB_FIXTURE],
                           check=True)
        else:
            def export(*args):
                copy = tmp_path / "export.epub"
                shutil.copyfile(sw.epub, copy)
                rewrite(copy, "opf")
                return str(tmp_path), "export"
            monkeypatch.setattr(helper, "do_calibre_export", export)
    # LibraryWorld puts unqualified models in main. The resume worker reads
    # metadata.db independently, so use the production layout for these rows.
    conn = sw.session.connection()
    conn.exec_driver_sql("CREATE TABLE calibre.books AS SELECT * FROM main.books")
    conn.exec_driver_sql("CREATE TABLE calibre.book_format_checksums AS SELECT * FROM main.book_format_checksums")
    conn.exec_driver_sql("DROP TABLE main.book_format_checksums")
    sw.reader.role |= constants.ROLE_VIEWER
    sw.session.commit()
    sw.enable_web()
    sw.app.register_blueprint(web)
    sw.web = sw.browser("reader")
    browser(sw, checked=True)
    response = sw.web.get("/download/1/epub")
    assert response.status_code == 200
    path = tmp_path / "reader.epub"
    path.write_bytes(response.data)
    digest = file_digest(path)
    assert (digest != sw.digest) == embed
    if embed:
        with zipfile.ZipFile(path) as served, zipfile.ZipFile(sw.epub) as original:
            changed = [n for n in original.namelist() if original.read(n) != served.read(n)]
            assert len(changed) == 1 and changed[0].endswith(".opf")
    assert sw.session.query(BookFormatChecksum).filter_by(checksum=digest).count()
    return digest


@pytest.mark.parametrize("change", ["export", "opf", "text", "order", "css", "other"])
def test_round_trip(sw, tmp_path, monkeypatch, change):
    digest = download(sw, tmp_path, monkeypatch, change == "export")
    if change == "other":
        sw.add_book(2, "Other")
        sw.session.query(BookFormatChecksum).filter_by(checksum=digest).update({"book": 2})
        sw.session.add(BookFormatChecksum(book=1, format="EPUB", checksum=digest))
        sw.session.commit()
    if change != "export":
        rewrite(sw.epub, change)
    assert file_digest(sw.epub) != digest
    sw.koreader("koreader-1", "KOReader", checked=True)
    device = sw.kobo_device("Kobo", checked=True)
    sw.download(device)
    own, sent, later = (span_rows()[i] for i in (5, 100, 300))
    sw.put(device, own["source"], own["span"], 5, _now() - timedelta(hours=1))
    sw.settle(device)
    sw.push(sent["xpointer"], 30, document=digest)
    exact = change in ("export", "opf")
    expected = sent if exact else own
    assert sw.synced_location(device) == span_location(expected["source"], expected["span"])
    words = sw.client.get(f"/kosync/syncs/progress/{digest}?position_kinds=locator,percentage,anchor",
                          headers=LibraryWorld.basic("reader"))
    assert words.status_code == 200
    assert bool(words.get_json().get("anchor")) == exact
    offered = resume(sw)["resume"]
    assert offered["percentage"] == pytest.approx(30)
    assert offered.get("cfi") == (cfi_of(sw, sent) if exact else None)
    sw.put(device, later["source"], later["span"], 80, after_now(5))
    percent, progress = sw.pull(document=digest)
    assert percent > 30
    assert progress == (later["xpointer"] if exact else None)


def test_browser_to_download(sw, tmp_path, monkeypatch):
    digest = download(sw, tmp_path, monkeypatch, False)
    rewrite(sw.epub, "opf")
    sw.koreader("koreader-1", "KOReader", checked=True)
    sent = span_rows()[100]
    save(sw, 30, cfi_of(sw, sent))
    assert sw.pull(document=digest) == (30, sent["xpointer"])


def test_migration():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE books (id INTEGER PRIMARY KEY);
        INSERT INTO books VALUES(1);
        CREATE TABLE book_format_checksums (id INTEGER PRIMARY KEY, book INTEGER,
            format TEXT, checksum TEXT, version TEXT, created TEXT);
        INSERT INTO book_format_checksums VALUES(1,1,'EPUB','old','koreader','today');
    """)
    for _ in range(2):
        ensure_checksum_table(db)
        assert db.execute("SELECT checksum, text_fingerprint FROM book_format_checksums").fetchall() == [
            ("old", None)]


@pytest.mark.parametrize("problem", ["duplicate", "encrypted", "missing", "bad_zip"])
def test_no_proof_for_ambiguous_or_unreadable_epub(tmp_path, problem):
    path = tmp_path / "odd.epub"
    if problem == "bad_zip":
        path.write_bytes(b"broken")
    else:
        with zipfile.ZipFile(EPUB_FIXTURE) as original, zipfile.ZipFile(path, "w") as z:
            for name in original.namelist():
                if problem == "missing" and name == span_rows()[100]["source"]:
                    continue
                z.writestr(name, original.read(name))
            if problem == "duplicate":
                with pytest.warns(UserWarning):
                    z.writestr("META-INF/container.xml", original.read("META-INF/container.xml"))
            elif problem == "encrypted":
                z.writestr("META-INF/encryption.xml", b"<encryption/>")
    assert text_fingerprint(path) is None


def test_no_proof_before_migration_or_when_read_only():
    from cps.services.koreader_position import recorded_fingerprint
    from cps.progress_syncing.checksums.manager import calculate_and_store_checksum
    db = sqlite3.connect(":memory:")
    digest = file_digest(EPUB_FIXTURE)
    assert recorded_fingerprint(1, digest, db) is None
    db.execute("CREATE TABLE book_format_checksums (id INTEGER PRIMARY KEY, book, format, "
               "checksum, version, created)")
    assert calculate_and_store_checksum(1, "EPUB", EPUB_FIXTURE, db) == digest
    db.execute("PRAGMA query_only=ON")
    ensure_checksum_table(db)
    assert recorded_fingerprint(1, digest, db) is None
    assert calculate_and_store_checksum(1, "EPUB", EPUB_FIXTURE, db) == digest
