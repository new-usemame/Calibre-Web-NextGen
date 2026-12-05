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

from contextlib import ExitStack, closing
import ctypes
import errno
from importlib.util import module_from_spec, spec_from_file_location
from inspect import unwrap
import os
from pathlib import Path
import shutil
import sqlite3
import time
from types import SimpleNamespace

import pytest

from cps import catalog_files, db
from cps.catalog_files import catalog_open_watch_supported
from tests.unit.value_map_world import app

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
    type(cdb)._replacement_checked_at = None  # the check interval has elapsed
    reconnected = cdb.reconnect_if_metadata_db_replaced(app_db)
    cdb.ensure_session()
    cdb.session.rollback()
    return reconnected


@pytest.fixture
def library(tmp_path, monkeypatch, request):
    monkeypatch.delenv("DESKTOP_COMPAT_MODE", raising=False)
    if getattr(request, "param", None):
        if not catalog_open_watch_supported():
            pytest.skip("catalog attachment verification needs local Linux file watches")
        monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
        monkeypatch.setenv("DESKTOP_COMPAT_MODE", str(request.param == "desktop"))
    monkeypatch.delenv("NETWORK_SHARE_MODE", raising=False)
    # A real reconnect disposes custom-column tables and changes Books mappings.
    # Give this library its own declarative registry, including its Books class.
    spec = spec_from_file_location("cps._reconnect_test_db", db.__file__)
    library_db = module_from_spec(spec)
    spec.loader.exec_module(library_db)
    catalog = library_db.CalibreDB
    lib = tmp_path / "library #1"
    lib.mkdir()
    _write_library(str(lib / "metadata.db"), ["Existing Book"])
    app_db = str(tmp_path / "app.db")
    sqlite3.connect(app_db).close()
    catalog.config = SimpleNamespace(config_calibre_dir=str(lib), db_configured=False,
                                     invalidate=lambda *a: None)
    try:
        catalog.setup_db(str(lib), app_db)
        yield str(lib), app_db, catalog(expire_on_commit=False, init=True)
    finally:
        catalog.dispose()
        if catalog.engine is not None:
            catalog.engine.dispose()
        library_db.Base.registry.dispose()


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
    engine = cdb.engine
    con = sqlite3.connect(os.path.join(lib, "metadata.db"))
    con.execute("INSERT INTO books(title) VALUES ('Added In Place')")
    con.commit()
    con.close()

    assert _next_request(cdb, app_db) is False
    assert cdb.engine is engine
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
    assert cdb.reconnect_if_metadata_db_replaced(app_db) is False
    assert _titles(cdb) == ["Existing Book"]


def test_the_same_file_under_a_new_inode_number_does_not_reconnect(library):
    # SMB mounted with noserverino renumbers an untouched file.
    lib, app_db, cdb = library
    path = os.path.join(lib, "metadata.db")
    past = time.time() - 60
    os.utime(path, (past, past))  # long settled, so only the guard can stop a reconnect
    assert _next_request(cdb, app_db) is False
    engine = cdb.engine
    staged = os.path.join(lib, ".metadata.db.copy")
    shutil.copy2(path, staged)
    os.replace(staged, path)

    assert _next_request(cdb, app_db) is False
    assert cdb.engine is engine


@pytest.mark.parametrize("library", ["static", "desktop"], indirect=True)
def test_worker_reconnects_after_same_size_and_mtime_replacement(library):
    lib, app_db, cdb = library
    path = os.path.join(lib, "metadata.db")
    # Start with a settled, checkpointed file. The new library fits in the
    # same pages, and a sync tool preserves the timestamps.
    cdb.session.execute(db.text("PRAGMA calibre.wal_checkpoint(TRUNCATE)"))
    past = time.time() - 60
    os.utime(path, (past, past))
    assert _next_request(cdb, app_db) is False
    staged = os.path.join(lib, ".metadata.db.copy")
    shutil.copyfile(path, staged)
    with closing(sqlite3.connect(staged)) as conn, conn:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("UPDATE books SET title = 'Replaced Book'")
    shutil.copystat(path, staged)
    assert os.stat(path).st_size == os.stat(staged).st_size
    os.replace(staged, path)

    assert _next_request(cdb, app_db) is True
    assert _titles(cdb) == ["Replaced Book"]
    attachment = cdb.session.connection().info["catalog_attachments"]["calibre"]
    assert attachment.path == path
    assert attachment.identity == (os.stat(path).st_dev, os.stat(path).st_ino)


@pytest.mark.parametrize("library", ["static"], indirect=True)
def test_old_wal_frames_do_not_follow_main_file_replacement(library):
    lib, app_db, cdb = library
    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Old WAL title'"))
    cdb.session.commit()
    assert os.stat(os.path.join(lib, "metadata.db-wal")).st_size > 0
    _sync_over(lib, ["Replacement title"])
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Replacement title"]


def test_reconnect_failure_does_not_acknowledge_an_unopened_file(library, monkeypatch):
    lib, app_db, cdb = library
    _sync_over(lib, ["Arrived after gap"])
    with monkeypatch.context() as patch:
        patch.setattr(type(cdb), "_reconnect", lambda *args: None)
        assert not _next_request(cdb, app_db)
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Arrived after gap"]


@pytest.mark.parametrize("library", ["static"], indirect=True)
def test_old_wal_reader_delays_adoption_without_losing_frames(library):
    lib, app_db, cdb = library
    with closing(sqlite3.connect(os.path.join(lib, "metadata.db"))) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT title FROM books").fetchall()
        cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Retained WAL title'"))
        cdb.session.commit()
        _sync_over(lib, ["Fresh library"])
        assert not _next_request(cdb, app_db)
        assert _titles(cdb) == ["Retained WAL title"]
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Fresh library"]


@pytest.mark.parametrize("library", ["desktop"], indirect=True)
def test_rollback_writer_delays_adoption_until_rollback(library):
    lib, app_db, cdb = library
    with closing(sqlite3.connect(os.path.join(lib, "metadata.db"))) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE books SET title = 'Uncommitted'")
        _sync_over(lib, ["Replacement"])
        assert not _next_request(cdb, app_db)
        writer.rollback()
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Replacement"]


@pytest.mark.parametrize("library", ["static"], indirect=True)
def test_empty_wal_with_uncommitted_writer_is_not_retired(library):
    lib, app_db, cdb = library
    cdb.session.execute(db.text("PRAGMA calibre.wal_checkpoint(TRUNCATE)")).all()
    with closing(sqlite3.connect(os.path.join(lib, "metadata.db"))) as writer:
        writer.execute("UPDATE books SET title = 'Late old commit'")
        assert os.stat(os.path.join(lib, "metadata.db-wal")).st_size == 0
        _sync_over(lib, ["Replacement"])
        assert not _next_request(cdb, app_db)
        writer.commit()
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Replacement"]


@pytest.mark.parametrize("library", ["static", "desktop"], indirect=True)
@pytest.mark.parametrize("original_returns", [False, True])
def test_file_disappears_inside_real_reconnect_then_returns(library, monkeypatch, original_returns):
    from cps import app
    from cps.api import books

    lib, app_db, cdb = library
    path = os.path.join(lib, "metadata.db")
    staged = path + ".returning"
    original_file = path + ".original"
    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Old WAL title'"))
    cdb.session.commit()
    os.rename(path, original_file)
    _sync_over(lib, ["Recovered"])
    original = cdb.setup_db

    def missing_during_setup(*args):
        os.replace(path, staged)
        return original(*args)

    with monkeypatch.context() as patch:
        patch.setattr(type(cdb), "setup_db", missing_during_setup)
        type(cdb)._replacement_checked_at = None
        assert not cdb.reconnect_if_metadata_db_replaced(app_db)
    assert not os.path.exists(path)
    assert cdb.engine is None
    assert cdb.session_factory is None
    monkeypatch.setattr(books, "calibre_db", cdb)
    with app.test_request_context("/api/v1/books?search=title"):
        response = app.make_response(books.list_books.__wrapped__())
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    os.replace(original_file if original_returns else staged, path)
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Old WAL title" if original_returns else "Recovered"]


@pytest.mark.parametrize("library", ["desktop"], indirect=True)
def test_desktop_attach_does_not_create_a_missing_metadata_db(library, monkeypatch):
    lib, app_db, cdb = library
    path = os.path.join(lib, "metadata.db")
    parked = path + ".parked"
    setup_globals = cdb.setup_db.__func__.__globals__
    make_uri = setup_globals["_metadata_db_uri"]

    def move_before_attach(filename):
        uri = make_uri(filename)
        os.rename(path, parked)
        return uri

    with monkeypatch.context() as patch:
        patch.setitem(setup_globals, "_metadata_db_uri", move_before_attach)
        with pytest.raises(setup_globals["CatalogTemporarilyUnavailable"]):
            _titles(cdb)
    assert not os.path.exists(path)
    os.rename(parked, path)
    assert not _next_request(cdb, app_db)
    assert _titles(cdb) == ["Existing Book"]


@pytest.mark.parametrize("library", ["desktop"], indirect=True)
def test_desktop_request_waits_for_monitor_to_adopt_replacement(library):
    lib, app_db, cdb = library
    setup_globals = cdb.setup_db.__func__.__globals__
    _sync_over(lib, ["Replacement"])
    # A request that arrives before the next monitor tick must not attach the
    # new path while the old database may still have open SQLite sidecars.
    with pytest.raises(setup_globals["CatalogTemporarilyUnavailable"]):
        _titles(cdb)
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Replacement"]


@pytest.mark.parametrize("library", ["static", "desktop"], indirect=True)
def test_reconnect_discards_a_handle_opened_during_an_ancestor_swap(library, monkeypatch):
    lib, app_db, cdb = library
    ancestor = os.path.dirname(lib)
    parked = ancestor + ".parked"
    temporary = ancestor + ".temporary"
    path = os.path.join(lib, "metadata.db")
    _sync_over(lib, ["Intended replacement"])
    os.mkdir(temporary)
    os.mkdir(os.path.join(temporary, os.path.basename(lib)))
    _write_library(os.path.join(temporary, os.path.relpath(path, ancestor)), ["Temporary wrong library"])
    shutil.copyfile(app_db, os.path.join(temporary, os.path.basename(app_db)))
    setup_globals = cdb.setup_db.__func__.__globals__
    attach = setup_globals["_attach_catalog_databases"]
    opened = []

    def swap_at_attach(execute, *args):
        def interleave(statement, parameters):
            if statement != "ATTACH DATABASE ? AS calibre":
                return execute(statement, parameters)
            os.rename(ancestor, parked)
            os.rename(temporary, ancestor)
            try:
                result = execute(statement, parameters)
                opened.append(True)
                return result
            finally:
                os.rename(ancestor, temporary)
                os.rename(parked, ancestor)

        return attach(interleave, *args)

    with monkeypatch.context() as patch:
        patch.setitem(setup_globals, "_attach_catalog_databases", swap_at_attach)
        type(cdb)._replacement_checked_at = None
        assert not cdb.reconnect_if_metadata_db_replaced(app_db)
    assert opened
    assert cdb.session_factory is None
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Intended replacement"]


@pytest.mark.parametrize("library", ["static"], indirect=True)
def test_invalidated_static_connection_reattaches_and_can_reconnect(library):
    lib, app_db, cdb = library
    session = cdb.session
    session.connection().invalidate()
    session.rollback()
    assert _titles(cdb) == ["Existing Book"]
    assert cdb.session.connection().info["catalog_attachments"]["calibre"].identity

    cdb.session.execute(db.text("UPDATE calibre.books SET title = 'Old WAL title'"))
    cdb.session.commit()
    _sync_over(lib, ["Replacement"])
    assert _next_request(cdb, app_db)
    assert _titles(cdb) == ["Replacement"]


def test_replacing_the_symlink_target_adopts_the_new_catalog(library, monkeypatch):
    folder, app_db, connection = library
    folder = Path(folder)
    original = folder / "metadata.db"
    target = folder / "catalog.sqlite"
    replacement = folder / "replacement.sqlite"
    cls = type(connection)
    cls.dispose()
    if cls.engine is not None:
        cls.engine.dispose()
    original.rename(target)
    original.symlink_to(target.name)
    if catalog_files.catalog_open_watch_supported():
        monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    cls.setup_db(str(folder), app_db)
    assert _titles(connection) == ["Existing Book"]
    with closing(sqlite3.connect(target)) as old_reader:
        old_reader.execute("PRAGMA journal_mode = WAL")
        old_reader.execute("UPDATE books SET title = 'Uncheckpointed title'")
        old_reader.commit()
        old_reader.execute("BEGIN")
        assert old_reader.execute("SELECT title FROM books").fetchone() == ("Uncheckpointed title",)
        _write_library(replacement, ["Replacement"])
        os.utime(replacement, (0, 0))
        replacement.replace(target)
        adopted = _next_request(connection, app_db)
        if adopted:
            assert _titles(connection) == ["Replacement"]
    if not adopted:
        assert _next_request(connection, app_db)
    assert _titles(connection) == ["Replacement"]


@pytest.mark.parametrize("desktop", ["true", "false"])
def test_watch_setup_permission_failure_keeps_library_readable(library, monkeypatch, desktop):
    folder, app_db, connection = library
    cls = type(connection)

    def deny_watch(*_):
        ctypes.set_errno(errno.EACCES)
        return -1

    monkeypatch.setattr(catalog_files, "_inotify_functions", lambda: (lambda _: os.dup(0), deny_watch))
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    monkeypatch.setenv("DESKTOP_COMPAT_MODE", desktop)
    cls.setup_db(folder, app_db)
    assert _titles(connection) == ["Existing Book"]
    assert "catalog_attachments" not in connection.session.connection().info


@pytest.fixture
def reconnect(library, monkeypatch, app):
    from cps import admin

    _, app_db, connection = library
    monkeypatch.setattr(admin, "calibre_db", connection)
    monkeypatch.setattr(admin, "config", connection.config)
    monkeypatch.setattr(admin.ub, "app_DB_path", app_db)
    monkeypatch.setattr(admin.cli_param, "reconnect_enable", True)

    def run(trigger):
        if trigger == "monitor":
            type(connection)._replacement_checked_at = None
            return connection.reconnect_if_metadata_db_replaced(app_db)
        if trigger == "admin":
            with app.test_request_context("/shutdown", method="POST", json={"parameter": 2}):
                response = app.make_response(unwrap(admin.shutdown)())
        else:
            with app.test_request_context("/reconnect"):
                response = app.make_response(admin.reconnect())
        if response.status_code == 503:
            assert response.headers["Retry-After"] == "1"
            assert response.get_json()["text"]
            return False
        assert response.status_code == 200
        return True

    return run


@pytest.mark.parametrize("rename_target", [True, False], ids=["rename", "hardlink"])
@pytest.mark.parametrize("trigger", ["monitor", "admin", "endpoint"])
def test_retargeting_the_same_inode_waits_for_the_old_wal(library, rename_target, trigger, reconnect):
    """Changing the attachment name must leave a live WAL with its owning handle."""
    library_dir, app_db, connection = library
    folder = Path(library_dir)
    link = folder / "metadata.db"
    old_target = folder / "old.sqlite"
    new_target = folder / "new.sqlite"
    cls = type(connection)

    cls.dispose()
    if cls.engine is not None:
        cls.engine.dispose()
    link.rename(old_target)
    link.symlink_to(old_target.name)
    cls.setup_db(str(folder), app_db)
    assert _titles(connection) == ["Existing Book"]
    past = time.time() - 60
    os.utime(old_target, (past, past))

    with closing(sqlite3.connect(old_target)) as old_reader:
        old_reader.execute("PRAGMA journal_mode = WAL")
        old_reader.execute("UPDATE books SET title = 'Saved in old WAL'")
        old_reader.commit()
        old_reader.execute("BEGIN")
        assert old_reader.execute("SELECT title FROM books").fetchone() == ("Saved in old WAL",)

        if rename_target:
            old_target.rename(new_target)
        else:
            new_target.hardlink_to(old_target)
        pending_link = folder / "metadata-next"
        pending_link.symlink_to(new_target.name)
        pending_link.replace(link)

        old_engine = connection.engine
        assert reconnect(trigger) is False
        assert connection.engine is old_engine
        assert _titles(connection) == ["Saved in old WAL"]

    assert reconnect(trigger) is True
    assert _titles(connection) == ["Saved in old WAL"]


@pytest.mark.parametrize("library", ["desktop"], indirect=True)
@pytest.mark.parametrize("trigger", ["monitor", "admin", "endpoint"])
def test_desktop_retries_when_the_renamed_catalog_is_safe(library, trigger, reconnect, monkeypatch):
    from cps import web

    library_dir, app_db, connection = library
    folder = Path(library_dir)
    link = folder / "metadata.db"
    old_target = folder / "old.sqlite"
    new_target = folder / "new.sqlite"
    old_wal = folder / "old.sqlite-wal"
    catalog = type(connection)

    catalog.dispose()
    catalog.engine.dispose()
    link.rename(old_target)
    link.symlink_to(old_target.name)
    catalog.setup_db(library_dir, app_db)
    assert _titles(connection) == ["Existing Book"]
    connection.session.close()
    monkeypatch.setattr(web, "calibre_db", connection)
    monkeypatch.setattr(web, "cwa_get_library_location", lambda: library_dir)
    monkeypatch.setattr(web, "_metadata_db_last_good", (None, 0.0))

    def retarget(target):
        pending = folder / "metadata-next"
        pending.symlink_to(target.name)
        pending.replace(link)

    unavailable = catalog.setup_db.__func__.__globals__["CatalogTemporarilyUnavailable"]
    settled_mtime = time.time() - 60
    with ExitStack() as readers:
        with closing(sqlite3.connect(old_target)) as writer:
            writer.execute("PRAGMA journal_mode = WAL")
            writer.execute("UPDATE books SET title = 'Saved in old WAL'")
            writer.commit()
            reader = readers.enter_context(closing(sqlite3.connect(old_target.as_uri() + "?mode=ro", uri=True)))
            reader.execute("BEGIN")
            assert reader.execute("SELECT title FROM books").fetchone() == ("Saved in old WAL",)

        old_target.rename(new_target)
        os.utime(new_target, (settled_mtime, settled_mtime))
        retarget(new_target)
        assert reconnect(trigger) is False
        with pytest.raises(unavailable):
            _titles(connection)

    # A read-only reader can close without checkpointing the committed pages.
    assert old_wal.stat().st_size > 0
    assert reconnect(trigger) is False
    with pytest.raises(unavailable):
        _titles(connection)

    # Restore the filename for SQLite to checkpoint its own WAL. Rename again
    # after that connection closes, so the destination is self-contained.
    new_target.rename(old_target)
    retarget(old_target)
    with closing(sqlite3.connect(old_target)) as original:
        assert original.execute("SELECT title FROM books").fetchone() == ("Saved in old WAL",)
        assert original.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)
    assert not old_wal.exists()
    old_target.rename(new_target)
    os.utime(new_target, (settled_mtime, settled_mtime))
    retarget(new_target)

    # A read-only health probe can still create SQLite sidecars in a writable directory.
    assert web._probe_metadata_db() is False
    assert not (folder / "new.sqlite-wal").exists()
    assert reconnect(trigger) is True
    assert _titles(connection) == ["Saved in old WAL"]
    assert web._probe_metadata_db() is True
