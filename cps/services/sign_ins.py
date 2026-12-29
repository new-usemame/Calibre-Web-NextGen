# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The browsers an account is signed in with, and signing one out from another.

Each sign-in is a row of ``user_session``. ``load_user`` turns a request away
once its row is gone, so deleting the row ends that sign-in at its next request,
also one kept by "Remember me".

``random`` names the sign-in. ``session_key`` only says which address and browser
version it came from, so two phones at home can have the same one.

A Kobo has no sign-in of its own: every request carries its token, and the row
(``way`` KOBO, one per token) only backs the cookie its reading services need.
Those rows aren't listed; the e-reader itself is, on the same page.
"""

import hashlib
from datetime import datetime, timedelta, timezone

from flask import g, has_request_context, request
from flask import session as flask_session
from sqlalchemy import or_

from .. import logger, ub
from .browser_sign_in import LIFETIME as LINK_LIFETIME, describe
from .user_notices import create_notice_event

log = logger.create()

PASSWORD, LINK, SINGLE_SIGN_ON, KOBO = "password", "link", "sso", "kobo"

STAYS_FOR = timedelta(days=31)
#: How far ``last_used_at`` may lag, so that a page load isn't a dozen writes.
LAST_USED_RESOLUTION = timedelta(minutes=5)

NOTICE_TYPE = "new-sign-in"
_LET_IN_AT = "let_in_at"


def _now():
    return datetime.now(timezone.utc)


def _aware(value):
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def _expiry():
    return int((datetime.now() + STAYS_FOR).timestamp())


def by(way):
    """Say how the ``login_user`` that follows signs in; a password otherwise."""
    g.sign_in_way = way


def kobo_nonce(auth_token):
    """The same ``random`` for every request with this Kobo token."""
    return hashlib.sha256(b"kobo:" + str(auth_token).encode("utf-8")).hexdigest()[:20]


def describe_new(row):
    """Fill in what the list shows about a row that is about to be stored."""
    row.way = getattr(g, "sign_in_way", PASSWORD)
    row.created_at = row.last_used_at = _now()
    row.browser, row.system = describe(request.headers.get("User-Agent"))


def announce(row):
    """Have the account's other browsers say once that a magic link let this one in."""
    if row.way != LINK or not _listed(row.user_id).filter(ub.User_Sessions.id != row.id).count():
        return
    try:
        create_notice_event(
            ub.session, notice_type=NOTICE_TYPE, occurrence_key=row.random, scope="global",
            audience_user_ids=[row.user_id],
            payload={"sign_in_id": row.id, "browser": row.browser, "system": row.system})
    except Exception as ex:  # the sign-in itself went through
        log.warning("Could not announce a sign-in by magic link: %s", ex)
        ub.session.rollback()


def let_in_from_here():
    """This browser just answered a magic link: it needs no notice about it."""
    flask_session[_LET_IN_AT] = int(_now().timestamp())


def note_use(row):
    """Record that ``row`` is in use, which also keeps it signed in."""
    now, last = _now(), _aware(row.last_used_at)
    if last is not None and abs(now - last) < LAST_USED_RESOLUTION:
        return
    session = ub.session
    if session.new or session.dirty or session.deleted:
        return  # Someone's half-made change: the next request records it.
    row.last_used_at, row.expiry = now, _expiry()
    if row.browser is None and row.system is None and has_request_context():
        row.browser, row.system = describe(request.headers.get("User-Agent"))
    try:
        session.commit()
    except Exception as ex:  # a missed stamp must never sign anyone out
        log.debug("Could not record the use of a sign-in: %s", ex)
        session.rollback()


def _listed(user_id):
    """Rows of ``user_id`` that are browsers. Rows from before these columns
    have no ``way``, and count once they've been used since."""
    rows = ub.User_Sessions
    return ub.session.query(rows).filter(
        rows.user_id == user_id, rows.last_used_at.isnot(None),
        or_(rows.way.is_(None), rows.way != KOBO))


def _nonce_here(user_id):
    """The ``random`` of this browser's own sign-in, or None (a reverse proxy
    signs in without one, and an admin may be changing somebody else)."""
    if not has_request_context() or str(flask_session.get("_user_id", "")) != str(user_id):
        return None
    return flask_session.get("_random")


def listing(user_id):
    """This browser first, then the one used last."""
    here = _nonce_here(user_id)
    rows = _listed(user_id).all()
    rows.sort(key=lambda row: (row.random == here, _aware(row.last_used_at)), reverse=True)
    return [{"id": row.id, "browser": row.browser, "system": row.system, "way": row.way,
             "created_at": _aware(row.created_at).isoformat() if row.created_at else None,
             "last_used_at": _aware(row.last_used_at).isoformat(),
             "current": row.random == here} for row in rows]


def end(user_id, sign_in_id):
    """Sign one browser out. False when it already was. No commit."""
    return _listed(user_id).filter(ub.User_Sessions.id == sign_in_id).delete(
        synchronize_session=False) == 1


def end_others(user_id):
    """Sign out every browser of ``user_id`` but this one, those the list can't
    show yet included. No commit."""
    rows = ub.User_Sessions
    query = ub.session.query(rows).filter(
        rows.user_id == user_id, or_(rows.way.is_(None), rows.way != KOBO))
    here = _nonce_here(user_id)
    if here:
        query = query.filter(rows.random != here)
    return query.delete(synchronize_session=False)


def notices_for_here(user_id, events):
    """Leave out what this browser shouldn't say: that it is itself new, that it
    let the new one in, that a browser signed in before it, or one that is gone."""
    if not any(event.notice_type == NOTICE_TYPE for event in events):
        return events
    rows = {row.id: row for row in _listed(user_id)}
    here = _nonce_here(user_id)
    mine = next((row for row in rows.values() if row.random == here), None)
    let_in_at = flask_session.get(_LET_IN_AT)

    def shown(event):
        if event.notice_type != NOTICE_TYPE:
            return True
        row, at = rows.get((event.payload_json or {}).get("sign_in_id")), _aware(event.created_at)
        if row is None or row is mine:
            return False
        if mine is not None and mine.created_at and _aware(mine.created_at) > at:
            return False
        return let_in_at is None or not 0 <= at.timestamp() - let_in_at + 1 <= LINK_LIFETIME.total_seconds()

    return [event for event in events if shown(event)]
