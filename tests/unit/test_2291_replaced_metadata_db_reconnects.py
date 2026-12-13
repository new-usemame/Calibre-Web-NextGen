# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""#2291: a library synced onto the server by a copy tool shows up without a
manual "Reconnect Calibre Database".

Sync tools write a new metadata.db and rename it over the old one. The
engine's single connection stays on the replaced file, so the per-request
snapshot reset still reads the old library. These tests drive the real
``CalibreDB.setup_db`` against a real SQLite library and swap the file the way
rsync/Syncthing do.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from cps import db

SCHEMA = """
CREATE TABLE books (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL DEFAULT 'Unknown',
    sort TEXT, author_sort TEXT, timestamp TIMESTAMP, pubdate TIMESTAMP,
    series_index REAL NOT NULL DEFAULT 1.0, last_modified TIMESTAMP, path TEXT NOT NULL DEFAULT '',
    has_cover INTEGER DEFAULT 0, uuid TEXT);
CREATE TABLE library_id (id INTEGER PRIMARY KEY, uuid TEXT NOT NULL);
INSERT INTO library_id VALUES (1, 'test-library');
CREATE TABLE custom_columns (id INTEGER PRIMARY KEY, label TEXT, name TEXT, datatype TEXT,
    mark_for_delete INTEGER, editable INTEGER, display TEXT, is_multiple INTEGER, normalized INTEGER);
"""

_CLASS_STATE = ("_init", "engine", "config", "session_factory", "_desktop_compat",
                "book_metadata_edits_available",
                "_metadata_db_path", "_metadata_db_identity", "_metadata_db_content",
                "_replacement_checked_at", "_replacement_candidate", "_catalog_handle",
                "_catalog_data_version")


def _write_library(path, titles):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO books(title) VALUES (?)", [(t,) for t in titles])
    con.commit()
    con.close()


def _sync_over(lib, titles, age_seconds=60):
    """Replace metadata.db the way a sync tool does: write beside, rename over."""
    staged = os.path.join(lib, ".metadata.db.partial")
    _write_library(staged, titles)
    if age_seconds:
        past = time.time() - age_seconds
        os.utime(staged, (past, past))
    os.replace(staged, os.path.join(lib, "metadata.db"))


def _titles(cdb):
    cdb.ensure_session()
    return sorted(r[0] for r in cdb.session.execute(db.text("SELECT title FROM calibre.books")))


def _next_request(cdb, app_db):
    """What each request does: the hook, then a fresh snapshot."""
    db.CalibreDB._replacement_checked_at = None  # the check interval has elapsed
    reconnected = db.CalibreDB.reconnect_if_metadata_db_replaced(app_db)
    cdb.ensure_session()
    cdb.session.rollback()
    return reconnected


@contextmanager
def _custom_columns_kept():
    """Closing a library drops every custom column, also those other tests mapped
    onto ``Books`` for good. Without their tables, deleting a book fails there."""
    tables = [t for t in db.Base.metadata.sorted_tables if "custom_column_" in t.key]
    classes = dict(db.cc_classes)
    attributes = {k: v for k, v in vars(db.Books).items() if k.startswith("custom_column_")}
    yield
    for table in tables:
        if table.key not in db.Base.metadata.tables:
            db.Base.metadata._add_table(table.name, table.schema, table)
    db.cc_classes.update(classes)
    for name, value in attributes.items():
        setattr(db.Books, name, value)


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.delenv("DESKTOP_COMPAT_MODE", raising=False)
    monkeypatch.delenv("NETWORK_SHARE_MODE", raising=False)
    saved = {name: getattr(db.CalibreDB, name) for name in _CLASS_STATE}
    lib = tmp_path / "library"
    lib.mkdir()
    _write_library(str(lib / "metadata.db"), ["Existing Book"])
    app_db = str(tmp_path / "app.db")
    sqlite3.connect(app_db).close()
    db.CalibreDB.config = SimpleNamespace(config_calibre_dir=str(lib), db_configured=False,
                                          invalidate=lambda *a: None)
    with _custom_columns_kept():
        db.CalibreDB.setup_db(str(lib), app_db)
        cdb = db.CalibreDB(expire_on_commit=False, init=True)
        yield str(lib), app_db, cdb
        db.CalibreDB.dispose()
    if db.CalibreDB.engine is not None:
        db.CalibreDB.engine.dispose()
    for name, value in saved.items():
        setattr(db.CalibreDB, name, value)


def test_a_synced_library_is_visible_on_the_next_request(library):
    lib, app_db, cdb = library
    assert _titles(cdb) == ["Existing Book"]

    _sync_over(lib, ["Existing Book", "Synced Book"])

    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Existing Book", "Synced Book"]
    # The adopted file is now the baseline: the following request is quiet.
    assert _next_request(cdb, app_db) is False
    assert _titles(cdb) == ["Existing Book", "Synced Book"]


def test_a_file_still_changing_is_adopted_once_it_settles(library):
    lib, app_db, cdb = library
    _sync_over(lib, ["Existing Book", "Half Copied"], age_seconds=0)

    assert _next_request(cdb, app_db) is False
    assert _titles(cdb) == ["Existing Book"]

    # Seen unchanged on the next check: complete, so adopt it.
    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Existing Book", "Half Copied"]


def test_edits_to_the_same_file_do_not_reconnect(library):
    lib, app_db, cdb = library
    engine = db.CalibreDB.engine
    con = sqlite3.connect(os.path.join(lib, "metadata.db"))
    con.execute("INSERT INTO books(title) VALUES ('Added In Place')")
    con.commit()
    con.close()

    assert _next_request(cdb, app_db) is False
    assert db.CalibreDB.engine is engine
    assert _titles(cdb) == ["Added In Place", "Existing Book"]


def test_a_library_missing_mid_swap_is_left_alone_until_it_returns(library):
    lib, app_db, cdb = library
    os.remove(os.path.join(lib, "metadata.db"))

    assert _next_request(cdb, app_db) is False

    _sync_over(lib, ["Existing Book", "Arrived Later"])
    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Arrived Later", "Existing Book"]


def test_checks_are_rate_limited_between_requests(library):
    lib, app_db, cdb = library
    assert _next_request(cdb, app_db) is False  # stamps the check time

    _sync_over(lib, ["Existing Book", "Synced Book"])
    assert db.CalibreDB.reconnect_if_metadata_db_replaced(app_db) is False
    assert _titles(cdb) == ["Existing Book"]


def test_the_same_file_under_a_new_inode_number_does_not_reconnect(library):
    # SMB mounted with noserverino renumbers an untouched file.
    lib, app_db, cdb = library
    path = os.path.join(lib, "metadata.db")
    past = time.time() - 60
    os.utime(path, (past, past))  # long settled, so only the guard can stop a reconnect
    assert _next_request(cdb, app_db) is False
    engine = db.CalibreDB.engine
    staged = os.path.join(lib, ".metadata.db.copy")
    shutil.copy2(path, staged)
    os.replace(staged, path)

    assert _next_request(cdb, app_db) is False
    assert db.CalibreDB.engine is engine


def test_a_sync_behind_a_linked_metadata_db_is_not_overwritten_either(library, tmp_path):
    """SQLite keeps the WAL beside the file the link points to."""
    folder, app_db, cdb = library
    live = os.path.join(folder, "metadata.db")
    store = tmp_path / "store"
    store.mkdir()
    db.CalibreDB.dispose()
    os.replace(live, store / "metadata.db")
    os.symlink(store / "metadata.db", live)
    db.CalibreDB.setup_db(folder, app_db)
    cdb.ensure_session()
    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Old edit'"))
    cdb.session.commit()
    _next_request(cdb, app_db)

    _sync_over(str(store), ["Synced Book"])
    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Synced Book"]


def test_a_synced_library_is_not_overwritten_by_the_old_files_journal(library):
    """The connection to the replaced file keeps its WAL at metadata.db-wal.

    SQLite does not checkpoint or delete that WAL when it closes a file that
    was renamed away, and the next open of metadata.db replays it over the new
    file. Edits made before the swap must not overwrite the synced library.
    """
    lib, app_db, cdb = library
    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Edited before the sync'"))
    cdb.session.commit()
    assert os.path.getsize(os.path.join(lib, "metadata.db-wal")) > 0

    _sync_over(lib, ["Synced Book"])

    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Synced Book"]
    db.CalibreDB.dispose()
    db.CalibreDB.engine.dispose()
    fresh = sqlite3.connect(os.path.join(lib, "metadata.db"))
    try:
        assert [r[0] for r in fresh.execute("SELECT title FROM books")] == ["Synced Book"]
        assert fresh.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        fresh.close()


def test_stopping_after_an_unnoticed_sync_leaves_the_synced_library_intact(library):
    """A swap the server never noticed must survive its shutdown and restart."""
    lib, app_db, cdb = library
    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Edited before the sync'"))
    cdb.session.commit()

    _sync_over(lib, ["Synced Book"])
    db.CalibreDB.dispose()
    db.CalibreDB.engine.dispose()

    fresh = sqlite3.connect(os.path.join(lib, "metadata.db"))
    try:
        assert [r[0] for r in fresh.execute("SELECT title FROM books")] == ["Synced Book"]
    finally:
        fresh.close()


def test_closing_does_not_wait_long_for_another_program_reading_the_library(library):
    """The checkpoint waits for readers; the server must not stall on one."""
    lib, app_db, cdb = library
    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Edited'"))
    cdb.session.commit()
    reader = sqlite3.connect(os.path.join(lib, "metadata.db"))
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM books").fetchone()
    try:
        started = time.monotonic()
        db.CalibreDB.dispose()
        assert time.monotonic() - started < 3
    finally:
        reader.close()


def _titles_in_file(lib):
    """What any other program opening metadata.db reads."""
    con = sqlite3.connect(os.path.join(lib, "metadata.db"))
    try:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        return [r[0] for r in con.execute("SELECT title FROM books")]
    finally:
        con.close()


def _edit(cdb, title):
    cdb.ensure_session()
    cdb.session.execute(db.text("UPDATE calibre.books SET title = :t"), {"t": title})
    cdb.session.commit()


def test_a_sync_waits_for_a_reader_of_the_old_library(library):
    """The old WAL can't be emptied under an older snapshot, so don't switch yet."""
    lib, app_db, cdb = library
    _edit(cdb, "First edit")
    reader = sqlite3.connect(os.path.join(lib, "metadata.db"))
    try:
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM books").fetchone()
        _edit(cdb, "Second edit")
        _sync_over(lib, ["Synced Book"])

        assert _next_request(cdb, app_db) is False
        assert _titles(cdb) == ["Second edit"]
    finally:
        reader.close()

    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Synced Book"]
    assert _titles_in_file(lib) == ["Synced Book"]


def test_closing_from_another_thread_keeps_an_edit_in_progress(library):
    """Every thread shares one SQLite connection; resetting it drops the edit."""
    lib, app_db, cdb = library
    _edit(cdb, "Committed")
    cdb.ensure_session()
    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'In progress'"))

    other = threading.Thread(target=db.CalibreDB.dispose)
    other.start()
    other.join(10)
    cdb.session.commit()

    assert _titles_in_file(lib) == ["In progress"]


def test_another_program_opening_a_synced_library_first_reads_it_unchanged(library):
    """The check between requests empties the WAL, so a later sync is safe."""
    lib, app_db, cdb = library
    _edit(cdb, "Edited before the sync")
    assert _next_request(cdb, app_db) is False

    _sync_over(lib, ["Synced Book"])

    assert _titles_in_file(lib) == ["Synced Book"]


def test_the_server_closes_the_library_when_it_stops(library, monkeypatch):
    from cps.server import WebServer
    lib, app_db, cdb = library
    _edit(cdb, "Edited before the sync")
    _sync_over(lib, ["Synced Book"])
    server = WebServer.__new__(WebServer)
    server.restart = False
    monkeypatch.setattr(WebServer, "_start_gevent", lambda self: None)
    monkeypatch.setattr(WebServer, "_start_tornado", lambda self: None)

    assert server.start() is True

    db.CalibreDB.engine.dispose()
    assert _titles_in_file(lib) == ["Synced Book"]


_OTHER_PROGRAM = """
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute("UPDATE books SET title = 'Added by another program'")
con.commit()
print("committed", flush=True)
sys.stdin.readline()
print(con.execute("SELECT title FROM books").fetchone()[0], flush=True)
con.execute("INSERT INTO books(title) VALUES ('And another')")
con.commit()
con.close()
"""


def test_another_programs_edit_to_the_synced_library_survives(library):
    """calibredb can open the new file before we do; its WAL has the same name."""
    lib, app_db, cdb = library
    assert _next_request(cdb, app_db) is False
    staged = os.path.join(lib, ".metadata.db.partial")
    _write_library(staged, ["Synced Book"])
    con = sqlite3.connect(staged)  # a library that was last open in WAL mode
    con.execute("PRAGMA journal_mode=WAL")
    con.close()
    os.utime(staged, (time.time() - 60,) * 2)
    os.replace(staged, os.path.join(lib, "metadata.db"))
    other = subprocess.Popen([sys.executable, "-c", _OTHER_PROGRAM, os.path.join(lib, "metadata.db")],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline() == "committed\n"

        for _ in range(2):
            db.CalibreDB._empty_catalog_wal()
        assert _next_request(cdb, app_db) is True
        assert _titles(cdb) == ["Added by another program"]

        out, _ = other.communicate("\n", timeout=20)
    finally:
        other.kill()
    assert out == "Added by another program\n"
    assert _titles_in_file(lib) == ["Added by another program", "And another"]


def test_another_programs_edit_to_the_old_library_does_not_reach_the_synced_one(library):
    """calibredb's commit stays in the WAL after it exits, because we hold the file."""
    lib, app_db, cdb = library
    other = subprocess.run([sys.executable, "-c", _OTHER_PROGRAM, os.path.join(lib, "metadata.db")],
                           input="\n", capture_output=True, text=True, timeout=20)
    assert other.returncode == 0, other.stderr
    assert os.path.getsize(os.path.join(lib, "metadata.db-wal")) > 0

    _sync_over(lib, ["Synced Book"])

    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Synced Book"]
    assert _titles_in_file(lib) == ["Synced Book"]


def test_our_edit_just_after_an_unnoticed_sync_does_not_reach_the_synced_library(library):
    lib, app_db, cdb = library
    _sync_over(lib, ["Synced Book"])
    _edit(cdb, "Edited on the replaced file")

    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Synced Book"]
    assert _titles_in_file(lib) == ["Synced Book"]


def test_an_edit_request_leaves_nothing_in_the_write_ahead_log(library, monkeypatch):
    """No request may follow for hours, and the sync can land in between."""
    import cps
    from tests.unit.test_application_factory import _stub_real_bootstrap
    lib, app_db, cdb = library
    services, *_ = _stub_real_bootstrap(monkeypatch)
    application = cps.create_app(cps.config, services)
    with application.test_request_context("/", method="POST"):
        _edit(cdb, "Edited")
        assert os.path.getsize(os.path.join(lib, "metadata.db-wal")) > 0

    assert os.path.getsize(os.path.join(lib, "metadata.db-wal")) == 0
    assert _titles_in_file(lib) == ["Edited"]


def test_a_sync_waits_for_an_unfinished_edit(library):
    """Switching closes the shared connection, and the edit's commit with it."""
    lib, app_db, cdb = library
    _edit(cdb, "First edit")
    db.CalibreDB._empty_catalog_wal()
    cdb.ensure_session()
    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Unfinished'"))
    _sync_over(lib, ["Synced Book"])

    db.CalibreDB._replacement_checked_at = None
    assert db.CalibreDB.reconnect_if_metadata_db_replaced(app_db) is False
    cdb.session.commit()

    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Synced Book"]


def test_a_network_share_library_is_not_locked_up_by_the_wal_check(library, monkeypatch):
    """Without a WAL any read waits for another program's write, for up to 60 s."""
    lib, app_db, cdb = library
    db.CalibreDB.dispose()
    db.CalibreDB.engine.dispose()
    con = sqlite3.connect(os.path.join(lib, "metadata.db"), check_same_thread=False)
    con.execute("PRAGMA journal_mode=DELETE")
    monkeypatch.setenv("NETWORK_SHARE_MODE", "true")
    db.CalibreDB.setup_db(lib, app_db)
    con.execute("BEGIN EXCLUSIVE")
    release = threading.Timer(3, con.rollback)
    release.start()
    started = time.monotonic()
    try:
        assert db.CalibreDB._empty_catalog_wal() is True
        assert time.monotonic() - started < 1
    finally:
        release.join()
        con.close()
