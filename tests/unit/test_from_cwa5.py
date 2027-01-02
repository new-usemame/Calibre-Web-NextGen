# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Carry-over of CWA 5 highlights, bookmarks, reviews and KOReader app passwords (#3499)."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from cps import from_cwa5, ub
from cps.services import app_passwords
from cps.services import kobo_annotation_authority as authority

pytestmark = pytest.mark.unit

BOOK_UUID = "11111111-2222-3333-4444-555555555555"
OTHER_UUID = "99999999-8888-7777-6666-555555555555"
THIRD_UUID = "33333333-3333-3333-3333-333333333333"

CWA5_TABLES_SQL = """
CREATE TABLE reader_annotation (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, book_id INTEGER NOT NULL,
    kind VARCHAR NOT NULL DEFAULT 'highlight', cfi VARCHAR NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    color VARCHAR NOT NULL DEFAULT '', style VARCHAR NOT NULL DEFAULT '',
    chapter VARCHAR NOT NULL DEFAULT '', device VARCHAR NOT NULL DEFAULT '',
    source VARCHAR NOT NULL DEFAULT '', source_id VARCHAR, position FLOAT,
    device_data TEXT, pos0 VARCHAR, pos1 VARCHAR, format VARCHAR NOT NULL DEFAULT '',
    format_cfi VARCHAR, client_id VARCHAR, created TIMESTAMP, updated TIMESTAMP, deleted TIMESTAMP
);
CREATE TABLE reader_review (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, book_id INTEGER NOT NULL,
    book_uuid VARCHAR NOT NULL, rating INTEGER, text TEXT NOT NULL DEFAULT '',
    shared BOOLEAN NOT NULL DEFAULT 1, updated TIMESTAMP, UNIQUE (user_id, book_id)
);
CREATE TABLE kosync_app_password (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name VARCHAR NOT NULL,
    key_hash VARCHAR NOT NULL UNIQUE, created TIMESTAMP, last_used TIMESTAMP,
    last_device VARCHAR, last_device_id VARCHAR
);
"""


def _make_library(lib_dir: Path, books=((1, BOOK_UUID),)) -> Path:
    lib_dir.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(lib_dir / "metadata.db")) as con:
        con.execute("CREATE TABLE IF NOT EXISTS books (id INTEGER PRIMARY KEY, uuid TEXT NOT NULL)")
        con.execute("DELETE FROM books")
        con.executemany("INSERT INTO books (id, uuid) VALUES (?, ?)", books)
        con.commit()
    return lib_dir


def _make_app_db(root: Path, *, with_cwa5=True, with_library=True,
                 books=((1, BOOK_UUID),), users=((1, "alice", "{}"),)):
    root.mkdir(parents=True, exist_ok=True)
    app_db = root / "app.db"
    lib_dir = _make_library(root / "library", books=books) if with_library else root / "missing_lib"
    engine = create_engine(f"sqlite:///{app_db}")
    ub.Base.metadata.create_all(engine)
    engine.dispose()
    with closing(sqlite3.connect(app_db)) as con:
        con.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, config_calibre_dir VARCHAR)")
        con.execute("INSERT INTO settings (id, config_calibre_dir) VALUES (1, ?)", (str(lib_dir),))
        for uid, name, vs in users:
            con.execute(
                "INSERT INTO user (id, name, password, role, view_settings) VALUES (?, ?, '!', 0, ?)",
                (uid, name, vs),
            )
        if with_cwa5:
            con.executescript(CWA5_TABLES_SQL)
        con.commit()
    return app_db, lib_dir


def _open_session(app_db: Path):
    engine = create_engine(f"sqlite:///{app_db}")
    return engine, sessionmaker(bind=engine)()


def _kobo_json(ann_id: str, kind: str = "highlight") -> str:
    obj = {
        "id": ann_id,
        "type": kind,
        "highlightedText": "" if kind == "dogear" else "It is a truth universally acknowledged",
        "clientLastModifiedUtc": "2026-06-01T12:00:00.000Z",
        "context": "" if kind == "dogear" else "It is a truth universally acknowledged.",
        "location": {
            "span": {
                "chapterFilename": "OEBPS/ch1.xhtml",
                "chapterProgress": 0.25,
                "chapterTitle": "Chapter 1",
                "startPath": "span#kobo.1.1",
                "startChar": 0,
                "endPath": "span#kobo.1.1",
                "endChar": 0 if kind == "dogear" else 38,
            }
        },
    }
    if kind != "dogear":
        obj.update(attachments={}, highlightColor="#F6F3B3", noteText="Opening line")
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def test_kobo_highlight_and_dogear_come_back_byte_for_byte(tmp_path, monkeypatch):
    app_db, _ = _make_app_db(tmp_path)
    hi_raw = _kobo_json("kobo-hi-1", "highlight")
    dog_raw = _kobo_json("kobo-dog-2", "dogear")
    with closing(sqlite3.connect(app_db)) as con:
        con.execute(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, text, note, color, "
            "source, source_id, device_data, created, updated) VALUES "
            "(1, 1, 1, 'highlight', 'It is a truth universally acknowledged', 'Opening line', "
            "'#F6F3B3', 'kobo', 'kobo-hi-1', ?, '2026-06-01 12:00:00', '2026-06-01 12:00:00')",
            (hi_raw,),
        )
        con.execute(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, source, source_id, "
            "device_data, created, updated) VALUES "
            "(2, 1, 1, 'bookmark', 'kobo', 'kobo-dog-2', ?, '2026-06-01 12:00:00', '2026-06-01 12:00:00')",
            (dog_raw,),
        )
        con.commit()

    from_cwa5.carry_over(str(app_db))

    engine, session = _open_session(app_db)
    try:
        monkeypatch.setattr(ub, "session", session)
        assert session.query(ub.KoboAnnotationMaterialization).count() == 2
        expected = (
            b'{"annotations":['
            + dog_raw.encode("utf-8") + b"," + hi_raw.encode("utf-8")
            + b'],"nextPageOffsetToken":null}'
        )
        rendered = authority.render_authoritative_complete_set(
            user_id=1, book_id=1, entitlement_id=BOOK_UUID, page_limit=100,
            device_id=42, log=logging.getLogger("test"), reason="cwa5_test", expected=True,
        )
        assert rendered is not None and rendered[0] == expected
        state = session.query(ub.KoboAnnotationBookState).filter_by(user_id=1, book_id=1).one()
        state.authority_status = "authoritative"
        state.ever_authoritative = True
        session.commit()
        steady = authority.render_owned_annotations(
            user_id=1, book_id=1, entitlement_id=BOOK_UUID,
            page_limit=100, device_id=42, log=logging.getLogger("test"),
        )
        assert steady is not None and steady[0] == expected
    finally:
        session.close()
        engine.dispose()
    with closing(sqlite3.connect(app_db)) as con:
        assert con.execute("SELECT COUNT(*) FROM reader_annotation").fetchone()[0] == 2


def test_webreader_bookmark_koreader_and_unanchored(tmp_path):
    app_db, _ = _make_app_db(tmp_path)
    with closing(sqlite3.connect(app_db)) as con:
        con.executemany(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, cfi, text, note, color, "
            "chapter, source, position, pos0, pos1, format, format_cfi, client_id) "
            "VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (1, 1, "highlight", "epubcfi(/6/4!/4/2,/1:0,/1:5)", "Web words", "Web note",
                 "gray", "Ch 1", "", None, None, None, "", None, "web-1"),
                (2, 1, "bookmark", "epubcfi(/6/6!/4/2)", "Bookmark excerpt", "", "",
                 "Ch 2", "", 33.5, None, None, "", None, None),
                (3, 1, "highlight", "epubcfi(/6/8!/4/2,/1:0,/1:6)", "KO words", "", "green",
                 "", "", None, "/body/DocFragment[1]/body/p[1]/text().0",
                 "/body/DocFragment[1]/body/p[1]/text().6", "", None, None),
                (4, 1, "highlight", "", "Exported quote", "", "blue", "", "koreader_export",
                 None, None, None, "", None, None),
                (5, 0, "highlight", "", "Unmatched export", "", "yellow", "", "koreader_export",
                 None, None, None, "", None, None),
                (6, 1, "highlight", "", "AZW3 quote", "", "red", "", "", None, None, None,
                 "AZW3", "epubcfi(/6/2!/4/2)", None),
            ],
        )
        con.commit()

    from_cwa5.carry_over(str(app_db))

    engine, session = _open_session(app_db)
    try:
        by_id = {a.annotation_id: a for a in session.query(ub.Annotation).all()}
        assert set(by_id) == {"web-1", "cwa5-3", "cwa5-4", "cwa5-6"}
        assert (by_id["web-1"].source, by_id["web-1"].position_type, by_id["web-1"].cfi_range,
                by_id["web-1"].highlight_color) == (
            "webreader", "cfi", "epubcfi(/6/4!/4/2,/1:0,/1:5)", "#A0A0A0",
        )
        ko = by_id["cwa5-3"]
        assert (ko.source, ko.position_type, ko.start_xpointer, ko.end_xpointer,
                ko.cfi_range, ko.highlight_color) == (
            "koreader", "koreader_xpointer",
            "/body/DocFragment[1]/body/p[1]/text().0",
            "/body/DocFragment[1]/body/p[1]/text().6",
            "epubcfi(/6/8!/4/2,/1:0,/1:6)", "#C6E09E",
        )
        assert (by_id["cwa5-4"].position_type, by_id["cwa5-4"].highlighted_text) == (
            "unanchored", "Exported quote",
        )
        assert (by_id["cwa5-6"].position_type, by_id["cwa5-6"].cfi_range,
                by_id["cwa5-6"].highlight_color) == ("unanchored", None, "#D9534F")
        bm = session.query(ub.PageBookmark).one()
        assert (bm.cfi, bm.chapter, bm.excerpt, bm.percentage) == (
            "epubcfi(/6/6!/4/2)", "Ch 2", "Bookmark excerpt", 33.5,
        )
    finally:
        session.close()
        engine.dispose()


def test_deleted_annotations_stay_out(tmp_path):
    app_db, _ = _make_app_db(tmp_path)
    with closing(sqlite3.connect(app_db)) as con:
        con.execute(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, cfi, text, source, "
            "source_id, device_data, deleted) VALUES "
            "(1, 1, 1, 'highlight', '', 'Gone Kobo', 'kobo', 'k-del', ?, '2026-06-02 00:00:00')",
            (_kobo_json("k-del"),),
        )
        con.execute(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, cfi, text, deleted) VALUES "
            "(2, 1, 1, 'highlight', 'epubcfi(/6/2!/4/2)', 'Gone Web', '2026-06-02 00:00:00'), "
            "(3, 1, 1, 'bookmark', 'epubcfi(/6/4!/4/2)', '', '2026-06-02 00:00:00')"
        )
        con.commit()

    from_cwa5.carry_over(str(app_db))

    engine, session = _open_session(app_db)
    try:
        assert session.query(ub.Annotation).count() == 0
        assert session.query(ub.PageBookmark).count() == 0
    finally:
        session.close()
        engine.dispose()


def test_existing_rows_preserved_and_second_start_and_plain_db_are_noops(tmp_path):
    plain_db, _ = _make_app_db(tmp_path / "plain", with_cwa5=False, with_library=False)
    from_cwa5.carry_over(str(plain_db))
    plain_engine = create_engine(f"sqlite:///{plain_db}")
    assert not inspect(plain_engine).has_table(from_cwa5.DONE)
    plain_engine.dispose()

    app_db, _ = _make_app_db(tmp_path / "roundtrip")
    engine, session = _open_session(app_db)
    try:
        session.add(ub.Annotation(
            user_id=1, book_id=1, annotation_id="kept-web", source="webreader",
            highlighted_text="Original CWNG", highlight_color="#F6F3B3",
            cfi_range="epubcfi(/6/2!/4/2)", position_type="cfi",
        ))
        session.add(ub.PageBookmark(
            id=7, user_id=1, book_id=1, cfi="epubcfi(/6/2!/4/2)", chapter="Original",
        ))
        session.commit()
    finally:
        session.close()
        engine.dispose()

    with closing(sqlite3.connect(app_db)) as con:
        con.execute(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, cfi, text, color, client_id) "
            "VALUES (1, 1, 1, 'highlight', 'epubcfi(/6/2!/4/2)', 'Changed', 'red', 'kept-web'), "
            "(2, 1, 1, 'bookmark', 'epubcfi(/6/9!/4/2)', '', '', 'nextgen-bookmark-7')"
        )
        con.commit()
    from_cwa5.carry_over(str(app_db))

    with closing(sqlite3.connect(app_db)) as con:
        con.execute(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, cfi, text) "
            "VALUES (3, 1, 1, 'highlight', 'epubcfi(/6/4!/4/2)', 'After mark')"
        )
        con.commit()
    from_cwa5.carry_over(str(app_db))

    engine, session = _open_session(app_db)
    try:
        ann = session.query(ub.Annotation).one()
        assert (ann.annotation_id, ann.highlighted_text, ann.highlight_color) == (
            "kept-web", "Original CWNG", "#F6F3B3",
        )
        bm = session.query(ub.PageBookmark).one()
        assert (bm.id, bm.chapter) == (7, "Original")
    finally:
        session.close()
        engine.dispose()


def test_back_to_cwa_and_here_again_brings_only_what_is_new(tmp_path):
    app_db, _ = _make_app_db(tmp_path / "twice")
    row = ("INSERT INTO reader_annotation (id, user_id, book_id, kind, cfi, text, note, color, client_id, created, updated) "
           "VALUES (?, 1, 1, 'highlight', ?, ?, ?, 'green', ?, ?, ?)")
    with closing(sqlite3.connect(app_db)) as con:
        for i, name in ((1, "deleted here"), (2, "stays")):
            con.execute(row, (i, f"epubcfi(/6/{2 * i}!/4/2)", name, "", None, "2026-12-30 10:00:00", "2026-12-30 10:00:00"))
        con.commit()
    from_cwa5.carry_over(str(app_db))
    with closing(sqlite3.connect(app_db)) as con:
        con.execute("DELETE FROM annotation WHERE highlighted_text = 'deleted here'")
        # CWA 5 again: it knows our highlight by our id; one gets a note, one is new, one was posted to Hardcover.
        con.execute("DELETE FROM reader_annotation WHERE id = 2")
        con.execute(row, (4, "epubcfi(/6/4!/4/2)", "stays", "added there", "cwa5-2", "2026-12-30 10:00:00", "2099-01-01 10:00:00"))
        con.execute(row, (5, "epubcfi(/6/8!/4/2)", "new there", "", None, "2099-01-01 10:00:00", "2099-01-01 10:00:00"))
        con.executescript("""
            CREATE TABLE kobo_annotation_sync (id INTEGER PRIMARY KEY, user_id INTEGER, annotation_id VARCHAR,
                book_id INTEGER, synced_to_hardcover BOOLEAN, hardcover_journal_id INTEGER, created_at DATETIME,
                last_synced DATETIME, highlighted_text VARCHAR, highlight_color VARCHAR, note_text VARCHAR);
            INSERT INTO kobo_annotation_sync VALUES
                (1, 1, 'cwa5-2', 1, 1, 77, '2099-01-01 10:00:00', '2099-01-01 10:00:00', 'stays', 'green', ''),
                (2, 1, 'from-cwa-4', 1, 0, NULL, '2099-01-01 10:00:00', '2099-01-01 10:00:00', 'only here', NULL, NULL);""")
        con.commit()
    from_cwa5.carry_over(str(app_db))

    with closing(sqlite3.connect(app_db)) as con:
        assert con.execute("SELECT highlighted_text, coalesce(note_text, '') FROM annotation ORDER BY id").fetchall() == [
            ("stays", "added there"), ("new there", ""), ("only here", "")]
        assert con.execute("SELECT a.annotation_id, t.target_record_id, t.status FROM annotation_sync_target t "
                           "JOIN annotation a ON a.id = t.annotation_id").fetchall() == [("cwa5-2", "77", "synced")]


def test_reviews_and_ratings_respect_book_uuid_and_sharing(tmp_path):
    sharing_vs = json.dumps({"preferences": {"share_book_ratings": True}})
    app_db, _ = _make_app_db(
        tmp_path,
        books=((1, BOOK_UUID), (2, OTHER_UUID), (3, THIRD_UUID)),
        users=((1, "private_user", "{}"), (2, "sharing_user", sharing_vs)),
    )
    with closing(sqlite3.connect(app_db)) as con:
        con.executemany(
            "INSERT INTO reader_review (id, user_id, book_id, book_uuid, rating, text, shared, updated) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, '2026-06-01 10:00:00')",
            [
                (1, 1, 1, BOOK_UUID, 8, "Loved it", 0),
                (2, 1, 2, BOOK_UUID, 6, "Wrong uuid for book 2", 1),
                (3, 2, 1, BOOK_UUID, 4, "Private thoughts", 0),
                (4, 2, 3, THIRD_UUID, 10, "Shared gem", 1),
            ],
        )
        con.commit()

    from_cwa5.carry_over(str(app_db))

    engine, session = _open_session(app_db)
    try:
        ratings = {(r.user_id, r.book_id): r.rating for r in session.query(ub.BookRating).all()}
        reviews = {(r.user_id, r.book_id): r.text for r in session.query(ub.BookReview).all()}
        assert ratings == {(1, 1): 8, (2, 3): 10}
        assert reviews == {(1, 1): "Loved it", (2, 1): "Private thoughts", (2, 3): "Shared gem"}
        assert session.get(ub.User, 2).view_settings["preferences"]["share_book_ratings"] is True
    finally:
        session.close()
        engine.dispose()


def test_kosync_app_password_signs_in_koreader_only(tmp_path):
    app_db, _ = _make_app_db(tmp_path)
    secret = "kobo-koreader-secret-token"
    md5_key = hashlib.md5(secret.encode("utf-8")).hexdigest()
    key_hash = hashlib.sha256(md5_key.encode("utf-8")).hexdigest()
    with closing(sqlite3.connect(app_db)) as con:
        con.execute(
            "INSERT INTO kosync_app_password (id, user_id, name, key_hash, created) "
            "VALUES (1, 1, 'Clara KOReader', ?, '2026-06-01 09:00:00')",
            (key_hash,),
        )
        con.commit()

    from_cwa5.carry_over(str(app_db))

    engine, session = _open_session(app_db)
    try:
        user = session.get(ub.User, 1)
        row = app_passwords.find_by_kosync_key(user, md5_key, session=session)
        assert row is not None and row.label == "Clara KOReader"
        assert app_passwords.find(user, secret, session=session) is None
        assert app_passwords.find_older(user, secret, session=session) is None
        assert app_passwords.find_older(user, "", session=session) is None
    finally:
        session.close()
        engine.dispose()


def test_missing_library_defers_until_next_start(tmp_path):
    app_db, lib_dir = _make_app_db(tmp_path, with_library=False)
    with closing(sqlite3.connect(app_db)) as con:
        con.execute(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, cfi, text) "
            "VALUES (1, 1, 1, 'highlight', 'epubcfi(/6/2!/4/2)', 'Waits for library')"
        )
        con.commit()

    from_cwa5.carry_over(str(app_db))
    engine, session = _open_session(app_db)
    try:
        assert not inspect(engine).has_table(from_cwa5.DONE)
        assert session.query(ub.Annotation).count() == 0
    finally:
        session.close()
        engine.dispose()

    _make_library(lib_dir)
    from_cwa5.carry_over(str(app_db))
    engine, session = _open_session(app_db)
    try:
        assert inspect(engine).has_table(from_cwa5.DONE)
        assert session.query(ub.Annotation).one().highlighted_text == "Waits for library"
    finally:
        session.close()
        engine.dispose()


def test_error_halfway_rolls_back_everything_and_start_goes_on(tmp_path, monkeypatch):
    app_db, _ = _make_app_db(tmp_path)
    with closing(sqlite3.connect(app_db)) as con:
        con.execute(
            "INSERT INTO reader_annotation (id, user_id, book_id, kind, source, source_id, device_data) "
            "VALUES (1, 1, 1, 'highlight', 'kobo', 'k-rollback', ?)",
            (_kobo_json("k-rollback"),),
        )
        con.execute(
            "INSERT INTO reader_review (id, user_id, book_id, book_uuid, rating, text, shared) "
            "VALUES (1, 1, 1, ?, 9, 'Great', 1)",
            (BOOK_UUID,),
        )
        con.commit()

    monkeypatch.setattr(
        from_cwa5, "_app_passwords",
        lambda _s, _c: (_ for _ in ()).throw(RuntimeError("injected failure halfway")),
    )
    prev_session, prev_path = ub.session, ub.app_DB_path
    try:
        ub.init_db(str(app_db))
    finally:
        ub.dispose()
        ub.session, ub.app_DB_path = prev_session, prev_path

    engine, session = _open_session(app_db)
    try:
        assert not inspect(engine).has_table(from_cwa5.DONE)
        assert session.query(ub.Annotation).count() == 0
        assert session.query(ub.KoboAnnotationMaterialization).count() == 0
        assert session.query(ub.BookRating).count() == 0
        assert session.query(ub.BookReview).count() == 0
    finally:
        session.close()
        engine.dispose()
