# SPDX-License-Identifier: GPL-3.0-or-later
"""#3423: new works by authors already in the library."""
from contextlib import nullcontext

import pytest

from cps import config, constants, db, ub
from cps.api import new_from_authors as api
from cps.services import new_from_authors as service
from cps.services.acquisition import admission
from tests.unit.test_2589_highlights_export import world  # noqa: F401

pytestmark = pytest.mark.unit
URL = "/api/v1/acquisition/new-from-authors"


def test_open_library_results(monkeypatch):
    # Open Library, 2026-12-30. A cover alone without language is too little.
    docs = [
        dict(author_name=["Brandon Sanderson", "Peter Orullian"], cover_i=15237276, edition_count=3,
             first_publish_year=2026, key="/works/OL45746319W", language=["eng"], title="Songs of the Dead"),
        dict(author_name=["Brandon Sanderson"], cover_i=15278534, edition_count=1,
             first_publish_year=2026, key="/works/OL46497868W", title="Rüzgar ve Hakikat"),
        dict(author_name=["Stephen King", "Peter Straub"], cover_i=15258940, edition_count=2,
             first_publish_year=2026, key="/works/OL44907743W", language=["por"], title="Other Worlds Than These"),
        dict(author_name=["Martha Wells"], cover_i=15154430, edition_count=3,
             first_publish_year=2026, key="/works/OL44660267W", language=["eng"], title="Platform Decay"),
    ]

    def pages(self, query, fields=service.FIELDS):
        if fields == service.FIELDS:
            return docs
        return [{"title": "Songs of the Dead"}] if "Songs of the Dead" in query else []

    monkeypatch.setattr(service.Search, "pages", pages)
    authors = [(1, "Brandon Sanderson"), (2, "Stephen King"), (3, "Martha Wells")]
    assert [book["title"] for book in service.lookup(authors, dict.fromkeys((1, 2, 3), {"eng"}), {})] == ["Platform Decay"]
    assert service.lookup(authors, dict.fromkeys((1, 2, 3), {"spa"}), {}) == []
    assert service.same_author("Percival L. Everett", "Percival Everett")
    assert not service.same_author("Percival L. Everett", "Percival J. Everett")


def test_a_translations_cover_is_replaced_by_the_books_own(monkeypatch):
    # Open Library, 2026-12-30: "Threshing Day" came with the cover of "Dia da Ceifa".
    asked = []
    monkeypatch.setattr(service.Search, "request", lambda self, params: asked.append(params["q"]) or {"docs": [
        {"editions": {"docs": [{"title": "Threshing Day (Wing and Claw Collection)", "cover_i": 15260611}]}}]})
    book = dict(key="/works/OL45870364W", title="Threshing Day", cover_i=15260919)
    assert service.Search().cover({**book, "editions": {"docs": [{"title": "Threshing day: Empyrean"}]}}) == 15260919
    assert service.Search().cover(book) == 15260919 and asked == []
    assert service.Search().cover({**book, "editions": {"docs": [{"title": "Dia da Ceifa"}]}}) == 15260611


@pytest.fixture
def library(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api, "calibre_db", world.cdb)
    monkeypatch.setattr(service.requests, "get", lambda *a, **kw: pytest.fail("unexpected network request"))
    monkeypatch.setattr(ub, "owned_session", lambda: nullcontext(world.session))
    monkeypatch.setattr(config, "config_new_from_authors", True, raising=False)
    monkeypatch.setattr(config, "config_default_locale", "en", raising=False)
    monkeypatch.setattr(admission, "instance_enabled", lambda path: True)
    monkeypatch.setattr(admission, "account_role", lambda path, owner: constants.ROLE_ACQUISITION_ACCESS)
    world.add_book(3, "Secret", authors=("Secret Author",), tags=("adult",))
    world.alice.denied_tags = "adult"
    for name, title in [("Secret Author", "Hidden"), ("Jane Austen", "The Visitor: A Novel")]:
        author = world.session.query(db.Authors).filter_by(name=name).one()
        world.session.add(ub.NewBook(author_id=author.id, author=name, title=title, year=2026,
                                     work_key=name, cover_id=123))
    world.session.commit()
    return world


def test_hidden_author_and_later_purchase(library):
    client = library.browser("alice")
    result = client.get(URL)
    assert result.status_code == 200
    assert [row["author"] for row in result.json["books"]] == ["Jane Austen"]
    hidden = library.session.query(ub.NewBook).filter_by(title="Hidden").one()
    assert client.get(f"{URL}/{hidden.id}/cover").status_code == 404
    library.add_book(4, "Series - Visitor", authors=("Jane Austen",))
    assert client.get(URL).json["books"] == []


def test_failed_search_preserves_previous_books(library, monkeypatch):
    from types import SimpleNamespace
    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=library.engine)
    monkeypatch.setattr(db, "CalibreDB", lambda **kw: SimpleNamespace(session=session()))
    authors, _, titles = service.library_data()
    assert "Ann, Other" in dict(authors).values()
    assert service.owned(titles, "Jane Austen", "The Emma: A Novel")
    assert not service.owned(titles, "Frank Herbert", "Emma")
    titles = service.owned_titles([("Rebecca Yarros", "Threshing Day: Empyrean 4"), ("Rebecca Yarros", "Iron Flame (Empyrean)")])
    assert service.owned(titles, "Rebecca Yarros", "Threshing Day") and service.owned(titles, "Rebecca Yarros", "Iron Flame")

    def failed(self, params):
        raise TimeoutError()

    monkeypatch.setattr(service.Search, "request", failed)
    monkeypatch.setattr(service, "fill_covers", lambda generation: None)
    service.refresh()
    assert library.session.query(ub.NewBook).count() == 2
    assert library.session.get(ub.NewBookLookup, 1).last_error
    assert not service.due()


def test_only_admin_can_switch_off(library, monkeypatch):
    client = library.browser("alice")
    assert client.post(URL, json={"enabled": False}).status_code == 403
    assert library.session.query(ub.NewBook).count() == 2
    monkeypatch.setattr(admission, "account_role", lambda path, owner: constants.ROLE_ADMIN)
    monkeypatch.setattr(config, "save_fields", lambda **values: config.__dict__.update(values))
    monkeypatch.setattr("cps.schedule.register_new_from_authors", lambda: None)
    assert client.post(URL, json={"enabled": False}).status_code == 200
    assert library.session.query(ub.NewBook).count() == 0
