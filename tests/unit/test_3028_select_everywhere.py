# SPDX-License-Identifier: GPL-3.0-or-later
"""Who may search the whole archive, and the uploader tag's database write (#3028)."""

import sqlite3

import pytest

from cps.api import search as api_search


pytestmark = pytest.mark.unit


@pytest.mark.parametrize("value", [None, ""])
def test_no_scope_stays_in_the_users_own_library(monkeypatch, value):
    monkeypatch.setattr(api_search, "_can_browse_global", lambda: False)
    assert api_search.search_scope(value) is None


@pytest.mark.parametrize("value", ["global", "unowned"])
def test_archive_scope_needs_the_global_library_permission(monkeypatch, value):
    monkeypatch.setattr(api_search, "_can_browse_global", lambda: False)
    with pytest.raises(PermissionError):
        api_search.search_scope(value)
    monkeypatch.setattr(api_search, "_can_browse_global", lambda: True)
    assert api_search.search_scope(value) == value


@pytest.mark.parametrize("value", ["everything", ["global"], 1, True])
def test_unknown_scope_is_refused_instead_of_widening_the_search(monkeypatch, value):
    monkeypatch.setattr(api_search, "_can_browse_global", lambda: True)
    with pytest.raises(ValueError):
        api_search.search_scope(value)


def test_uploader_tag_joins_the_books_own_tags():
    from scripts.ingest_processor import add_tag_to_books

    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, UNIQUE(name));
        CREATE TABLE books_tags_link (id INTEGER PRIMARY KEY, book INTEGER NOT NULL,
                                      tag INTEGER NOT NULL, UNIQUE(book, tag));
        CREATE TABLE metadata_dirtied (id INTEGER PRIMARY KEY, book INTEGER NOT NULL, UNIQUE(book));
        INSERT INTO tags(id, name) VALUES (1, 'Fiction'), (2, 'User/Jane');
        INSERT INTO books_tags_link(book, tag) VALUES (10, 1), (11, 2);
    """)
    assert add_tag_to_books(con, [10, 11, 10], "user/jane") == 1
    assert con.execute("SELECT book, tag FROM books_tags_link ORDER BY book, tag").fetchall() == [
        (10, 1), (10, 2), (11, 2)]
    assert con.execute("SELECT book FROM metadata_dirtied").fetchall() == [(10,)]
    assert add_tag_to_books(con, [12], "user/new") == 1
    assert con.execute("SELECT name FROM tags ORDER BY id").fetchall()[-1] == ("user/new",)
