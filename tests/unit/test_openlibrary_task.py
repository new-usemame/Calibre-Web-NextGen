# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Task state machine: what reaches the library and what the run logs.

No network: the task's ``_get_edition`` / ``_get_marc`` are replaced. Files go
to ``tmp_path``, so the real library is never touched.
"""
from __future__ import annotations

import hashlib
import json
import logging

import pytest

import cps.tasks.openlibrary_savesearch as mod
from cps.services.openlibrary_edition import OLUnavailable
from cps.services.worker import STAT_CANCELLED

pytestmark = pytest.mark.unit

ISBN = "9780521821490"
OTHER_ISBN = "9780306406157"
ISBN10_FOR_OTHER = "0306406152"
EDITION = {
    "key": "/books/OL1M",
    "title": "The Crusades",
    "isbn_13": [ISBN],
    "source_records": [
        "marc:marc_loc_2016/BooksAll.2016.part31.utf8:100:200",
    ],
}


class Ident:
    def __init__(self, value, itype="isbn"):
        self.type = itype
        self.val = value


class Book:
    def __init__(self, identifiers=None):
        self.id = 1
        self.path = "Author/Title (1)"
        self.identifiers = identifiers if identifiers is not None else [Ident(ISBN)]


@pytest.fixture
def task(monkeypatch, tmp_path):
    monkeypatch.setattr(mod.config, "config_use_google_drive", False, raising=False)
    monkeypatch.setattr(mod.config, "config_openlibrary_save_data", True, raising=False)
    monkeypatch.setattr(mod.config, "get_book_path", lambda: str(tmp_path))
    return mod.TaskSaveOpenLibrarySearch(book_id=1)


def _book_dir(tmp_path):
    return tmp_path / "Author" / "Title (1)"


def _target(tmp_path, isbn=ISBN):
    return _book_dir(tmp_path) / "data" / "metadata" / isbn / "openlibrary"


def _legacy_target(tmp_path):
    return _book_dir(tmp_path) / "data" / "openlibrary"


def _manifest(tmp_path, isbn=ISBN):
    return json.loads(
        (_target(tmp_path, isbn) / "sources.json").read_text(encoding="utf-8"))


def test_disabled_setting_writes_nothing(task, tmp_path, monkeypatch):
    monkeypatch.setattr(mod.config, "config_openlibrary_save_data", False, raising=False)

    def must_not_run(_isbn):
        raise AssertionError("the edition must not be fetched")

    monkeypatch.setattr(task, "_get_edition", must_not_run)
    assert task._save_book(Book(), ISBN) == "disabled"
    assert not _target(tmp_path).exists()


def test_disabled_setting_skips_run_without_opening_db(task, tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="cps")
    monkeypatch.setattr(mod.config, "config_openlibrary_save_data", False, raising=False)

    def must_not_open(**_kwargs):
        raise AssertionError("the database must not be opened")

    monkeypatch.setattr(mod.db, "CalibreDB", must_not_open)
    task.run(None)
    assert not _target(tmp_path).exists()
    assert "Open Library save for book 1 (-): disabled" in caplog.text
    assert caplog.records[-1].levelno == logging.DEBUG


def test_no_isbn_writes_nothing(task, tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger="cps")
    book = Book(identifiers=[])
    outcome = task._save_book(book, "")
    task._log_outcome("", outcome)
    assert outcome == "no_isbn"
    assert not _target(tmp_path).exists()
    assert "Open Library save for book 1 (-): no_isbn" in caplog.text
    assert caplog.records[-1].levelno == logging.DEBUG


def test_404_writes_nothing_and_logs_not_found(task, tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="cps")
    monkeypatch.setattr(task, "_get_edition", lambda _isbn: None)
    outcome = task._save_book(Book(), ISBN)
    task._log_outcome(ISBN, outcome)
    assert outcome == "not_found"
    assert not _target(tmp_path).exists()
    assert "Open Library save for book 1 (9780521821490): not_found" in caplog.text
    assert caplog.records[-1].levelno == logging.INFO


def test_outage_writes_nothing_and_logs_unavailable(task, tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="cps")

    def unavailable(_isbn):
        raise OLUnavailable("HTTP 429", status="rate_limited")

    monkeypatch.setattr(task, "_get_edition", unavailable)
    outcome = task._save_book(Book(), ISBN)
    task._log_outcome(ISBN, outcome)
    assert outcome == "unavailable:rate_limited"
    assert not _target(tmp_path).exists()
    assert "Open Library save for book 1 (9780521821490): unavailable:rate_limited" in caplog.text
    assert caplog.records[-1].levelno == logging.WARNING


def test_complete_archive_and_manifest(task, tmp_path, monkeypatch):
    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(EDITION))
    monkeypatch.setattr(task, "_get_marc", lambda *_args: b"MARC")
    assert task._save_book(Book(), ISBN) == "saved"

    target = _target(tmp_path)
    assert (target / "edition.json").is_file()
    assert json.loads((target / "authors.json").read_text(encoding="utf-8")) == []
    assert (target / "marc_1_marc_loc_2016_100.mrc").read_bytes() == b"MARC"
    manifest = _manifest(tmp_path)
    assert manifest["status"] == "complete"
    assert manifest["edition_key"] == "/books/OL1M"
    assert {s["locator"] for s in manifest["sources"]} == {
        f"isbn:{ISBN}",
        "authors",
        "marc:marc_loc_2016/BooksAll.2016.part31.utf8:100:200",
    }


def test_edition_without_marc_is_no_marc(task, tmp_path, monkeypatch):
    edition = {"key": "/books/OL2M", "title": "No MARC", "isbn_13": [ISBN],
               "source_records": []}
    monkeypatch.setattr(task, "_get_edition", lambda _isbn: edition)
    assert task._save_book(Book(), ISBN) == "saved"
    assert _manifest(tmp_path)["status"] == "no_marc"


def test_partial_then_retry_only_fetches_the_missing_locator(task, tmp_path, monkeypatch):
    edition = dict(EDITION)
    edition["source_records"] = [
        "marc:marc_loc_2016/BooksAll.2016.part31.utf8:100:200",
        "marc:marc_columbia/Columbia-extract.utf8:300:400",
    ]

    def first_run(item, _fname, _off, _ln):
        if item == "marc_columbia":
            raise OLUnavailable("archive.org HTTP 503")
        return b"FIRST"

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_marc", first_run)
    assert task._save_book(Book(), ISBN) == "saved"
    assert _manifest(tmp_path)["status"] == "partial"

    calls = []

    def second_run(item, fname, off, ln):
        calls.append((item, fname, off, ln))
        return b"SECOND"

    monkeypatch.setattr(task, "_get_marc", second_run)
    assert task._save_book(Book(), ISBN) == "saved"
    assert calls == [("marc_columbia", "Columbia-extract.utf8", "300", "400")]
    manifest = _manifest(tmp_path)
    assert manifest["status"] == "complete"
    assert (target_file := _target(tmp_path) / "marc_2_marc_columbia_300.mrc").is_file()
    assert target_file.read_bytes() == b"SECOND"


def test_complete_archive_is_skipped_without_network(task, tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="cps")
    target = _target(tmp_path)
    target.mkdir(parents=True)
    (target / "edition.json").write_text(json.dumps({
        "key": "/books/OL1M", "title": "The Crusades", "isbn_13": [ISBN],
        "source_records": [],
    }), encoding="utf-8")
    (target / "authors.json").write_text("[]", encoding="utf-8")
    (target / "sources.json").write_text(json.dumps({
        "isbn": ISBN, "status": "complete", "sources": [], "edition_key": "/books/OL1M",
    }), encoding="utf-8")

    def must_not_run(_isbn):
        raise AssertionError("the edition must not be fetched")

    monkeypatch.setattr(task, "_get_edition", must_not_run)
    monkeypatch.setattr(task, "_get_author", lambda _key: (_ for _ in ()).throw(
        AssertionError("author must not be fetched")))
    monkeypatch.setattr(task, "_get_cover", lambda _cover_id: (_ for _ in ()).throw(
        AssertionError("cover must not be fetched")))
    outcome = task._save_book(Book(), ISBN)
    task._log_outcome(ISBN, outcome)
    assert outcome == "skipped_complete"
    assert "Open Library save for book 1 (9780521821490): skipped_complete" in caplog.text
    assert caplog.records[-1].levelno == logging.DEBUG


def test_legacy_no_marc_manifest_with_real_locators_is_retried(task, tmp_path, monkeypatch):
    target = _target(tmp_path)
    target.mkdir(parents=True)
    edition = {
        "key": "/books/OL3M",
        "title": "After Dark",
        "isbn_13": [ISBN],
        "source_records": [
            "marc_overdrive/InternetArchiveCrMarc-2010-06-11o.mrc:2799750:1952",
        ],
    }
    data = json.dumps(edition).encode("utf-8")
    (target / "edition.json").write_bytes(data)
    (target / "sources.json").write_text(json.dumps({
        "isbn": ISBN,
        "status": "no_marc",
        "edition_key": edition["key"],
        "sources": [{
            "locator": f"isbn:{ISBN}",
            "file": "edition.json",
            "sha256": hashlib.sha256(data).hexdigest(),
        }],
    }), encoding="utf-8")

    def must_not_run(_isbn):
        raise AssertionError("the saved edition should be reused")

    monkeypatch.setattr(task, "_get_edition", must_not_run)
    monkeypatch.setattr(task, "_get_marc", lambda *_args: b"REALMARC")
    assert task._save_book(Book(), ISBN) == "saved"
    assert _manifest(tmp_path)["status"] == "complete"
    assert (_target(tmp_path) / "marc_1_marc_overdrive_2799750.mrc").read_bytes() == b"REALMARC"


def test_legacy_failed_manifest_is_retried(task, tmp_path, monkeypatch):
    target = _target(tmp_path)
    target.mkdir(parents=True)
    (target / "sources.json").write_text(json.dumps({
        "isbn": ISBN, "status": "failed", "sources": [],
    }), encoding="utf-8")

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(EDITION))
    monkeypatch.setattr(task, "_get_marc", lambda *_args: b"MARC")
    assert task._save_book(Book(), ISBN) == "saved"
    assert _manifest(tmp_path)["status"] == "complete"


def test_cancelled_before_work_writes_nothing(task, tmp_path):
    task.stat = STAT_CANCELLED
    assert task._save_book(Book(), ISBN) == "cancelled"
    assert not _target(tmp_path).exists()


def test_cancellation_during_marc_leaves_a_partial_manifest(task, tmp_path, monkeypatch):
    def cancel(_item, _fname, _off, _ln):
        task.stat = STAT_CANCELLED
        raise OLUnavailable("cancelled")

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(EDITION))
    monkeypatch.setattr(task, "_get_marc", cancel)
    assert task._save_book(Book(), ISBN) == "cancelled"
    assert _manifest(tmp_path)["status"] == "partial"


def test_google_drive_is_reported_as_unavailable_storage(task, tmp_path, monkeypatch):
    monkeypatch.setattr(mod.config, "config_use_google_drive", True, raising=False)
    assert task._save_book(Book(), ISBN) == "unavailable:storage"
    assert not _target(tmp_path).exists()


def test_run_logs_exactly_one_outcome_line(task, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="cps")
    book = Book()

    class FakeDB:
        def __init__(self, **_kwargs):
            self.session = None

        def get_book(self, _book_id):
            return book

    monkeypatch.setattr(mod.db, "CalibreDB", lambda **_kwargs: FakeDB())
    monkeypatch.setattr(task, "_get_edition", lambda _isbn: None)

    task.run(None)

    lines = [r for r in caplog.records
             if r.getMessage().startswith("Open Library save for book")]
    assert len(lines) == 1
    assert "not_found" in lines[0].getMessage()


def test_matching_isbn_10_on_the_edition_is_accepted(task, tmp_path, monkeypatch):
    edition = {
        "key": "/books/OL10M",
        "title": "Other Book",
        "isbn_10": [ISBN10_FOR_OTHER],
        "source_records": [],
    }
    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    assert task._save_book(Book(identifiers=[Ident(OTHER_ISBN)]), OTHER_ISBN) == "saved"
    target = _target(tmp_path, OTHER_ISBN)
    assert (target / "edition.json").is_file()
    assert _manifest(tmp_path, OTHER_ISBN)["status"] == "no_marc"


@pytest.mark.parametrize("edition", [
    {"key": "/books/OL9M", "title": "Wrong ISBN 13",
     "isbn_13": [OTHER_ISBN], "source_records": []},
    {"key": "/books/OL9M", "title": "Wrong ISBN 10",
     "isbn_10": [ISBN10_FOR_OTHER], "source_records": []},
    {"key": "/books/OL9M", "title": "No ISBN fields", "source_records": []},
])
def test_edition_not_carrying_the_requested_isbn_writes_nothing(
        task, tmp_path, monkeypatch, edition):
    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    assert task._save_book(Book(), ISBN) == "not_found"
    assert not _target(tmp_path).exists()
    assert not _target(tmp_path).parent.exists()


def test_changing_isbn_keeps_old_folder_and_writes_a_fresh_manifest(
        task, tmp_path, monkeypatch):
    editions = {
        OTHER_ISBN: {
            "key": "/books/OL_OLD",
            "title": "Old Edition",
            "isbn_13": [OTHER_ISBN],
            "source_records": ["marc:marc_old/Old.mrc:10:20"],
        },
        ISBN: {
            "key": "/books/OL_NEW",
            "title": "New Edition",
            "isbn_13": [ISBN],
            "source_records": ["marc:marc_new/New.mrc:30:40"],
        },
    }
    monkeypatch.setattr(task, "_get_edition", lambda isbn: dict(editions[isbn]))
    monkeypatch.setattr(
        task, "_get_marc", lambda item, _fname, _off, _ln: f"RAW-{item}".encode())

    book = Book()
    assert task._save_book(book, OTHER_ISBN) == "saved"
    old_target = _target(tmp_path, OTHER_ISBN)
    old_snapshot = {p.name: p.read_bytes() for p in old_target.iterdir()}

    assert task._save_book(book, ISBN) == "saved"

    assert {p.name: p.read_bytes() for p in old_target.iterdir()} == old_snapshot
    assert _manifest(tmp_path, OTHER_ISBN)["isbn"] == OTHER_ISBN
    new_target = _target(tmp_path, ISBN)
    assert not any("marc_old" in p.name for p in new_target.iterdir())
    manifest = _manifest(tmp_path)
    assert manifest["isbn"] == ISBN
    assert {s["locator"] for s in manifest["sources"]} == {
        f"isbn:{ISBN}",
        "authors",
        "marc:marc_new/New.mrc:30:40",
    }


def test_legacy_archive_is_migrated_using_the_isbn_in_its_manifest(
        task, tmp_path, monkeypatch):
    legacy = _legacy_target(tmp_path)
    legacy.mkdir(parents=True)
    edition_bytes = b'{"key": "/books/OL_OLD", "title": "Old"}'
    marc_bytes = b"RAW-LEGACY-MARC"
    (legacy / "edition.json").write_bytes(edition_bytes)
    (legacy / "marc_1_marc_old_10.mrc").write_bytes(marc_bytes)
    manifest_text = json.dumps({
        "isbn": OTHER_ISBN,
        "edition_key": "/books/OL_OLD",
        "status": "complete",
        "sources": [],
    }, sort_keys=True)
    (legacy / "sources.json").write_text(manifest_text, encoding="utf-8")

    def must_not_fetch(_isbn):
        raise AssertionError("a complete migrated archive must not be fetched")

    monkeypatch.setattr(task, "_get_edition", must_not_fetch)
    book = Book(identifiers=[Ident(OTHER_ISBN)])
    assert task._save_book(book, OTHER_ISBN) == "saved"

    assert not legacy.exists()
    destination = _target(tmp_path, OTHER_ISBN)
    assert (destination / "edition.json").read_bytes() == edition_bytes
    assert (destination / "marc_1_marc_old_10.mrc").read_bytes() == marc_bytes
    assert json.loads((destination / "authors.json").read_text(encoding="utf-8")) == []
    manifest = _manifest(tmp_path, OTHER_ISBN)
    assert manifest["isbn"] == OTHER_ISBN
    assert manifest["status"] == "no_marc"
    assert {s["locator"] for s in manifest["sources"]} == {"authors"}
    # The one revisit added authors.json; now the archive is final.
    assert task._save_book(book, OTHER_ISBN) == "skipped_complete"


def test_legacy_migration_uses_manifest_isbn_after_the_book_isbn_changed(
        task, tmp_path, monkeypatch):
    legacy = _legacy_target(tmp_path)
    legacy.mkdir(parents=True)
    (legacy / "edition.json").write_bytes(b"OLD-EDITION")
    (legacy / "sources.json").write_text(json.dumps({
        "isbn": OTHER_ISBN,
        "status": "complete",
        "sources": [],
    }), encoding="utf-8")

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(EDITION))
    monkeypatch.setattr(task, "_get_marc", lambda *_args: b"NEW-MARC")
    assert task._save_book(Book(), ISBN) == "saved"

    assert not legacy.exists()
    assert (_target(tmp_path, OTHER_ISBN) / "edition.json").read_bytes() == b"OLD-EDITION"
    assert _manifest(tmp_path, OTHER_ISBN)["isbn"] == OTHER_ISBN
    assert _manifest(tmp_path)["isbn"] == ISBN
    assert {s["locator"] for s in _manifest(tmp_path)["sources"]} == {
        f"isbn:{ISBN}",
        "authors",
        "marc:marc_loc_2016/BooksAll.2016.part31.utf8:100:200",
    }


def test_legacy_migration_never_overwrites_an_existing_destination(
        task, tmp_path, monkeypatch):
    legacy = _legacy_target(tmp_path)
    legacy.mkdir(parents=True)
    (legacy / "edition.json").write_bytes(b"LEGACY")
    (legacy / "sources.json").write_text(json.dumps({
        "isbn": OTHER_ISBN,
        "status": "complete",
        "sources": [],
    }), encoding="utf-8")

    destination = _target(tmp_path, OTHER_ISBN)
    destination.mkdir(parents=True)
    (destination / "edition.json").write_bytes(b"EXISTING")

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(EDITION))
    monkeypatch.setattr(task, "_get_marc", lambda *_args: b"NEW-MARC")
    assert task._save_book(Book(), ISBN) == "saved"

    assert (destination / "edition.json").read_bytes() == b"EXISTING"
    assert (legacy / "edition.json").read_bytes() == b"LEGACY"
    assert (legacy / "sources.json").is_file()


def test_failed_migration_leaves_the_legacy_archive_in_place(
        task, tmp_path, monkeypatch):
    legacy = _legacy_target(tmp_path)
    legacy.mkdir(parents=True)
    (legacy / "edition.json").write_bytes(b"LEGACY")
    (legacy / "sources.json").write_text(json.dumps({
        "isbn": OTHER_ISBN,
        "status": "complete",
        "sources": [],
    }), encoding="utf-8")

    blocked_parent = _target(tmp_path, OTHER_ISBN).parent
    blocked_parent.parent.mkdir(parents=True)
    blocked_parent.write_bytes(b"NOT A DIRECTORY")

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(EDITION))
    monkeypatch.setattr(task, "_get_marc", lambda *_args: b"NEW-MARC")
    assert task._save_book(Book(), ISBN) == "saved"

    assert (legacy / "edition.json").read_bytes() == b"LEGACY"
    assert json.loads((legacy / "sources.json").read_text(encoding="utf-8"))["isbn"] == OTHER_ISBN
    assert blocked_parent.read_bytes() == b"NOT A DIRECTORY"


def test_invalid_isbn_writes_nothing(task, tmp_path, monkeypatch):
    def must_not_fetch(_isbn):
        raise AssertionError("an invalid ISBN must not be fetched")

    monkeypatch.setattr(task, "_get_edition", must_not_fetch)
    assert mod._book_isbn(Book(identifiers=[Ident("9780000000000")])) == ""
    assert task._save_book(Book(), "9780000000000") == "no_isbn"
    assert not (_book_dir(tmp_path) / "data").exists()


def test_three_marc_locators_middle_failure_is_retried_alone(
        task, tmp_path, monkeypatch):
    edition = {
        "key": "/books/OL4M",
        "title": "Three Records",
        "isbn_13": [ISBN],
        "source_records": [
            "marc:marc_loc_2016/BooksAll.utf8:100:200",
            "bwb:not-a-marc-locator",
            "marc:marc_columbia/Columbia.utf8:300:400",
            "marc_overdrive/Other.mrc:500:600",
        ],
    }

    def first(item, _fname, _off, _ln):
        if item == "marc_columbia":
            raise OLUnavailable("archive.org HTTP 503")
        return b"\xff\xfeRAW-" + item.encode()

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_marc", first)
    assert task._save_book(Book(), ISBN) == "saved"

    target = _target(tmp_path)
    assert _manifest(tmp_path)["status"] == "partial"
    assert (target / "marc_1_marc_loc_2016_100.mrc").read_bytes() == b"\xff\xfeRAW-marc_loc_2016"
    assert not (target / "marc_2_marc_columbia_300.mrc").exists()
    assert (target / "marc_3_marc_overdrive_500.mrc").read_bytes() == b"\xff\xfeRAW-marc_overdrive"

    calls = []

    def second(item, fname, off, ln):
        calls.append((item, fname, off, ln))
        return b"\xff\xfeRAW-marc_columbia"

    def must_not_fetch(_isbn):
        raise AssertionError("the saved edition should be reused")

    monkeypatch.setattr(task, "_get_edition", must_not_fetch)
    monkeypatch.setattr(task, "_get_marc", second)
    assert task._save_book(Book(), ISBN) == "saved"

    assert calls == [("marc_columbia", "Columbia.utf8", "300", "400")]
    assert (target / "marc_2_marc_columbia_300.mrc").read_bytes() == b"\xff\xfeRAW-marc_columbia"
    manifest = _manifest(tmp_path)
    assert manifest["status"] == "complete"
    assert {s["locator"] for s in manifest["sources"]
            if s["locator"].startswith("marc:")} == {
        "marc:marc_loc_2016/BooksAll.utf8:100:200",
        "marc:marc_columbia/Columbia.utf8:300:400",
        "marc:marc_overdrive/Other.mrc:500:600",
    }


def test_author_keys_are_resolved_to_authors_json(task, tmp_path, monkeypatch):
    edition = {
        "key": "/books/OL_AUTH",
        "title": "Two Authors",
        "isbn_13": [ISBN],
        "authors": [
            {"key": "/authors/OL1A"},
            {"key": "/authors/OL2A"},
        ],
        "source_records": [],
    }
    names = {
        "/authors/OL1A": "Jane Doe",
        "/authors/OL2A": "Sam Roe",
    }
    seen = []

    def fake_author(key):
        seen.append(key)
        return names[key]

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_author", fake_author)
    assert task._save_book(Book(), ISBN) == "saved"

    target = _target(tmp_path)
    authors = json.loads((target / "authors.json").read_text(encoding="utf-8"))
    assert authors == [
        {"key": "/authors/OL1A", "name": "Jane Doe"},
        {"key": "/authors/OL2A", "name": "Sam Roe"},
    ]
    assert seen == ["/authors/OL1A", "/authors/OL2A"]
    manifest = _manifest(tmp_path)
    assert manifest["status"] == "no_marc"
    author_source = next(s for s in manifest["sources"] if s["locator"] == "authors")
    assert author_source["file"] == "authors.json"
    assert author_source["sha256"] == hashlib.sha256(
        (target / "authors.json").read_bytes()).hexdigest()


@pytest.mark.parametrize("failure", ["missing", "unavailable"])
def test_failed_author_lookup_marks_partial_and_is_retried(
        task, tmp_path, monkeypatch, failure):
    edition = {
        "key": "/books/OL_AUTH_FAIL",
        "title": "Author Retry",
        "isbn_13": [ISBN],
        "authors": [
            {"key": "/authors/OL1A"},
            {"key": "/authors/OL2A"},
        ],
        "source_records": [],
    }

    def first_author(key):
        if key == "/authors/OL2A":
            if failure == "unavailable":
                raise OLUnavailable("HTTP 503")
            return None
        return "Jane Doe"

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_author", first_author)
    assert task._save_book(Book(), ISBN) == "saved"
    assert _manifest(tmp_path)["status"] == "partial"
    assert json.loads((_target(tmp_path) / "authors.json").read_text(encoding="utf-8")) == [
        {"key": "/authors/OL1A", "name": "Jane Doe"},
    ]

    monkeypatch.setattr(
        task, "_get_author",
        lambda key: {"/authors/OL1A": "Jane Doe", "/authors/OL2A": "Sam Roe"}[key])
    assert task._save_book(Book(), ISBN) == "saved"
    manifest = _manifest(tmp_path)
    assert manifest["status"] == "no_marc"
    assert json.loads((_target(tmp_path) / "authors.json").read_text(encoding="utf-8")) == [
        {"key": "/authors/OL1A", "name": "Jane Doe"},
        {"key": "/authors/OL2A", "name": "Sam Roe"},
    ]


JPEG = b"\xff\xd8\xff\xe0fake-jpeg-cover"


def test_exact_edition_cover_is_saved_and_hashed(task, tmp_path, monkeypatch):
    edition = {
        "key": "/books/OL_COVER",
        "title": "Covered",
        "isbn_13": [ISBN],
        "covers": [14759191, 999],
        "source_records": [],
    }
    seen = []

    def fake_cover(cover_id):
        seen.append(cover_id)
        return JPEG

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_cover", fake_cover)
    assert task._save_book(Book(), ISBN) == "saved"

    target = _target(tmp_path)
    assert seen == [14759191]
    assert (target / "cover.jpg").read_bytes() == JPEG
    manifest = _manifest(tmp_path)
    assert manifest["status"] == "no_marc"
    cover_source = next(s for s in manifest["sources"] if s["locator"] == "cover:14759191")
    assert cover_source["file"] == "cover.jpg"
    assert cover_source["sha256"] == hashlib.sha256(JPEG).hexdigest()


def test_edition_without_a_positive_cover_writes_no_file_and_is_not_an_error(
        task, tmp_path, monkeypatch):
    edition = {
        "key": "/books/OL38354231M",
        "title": "Minoan and Mycenaean Art, Part 1",
        "isbn_13": ["9781575065731"],
        "covers": [-1, 0],
        "source_records": [],
    }

    def must_not_fetch_cover(_cover_id):
        raise AssertionError("the sibling edition cover must not be fetched")

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_cover", must_not_fetch_cover)
    assert task._save_book(Book(), "9781575065731") == "saved"

    target = _target(tmp_path, "9781575065731")
    assert not (target / "cover.jpg").exists()
    manifest = _manifest(tmp_path, "9781575065731")
    assert manifest["status"] == "no_marc"
    assert not any(s["locator"].startswith("cover:") for s in manifest["sources"])


def test_cover_404_is_recorded_unavailable_and_not_retried(task, tmp_path, monkeypatch):
    edition = {
        "key": "/books/OL_COVER_404",
        "title": "Unavailable Cover",
        "isbn_13": [ISBN],
        "covers": [555],
        "source_records": [],
    }
    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_cover", lambda _cover_id: None)
    assert task._save_book(Book(), ISBN) == "saved"

    target = _target(tmp_path)
    assert not (target / "cover.jpg").exists()
    manifest = _manifest(tmp_path)
    assert manifest["status"] == "no_marc"
    marker = next(s for s in manifest["sources"] if s["locator"] == "cover:555")
    assert marker["available"] is False

    def must_not_run(*_args):
        raise AssertionError("the unavailable cover must not be requested again")

    monkeypatch.setattr(task, "_get_cover", must_not_run)
    monkeypatch.setattr(task, "_get_edition", must_not_run)
    assert task._save_book(Book(), ISBN) == "skipped_complete"


def test_cover_failure_marks_partial_and_is_retried(task, tmp_path, monkeypatch):
    edition = {
        "key": "/books/OL_COVER_FAIL",
        "title": "Cover Retry",
        "isbn_13": [ISBN],
        "covers": [777],
        "source_records": [],
    }

    def fail_cover(_cover_id):
        raise OLUnavailable("covers HTTP 503")

    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_cover", fail_cover)
    assert task._save_book(Book(), ISBN) == "saved"
    assert _manifest(tmp_path)["status"] == "partial"
    assert not (_target(tmp_path) / "cover.jpg").exists()

    monkeypatch.setattr(task, "_get_cover", lambda _cover_id: JPEG)
    assert task._save_book(Book(), ISBN) == "saved"
    assert _manifest(tmp_path)["status"] == "no_marc"
    assert (_target(tmp_path) / "cover.jpg").read_bytes() == JPEG


def test_cover_body_must_be_an_image(task, tmp_path, monkeypatch):
    edition = {
        "key": "/books/OL_COVER_BAD",
        "title": "Not an Image",
        "isbn_13": [ISBN],
        "covers": [777],
        "source_records": [],
    }
    monkeypatch.setattr(task, "_get_edition", lambda _isbn: dict(edition))
    monkeypatch.setattr(task, "_get_cover", lambda _cover_id: b"<html>error</html>")
    assert task._save_book(Book(), ISBN) == "saved"
    assert _manifest(tmp_path)["status"] == "partial"
    assert not (_target(tmp_path) / "cover.jpg").exists()


@pytest.mark.parametrize("old_status,source_records", [
    ("complete", ["marc:marc_loc_2016/BooksAll.utf8:100:200"]),
    ("no_marc", []),
])
def test_existing_final_archive_missing_authors_and_cover_is_revisited_once(
        task, tmp_path, monkeypatch, old_status, source_records):
    target = _target(tmp_path)
    target.mkdir(parents=True)
    edition = {
        "key": "/books/OL_OLD_ARCHIVE",
        "title": "Old Archive",
        "isbn_13": [ISBN],
        "authors": [{"key": "/authors/OL1A"}],
        "covers": [321],
        "source_records": source_records,
    }
    edition_data = json.dumps(edition).encode("utf-8")
    (target / "edition.json").write_bytes(edition_data)
    sources = [{
        "file": "edition.json",
        "locator": f"isbn:{ISBN}",
        "sha256": hashlib.sha256(edition_data).hexdigest(),
        "fetched_at": "2026-01-01T00:00:00+00:00",
    }]
    if source_records:
        marc = b"OLD-MARC"
        (target / "marc_1_marc_loc_2016_100.mrc").write_bytes(marc)
        sources.append({
            "file": "marc_1_marc_loc_2016_100.mrc",
            "locator": "marc:marc_loc_2016/BooksAll.utf8:100:200",
            "sha256": hashlib.sha256(marc).hexdigest(),
            "fetched_at": "2026-01-01T00:00:00+00:00",
        })
    (target / "sources.json").write_text(json.dumps({
        "isbn": ISBN,
        "edition_key": edition["key"],
        "status": old_status,
        "sources": sources,
    }), encoding="utf-8")

    def must_not_run(*_args):
        raise AssertionError("already saved edition/MARC must not be fetched again")

    monkeypatch.setattr(task, "_get_edition", must_not_run)
    monkeypatch.setattr(task, "_get_marc", must_not_run)
    monkeypatch.setattr(task, "_get_author", lambda _key: "Jane Doe")
    monkeypatch.setattr(task, "_get_cover", lambda _cover_id: JPEG)

    assert task._save_book(Book(), ISBN) == "saved"
    assert json.loads((target / "authors.json").read_text(encoding="utf-8")) == [
        {"key": "/authors/OL1A", "name": "Jane Doe"},
    ]
    assert (target / "cover.jpg").read_bytes() == JPEG
    manifest = _manifest(tmp_path)
    assert manifest["status"] == old_status
    assert {"authors", "cover:321", f"isbn:{ISBN}"} <= {
        s["locator"] for s in manifest["sources"]}

    monkeypatch.setattr(task, "_get_author", must_not_run)
    monkeypatch.setattr(task, "_get_cover", must_not_run)
    assert task._save_book(Book(), ISBN) == "skipped_complete"
