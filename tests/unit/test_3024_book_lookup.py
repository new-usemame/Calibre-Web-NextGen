# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fetch metadata uses the book's ISBN and author, not its title alone (#3024)."""
import inspect
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from cps.services import book_lookup
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata, ProviderRefused

pytestmark = pytest.mark.unit

ISBN = "9780199554768"
TITLE, AUTHOR = "The Crusades", "David Nicolle"


def record(title, author, isbn=None, source="p"):
    return MetaRecord(id=f"{title}/{author}", title=title, authors=[author], url="",
                      source=MetaSourceInfo(id=source, description=source, link=""),
                      identifiers={"isbn": isbn} if isbn else {})


NAMESAKE = record(TITLE, "Thomas Asbridge")
RIGHT = record(TITLE, AUTHOR)


class Source(Metadata):
    """Answers the queries it is given and remembers what it was asked."""
    __name__ = __id__ = "p"

    def __init__(self, answers, isbn=True, author=True):
        super().__init__()
        self.answers, self.asked = answers, []
        self.SUPPORTS_ISBN_QUERY, self.AUTHOR_IN_QUERY = isbn, author

    def search(self, query, generic_cover="", locale="en"):
        self.asked.append(query)
        answer = self.answers.get(query, [])
        if isinstance(answer, Exception):
            raise answer
        return answer


def look_up(source, query=TITLE, author=AUTHOR, isbn=ISBN):
    return book_lookup.search(source, query, author=author, isbn=isbn)


def test_an_isbn_hit_is_the_only_question_asked():
    edition = record("The Crusades: Islamic Perspectives", AUTHOR, ISBN)
    source = Source({f"isbn:{ISBN}": [edition]})
    assert look_up(source) == [edition]
    assert source.asked == [f"isbn:{ISBN}"]


def test_a_book_filed_under_the_wrong_isbn_is_still_found():
    cookbook = record("Simple Vegan Suppers", "Ana Petrova", ISBN)
    source = Source({f"isbn:{ISBN}": [cookbook], f"{TITLE} {AUTHOR}": [RIGHT]})
    assert look_up(source) == [RIGHT]


def test_title_and_author_then_title_alone():
    source = Source({TITLE: [NAMESAKE, RIGHT]})
    # The author's own book leads its namesakes.
    assert look_up(source) == [RIGHT, NAMESAKE]
    assert source.asked == [f"isbn:{ISBN}", f"{TITLE} {AUTHOR}", TITLE]


def test_unrelated_hits_for_title_and_author_do_not_hide_the_title_search():
    stray = record("Saladin", AUTHOR)
    source = Source({f"{TITLE} {AUTHOR}": [stray], TITLE: [stray, RIGHT]}, isbn=False)
    assert look_up(source) == [RIGHT, stray]


def test_a_source_is_asked_only_what_it_understands():
    source = Source({}, isbn=False, author=False)
    look_up(source)
    assert source.asked == [TITLE]


def test_without_author_or_isbn_the_search_is_the_sources_own():
    source = Source({TITLE: [NAMESAKE, RIGHT]})
    assert look_up(source, author="", isbn=None) == [NAMESAKE, RIGHT]
    assert source.asked == [TITLE]


def test_a_refusal_is_not_followed_by_more_requests():
    source = Source({f"isbn:{ISBN}": ProviderRefused("rate_limited", "later")})
    with pytest.raises(ProviderRefused):
        look_up(source)
    assert len(source.asked) == 1


@pytest.mark.parametrize(("stored", "spoken"), [
    ("Nicolle, David & Hook, Christa", "David Nicolle"),
    ("David Nicolle & Christa Hook", "David Nicolle"),
    ("Nicolle| David", "David Nicolle"),
    ("Homer", "Homer"),
    ("Unknown", ""),
    ("", ""),
    (None, ""),
])
def test_first_author_reads_as_spoken(stored, spoken):
    assert book_lookup.first_author(stored) == spoken


def test_first_isbn_skips_values_that_are_not_isbns():
    assert book_lookup.first_isbn(f"B00ABCDEFG, 9780199554760,978-0-19-955476-8") == ISBN


# -- the endpoint ------------------------------------------------------------

@pytest.fixture
def fetch(monkeypatch):
    from cps import app, search_metadata as search

    monkeypatch.setattr(search, "current_user", SimpleNamespace(view_settings={}))
    monkeypatch.setattr(search, "_get_global_provider_enabled_map", lambda: {})
    monkeypatch.setattr(search, "_get_provider_hierarchy", lambda: ["first", "second"])
    monkeypatch.setattr(search, "boost_covers", lambda _: None)
    monkeypatch.setattr(search, "get_locale", lambda: "en")

    def _fetch(sources, **form):
        monkeypatch.setattr(search, "cl", sources)
        with app.test_request_context("/metadata/search", method="POST", data=form):
            return inspect.unwrap(search.metadata_search)().get_json()["results"]
    return _fetch


def test_the_exact_edition_leads_whichever_source_has_it(fetch):
    first = Source({f"{TITLE} {AUTHOR}": [record(TITLE, AUTHOR, source="first")]}, isbn=False)
    first.__id__ = "first"
    second = Source({f"isbn:{ISBN}": [record(TITLE, AUTHOR, ISBN, source="second")]})
    second.__id__ = "second"
    results = fetch([first, second], query=TITLE, authors=AUTHOR, isbn=ISBN)
    assert [r["source"]["id"] for r in results] == ["second", "first"]


def test_typed_text_is_searched_as_typed(fetch):
    source = Source({"Saladin": [record("Saladin", AUTHOR)]})
    assert len(fetch([source], query="Saladin")) == 1
    assert source.asked == ["Saladin"]


def test_a_typed_isbn_is_looked_up(fetch):
    source = Source({f"isbn:{ISBN}": [record("Any Title", "Anyone", ISBN)]})
    assert len(fetch([source], query="978-0-19-955476-8")) == 1
    assert source.asked == [f"isbn:{ISBN}"]


# -- what each source sends --------------------------------------------------

class Sent(Exception):
    pass


def _sent_by(monkeypatch, module_name, class_name):
    """Every URL, parameter and body ``isbn:`` makes the provider send."""
    import importlib
    module = importlib.import_module(f"cps.metadata_provider.{module_name}")
    provider = getattr(module, class_name)()
    provider.active = True
    sent = []

    def capture(url, *_args, params=None, json=None, **_kwargs):
        sent.append({"url": url, "params": params, "json": json})
        raise Sent

    # Most providers use their own imported ``requests``; Open Library goes
    # through the shared openlibrary_edition service instead.
    import requests as requests_module
    requests_owner = getattr(module, "requests", requests_module)
    for name in ("get", "post"):
        monkeypatch.setattr(requests_owner, name, capture)
        if hasattr(provider, "session"):
            monkeypatch.setattr(provider.session, name, capture, raising=False)
    if module_name == "hardcover":
        monkeypatch.setattr(module, "current_user", SimpleNamespace(hardcover_token="t"))
        monkeypatch.setattr(module, "config", SimpleNamespace(resolved_hardcover_token=lambda: "t"))
    if module_name == "google":
        monkeypatch.setattr(module, "config", SimpleNamespace(config_google_books_api_key=None))
    assert provider.SUPPORTS_ISBN_QUERY
    try:
        provider.search(f"isbn:{ISBN}")
    except (Sent, ProviderRefused):
        pass
    return sent


@pytest.mark.parametrize(("module_name", "class_name", "field", "expected"), [
    ("google", "Google", "q", f"isbn:{ISBN}"),
    ("apple_books", "AppleBooks", "isbn", ISBN),
    ("amazon", "Amazon", "field-keywords", ISBN),
    ("douban", "Douban", "q", ISBN),
])
def test_isbn_lookup_reaches_the_source_in_its_own_syntax(monkeypatch, module_name, class_name, field, expected):
    sent = _sent_by(monkeypatch, module_name, class_name)
    assert len(sent) == 1
    fields = {k: v[0] for k, v in parse_qs(urlsplit(sent[0]["url"]).query).items()}
    fields.update(sent[0]["params"] or {})
    assert fields[field] == expected


def test_open_library_isbn_lookup_uses_the_edition_endpoint(monkeypatch):
    sent = _sent_by(monkeypatch, "openlibrary", "OpenLibrary")
    assert len(sent) == 1
    assert sent[0]["url"] == f"https://openlibrary.org/isbn/{ISBN}.json"


def test_hardcover_is_asked_for_the_bare_isbn(monkeypatch):
    sent = _sent_by(monkeypatch, "hardcover", "Hardcover")
    assert {s["json"]["variables"]["query"] for s in sent} == {ISBN}


def test_open_library_describes_the_matching_edition():
    from cps.metadata_provider.openlibrary import OpenLibrary
    # Shape of search.json?isbn=9780141439518 on 2026-12-13.
    work = {"key": "/works/OL66554W", "title": "Pride and Prejudice", "author_name": ["Jane Austen"],
            "isbn": ["9789750738609"], "publisher": ["Can Yaynlar"], "language": ["tur", "eng"],
            "first_publish_year": 1813,
            "editions": {"docs": [{"key": "/books/OL7355422M", "title": "Pride and Prejudice",
                                   "isbn": ["0141439513", "9780141439518"],
                                   "publisher": ["Penguin"], "language": ["eng"]}]}}
    merged = OpenLibrary._with_matching_edition(work, "9780141439518")
    found = OpenLibrary()._parse_doc(merged, generic_cover="", locale="en")
    assert found.identifiers == {"isbn": "9780141439518", "openlibrary": "OL66554W"}
    assert (found.publisher, found.languages, found.publishedDate) == ("Penguin", ["English"], "1813")
