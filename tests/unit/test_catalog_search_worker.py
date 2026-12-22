# SPDX-License-Identifier: GPL-3.0-or-later
"""The gevent catalog worker must paginate the same visible books as Flask."""
from contextlib import closing
from datetime import datetime
from io import BytesIO
from pathlib import Path
import shutil
import sqlite3
from threading import get_ident
from types import SimpleNamespace
from unittest.mock import patch

import gevent
import pytest
from gevent.pywsgi import Input
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from cps import app, constants, db, ub
from cps import catalog_files
from cps.services import catalog_search_worker as worker

pytestmark = pytest.mark.unit


@pytest.fixture
def search(tmp_path, monkeypatch, request):
    from cps.api import books

    if not catalog_files.catalog_open_watch_supported():
        pytest.skip("catalog attachment verification needs local Linux file watches")
    app_path = tmp_path / "app.db"
    app_engine = ub._create_app_db_engine(app_path)
    ub._track_search_settings_file(app_engine)
    ub.Base.metadata.create_all(app_engine, tables=[
        ub.User.__table__, ub.ArchivedBook.__table__, ub.ReadBook.__table__, ub.UserHiddenBook.__table__,
        ub.UserLibraryBook.__table__, ub.UserBookCover.__table__, ub.Shelf.__table__, ub.BookShelf.__table__,
        ub.BookRating.__table__, ub.FavoriteBook.__table__,
    ])
    app_engine.dispose()  # The bootstrap connection created the file.

    (tmp_path / "metadata.db").touch()
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={
        "uri": True, "check_same_thread": False, "factory": db._SerializedSqliteConnection})
    with engine.begin() as conn:
        db._attach_search_catalog(conn, catalog_files.CatalogFile.at_path(tmp_path / "metadata.db"),
                                  catalog_files.CatalogFile.at_path(app_path))
        db._register_sqlite_udfs(conn.connection, None)
        db.Base.metadata.create_all(conn.execution_options(schema_translate_map={None: "calibre"}))

    config = SimpleNamespace(config_restricted_column=0, config_read_column=0,
                             config_books_per_page=2, config_anonbrowse=1)
    viewer = SimpleNamespace(id=1, is_authenticated=True, is_anonymous=False, filter_language=lambda: "all",
                             list_allowed_tags=lambda: [""], list_denied_tags=lambda: [""],
                             allowed_column_value="", denied_column_value="", has_own_library=False)
    monkeypatch.setattr(books, "config", config)
    monkeypatch.setattr(db, "current_user", viewer)
    monkeypatch.setattr(books, "current_user", viewer)
    if not getattr(request, "param", False):
        monkeypatch.setattr(books, "_rows_to_items", lambda rows, _, **kwargs: [row.Books.id for row in rows])
    monkeypatch.setattr(worker, "_pool", None)
    monkeypatch.setattr(worker, "_admission", None)
    monkeypatch.setattr(worker, "_running", None)
    monkeypatch.delenv("CWNG_EXPERIMENTAL_SEARCH_THREADS", raising=False)
    monkeypatch.delenv("CWNG_EXPERIMENTAL_SEARCH_ADMISSION", raising=False)

    with Session(engine) as session, Session(app_engine) as app_session:
        cdb = object.__new__(db.CalibreDB)
        cdb.session = session
        cdb.engine = engine
        cdb._metadata_db_path = str(tmp_path / "metadata.db")
        identity = (tmp_path / "metadata.db").stat()
        cdb._metadata_db_identity = (identity.st_dev, identity.st_ino)
        cdb.config = config
        cdb.get_cc_columns = lambda *args, **kwargs: []
        monkeypatch.setattr(books, "calibre_db", cdb)
        monkeypatch.setattr(ub, "session", app_session)

        for book_id, day in [(1, 3), (2, 2), (3, 2), (4, 1), (5, 4)]:
            stamp = datetime(2026, 1, day)
            book = db.Books("Café", "Café", "", stamp, stamp, "1.0", stamp,
                            f"book-{book_id}", 0, [], [])
            book.id = book_id
            session.add(book)
        session.commit()
        app_session.add(ub.UserHiddenBook(user_id=viewer.id, book_id=5))
        app_session.commit()

        def request_books(*, gevent_input=True, **params):
            environ = {"wsgi.input": Input(BytesIO(), 0)} if gevent_input else {}
            with app.test_request_context("/api/v1/books", query_string={"search": "cafe", **params},
                                          environ_overrides=environ):
                return app.make_response(books.list_books.__wrapped__())

        try:
            yield request_books
        finally:
            if worker._pool is not None:
                worker._pool.kill()
    engine.dispose()
    app_engine.dispose()


@pytest.mark.parametrize(("params", "single_scan", "expected"), [
    ({"page": 1}, False, [1, 3]),
    ({"page": 1}, True, [1, 3]),
    ({"page": 2}, True, [2, 4]),
    ({"page": 3}, True, []),
])
def test_worker_matches_inline_page(search, monkeypatch, params, single_scan, expected):
    monkeypatch.delenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", raising=False)
    inline = search(**params).get_json()
    assert (inline["total"], inline["items"]) == (4, expected)

    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_SINGLE_SCAN", str(int(single_scan)))
    with patch.object(worker, "_read", wraps=worker._read) as read:
        assert search(**params).get_json() == inline
    read.assert_called_once()
    assert (read.call_args.args[3] is not None) == single_scan


@pytest.mark.parametrize("mode, params, key, expected", [
    (None, {"select_all": 1}, "ids", [1, 3, 2, 4]),
    ("DESKTOP_COMPAT_MODE", {}, "items", [1, 3]),
    ("NETWORK_SHARE_MODE", {}, "items", [1, 3]),
])
def test_unsupported_search_uses_inline(search, monkeypatch, mode, params, key, expected):
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    if mode:
        monkeypatch.setenv(mode, "true")
    with patch.object(worker, "select_page") as offload:
        response = search(**params)
    offload.assert_not_called()
    assert response.status_code == 200
    assert (response.json["total"], response.json[key]) == (4, expected)


def test_non_gevent_search_falls_back_inline(search, monkeypatch):
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    body = search(gevent_input=False).get_json()
    assert (body["total"], body["items"]) == (4, [1, 3])
    assert worker._pool is None


def test_full_admission_waits_for_slot_then_times_out(search, monkeypatch):
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    assert search().status_code == 200
    admission = worker._admission
    for _ in range(8):
        assert admission.acquire(blocking=False)
    assert not admission.acquire(blocking=False)

    busy = search()
    assert busy.status_code == 503
    assert busy.get_json()["error"]["code"] == "search_busy"
    assert busy.headers["Retry-After"] == "1"

    # Only a cooperative wait can run this greenlet and admit the next search.
    release = gevent.spawn(admission.release)
    assert search().status_code == 200
    release.get()


def test_search_uses_current_visibility_after_worker_wait(search, monkeypatch):
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    select_page = worker.select_page

    def hide_after_query_is_built(*args, **kwargs):
        monkeypatch.setattr(worker, "select_page", select_page)
        ub.session.add(ub.UserHiddenBook(user_id=1, book_id=1))
        ub.session.commit()
        return select_page(*args, **kwargs)

    monkeypatch.setattr(worker, "select_page", hide_after_query_is_built)
    queued = search()
    monkeypatch.delenv("CWNG_EXPERIMENTAL_SEARCH_WORKER")
    inline = search()
    assert queued.status_code == 200
    assert queued.get_json() == inline.get_json()
    assert queued.get_json()["total"] == 3
    assert 1 not in queued.json["items"]


def test_search_rejects_results_across_metadata_replacement(search, monkeypatch, tmp_path):
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    read = worker._read

    def replace_before_worker_opens(source, *args):
        live = Path(source.attachments["calibre"].path)
        replacement = tmp_path / "replacement.db"
        shutil.copyfile(live, replacement)
        with sqlite3.connect(replacement) as conn:
            conn.execute("DELETE FROM books WHERE id <> 4")
        replacement.replace(live)
        return read(source, *args)

    monkeypatch.setattr(worker, "_read", replace_before_worker_opens)
    response = search()
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert "items" not in response.json


@pytest.mark.parametrize("phase", ["observer", "selection", "verification"])
@pytest.mark.parametrize("schema,filename", [("calibre", "metadata.db"), ("app_settings", "app.db")])
def test_search_rejects_a_database_swapped_only_during_attach(
        search, worker_counts, commit_after_read, monkeypatch, tmp_path, phase, schema, filename):
    from sqlalchemy.engine import Connection

    live = tmp_path / filename
    temporary = tmp_path / "temporary.db"
    parked = tmp_path / "parked.db"
    shutil.copyfile(live, temporary)
    if schema == "calibre":
        with sqlite3.connect(temporary) as writer:
            writer.execute("DELETE FROM books WHERE id = 1")
    else:
        with sqlite3.connect(temporary) as writer:
            writer.execute("INSERT INTO archived_book (user_id, book_id, is_archived) VALUES (1, 1, 1)")
    serving = get_ident()
    execute = Connection.exec_driver_sql
    matching_opens = 0
    if phase == "verification":
        monkeypatch.setattr(db.current_user, "list_denied_tags", lambda: ["restricted"])
        commit_after_read("metadata.db", "UPDATE books SET has_cover = 1 - COALESCE(has_cover, 0) WHERE id = 4")
    open_to_swap = 2 if phase == "verification" else 1

    def swap_at_attach(connection, statement, *args, **kwargs):
        nonlocal matching_opens
        if (statement != f"ATTACH DATABASE ? AS {schema}"
                or (get_ident() == serving) != (phase == "observer")):
            return execute(connection, statement, *args, **kwargs)
        matching_opens += 1
        if matching_opens != open_to_swap:
            return execute(connection, statement, *args, **kwargs)
        live.rename(parked)
        temporary.rename(live)
        try:
            return execute(connection, statement, *args, **kwargs)
        finally:
            live.rename(temporary)
            parked.rename(live)

    with monkeypatch.context() as patch:
        patch.setattr(Connection, "exec_driver_sql", swap_at_attach)
        response = search()
    assert matching_opens == open_to_swap
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert response.json["error"]["code"] == "search_busy"
    assert not {"total", "ids", "items"} & response.json.keys()
    assert worker._admission.counter == 8
    assert worker._running.counter == 1

    recovered = search()
    assert recovered.status_code == 200
    assert recovered.json["total"] == 4
    assert recovered.json["items"] == [1, 3]


def test_search_retries_when_the_attachment_watch_cannot_be_opened(search, worker_counts, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(catalog_files, "_inotify_functions", lambda: (lambda _: -1, None))
        response = search()
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert not worker_counts
    assert search().status_code == 200


def test_search_uses_inline_when_the_serving_connection_has_no_watch_proof(search, monkeypatch):
    from cps.api import books

    books.calibre_db.session.connection().info.pop("catalog_attachments")
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    response = search()
    assert response.status_code == 200
    assert (response.json["total"], response.json["items"]) == (4, [1, 3])
    assert worker._pool is None


def test_search_retries_when_request_settings_file_is_unproven(search, worker_counts):
    ub.session.connection().info.pop("search_settings_file", None)
    response = search()
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert not worker_counts


def test_unrelated_file_rename_during_attach_does_not_reject_search(search, worker_counts, monkeypatch, tmp_path):
    from sqlalchemy.engine import Connection

    staged = tmp_path / "unrelated.partial"
    staged.touch()
    execute = Connection.exec_driver_sql

    def rename_sibling(connection, statement, *args, **kwargs):
        if statement == "ATTACH DATABASE ? AS calibre" and staged.exists():
            staged.rename(tmp_path / "unrelated.finished")
        return execute(connection, statement, *args, **kwargs)

    monkeypatch.setattr(Connection, "exec_driver_sql", rename_sibling)
    response = search()
    assert (tmp_path / "unrelated.finished").exists()
    assert response.status_code == 200
    assert response.json["total"] == 4
    assert len(worker_counts) == 1


@pytest.fixture
def guest(search, monkeypatch):
    from cps.api import books

    # Retain the ORM instance. Another connection's commit must refresh both
    # this identity-map entry and the detached Anonymous settings copy.
    account = ub.User(name="Guest", role=constants.ROLE_ANONYMOUS)
    ub.session.add(account)
    ub.session.commit()
    viewer = ub.Anonymous()
    monkeypatch.setattr(books, "current_user", viewer)
    monkeypatch.setattr(db, "current_user", viewer)
    return account


@pytest.fixture
def worker_counts(monkeypatch):
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_SINGLE_SCAN", "0")
    serving_thread = get_ident()
    counts = []

    def record(_conn, _cursor, statement, *_args):
        if statement.startswith("SELECT count(*)") and "books" in statement:
            counts.append(get_ident())
            assert counts[-1] != serving_thread, "catalog count ran on the serving thread"

    event.listen(Engine, "before_cursor_execute", record)
    try:
        yield counts
    finally:
        event.remove(Engine, "before_cursor_execute", record)


@pytest.fixture
def commit_after_read(monkeypatch, tmp_path):
    """Commit on a separate connection after the worker takes its snapshot."""
    read = worker._read

    def install(database, sql, params=()):
        def read_then_commit(*args):
            result = read(*args)
            with sqlite3.connect(tmp_path / database) as conn:
                conn.execute(sql, params)
            return result

        monkeypatch.setattr(worker, "_read", read_then_commit)

    return install


@pytest.fixture
def commit_before_hydration(monkeypatch, tmp_path):
    read = worker._read

    def install(sql, params=()):
        def interleave(source, count, page, combined, visibility, hydrate):
            def edit_then_hydrate(connection, ids):
                monkeypatch.setattr(worker, "_read", read)
                with sqlite3.connect(tmp_path / "metadata.db") as writer:
                    writer.execute(sql, params)
                return hydrate(connection, ids)

            return read(source, count, page, combined, visibility, edit_then_hydrate)

        monkeypatch.setattr(worker, "_read", interleave)

    return install


def test_guest_settings_refreshed_after_worker_read(search, guest, worker_counts, commit_after_read):
    commit_after_read("app.db", "UPDATE user SET allowed_tags = 'private' WHERE id = ?", (guest.id,))
    response = search()
    assert response.status_code == 200
    assert response.json["items"] == []
    assert response.json["total"] == 0
    assert len(worker_counts) == 2


@pytest.mark.parametrize("change", ["disabled", "deleted"])
def test_guest_access_lost_during_search(search, guest, monkeypatch, tmp_path, change):
    from cps.api import books

    select_page = worker.select_page

    def lose_access(*args, **kwargs):
        page = select_page(*args, **kwargs)
        if change == "disabled":
            monkeypatch.setattr(books.config, "config_anonbrowse", 0)
        else:
            with sqlite3.connect(tmp_path / "app.db") as conn:
                conn.execute("DELETE FROM user WHERE id = ?", (guest.id,))
        return page

    monkeypatch.setenv("CWNG_EXPERIMENTAL_SEARCH_WORKER", "1")
    monkeypatch.setattr(worker, "select_page", lose_access)
    response = search()
    assert response.status_code == 503
    assert response.json["error"]["code"] == "search_busy"


@pytest.mark.parametrize("restrict", [False, True])
def test_metadata_commit_during_worker_read(search, worker_counts, monkeypatch, tmp_path,
                                            commit_after_read, restrict):
    monkeypatch.setattr(db.current_user, "list_denied_tags", lambda: ["restricted"])
    if restrict:
        with sqlite3.connect(tmp_path / "metadata.db") as conn:
            conn.execute("INSERT INTO tags(id, name) VALUES (1, 'restricted')")
        commit_after_read("metadata.db", "INSERT OR IGNORE INTO books_tags_link(book, tag) VALUES (1, 1)")
    else:
        commit_after_read("metadata.db", "UPDATE books SET has_cover = 1 - has_cover WHERE id = 1")
    response = search()
    assert response.status_code == 200
    ids = [3, 2, 4] if restrict else [1, 3, 2, 4]
    assert response.json["items"] == ids[:2]
    assert response.json["total"] == len(ids)
    assert len(worker_counts) == (2 if restrict else 1)


@pytest.fixture
def slow_search(search, worker_counts, monkeypatch, tmp_path):
    """A library in WAL mode, and a search whose first read takes seconds."""
    from cps.api import books
    handle = books.calibre_db.session.connection().connection.dbapi_connection
    books.calibre_db.session.rollback()
    handle.execute("PRAGMA calibre.journal_mode=WAL")
    wal = tmp_path / "metadata.db-wal"
    monkeypatch.setattr(db.CalibreDB, "_catalog_handle", (handle, str(wal)))
    monkeypatch.setattr(db.CalibreDB, "_checkpointed_changes", handle.total_changes)
    read, reading = worker._read, []

    def read_slowly(source, count, page, combined, visibility, hydrate):
        def hydrate_slowly(connection, ids):
            if not reading:
                reading.append(True)
                connection.exec_driver_sql("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n"
                                           " WHERE i < 10000000) SELECT count(*) FROM n").scalar_one()
            return hydrate(connection, ids)

        return read(source, count, page, combined, visibility, hydrate_slowly)

    monkeypatch.setattr(worker, "_read", read_slowly)

    def run(edit):
        def edit_while_reading():
            while not reading:
                gevent.sleep(0.005)
            edit(handle)

        editing = gevent.spawn(edit_while_reading)
        response = search()
        editing.get(timeout=10)
        assert not catalog_files.open_readers and not catalog_files.search_stops
        return response

    return SimpleNamespace(run=run, wal=wal, empty_wal=books.calibre_db._empty_catalog_wal)


@pytest.mark.parametrize("search", [True], indirect=True)
def test_an_edit_made_during_a_search_restarts_it(slow_search, capfd):
    """The search would keep the edit in metadata.db-wal, which SQLite replays over
    a library synced into place later. The edit stops it, and it finds the edit."""
    edits = []

    def edit(handle):
        handle.execute("UPDATE calibre.books SET title = 'Café Edited' WHERE id = 1")
        handle.commit()
        edits.append((slow_search.empty_wal(), slow_search.wal.stat().st_size))

    response = slow_search.run(edit)
    assert edits == [(True, 0)]
    assert response.status_code == 200
    assert "Café Edited" in [item["title"] for item in response.json["items"]]
    assert "Traceback" not in capfd.readouterr().err


@pytest.mark.parametrize("editor", ["another program", "cancelled request"])
def test_a_search_empties_the_wal_it_kept_from_being_emptied(slow_search, tmp_path, editor):
    statement = "UPDATE {}books SET has_cover = 1 - has_cover WHERE id = 1"

    def edit(handle):
        if editor == "another program":
            with closing(sqlite3.connect(tmp_path / "metadata.db")) as writer:
                writer.execute(statement.format(""))
                writer.commit()
            assert slow_search.empty_wal() is False
        else:
            handle.execute(statement.format("calibre."))
            handle.commit()
            request = gevent.spawn(slow_search.empty_wal)
            while not catalog_files.search_stops:
                gevent.sleep(0)
            request.kill()
        assert slow_search.wal.stat().st_size > 0

    assert slow_search.run(edit).status_code == 200
    assert slow_search.wal.stat().st_size == 0


def test_deleted_book_reselected_off_thread(search, worker_counts, commit_after_read):
    commit_after_read("metadata.db", "DELETE FROM books WHERE id = 1")
    response = search()
    assert response.status_code == 200
    assert response.json["total"] == 3
    assert response.json["items"] == [3, 2]
    assert len(worker_counts) == 2


@pytest.mark.parametrize("search", [True], indirect=True)
@pytest.mark.parametrize("book_id,new_title,expected", [
    (1, "Café Zebra", (4, [(2, "Café Bravo"), (3, "Café Charlie")])),
    (4, "Removed from search", (3, [(1, "Café Alpha"), (2, "Café Bravo")])),
])
def test_edit_between_selection_and_hydration_uses_one_snapshot(
        search, worker_counts, commit_before_hydration, tmp_path, book_id, new_title, expected):
    path = tmp_path / "metadata.db"
    with sqlite3.connect(path) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        titles = [(f"Café {word}", f"Café {word}", index) for index, word in
                  enumerate(("Alpha", "Bravo", "Charlie", "Delta"), 1)]
        writer.executemany("UPDATE books SET title = ?, sort = ? WHERE id = ?", titles)

    def page_snapshot(response):
        assert response.status_code == 200
        return response.json["total"], [(item["id"], item["title"]) for item in response.json["items"]]

    commit_before_hydration("UPDATE books SET title = ?, sort = ? WHERE id = ?", (new_title, new_title, book_id))
    assert page_snapshot(search(sort="abc")) == (4, [(1, "Café Alpha"), (2, "Café Bravo")])
    assert len(worker_counts) == 1
    assert page_snapshot(search(sort="abc")) == expected


@pytest.mark.parametrize("search", [True], indirect=True)
def test_rated_page_uses_rating_from_selection_snapshot(search, worker_counts, commit_after_read):
    ub.session.add(ub.BookRating(user_id=1, book_id=1, rating=10))
    ub.session.commit()
    commit_after_read("app.db", "UPDATE book_rating SET rating = 8 WHERE user_id = 1 AND book_id = 1")

    response = search(filter="rated")
    assert response.status_code == 200
    assert response.json["total"] == 1
    assert [(item["id"], item["personal_rating"]) for item in response.json["items"]] == [(1, 10)]
    assert len(worker_counts) == 1

    refreshed = search(filter="rated")
    assert refreshed.status_code == 200
    assert (refreshed.json["total"], refreshed.json["items"]) == (0, [])


@pytest.mark.parametrize("search", [True], indirect=True)
def test_custom_sort_values_come_from_the_selected_snapshot(
        search, worker_counts, commit_before_hydration, monkeypatch, tmp_path):
    from sqlalchemy import Column, Integer, Table
    from sqlalchemy.orm import registry
    from cps import custom_column_sort
    from cps.api import books

    class Score:
        pass

    mapping = registry()
    mapping.map_imperatively(Score, Table(
        "custom_column_12", mapping.metadata,
        Column("book", Integer, primary_key=True), Column("value", Integer),
    ))
    monkeypatch.setitem(db.cc_classes, 12, Score)
    monkeypatch.setattr(custom_column_sort, "calibre_db", books.calibre_db)
    monkeypatch.setattr(books.config, "config_sortable_custom_columns", "12", raising=False)
    with sqlite3.connect(tmp_path / "metadata.db") as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("INSERT INTO custom_columns (id, label, name, datatype) VALUES (12, 'score', 'Score', 'int')")
        writer.execute("CREATE TABLE custom_column_12 (book INTEGER PRIMARY KEY, value INTEGER)")
        writer.executemany("INSERT INTO custom_column_12 VALUES (?, ?)", [(1, 10), (2, 20), (3, 30), (4, 40)])

    def sorted_page():
        response = search(sort="cc-12-asc")
        assert response.status_code == 200
        assert response.json["sort"] == "cc-12-asc"
        return [(item["id"], item["custom_columns"]["12"][0]["value"]) for item in response.json["items"]]

    try:
        commit_before_hydration("UPDATE custom_column_12 SET value = 50 WHERE book = 1")
        assert sorted_page() == [(1, 10), (2, 20)]
        assert len(worker_counts) == 1
        assert sorted_page() == [(2, 20), (3, 30)]
    finally:
        mapping.dispose()


def test_continuously_changing_policy_returns_busy(search, guest, worker_counts, commit_after_read):
    commit_after_read("app.db", "UPDATE user SET allowed_tags = CASE allowed_tags WHEN '' THEN 'private' "
                      "ELSE '' END WHERE id = ?", (guest.id,))
    response = search()
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert len(worker_counts) == 2
    assert worker._admission.counter == 8
    assert worker._running.counter == 1


def test_guest_change_during_response_is_checked(search, guest, worker_counts, monkeypatch, tmp_path):
    from cps.api import books

    name = "_rows_to_items"
    render = getattr(books, name)
    guest_id = guest.id

    def change_during_render(*args, **kwargs):
        response = render(*args, **kwargs)
        monkeypatch.setattr(books, name, render)
        with sqlite3.connect(tmp_path / "app.db") as conn:
            conn.execute("UPDATE user SET allowed_tags = 'private' WHERE id = ?", (guest_id,))
        return response

    monkeypatch.setattr(books, name, change_during_render)
    response = search()
    assert response.status_code == 200
    assert response.json["total"] == 0
    assert response.json["items"] == []
    assert len(worker_counts) == 2


def test_language_policy_revalidated_against_metadata(search, worker_counts, monkeypatch, tmp_path,
                                                      commit_after_read):
    monkeypatch.setattr(db.current_user, "filter_language", lambda: "eng")
    with sqlite3.connect(tmp_path / "metadata.db") as conn:
        conn.execute("INSERT INTO languages(id, lang_code) VALUES (1, 'eng')")
        conn.executemany("INSERT INTO books_languages_link(book, lang_code) VALUES (?, 1)", [(1,), (2,)])
    commit_after_read("metadata.db", "DELETE FROM books_languages_link WHERE book = 1")
    response = search()
    assert response.status_code == 200
    assert (response.json["total"], response.json["items"]) == (1, [2])
    assert len(worker_counts) == 2


def test_custom_column_visibility_rechecked_after_commit(search, worker_counts, monkeypatch,
                                                       tmp_path, commit_after_read):
    from cps.api import books

    column_id = 29781
    if column_id not in db.cc_classes:
        db.CalibreDB.setup_db_cc_classes([SimpleNamespace(id=column_id, datatype="bool")])
    monkeypatch.setattr(books.config, "config_restricted_column", column_id)
    monkeypatch.setattr(db.current_user, "allowed_column_value", "true")
    with sqlite3.connect(tmp_path / "metadata.db") as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS custom_column_29781 "
                     "(id INTEGER PRIMARY KEY, book INTEGER, value BOOLEAN)")
        conn.executemany("INSERT INTO custom_column_29781(book, value) VALUES (?, 1)", [(1,), (2,)])
    commit_after_read("metadata.db", "UPDATE custom_column_29781 SET value = 0 WHERE book = 1")
    response = search()
    assert response.status_code == 200
    assert (response.json["total"], response.json["items"]) == (1, [2])
    assert len(worker_counts) == 2


def test_hidden_book_id_is_read_from_current_row(search, worker_counts, commit_after_read):
    # A row held by the app session can be stale after another writer reuses
    # its primary key. Reload the projected book ID when rebuilding the filter.
    retained = ub.session.query(ub.UserHiddenBook).one()
    assert retained.book_id == 5
    commit_after_read("app.db", "UPDATE user_hidden_book SET book_id = 1 WHERE id = ?", (retained.id,))
    response = search()
    assert response.status_code == 200
    assert response.json["total"] == 4
    assert response.json["items"] == [5, 3]


def test_membership_revoked_during_selection(search, worker_counts, commit_after_read, monkeypatch):
    monkeypatch.setattr(db.current_user, "has_own_library", True)
    ub.session.add_all([ub.UserLibraryBook(user_id=1, book_id=i) for i in (1, 2)])
    ub.session.commit()
    commit_after_read("app.db", "DELETE FROM user_library_book WHERE user_id = 1 AND book_id = 1")
    response = search()
    assert response.status_code == 200
    assert response.json["total"] == 1
    assert response.json["items"] == [2]


@pytest.mark.parametrize("settings", [False, True])
def test_pinned_request_snapshot_cannot_certify_a_selection(search, worker_counts, settings):
    from cps.api import books

    session = ub.session if settings else books.calibre_db.session
    conn = session.connection()
    conn.exec_driver_sql("BEGIN")
    try:
        conn.exec_driver_sql("SELECT id FROM user" if settings else "SELECT id FROM calibre.books").all()
        response = search()
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "1"
    finally:
        session.rollback()


def test_catalog_reopen_cannot_certify_visibility_against_old_settings(search, worker_counts, monkeypatch, tmp_path):
    from cps.api import books

    restored_settings = tmp_path / "restored-app.db"
    with closing(sqlite3.connect(tmp_path / "app.db")) as old, \
            closing(sqlite3.connect(restored_settings)) as restored, restored:
        old.backup(restored)
        restored.execute("UPDATE user_hidden_book SET book_id = 1 WHERE user_id = 1")

    engine = create_engine("sqlite://", connect_args={"uri": True}, poolclass=StaticPool)
    app_engine = ub._create_app_db_engine(restored_settings)
    ub._track_search_settings_file(app_engine)
    try:
        with engine.begin() as conn:
            db._attach_search_catalog(conn, catalog_files.CatalogFile.at_path(tmp_path / "metadata.db"),
                                      catalog_files.CatalogFile.at_path(restored_settings))
            db._register_sqlite_udfs(conn.connection, None)
        with Session(engine) as catalog_session, Session(app_engine) as settings_session:
            monkeypatch.setattr(books.calibre_db, "engine", engine)
            monkeypatch.setattr(books.calibre_db, "session", catalog_session)

            response = search()
            assert response.status_code == 503
            assert response.headers["Retry-After"] == "1"
            assert response.json["error"]["code"] == "search_busy"
            assert not {"total", "items"} & response.json.keys()
            assert not worker_counts

            monkeypatch.setattr(ub, "session", settings_session)
            recovered = search()
            assert recovered.status_code == 200
            assert (recovered.json["total"], recovered.json["items"]) == (4, [5, 3])
            assert len(worker_counts) == 1
    finally:
        app_engine.dispose()
        engine.dispose()


@pytest.mark.parametrize("when", ["before_selection", "during_response"])
def test_request_attachment_survives_monitor_baseline_change(search, worker_counts, monkeypatch, tmp_path, when):
    from cps.api import books

    def replace():
        path = tmp_path / "metadata.db"
        staged = tmp_path / "next.db"
        shutil.copy2(path, staged)
        staged.replace(path)
        # The monitor's pathname observation advances while the old handle lives.
        books.calibre_db._metadata_db_identity = catalog_files.file_identity(path)

    if when == "before_selection":
        replace()
    else:
        render = books._rows_to_items

        def render_then_swap(*args, **kwargs):
            result = render(*args, **kwargs)
            replace()
            return result

        monkeypatch.setattr(books, "_rows_to_items", render_then_swap)
    response = search()
    assert response.status_code == 503
    assert "items" not in response.json
    assert response.headers["Retry-After"] == "1"


def test_observer_retries_when_an_attachment_is_exclusively_locked(search, tmp_path):
    from cps.api import books

    conn = books.calibre_db.session.connection()
    source = worker._CatalogSource(conn.info["catalog_attachments"])
    with sqlite3.connect(tmp_path / "metadata.db", timeout=0) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        with pytest.raises(worker.SearchBusy), worker._reader(source, snapshot=False) as observer:
            worker._data_version(observer, "calibre")
    with worker._reader(source, snapshot=False) as observer:
        assert worker._data_version(observer, "calibre") > 0


@pytest.mark.parametrize("search", [True], indirect=True)
def test_typeahead_page_only_contains_current_library_titles_and_authors(search, monkeypatch):
    from cps.api import books

    monkeypatch.setattr(db.current_user, "has_own_library", True)
    session = books.calibre_db.session
    for book in session.query(db.Books).all():
        book.title = f"Café {book.id}"
        book.authors = [db.Authors(f"Café Writer {book.id}", "Writer")]
    session.commit()
    # Book 5 belongs to this user but is hidden. Books 2–4 are outside
    # the personal library, even though they match the same search term.
    ub.session.add_all([ub.UserLibraryBook(user_id=1, book_id=i) for i in (1, 5)])
    ub.session.commit()

    page = search(page=1, per_page=12, sort="new", search="cafe").json
    assert [(item["title"], item["authors"]) for item in page["items"]] == [
        ("Café 1", ["Café Writer 1"]),
    ]
