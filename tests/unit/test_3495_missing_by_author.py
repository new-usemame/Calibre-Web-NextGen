# SPDX-License-Identifier: GPL-3.0-or-later
from collections import OrderedDict
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
import requests
from sqlalchemy import MetaData, create_engine

from cps import db, ub
from cps.services import new_from_authors as service
from cps.services.acquisition import wishes
from cps.services.acquisition.storage import define_tables
from tests.unit.test_3423_new_from_authors import library, world  # noqa: F401
from tests.unit.test_acquisition_api import api  # noqa: F401
from tests.unit.test_acquisition_wishes import WISHES

pytestmark = pytest.mark.unit
AUTHORS = "/api/v1/acquisition/authors"


@pytest.fixture
def requests_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'requests.db'}")
    define_tables(MetaData()).jobs.metadata.create_all(engine)
    ub.AcquisitionWish.__table__.create(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE user (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("INSERT INTO user VALUES (1),(2),(3),(4),(5)")
    monkeypatch.setattr(ub, "app_DB_path", str(tmp_path / "requests.db"))


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch):
    monkeypatch.setattr(service, "_searches", OrderedDict())
    monkeypatch.setattr(service, "_pictures", OrderedDict())


def answer(docs):
    return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: {"docs": docs})


def path(library, name):
    author = library.session.query(db.Authors).filter_by(name=name).one()
    return f"{AUTHORS}/{author.id}/missing"


def test_french_editions_and_arrival(library, requests_db, monkeypatch):
    author = "Frank Herbert"
    book = library.add_book(4, "Le Messie de Dune", authors=(author,))
    book.languages.append(db.Languages("fra"))
    library.session.commit()
    calls = []

    def work(i, title, french="", by=("A1",), languages=("eng", "fre"), editions=9):
        return dict(key=f"/works/OL{i}W", title=title, edition_count=editions, cover_i=100+i, author_key=list(by),
                    language=list(languages), first_publish_year=1976, editions={"docs": [
                        dict(title=french or title, language=["fre" if french else "eng"], cover_i=i)]})

    def search(url, params=None, **kwargs):
        calls.append(params)
        if params is None:
            return nullcontext(SimpleNamespace(is_redirect=False, status_code=200, raise_for_status=lambda: None,
                                               headers={"Content-Type": "image/jpeg"}, iter_content=lambda n: [b"jpg"]))
        if url.endswith("/search/authors.json"):
            return answer([dict(key="A1", name="フランク", alternate_names=[author], work_count=9),
                           dict(key="A2", name="Brian Herbert", work_count=99)])
        return answer([
            work(1, "Dune Messiah", "Le Messie de Dune"),
            work(2, "Children of Dune", "les Enfants de Dune (Dune 3)."),
            work(3, "Dune Messiah and Children of Dune", "Tout Dune"), work(4, "Dune Boxed Set", "Coffret"),
            work(5, "Dune Trilogy", "Dune, la trilogie"), work(6, "Anthology", "Anthologie", by=("B", "A1", "C", "D")),
            work(7, "Dyyni", languages=("fin",)), work(8, "Enfants de Dune", "Enfants de Dune")])

    monkeypatch.setattr(requests, "get", search)
    client = library.browser("alice")
    url = path(library, author)
    title = "Les Enfants de Dune"
    assert client.get(url).json == dict(author=author, books=[
        dict(work="/works/OL2W", title=title, year=1976, cover_id=2, requested=False)])
    assert calls[1]["lang"] == "fr" and calls[1]["q"] == "author_key:(A1)"
    assert client.get(AUTHORS + "/cover/1").status_code == 404
    for _ in range(2):
        cover = client.get(AUTHORS + "/cover/2")
        assert cover.data == b"jpg" and cover.headers["X-Content-Type-Options"] == "nosniff"
    wishes.ask(library.alice.id, title, author)
    assert client.get(url).json["books"][0]["requested"]
    library.add_book(5, title, authors=(author,))
    assert client.get(url).json["books"] == [] and calls[2:] == [None]


def test_original_titles_for_who_writes_in_this_language(monkeypatch):
    def work(title, edition, editions, language="eng"):
        return dict(key=title, title=title, edition_count=editions, author_key=["A"], language=["eng", "ger"],
                    editions={"docs": [dict(title=edition, language=[language])]})

    works = [work("And Then There Were None", "Ten Little Indians", 200), work("Curtain", "Curtain", 150),
             work("The Hollow", "THE HOLLOW", 100), work("海辺のカフカ", "Kafka am Strand", 90, "ger")]
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: answer(
        [dict(key="A", name="Agatha Christie", work_count=1)] if "authors" in url else works))
    assert [b["title"] for b in service.missing("Agatha Christie", "eng", {})] == [
        "And Then There Were None", "Curtain", "The Hollow"]


def test_hidden_author_unknown_cover_and_retry(library, requests_db, monkeypatch):
    calls = []

    def search(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise requests.HTTPError("Jane Austen")
        return answer([])

    monkeypatch.setattr(requests, "get", search)
    client = library.browser("alice")
    assert client.get(path(library, "Secret Author")).status_code == 404
    assert client.get(AUTHORS + "/cover/999").status_code == 404 and not calls
    url = path(library, "Jane Austen")
    failed = client.get(url)
    assert failed.status_code == 502 and failed.json["error"]["code"] == "source_unavailable"
    assert client.get(url).status_code == 200 and len(calls) == 2


def test_batch_preserves_order_and_refuses_overflow(api):
    client = api[0]
    books = [dict(title=str(i), author="A") for i in range(101)]

    def ask(batch):
        return client.post(WISHES, json=dict(books=batch))

    first = ask(books[:3])
    assert first.status_code == 201
    assert [w["title"] for w in first.json["wishes"]] == ["0", "1", "2"]
    assert ask(books[:3]).json == first.json
    for start in (3, 43, 83):
        assert ask(books[start:min(start+40, 99)]).status_code == 201
    assert ask(books[99:]).status_code == 409
    assert len(client.get(WISHES).json["wishes"]) == 99
