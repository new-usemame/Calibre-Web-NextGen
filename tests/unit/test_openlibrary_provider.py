# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Open Library provider refusals and MARC source ordering.

No network. The retry helper is stubbed so a refusal is tested without the
back-off waits, and MARC parsing is replaced at the module boundary.
"""
from __future__ import annotations

import pytest

import cps.metadata_provider.openlibrary as ol_mod
from cps.metadata_provider.openlibrary import OpenLibrary
from cps.services.Metadata import ProviderRefused
from cps.services.openlibrary_edition import OLUnavailable, marc_locators, ordered_marc_locators

pytestmark = pytest.mark.unit

ISBN_QUERY = "isbn:9780521821490"


@pytest.fixture
def provider(monkeypatch):
    instance = OpenLibrary()
    instance.active = True
    # The helper's real job is covered in test_openlibrary_http.py.
    monkeypatch.setattr(ol_mod, "call_with_retries", lambda fn, **_kwargs: fn())
    return instance


def _raise(exc):
    def fail(_isbn):
        raise exc
    return fail


@pytest.mark.parametrize("status", ["rate_limited", "blocked", "error"])
def test_an_isbn_lookup_refusal_becomes_provider_refused(provider, monkeypatch, status):
    monkeypatch.setattr(ol_mod, "fetch_edition", _raise(
        OLUnavailable("HTTP failure", status=status)))
    with pytest.raises(ProviderRefused) as info:
        provider.search(ISBN_QUERY)
    assert info.value.status == status
    assert str(info.value)


def test_a_rate_limit_explains_the_contact_email(provider, monkeypatch):
    monkeypatch.setattr(ol_mod, "fetch_edition", _raise(
        OLUnavailable("HTTP 429", status="rate_limited")))
    with pytest.raises(ProviderRefused) as info:
        provider.search(ISBN_QUERY)
    assert info.value.status == "rate_limited"
    assert "contact email" in str(info.value)
    assert "@" not in str(info.value)


def test_invalid_edition_json_is_an_error_refusal(provider, monkeypatch):
    monkeypatch.setattr(ol_mod, "fetch_edition", _raise(ValueError("bad json")))
    with pytest.raises(ProviderRefused) as info:
        provider.search(ISBN_QUERY)
    assert info.value.status == "error"
    assert "could not read" in str(info.value)


def test_a_missing_edition_is_an_empty_result_not_a_refusal(provider, monkeypatch):
    monkeypatch.setattr(ol_mod, "fetch_edition", lambda _isbn: None)
    assert provider.search(ISBN_QUERY) == []


def test_the_series_lookup_prefers_the_loc_updates_record(provider, monkeypatch):
    edition = {"source_records": [
        "marc:scriblio/other.utf8:1:2",
        "marc:marc_loc_2016/BooksAll.utf8:3:4",
        "marc:marc_loc_updates/BooksAll.utf8:5:6",
    ]}
    seen = []

    def fetch_marc(*args):
        seen.append(args)
        return b"record"

    monkeypatch.setattr(ol_mod, "fetch_marc", fetch_marc)
    monkeypatch.setattr(ol_mod, "parse_marc", lambda _data: object())
    monkeypatch.setattr(ol_mod, "series_from_marc", lambda _record: ("Series", 7))

    assert provider._series(edition) == ("Series", 7)
    assert seen[0][0] == "marc_loc_updates"


def test_real_open_library_source_records_without_a_prefix_are_parsed():
    edition = {"source_records": [
        "marc_overdrive/InternetArchiveCrMarc-2010-06-11o.mrc:2799750:1952",
    ]}
    assert marc_locators(edition) == [
        ("marc_overdrive", "InternetArchiveCrMarc-2010-06-11o.mrc", "2799750", "1952"),
    ]


def test_the_task_order_keeps_the_original_positions():
    edition = {"source_records": [
        "marc:scriblio/other.utf8:1:2",
        "marc:marc_loc_2016/BooksAll.utf8:3:4",
        "marc:marc_loc_updates/BooksAll.utf8:5:6",
    ]}
    # The provider reorders for authority; the save task must not, because its
    # file names contain the 1-based position.
    assert [loc[0] for loc in marc_locators(edition)] == [
        "scriblio", "marc_loc_2016", "marc_loc_updates"]
    assert [loc[0] for loc in ordered_marc_locators(edition)] == [
        "marc_loc_updates", "marc_loc_2016", "scriblio"]


def test_isbn_lookup_accepts_a_matching_isbn_10(provider, monkeypatch):
    edition = {
        "key": "/books/OL10M",
        "title": "Other Book",
        "isbn_10": ["0306406152"],
    }
    monkeypatch.setattr(ol_mod, "fetch_edition", lambda _isbn: dict(edition))
    results = provider.search("isbn:9780306406157")
    assert [result.title for result in results] == ["Other Book"]


def test_isbn_lookup_ignores_an_edition_carrying_another_isbn(provider, monkeypatch):
    edition = {
        "key": "/books/OL9M",
        "title": "Wrong Edition",
        "isbn_13": ["9780306406157"],
    }
    monkeypatch.setattr(ol_mod, "fetch_edition", lambda _isbn: dict(edition))
    assert provider.search(ISBN_QUERY) == []


def test_isbn_lookup_resolves_structured_author_names(provider, monkeypatch):
    edition = {
        "key": "/books/OL11M",
        "title": "Authored Edition",
        "isbn_13": ["9780521821490"],
        "authors": [
            {"key": "/authors/OL1A"},
            {"key": "/authors/OL2A"},
        ],
        "by_statement": "wrong statement",
    }
    seen = []

    def fake_author(key):
        seen.append(key)
        return {
            "/authors/OL1A": "Jane Doe",
            "/authors/OL2A": "Sam Roe",
        }[key]

    monkeypatch.setattr(ol_mod, "fetch_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(ol_mod, "fetch_author", fake_author)
    results = provider.search(ISBN_QUERY)
    assert len(results) == 1
    assert results[0].authors == ["Jane Doe", "Sam Roe"]
    assert seen == ["/authors/OL1A", "/authors/OL2A"]


def test_isbn_lookup_falls_back_to_by_statement_when_author_lookup_fails(provider, monkeypatch):
    edition = {
        "key": "/books/OL12M",
        "title": "Fallback Edition",
        "isbn_13": ["9780521821490"],
        "authors": [{"key": "/authors/OL1A"}],
        "by_statement": "Jane Doe",
    }

    def fail_author(_key):
        raise OLUnavailable("HTTP 500")

    monkeypatch.setattr(ol_mod, "fetch_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(ol_mod, "fetch_author", fail_author)
    results = provider.search(ISBN_QUERY)
    assert results[0].authors == ["Jane Doe"]


def test_isbn_lookup_no_cover_does_not_fall_back_to_olid(provider, monkeypatch):
    # OL38354231M (Part 1, 9781575065731) has no cover; its sibling Part 2 has
    # 14759191. The exact edition must not use an OLID or sibling fallback.
    edition = {
        "key": "/books/OL38354231M",
        "title": "Part 1",
        "isbn_13": ["9781575065731"],
        "covers": [-1],
    }
    monkeypatch.setattr(ol_mod, "fetch_edition", lambda _isbn: dict(edition))
    results = provider.search("isbn:9781575065731", generic_cover="generic-cover.jpg")
    assert len(results) == 1
    assert results[0].cover == "generic-cover.jpg"
    assert "14759191" not in results[0].cover
    assert "/olid/" not in results[0].cover


def test_isbn_lookup_uses_exact_edition_first_positive_cover(provider, monkeypatch):
    edition = {
        "key": "/books/OL13M",
        "title": "Covered Edition",
        "isbn_13": ["9780521821490"],
        "covers": [-1, 555, 999],
    }
    monkeypatch.setattr(ol_mod, "fetch_edition", lambda _isbn: dict(edition))
    results = provider.search(ISBN_QUERY)
    assert results[0].cover == (
        "https://covers.openlibrary.org/b/id/555-L.jpg")


def test_parse_doc_ignores_work_cover_for_an_isbn_match(provider):
    doc = {
        "key": "/works/OL2757084W",
        "title": "Minoan and Mycenaean Art, Part 1",
        "author_name": ["Reynold Higgins"],
        "cover_i": 14759191,
        "cover_edition_key": "OL28751610M",
    }
    record = provider._parse_doc(
        doc, generic_cover="generic-cover.jpg", locale="en", isbn_match=True)
    assert record.cover == "generic-cover.jpg"


def test_with_matching_edition_for_isbn_drops_work_cover_and_uses_edition_cover():
    doc = {
        "key": "/works/W1",
        "title": "Work Title",
        "cover_i": 14759191,
        "cover_edition_key": "OL28751610M",
        "editions": {"docs": [{
            "title": "Edition Title",
            "isbn": ["9781575065731"],
            "cover_i": -1,
        }]},
    }
    merged = OpenLibrary._with_matching_edition(doc, "9781575065731")
    assert "cover_i" not in merged
    assert "cover_edition_key" not in merged
    assert "_edition_cover_i" not in merged

    doc["editions"]["docs"][0]["cover_i"] = 777
    merged = OpenLibrary._with_matching_edition(doc, "9781575065731")
    assert merged["_edition_cover_i"] == 777
    assert "cover_i" not in merged
