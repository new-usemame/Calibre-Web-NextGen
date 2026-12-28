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
EDITION = {
    "key": "/books/OL1M",
    "title": "The Crusades",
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


def _target(tmp_path):
    return tmp_path / "Author" / "Title (1)" / "data" / "openlibrary"


def _manifest(tmp_path):
    return json.loads((_target(tmp_path) / "sources.json").read_text(encoding="utf-8"))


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
    assert (target / "marc_1_marc_loc_2016_100.mrc").read_bytes() == b"MARC"
    manifest = _manifest(tmp_path)
    assert manifest["status"] == "complete"
    assert manifest["edition_key"] == "/books/OL1M"
    assert {s["locator"] for s in manifest["sources"]} == {
        f"isbn:{ISBN}",
        "marc:marc_loc_2016/BooksAll.2016.part31.utf8:100:200",
    }


def test_edition_without_marc_is_no_marc(task, tmp_path, monkeypatch):
    edition = {"key": "/books/OL2M", "title": "No MARC", "source_records": []}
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
    (target / "sources.json").write_text(json.dumps({
        "isbn": ISBN, "status": "complete", "sources": [], "edition_key": "/books/OL1M",
    }), encoding="utf-8")

    def must_not_run(_isbn):
        raise AssertionError("the edition must not be fetched")

    monkeypatch.setattr(task, "_get_edition", must_not_run)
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
