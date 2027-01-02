# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""What happened on the server since a given point, for ``event_hooks``."""

import json
from datetime import datetime, timezone

import sqlalchemy as sa


def since(session, name, after, until, user_id):
    """The events later than ``after``, up to and including ``until``."""
    return {"book_added": _books, "import_failed": _failures,
            "request_arrived": _arrivals, "request_waiting": _waiting}[name](session, after, until, user_id)


def _event(name, stamp, user_id, book_id=None, **extra):
    from .event_hooks import Event
    return Event(name, stamp, user_id, book_id, extra)


def _books(_session, after, until, user_id):
    # By id, so a book counts however it came in: upload, import folder,
    # Calibre itself. One that was removed again meanwhile isn't listed.
    from .event_hooks import _library
    with _library() as library:
        ids = library.session.execute(
            sa.text("SELECT id FROM books WHERE id > :after AND id <= :until ORDER BY id"),
            {"after": after, "until": until}).scalars().all()
    now = datetime.now(timezone.utc)
    return [_event("book_added", now, user_id, book_id) for book_id in ids]


def _failures(_session, after, until, user_id):
    from ..cwa_db_loader import load_cwa_db
    rows = [row for row in load_cwa_db().CWA_DB().get_ingest_results()
            if after < row["id"] <= until and row["result"] in ("failed", "retained", "timed_out")]
    now = datetime.now(timezone.utc)
    return [_event("import_failed", now, user_id, subject=row["filename"], reason=row["detail"] or row["result"])
            for row in reversed(rows)]


def _arrivals(session, after, until, user_id):
    rows = session.execute(sa.text(
        "SELECT r.created_at, r.book_ids_json, j.title FROM acquisition_import_receipt r "
        "JOIN acquisition_job j ON j.id = r.job_id "
        "WHERE r.created_at > :after AND r.created_at <= :until AND j.owner_id = :user ORDER BY r.created_at"),
        {"after": after, "until": until, "user": user_id}).all()
    rows += [(stamp, json.dumps([book_id]), title) for stamp, book_id, title in session.execute(sa.text(
        "SELECT updated_at, book_id, title FROM acquisition_wish WHERE state = 'arrived' "
        "AND updated_at > :after AND updated_at <= :until AND user_id = :user"),
        {"after": after, "until": until, "user": user_id}).all()]
    return [_event("request_arrived", datetime.fromtimestamp(stamp, timezone.utc), user_id, book_id, subject=title)
            for stamp, ids, title in rows for book_id in (json.loads(ids) or [None])]


def _waiting(session, after, until, user_id):
    rows = session.execute(sa.text(
        "SELECT j.updated_at, j.title, u.name FROM acquisition_job j LEFT JOIN user u ON u.id = j.owner_id "
        "WHERE j.state = 'awaiting_approval' AND j.updated_at > :after AND j.updated_at <= :until "
        "ORDER BY j.updated_at"),
        {"after": after, "until": until}).all()
    from .acquisition.admission import ORDER_ROLES
    rows.extend(session.execute(sa.text(
        "SELECT CASE WHEN w.found_at > :after AND w.found_at <= :until THEN w.found_at ELSE w.created_at END, "
        "w.title, u.name FROM acquisition_wish w JOIN user u ON u.id=w.user_id "
        "WHERE w.state='open' AND ((w.created_at > :after AND w.created_at <= :until AND (u.role & :roles)=0) "
        "OR (w.found_at > :after AND w.found_at <= :until))"),
        {"after": after, "until": until, "roles": ORDER_ROLES}).all())
    rows.sort(key=lambda row: row[0])
    return [_event("request_waiting", datetime.fromtimestamp(stamp, timezone.utc), user_id,
                   subject=title, requested_by=person)
            for stamp, title, person in rows]
