# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""#3062: a library can file authors as written and ignore a file's sort names."""

import sqlite3
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cps import db, editbooks, helper

TITLE_REGEX = r"^(A|The|An)\s+"


def _ingest_library(title_regex=TITLE_REGEX):
    import ingest_processor

    con = sqlite3.connect(":memory:")
    assert ingest_processor.NewBookProcessor._register_title_sort_function(
        SimpleNamespace(_title_sort_regex=title_regex), con)
    con.executescript("""
        CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, sort TEXT, author_sort TEXT);
        CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT, sort TEXT);
        CREATE TABLE books_authors_link (id INTEGER PRIMARY KEY, book INTEGER, author INTEGER);
        INSERT INTO authors VALUES (1, 'Jane Austen', 'Austen, Jane'), (2, 'Mark Twain', 'Clemens, Samuel'),
                                   (3, 'Seth Grahame-Smith', 'Grahame-Smith, Seth');
        INSERT INTO books VALUES
            (1, 'Emma', 'Emma', 'Austen, Jane'),
            (2, 'The Zombies', 'Zombies, The', 'Austen, Jane & Grahame-Smith, Seth'),
            (3, 'The Pilot', 'Twain 04', 'Clemens, Samuel'),
            (4, 'The Watsons', 'Austen 07', 'AUSTEN 07');
        INSERT INTO books_authors_link (book, author) VALUES (1, 1), (2, 1), (2, 3), (3, 2), (4, 1);
    """)
    return con


def _sorts(con):
    return {row[0]: row[1:] for row in con.execute("SELECT id, sort, author_sort FROM books")}


def test_import_files_authors_as_written_and_keeps_chosen_sorts():
    import ingest_processor

    con = _ingest_library()
    ingest_processor.apply_library_sort_settings(con, [2, 3, 4], as_written=True, ignore_file_sort=False)

    assert _sorts(con) == {
        1: ("Emma", "Jane Austen"),  # the author's other book follows
        2: ("Zombies, The", "Jane Austen & Seth Grahame-Smith"),
        3: ("Twain 04", "Clemens, Samuel"),
        4: ("Austen 07", "AUSTEN 07"),
    }
    assert con.execute("SELECT sort FROM authors ORDER BY id").fetchall() == [
        ("Jane Austen",), ("Clemens, Samuel",), ("Seth Grahame-Smith",)]


def test_import_can_ignore_the_files_own_sort_names():
    import ingest_processor

    con = _ingest_library()
    ingest_processor.apply_library_sort_settings(con, [4], as_written=False, ignore_file_sort=True)

    assert _sorts(con)[4] == ("Watsons, The", "Austen, Jane")
    assert _sorts(con)[3] == ("Twain 04", "Clemens, Samuel"), "only the imported book changes"


def test_an_empty_title_rule_sorts_imported_titles_as_written():
    import ingest_processor

    con = _ingest_library(title_regex="")
    ingest_processor.apply_library_sort_settings(
        con, [2, 4], as_written=False, ignore_file_sort=False, titles_as_written=True)

    assert _sorts(con)[2][0] == "The Zombies"
    assert _sorts(con)[4][0] == "Austen 07"


@pytest.fixture
def library(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS calibre")
        db.Base.metadata.create_all(connection)
    session = sessionmaker(bind=engine)()
    author = db.Authors("Jane Austen", "Austen, Jane")
    pen_name = db.Authors("Mark Twain", "Clemens, Samuel")
    for title in ("Emma", "Persuasion"):
        book = db.Books(title, title, "Austen, Jane", db.Books.DEFAULT_PUBDATE, db.Books.DEFAULT_PUBDATE,
                        "1.0", db.Books.DEFAULT_PUBDATE, title, 0, [], [])
        book.authors.append(author)
        session.add(book)
    session.add(pen_name)
    session.commit()
    monkeypatch.setattr(editbooks, "calibre_db", SimpleNamespace(session=session))
    config = SimpleNamespace(config_author_sort_as_written=True)
    monkeypatch.setattr(editbooks, "config", config)
    monkeypatch.setattr(helper, "config", config)
    yield session, config
    session.close()


def test_editing_files_the_author_as_written_in_all_their_books(library):
    session, _config = library
    author, pen_name = session.query(db.Authors).order_by(db.Authors.id).all()

    assert editbooks._library_author_sort(author) == "Jane Austen"
    assert editbooks._library_author_sort(pen_name) == "Clemens, Samuel"
    assert [book.author_sort for book in session.query(db.Books)] == ["Jane Austen", "Jane Austen"]
    assert helper.get_sorted_author("Ursula K. Le Guin") == "Ursula K. Le Guin"


def test_without_the_setting_authors_stay_last_name_first(library):
    session, config = library
    config.config_author_sort_as_written = False

    assert editbooks._library_author_sort(session.query(db.Authors).first()) == "Austen, Jane"
    assert helper.get_sorted_author("Ursula K. Le Guin") == "Guin, Ursula K. Le"
