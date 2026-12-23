# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Progress reaches Hardcover even when the user_book has no edition.

Books added by the auto-match, the review page or a shelf sync are inserted
with ``hardcover-id`` only, so Hardcover stores the user_book without an
edition and without a page count. Every progress push then logged "Hardcover
user_book has no edition page count; progress not synced" and stopped, and
the reader had to pick an edition by hand on hardcover.app for each book.
"""

from __future__ import annotations

import pytest

from cps.services.hardcover import (
    HardcoverClient, STATUS_READ, STATUS_READING, STATUS_WANT_TO_READ)

pytestmark = pytest.mark.unit


class FakeApi:
    """Answers the client's GraphQL calls by recognising each query."""

    def __init__(self, editions, defaults=None, refuse_users_count=False, defaults_error=False):
        self.editions = editions
        self.defaults = defaults or {}
        self.refuse_users_count = refuse_users_count
        self.defaults_error = defaults_error
        self.calls = []

    def __call__(self, query, variables=None):
        self.calls.append((query, variables or {}))
        if "editions(where" in query:
            if self.refuse_users_count and "users_count" in query:
                raise Exception("GraphQL error: field 'users_count' not found")
            editions = list(self.editions)
            where = (variables or {}).get("where", {})
            if "id" in where:
                editions = [e for e in editions if e["id"] in where["id"]["_in"]]
            if "reading_format_id" in where:
                editions = [e for e in editions if e["reading_format_id"] == where["reading_format_id"]["_eq"]]
            for order in reversed((variables or {}).get("order", [])):
                field, direction = next(iter(order.items()))
                editions.sort(key=lambda e: e.get(field) or 0, reverse=direction.startswith("desc"))
            return {"editions": editions[:(variables or {}).get("limit", 100)]}
        if "default_ebook_edition_id" in query:
            if self.defaults_error:
                raise Exception("GraphQL error: field not found")
            return {"books": [self.defaults]}
        if "update_user_book(" in query:
            return {"update_user_book": {"error": None}}
        if "update_user_book_read" in query:
            return {"update_user_book_read": {"id": 1}}
        raise AssertionError(f"unexpected query: {query}")

    def read_update(self):
        return next(v for q, v in self.calls if "update_user_book_read" in q)

    def edition_saved(self):
        return [v["edition_id"] for q, v in self.calls if "update_user_book(" in q]


def _client(api, reads=({"id": 34, "started_at": "2026-10-01"},)):
    client = HardcoverClient.__new__(HardcoverClient)
    client.execute = api
    client.get_user_book = lambda ids: {
        "id": 12, "book_id": 9, "status_id": STATUS_READING,
        "edition": None, "user_book_reads": list(reads),
    }
    client.change_book_status = lambda book, status: book
    return client


EDITIONS = [
    {"id": 101, "pages": 400, "reading_format_id": 1, "users_count": 900},  # hardcover
    {"id": 202, "pages": 380, "reading_format_id": 4, "users_count": 50},   # e-book
    {"id": 303, "pages": 390, "reading_format_id": 4, "users_count": 300},  # e-book
]


def test_the_books_own_edition_identifier_wins():
    api = FakeApi(EDITIONS, defaults={"default_ebook_edition_id": 303})
    _client(api).update_reading_progress({"hardcover-id": "9", "hardcover-edition": "101"}, 50)

    assert api.read_update()["editionId"] == 101
    assert api.read_update()["pages"] == 200
    assert api.edition_saved() == [101]


def test_hardcovers_default_ebook_edition_comes_next():
    api = FakeApi(EDITIONS, defaults={"default_ebook_edition_id": 202,
                                      "default_physical_edition_id": 101})
    _client(api).update_reading_progress({"hardcover-id": "9"}, 50)

    assert api.read_update()["editionId"] == 202
    assert api.read_update()["pages"] == 190


def test_without_defaults_the_most_shelved_ebook_is_used():
    api = FakeApi(EDITIONS, defaults_error=True)
    _client(api).update_reading_progress({"hardcover-id": "9"}, 10)

    assert api.read_update()["editionId"] == 303
    assert api.read_update()["pages"] == 39


def test_a_schema_without_users_count_still_finds_an_edition():
    editions = [{k: v for k, v in e.items() if k != "users_count"} for e in EDITIONS]
    api = FakeApi(editions, defaults_error=True, refuse_users_count=True)
    _client(api).update_reading_progress({"hardcover-id": "9"}, 10)

    assert api.read_update()["editionId"] in (202, 303)


def test_no_edition_with_pages_keeps_the_old_behaviour():
    api = FakeApi([], defaults_error=True)
    _client(api).update_reading_progress({"hardcover-id": "9"}, 50)

    assert not any("update_user_book_read" in q for q, _ in api.calls)
    assert api.edition_saved() == []


class Account:
    """A Hardcover account that keeps its book, status and reads between syncs."""

    def __init__(self, status=None, refuse_reads=False):
        self.reads, self.refuse_reads = [], refuse_reads
        self.edition = {"id": 101, "pages": 400}
        self.status = status

    def row(self):
        return {"id": 12, "book_id": 9, "status_id": self.status, "edition": self.edition,
                "user_book_reads": [r for r in self.reads if not r["finished_at"]]}

    def __call__(self, query, variables=None):
        v = variables
        if "insert_user_book_read(" in query:
            if self.refuse_reads:
                return {"insert_user_book_read": {"error": "refused", "user_book_read": None}}
            self.reads.append({"id": 70 + len(self.reads), "started_at": v["startedAt"], "finished_at": None,
                               "edition_id": v["editionId"], "progress_pages": v["pages"]})
            return {"insert_user_book_read": {"error": None, "user_book_read": dict(self.reads[-1])}}
        if "update_user_book_read(" in query:
            read = next(r for r in self.reads if r["id"] == v["readId"])
            read.update(progress_pages=v["pages"], finished_at=v["finishedAt"], edition_id=v["editionId"])
            return {"update_user_book_read": {"id": read["id"]}}
        if "insert_user_book(" in query:
            self.status = v["object"]["status_id"]
            return {"insert_user_book": {"error": None, "user_book": self.row()}}
        if "update_user_book(" in query:
            self.status = v["status_id"]
            return {"update_user_book": {"error": None, "user_book": self.row()}}
        if "user_books(" in query:
            return {"me": [{"user_books": [self.row()] if self.status else []}]}
        raise AssertionError(f"unexpected query: {query}")

    def sync(self, percent):
        client = HardcoverClient.__new__(HardcoverClient)
        client.execute, client.privacy = self, 1
        client.update_reading_progress({"hardcover-id": "9"}, percent)


@pytest.mark.parametrize("status", [None, STATUS_WANT_TO_READ, STATUS_READING, STATUS_READ])
def test_the_first_progress_opens_a_read_and_later_ones_reuse_it(status):
    """#3237: a new or Want to Read book has no read yet, so its progress was dropped."""
    account = Account(status)
    account.sync(25)
    assert account.status == STATUS_READING
    assert [(r["progress_pages"], r["edition_id"], r["finished_at"]) for r in account.reads] == [(100, 101, None)]
    account.sync(50)
    assert [r["progress_pages"] for r in account.reads] == [200]


@pytest.mark.parametrize("status", [None, STATUS_WANT_TO_READ])
def test_a_book_finished_before_its_first_sync_is_read(status):
    account = Account(status)
    account.sync(100)
    account.sync(100)
    assert account.status == STATUS_READ
    assert [r["progress_pages"] for r in account.reads] == [400]
    assert account.reads[0]["finished_at"]


def test_a_finished_book_is_read_even_when_hardcover_refuses_the_read():
    account = Account(STATUS_WANT_TO_READ, refuse_reads=True)
    account.sync(100)
    assert account.status == STATUS_READ


@pytest.mark.parametrize("preferred", ["own", "default", "popular"])
def test_preferred_edition_is_found_beyond_the_first_hundred(preferred):
    """A popular work's large edition list cannot hide the requested edition."""
    editions = [{"id": i, "pages": 200, "reading_format_id": 1, "users_count": 1}
                for i in range(1, 151)]
    editions.append({"id": 999, "pages": 400, "reading_format_id": 4, "users_count": 500})
    api = FakeApi(editions, defaults={"default_ebook_edition_id": 999} if preferred == "default" else {})
    ids = {"hardcover-id": "9"}
    if preferred == "own":
        ids["hardcover-edition"] = "999"

    _client(api).update_reading_progress(ids, 50)

    assert api.read_update()["editionId"] == 999
    assert api.read_update()["pages"] == 200
