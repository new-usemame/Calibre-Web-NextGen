# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""An import runs the admin's tag rules over the book it added (#2438)."""
import sqlite3
from contextlib import nullcontext

import pytest

import ingest_processor as ip
from cps import helper, ub
from tests.unit.value_map_world import app_db  # noqa: F401

pytestmark = pytest.mark.unit


@pytest.fixture
def importer(tmp_path, monkeypatch, app_db):
    path = tmp_path / "metadata.db"
    with sqlite3.connect(path) as con:
        con.executescript("""
            CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT);
            CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE books_authors_link (id INTEGER PRIMARY KEY, book INTEGER, author INTEGER);
            CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, UNIQUE (name));
            CREATE TABLE books_tags_link (id INTEGER PRIMARY KEY, book INTEGER, tag INTEGER, UNIQUE (book, tag));
            CREATE TABLE metadata_dirtied (id INTEGER PRIMARY KEY, book INTEGER, UNIQUE (book));
            INSERT INTO books VALUES (1, 'Old'), (2, 'New');
            INSERT INTO authors VALUES (1, 'Ann Author');
            INSERT INTO books_authors_link VALUES (1, 2, 1);
            INSERT INTO tags VALUES (1, 'General'), (2, 'Sci-Fi');
            INSERT INTO books_tags_link VALUES (1, 1, 1), (2, 2, 1), (3, 2, 2);
        """)
    app_db.add(ub.MetadataValueRule(field="tags", incoming="General", incoming_key="general", targets=[]))
    app_db.add(ub.MetadataValueRule(field="tags", incoming="Sci-Fi", incoming_key="sci-fi",
                                    targets=["Science Fiction"]))
    app_db.commit()
    monkeypatch.setattr(ip, "_CPS_AVAILABLE", True)
    monkeypatch.setattr(ip, "_ub", ub, raising=False)
    monkeypatch.setattr(ub, "session", app_db)
    monkeypatch.setattr(ip, "offline_library_access", nullcontext)
    monkeypatch.setattr(ip, "metadata_db_write_lock", nullcontext)
    processor = object.__new__(ip.NewBookProcessor)
    processor.metadata_db = str(path)
    processor.cwa_settings = {}
    processor.queued = []
    monkeypatch.setattr(helper, "log_metadata_change", lambda book, changed: processor.queued.append(
        (book.id, book.title, [a.name for a in book.authors], changed)))
    return processor


def _tags(processor):
    with sqlite3.connect(processor.metadata_db) as con:
        return con.execute("SELECT l.book, t.name FROM books_tags_link l JOIN tags t ON t.id = l.tag"
                           " ORDER BY l.book, l.id").fetchall()


def test_only_the_added_book_is_tidied_and_its_file_follows(importer):
    importer.apply_tag_rules([2])
    assert _tags(importer) == [(1, "General"), (2, "Science Fiction")]
    assert importer.queued == [(2, "New", ["Ann Author"], {"metadata": True})]


def test_an_import_that_added_no_book_changes_nothing(importer):
    before = _tags(importer)
    importer.apply_tag_rules(None)
    importer.apply_tag_rules([])
    assert _tags(importer) == before and importer.queued == []


def test_rules_that_cannot_be_read_do_not_fail_the_import(importer, monkeypatch, capsys):
    before = _tags(importer)
    monkeypatch.setattr(ub, "session", None)
    importer.apply_tag_rules([2])
    assert _tags(importer) == before
    assert "WARN" in capsys.readouterr().out
