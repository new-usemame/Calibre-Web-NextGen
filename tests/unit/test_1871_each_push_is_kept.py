# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""#1871 — each completed remote push commits its target_record_id immediately."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from cps import db, ub
from cps.services import annotation_sync
from cps.services.annotation_sync.base import AnnotationSyncTargetHandler, SyncResult
from cps.tasks.annotation_sync import TaskAnnotationSync

pytestmark = pytest.mark.unit
BOOK = SimpleNamespace(id=7, title="Book 7")


class RecordingHandler(AnnotationSyncTargetHandler):
    """Mimics Hardcover: CREATE when no target_record_id exists, UPDATE when it does."""

    target_name = "stub"

    def __init__(self):
        self.creates, self.updates = [], []

    def is_enabled(self, user):
        return True

    def push(self, annotation, book, user, payload=None):
        existing = annotation.sync_target(self.target_name)
        record_id = existing.target_record_id if existing else None
        if record_id:
            self.updates.append((record_id, annotation.annotation_id))
            return SyncResult(status="synced", target_record_id=record_id)
        new_id = f"remote-{len(self.creates) + 1}"
        self.creates.append((new_id, annotation.annotation_id))
        return SyncResult(status="synced", target_record_id=new_id)

    def delete(self, sync_target, user):
        return SyncResult(status="tombstone", target_record_id=sync_target.target_record_id)


@pytest.fixture
def env(tmp_path):
    annotation_sync.reset_registry_for_testing()
    annotation_sync.set_remote_enqueue(None)
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"timeout": 30})
    ub.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    session.execute(text("PRAGMA foreign_keys=ON"))
    user = ub.User(name="u", email="u@example.invalid", role=0, password="x", hardcover_token="t")
    session.add(user)
    session.commit()
    handler = RecordingHandler()
    annotation_sync.register_handler(handler)
    try:
        yield Session, session, user, handler
    finally:
        session.close()
        engine.dispose()
        annotation_sync.reset_registry_for_testing()
        annotation_sync.set_remote_enqueue(None)


def _seed_pending_jobs(session, user):
    stale = datetime.now(timezone.utc) - timedelta(hours=2)
    jobs = []
    for aid in ("ann-1", "ann-2"):
        ann = ub.Annotation(user_id=user.id, book_id=BOOK.id, annotation_id=aid,
                            source="kobo", highlighted_text=aid)
        ann.sync_targets.append(ub.AnnotationSyncTarget(
            target="stub", status="pending", updated_at=stale,
        ))
        session.add(ann)
        session.flush()
        jobs.append({"op": "push", "annotation": ann.id, "book": BOOK.id, "payload": None})
    session.commit()
    return jobs


def _assert_only_second_retried(Session, user_id, handler):
    with Session() as verify:
        targets = {
            t.annotation.annotation_id: (t.status, t.target_record_id)
            for t in verify.query(ub.AnnotationSyncTarget).all()
        }
        assert targets == {"ann-1": ("synced", "remote-1"), "ann-2": ("pending", None)}
        verify_user = verify.query(ub.User).filter(ub.User.id == user_id).one()
        assert annotation_sync.send_left_behind(
            verify, verify_user, book_loader=lambda _bid: BOOK,
        ) == 1
        assert [aid for _rid, aid in handler.creates].count("ann-1") == 1
        assert handler.updates == []


def test_task_annotation_sync_keeps_first_push_when_second_commit_fails(env, monkeypatch):
    Session, session, user, handler = env
    jobs = _seed_pending_jobs(session, user)
    worker_session = Session()
    real_commit, commits = worker_session.commit, {"n": 0}

    def fail_second_commit():
        commits["n"] += 1
        if commits["n"] == 2:
            raise OperationalError("COMMIT", {}, RuntimeError("database is locked"))
        return real_commit()

    monkeypatch.setattr(worker_session, "commit", fail_second_commit)
    monkeypatch.setattr(ub, "init_db_thread", lambda: worker_session)
    monkeypatch.setattr(
        db, "CalibreDB",
        lambda **_kw: SimpleNamespace(
            session=SimpleNamespace(
                query=lambda *_a: SimpleNamespace(
                    filter=lambda *_f: SimpleNamespace(first=lambda: BOOK)
                ),
                close=lambda: None,
            )
        ),
    )

    TaskAnnotationSync(user.id, jobs).run(None)
    _assert_only_second_retried(Session, user.id, handler)


def test_run_jobs_inline_keeps_first_push_when_second_commit_returns_false(env, monkeypatch):
    Session, session, user, handler = env
    jobs = _seed_pending_jobs(session, user)
    commits = {"n": 0}

    def fail_second_ub_commit():
        commits["n"] += 1
        if commits["n"] == 2:
            session.rollback()
            return False
        session.commit()
        return True

    monkeypatch.setattr(ub, "session", session)
    monkeypatch.setattr(ub, "session_commit", fail_second_ub_commit)

    assert annotation_sync.run_jobs_inline(user, jobs, book=BOOK) is False
    _assert_only_second_retried(Session, user.id, handler)


def test_inline_dispatch_skips_remote_push_when_local_commit_fails(env, monkeypatch):
    _Session, session, user, handler = env
    attempts = {"n": 0}

    def fail_first_commit():
        attempts["n"] += 1
        if attempts["n"] == 1:
            session.rollback()
            return False
        session.commit()
        return True

    monkeypatch.setattr(ub, "session", session)
    monkeypatch.setattr(ub, "session_commit", fail_first_commit)
    payload = {"id": "ann-inline", "highlightedText": "hello", "highlightColor": "yellow"}

    assert annotation_sync.dispatch_annotation_sync([payload], BOOK, user) is False
    assert handler.creates == []
    assert annotation_sync.dispatch_annotation_sync([payload], BOOK, user) is True
    assert handler.creates == [("remote-1", "ann-inline")]
