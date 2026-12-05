# SPDX-License-Identifier: GPL-3.0-or-later
"""Advanced search counts distinct manual shelves visible to the reader (#3067)."""

from inspect import unwrap
from types import SimpleNamespace

from flask import Flask
from flask_babel import Babel
import pytest
from sqlalchemy import create_engine, true
from sqlalchemy.orm import sessionmaker

from cps import db, search, ub
from cps.api import books, search as search_api


pytestmark = pytest.mark.unit


@pytest.fixture
def search_app(monkeypatch):
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS calibre")
    db.Base.metadata.create_all(engine)
    ub.Base.metadata.create_all(engine)
    app = Flask(__name__)
    Babel(app)
    with sessionmaker(bind=engine)() as session:
        session.execute(db.Books.__table__.insert(), [
            {"id": i, "title": title, "sort": title, "path": "", "author_sort": ""}
            for i, title in enumerate(("Zero", "One", "Two", "Private only"), 1)
        ])
        session.add_all([
            ub.Shelf(id=1, name="My private shelf", user_id=1, is_public=0),
            ub.Shelf(id=2, name="Shared shelf", user_id=2, is_public=1),
            ub.Shelf(id=3, name="Someone else's private shelf", user_id=2, is_public=0),
            ub.MagicShelf(id=1, name="Matches every book", user_id=1, is_public=0, rules={}),
        ])
        session.flush()
        session.execute(ub.BookShelf.__table__.insert(), [
            {"shelf": shelf_id, "book_id": book_id}
            for shelf_id, book_id in [(1, 2), (1, 3), (1, 3), (2, 3), (3, 4)]
        ])
        session.commit()
        actor = SimpleNamespace(id=1, is_authenticated=True, is_anonymous=False)
        monkeypatch.setattr(search_api, "current_user", actor, raising=False)
        monkeypatch.setattr(search.calibre_db, "session", session)
        monkeypatch.setattr(search.calibre_db, "ensure_session", lambda: None)
        monkeypatch.setattr(search.calibre_db, "common_filters", lambda *_: true())
        monkeypatch.setattr(search.calibre_db, "get_cc_columns", lambda *_args, **_kwargs: [])
        monkeypatch.setattr(db, "current_user", actor)
        monkeypatch.setattr(search.config, "config_read_column", 0, raising=False)
        monkeypatch.setattr(search_api.config, "config_books_per_page", 60, raising=False)
        monkeypatch.setattr(search_api, "_rows_to_items", lambda rows: [{"id": row.Books.id} for row in rows])
        try:
            yield app, actor
        finally:
            session.close()
            engine.dispose()


@pytest.mark.parametrize(("operator", "count", "expected"), [
    ("exactly", 0, {1, 4}),
    ("exactly", 1, {2}),
    ("at_least", 2, {3}),
    ("at_most", 1, {1, 2, 4}),
])
def test_shelf_count_applies_to_pages_selection_and_export(search_app, operator, count, expected):
    app, _ = search_app
    params = {"shelf_count": {"operator": operator, "count": count}}
    with app.test_request_context(json=params):
        result = unwrap(search_api.advanced_search)().get_json()
        assert {row["id"] for row in result["items"]} == expected
        assert result["total"] == len(expected)
        assert {row.Books.id for row in books._advanced_export_query(params)} == expected

    with app.test_request_context(json={**params, "select_all": True}):
        result = unwrap(search_api.advanced_search)().get_json()
        assert set(result["ids"]) == expected
        assert result["total"] == len(expected)


@pytest.mark.parametrize("authenticated", [False, True], ids=["anonymous", "guest-account"])
def test_anonymous_reader_counts_only_public_shelves(search_app, authenticated):
    app, actor = search_app
    actor.is_authenticated = authenticated
    actor.is_anonymous = True
    with app.test_request_context(json={"shelf_count": {"operator": "exactly", "count": 0}}):
        result = unwrap(search_api.advanced_search)().get_json()
        assert {row["id"] for row in result["items"]} == {1, 2, 4}


@pytest.mark.parametrize("value", [
    {"operator": "exactly", "count": False},
    {"operator": "exactly", "count": -1},
    {"operator": "exactly", "count": 1.5},
    {"operator": "exactly", "count": 2**31},
    {"operator": [], "count": 0},
    {"operator": "other", "count": 1},
    [],
])
def test_invalid_shelf_count_returns_a_client_error(search_app, value):
    app, _ = search_app
    with app.test_request_context(json={"shelf_count": value}):
        _, status = unwrap(search_api.advanced_search)()
        assert status == 400
        with pytest.raises(books.BookExportRequestError):
            books._advanced_export_query({"shelf_count": value})
