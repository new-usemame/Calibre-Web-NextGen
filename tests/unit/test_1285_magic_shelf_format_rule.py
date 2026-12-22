# SPDX-License-Identifier: GPL-3.0-or-later
"""Smart shelves can select books by the file formats they have (#1285)."""
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import cps
from cps import db, magic_shelf

pytestmark = pytest.mark.unit

LIBRARY = {
    "both": ["EPUB", "PDF"],
    "epub only": ["EPUB"],
    "pdf only": ["PDF"],
    "no file": [],
}


@pytest.fixture
def library():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as connection:
        connection.execute(text("ATTACH DATABASE ':memory:' AS calibre"))
    db.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    for title, formats in LIBRARY.items():
        book = db.Books(title=title, sort=title, author_sort="A", timestamp=None, pubdate=None,
                        series_index=1.0, last_modified=None, path=title, has_cover=0, authors=[], tags=[])
        session.add(book)
        session.flush()
        for name in formats:
            session.add(db.Data(book.id, name, 1, title))
    session.commit()
    yield session
    session.close()
    engine.dispose()


@pytest.mark.parametrize("operator, value, expected", [
    ("equal", "PDF", {"both", "pdf only"}),
    ("not_equal", "PDF", {"epub only", "no file"}),
    ("is_empty", None, {"no file"}),
    ("is_not_empty", None, {"both", "epub only", "pdf only"}),
    ("equal", "CBZ", set()),
])
def test_format_rule_selects_books_by_the_files_they_have(library, operator, value, expected):
    query = magic_shelf.build_query_from_rules({
        "condition": "AND", "rules": [{"id": "format", "operator": operator, "value": value}],
    })
    assert query is not None, "the engine dropped the format rule"
    assert {title for (title,) in library.query(db.Books.title).filter(query)} == expected


def test_rule_builders_offer_a_picker_of_the_formats_in_the_library(library, monkeypatch, babel_request_app):
    monkeypatch.setattr(cps, "calibre_db", SimpleNamespace(session=library))
    with babel_request_app.test_request_context():
        schema = magic_shelf.build_rule_schema_for_locale("en")
    field = next((field for field in schema["fields"] if field["id"] == "format"), None)
    assert field is not None, "neither rule builder offers Format"
    assert field["input"] == "select"
    assert field["values"] == {"EPUB": "EPUB", "PDF": "PDF"}
    assert set(field["operators"]) == {"equal", "not_equal", "is_empty", "is_not_empty"}
