# -*- coding: utf-8 -*-
"""What a metadata fetch's new title and author change besides themselves (#3287)."""

import sqlite3
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

import cps.helper as helper
import cps.metadata_helper as m
from cps import db
from tests.unit.test_autofetch_text_change_recorded import (  # noqa: F401
    _meta, _settings, harness, library)
from tests.unit.test_ingest_overwrite_guard import _processor, ingest_processor  # noqa: F401

pytestmark = pytest.mark.unit


def test_fetched_authors_get_sort_names(harness, library, monkeypatch):  # noqa: F811
    monkeypatch.setattr(helper, "config", SimpleNamespace(config_author_sort_as_written=False))
    harness["settings"] = _settings(auto_metadata_smart_application=False, auto_metadata_update_authors=True)
    library.add(db.Authors("Sam Roe", "Roe the Elder"))
    library.commit()
    assert m._apply_metadata_to_book(
        harness["book"], _meta(authors=["Jane Doe", "Sam Roe", "Jane Doe", "King, Jr."]), harness["cdb"])
    library.expire_all()
    book = library.get(db.Books, 1)
    assert {a.name: a.sort for a in book.authors} == {
        "Jane Doe": "Doe, Jane", "Sam Roe": "Roe the Elder", "King| Jr.": "King, Jr."}
    assert book.author_sort == "Doe, Jane & Roe the Elder & King, Jr."


def test_a_book_without_an_author_is_searched_by_title_and_gets_no_placeholder(harness, library, monkeypatch):  # noqa: F811
    unknown = db.Authors("Unknown", "Unknown")
    harness["book"].authors = [unknown]
    library.commit()
    harness["settings"] = _settings(auto_metadata_smart_application=False, auto_metadata_update_authors=True,
                                    metadata_provider_hierarchy='["fake"]')
    asked = []

    def search(query, *_args):
        asked.append(query)
        return [_meta(title="Book 1", authors=["unknown author"])]

    monkeypatch.setattr(m, "metadata_providers", [SimpleNamespace(
        __id__="fake", __name__="Fake", active=True, search=search)])
    monkeypatch.setattr(m.db, "CalibreDB", type("CDB", (), {
        "session_factory": True, "__new__": lambda cls, **_kw: harness["cdb"]}))
    m.fetch_and_apply_metadata(1)
    assert asked[0] == "Book 1"
    assert [a.name for a in library.get(db.Books, 1).authors] == ["Unknown"]


@pytest.mark.parametrize("fetched, folder", [(True, "Karel Capek/Valka s mloky (1)"), (False, "Unknown/scan (1)")])
def test_ascii_file_names_follow_a_fetch(ingest_processor, tmp_path, monkeypatch, fetched, folder):  # noqa: F811
    processor = _processor(ingest_processor, tmp_path)
    app_db = tmp_path / "app.db"
    with sqlite3.connect(app_db) as con:
        con.execute("CREATE TABLE settings (config_unicode_filename INTEGER)")
        con.execute("INSERT INTO settings VALUES (1)")
    with sqlite3.connect(processor.metadata_db) as con:
        con.executescript("""
            CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, path TEXT);
            CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE books_authors_link (id INTEGER PRIMARY KEY, book INTEGER, author INTEGER);
            CREATE TABLE data (id INTEGER PRIMARY KEY, book INTEGER, format TEXT, name TEXT);
            INSERT INTO books VALUES (1, 'Válka s mloky', 'Unknown/scan (1)');
            INSERT INTO authors VALUES (1, 'Karel Čapek');
            INSERT INTO books_authors_link VALUES (1, 1, 1);
            INSERT INTO data VALUES (1, 1, 'EPUB', 'scan - Unknown');
        """)
    old = tmp_path / "library" / "Unknown" / "scan (1)"
    old.mkdir(parents=True)
    (old / "scan - Unknown.epub").write_bytes(b"book")
    monkeypatch.setattr(ingest_processor, "get_app_db_path", lambda: str(app_db))
    monkeypatch.setattr(ingest_processor, "offline_library_access", nullcontext)
    monkeypatch.setattr(ingest_processor, "metadata_db_write_lock", nullcontext)
    monkeypatch.setattr(processor, "_register_title_sort_function", lambda _con: True)
    monkeypatch.setattr(ingest_processor, "_CPS_AVAILABLE", True)
    monkeypatch.setattr(ingest_processor, "fetch_and_apply_metadata", lambda _id: fetched)

    processor.fetch_metadata_if_enabled(book_id=1)
    processor._fix_unicode_path(1)

    with sqlite3.connect(processor.metadata_db) as con:
        path, name = con.execute("SELECT b.path, d.name FROM books b JOIN data d ON d.book = b.id").fetchone()
    assert path == folder
    assert (tmp_path / "library" / path / f"{name}.epub").is_file()
    assert (tmp_path / "library" / "Unknown").exists() is not fetched
