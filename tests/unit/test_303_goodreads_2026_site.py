# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Goodreads as it answered in December 2026 (#303).

Its search page sends scripts a browser check (HTTP 202, no error status), and a
book page keeps the description, genres, publisher, date and series outside its
JSON-LD. The fixtures have the shape of the real answers and invented books.
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from cps.metadata_provider.goodreads import Goodreads
from cps.search_metadata import _classify_provider_failure
from cps.services import book_lookup
from cps.services.cover_picker import gather_cover_candidates

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "metadata"
SUGGESTIONS = (FIXTURES / "goodreads_suggestions.json").read_text(encoding="utf-8")
PAGE = (FIXTURES / "goodreads_book_2026.html").read_text(encoding="utf-8")
URL = "https://www.goodreads.com/book/show/904-the-salt-lantern"


def answer(text="", status=200, **headers):
    response = requests.Response()
    response.status_code = status
    response.encoding = "utf-8"
    response._content = text.encode()
    response.headers.update({key.replace("_", "-"): value for key, value in headers.items()})
    return response


CHECK = answer("<html></html>", 202, x_amzn_waf_action="challenge")


@pytest.fixture
def site(monkeypatch):
    """Goodreads: only the suggestions address answers a search."""
    class Site:
        suggestions = answer(SUGGESTIONS)
        pages = {URL: answer(PAGE)}
        asked = []

        def get(self, _session, url, **_kwargs):
            self.asked.append(url)
            if "/book/auto_complete" in url:
                return self.suggestions
            return self.pages.get(url, CHECK)

    fake = Site()
    fake.asked = []
    fake.pages = dict(Site.pages)
    monkeypatch.setattr(requests.Session, "get", lambda session, url, **kw: fake.get(session, url, **kw))
    return fake


def status_shown():
    """What the search tells the user about Goodreads."""
    _, statuses = gather_cover_candidates(
        providers=[Goodreads()], query="The Salt Lantern Ada Quill", static_cover="", locale="en",
        classify_failure=_classify_provider_failure)
    return statuses[0].status, statuses[0].message


def test_a_search_returns_the_book_with_every_field(site):
    record = Goodreads().search("The Salt Lantern Ada Quill")[0]
    assert (record.title, record.authors) == ("The Salt Lantern", ["Ada Quill", "Tomas Reyl"])
    assert record.description == "A keeper finds a <b>second</b> flame.<br />It answers her."
    assert record.tags == ["Fantasy", "Mystery"]
    assert (record.publisher, record.publishedDate) == ("Tidemark Press", "2024-10-29")
    assert (record.series, record.series_index) == ("Harbour Lights", 2)
    assert record.identifiers == {"goodreads": "904", "isbn": "9780306406157"}
    assert (record.rating, record.page_count) == (4, 312)
    assert record.cover == "https://m.example/books/904.jpg"


def test_an_audio_edition_does_not_give_its_disc_count_as_pages():
    page = PAGE.replace('"bookFormat": "ebook"', '"bookFormat": "Audio CD"')
    assert Goodreads._parse_book(page, URL).page_count is None


def test_the_book_is_read_before_study_notes_and_readers_own_entries(site):
    Goodreads().search("The Salt Lantern Ada Quill")
    assert site.asked[1] == URL


def test_a_stored_isbn_is_what_goodreads_is_asked_for(site):
    found = book_lookup.search(Goodreads(), "The Salt Lantern", author="Ada Quill", isbn="9780306406157")
    assert found[0].identifiers["isbn"] == "9780306406157"
    assert [parse_qs(urlsplit(url).query)["q"] for url in site.asked if "auto_complete" in url] == [["9780306406157"]]


@pytest.mark.parametrize("where", ["suggestions", "pages"])
def test_a_browser_check_is_reported_as_a_refusal(site, where):
    if where == "suggestions":
        site.suggestions = CHECK
    else:
        site.pages = {}
    status, message = status_shown()
    assert status == "blocked"
    assert "Goodreads" in message and "Try again later" in message


def test_a_browser_check_ends_the_page_reads_but_keeps_what_was_read(site):
    assert [record.title for record in Goodreads().search("The Salt Lantern Ada Quill")] == ["The Salt Lantern"]
    assert len(site.asked) == 3  # the search, the book, and the one page that was refused


def test_no_match_is_still_no_results(site):
    site.suggestions = answer("[]")
    assert status_shown()[0] == "empty"


@pytest.mark.parametrize("changed", ['[{"book": 1}]', '{"books": []}', "<html>Sign in</html>"])
def test_an_unreadable_search_answer_is_not_no_results(site, changed):
    site.suggestions = answer(changed)
    assert status_shown()[0] == "error"


def test_a_page_that_says_nothing_still_gives_what_the_suggestion_said(site):
    site.pages[URL] = answer("<html>new design</html>")
    record = Goodreads().search("The Salt Lantern Ada Quill")[0]
    assert (record.title, record.authors, record.series, record.series_index, record.rating) == (
        "The Salt Lantern", ["Ada Quill"], "Harbour Lights", 2, 4)
    assert record.cover == "https://i.example/books/1700000000i/904.jpg"
    assert not record.description  # the suggestion's is cut off mid-sentence


def _damage(value, path=()):
    """Every copy of ``value`` with one key gone or holding the wrong type."""
    for key in (value if isinstance(value, dict) else range(len(value)) if isinstance(value, list) else ()):
        for wrong in (None, "x", 7, [], {}, ["x"], {"x": 1}):
            yield path + (key,), wrong
        yield from _damage(value[key], path + (key,))


def test_missing_or_changed_page_data_costs_fields_and_never_an_exception():
    assert Goodreads._parse_book(PAGE, URL).publisher == "Tidemark Press"
    head, rest = PAGE.split('type="application/json">')
    data, tail = rest.split("</script>")
    for path, wrong in _damage(json.loads(data)):
        page = json.loads(data)
        parent = page
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = wrong
        record = Goodreads._parse_book(
            f'{head}type="application/json">{json.dumps(page)}</script>{tail}', URL)
        assert record.title and record.authors, (path, wrong)
        assert record.publisher != "Wrong Press", (path, wrong)
