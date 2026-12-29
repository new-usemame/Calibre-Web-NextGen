# SPDX-License-Identifier: GPL-3.0-or-later
"""Highlights reach Hardcover also when it refuses for too many requests."""

import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cps import ub
from cps.services import annotation_sync, hardcover
from cps.services.annotation_sync.base import AnnotationSyncTargetHandler, SyncResult


class Answer:
    def __init__(self, status_code, data=None):
        self.status_code, self._data = status_code, data

    def raise_for_status(self):
        assert self.status_code == 200

    def json(self):
        return {"data": self._data}


@pytest.fixture
def api(monkeypatch):
    """Hardcover, answering from a list; the seconds waited are collected."""
    answers, waited = [], []
    monkeypatch.setattr(hardcover.requests, "post", lambda *a, **kw: answers.pop(0))
    # This module's clock only: other threads of the app sleep too, and were counted here.
    monkeypatch.setattr(hardcover, "time", SimpleNamespace(sleep=waited.append, monotonic=time.monotonic, time=time.time))
    client = hardcover.HardcoverClient.__new__(hardcover.HardcoverClient)
    client.endpoint, client.headers = "http://hardcover.invalid", {}
    return client, answers, waited


def test_a_busy_hardcover_is_asked_again(api):
    client, answers, waited = api
    answers += [Answer(429), Answer(429), Answer(200, {"me": []})]
    assert client.execute("query") == {"me": []}
    assert waited == [15, 30]


def test_after_the_last_wait_the_rest_fails_at_once(api):
    client, answers, waited = api
    answers += [Answer(429)] * 5
    with pytest.raises(hardcover.HardcoverBusy):
        client.execute("query")
    with pytest.raises(hardcover.HardcoverBusy):
        client.execute("query")
    assert waited == [15, 30, 60] and answers == []


def test_an_edited_note_counts_as_sent(api):
    client, answers, _waited = api
    answers.append(Answer(200, {"update_reading_journal": {"errors": None, "id": 7}}))
    assert client.update_journal_entry(7, note_text="new", highlighted_text="text") == {"id": 7}


class Remote(AnnotationSyncTargetHandler):
    target_name = "hardcover"

    def __init__(self, busy_after=99):
        self.sent, self.busy_after = [], busy_after

    def is_enabled(self, user):
        return True

    def push(self, annotation, book, user, payload=None):
        if len(self.sent) >= self.busy_after:
            return SyncResult(status="failed", error_message="Hardcover is busy (429 Too Many Requests)")
        self.sent.append((annotation.annotation_id, payload))
        return SyncResult(status="synced", target_record_id="1")

    def delete(self, sync_target, user):
        raise AssertionError("nothing is deleted here")


@pytest.fixture
def highlights(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    ub.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    user = ub.User(name="u", email="u@example.org", role=0, password="x")
    session.add(user)
    session.commit()
    now = datetime.now(timezone.utc)

    def add(name, status, error=None, age=timedelta(), **extra):
        row = ub.Annotation(user_id=user.id, annotation_id=name, book_id=1, source="kobo",
                            highlighted_text=name, **extra)
        row.sync_targets.append(ub.AnnotationSyncTarget(
            target="hardcover", status=status, error_message=error, updated_at=now - age))
        session.add(row)
        session.commit()
        return row

    annotation_sync.reset_registry_for_testing()
    yield session, user, add
    session.close()
    annotation_sync.reset_registry_for_testing()


def test_what_stayed_behind_is_sent_with_its_place(highlights):
    session, user, add = highlights
    old = "HTTP error occurred: 429 Client Error: Too Many Requests"
    refused = add("refused", "failed", old, timedelta(days=3))
    place = {"span": {"chapterFilename": "c1.xhtml", "chapterProgress": 0.5}}
    session.add(ub.KoboAnnotationMaterialization(
        annotation_id=refused.id, raw_annotation_json=b"{}", raw_location_json=json.dumps(place).encode(),
        raw_client_modified_utc="", payload_sha256="0" * 64, provenance="kobo_patch",
        attachments_state="missing"))
    session.commit()
    add("lost queue", "pending", age=timedelta(hours=2))
    add("still queued", "pending")
    add("no identifiers", "failed", "book has no Hardcover-compatible identifiers")
    add("deleted", "failed", old, hidden=True)
    add("sent", "synced")
    remote = Remote()
    annotation_sync.register_handler(remote)

    assert annotation_sync.send_left_behind(session, user, book_loader=lambda _id: object()) == 2
    assert remote.sent == [("refused", {"location": place}), ("lost queue", None)]
    assert annotation_sync.send_left_behind(session, user, book_loader=lambda _id: object()) == 0


def test_it_stops_when_the_remote_is_busy_again(highlights):
    session, user, add = highlights
    for n in range(4):
        add(f"h{n}", "failed", "429", timedelta(hours=9 - n))
    annotation_sync.register_handler(Remote(busy_after=1))
    assert annotation_sync.send_left_behind(session, user, book_loader=lambda _id: object()) == 2
