# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared highlights on Kobo's own reader (#3310).

A Kobo asks for a book's highlights when it downloads the book, or when the
answer to ``checkforchanges`` names it. What it gets then REPLACES everything it
holds for that book. A lost upload is not visible to the server: measured on a
Clara BW (firmware 4.46.23852), a PATCH that never arrived is followed by a
normal ``checkforchanges`` with the old ETag, and naming the book at that moment
erases the unsent highlight for good. So a book is named only when all hold:

* another of the person's sharing devices changed something this Kobo hasn't
  been served. The ETag we answer with carries a mark for that, and the Kobo
  sends the ETag back, so nothing has to be stored;
* the ETag shows the Kobo's set is one this CWNG knows: this database served it
  (a new or restored one didn't, though its books keep their ids), or it was
  empty when the Kobo first got the book from CWNG;
* it isn't a close, when new highlights are being uploaded for the first time.
  Opening a book or syncing sends anything left over before it asks;
* this Kobo's uploads are known to arrive, and none for this book is under way
  or has failed since the last one that was stored.

If the answer itself is lost, the Kobo shows no highlights for the book, sends
no deletions and keeps its old ETag, so the next check restores everything.
"""

import hashlib
import json
import re
import threading
import time
from types import SimpleNamespace

from sqlalchemy import and_, or_

from cps import ub
from cps.services import highlight_sharing
from cps.services.annotation_colors import to_storage_color

_ETAG = re.compile(r'^W/"CWNG:(?P<generation>[^:"]+):(?P<revision>\d+):[0-9a-f]{16}'
                   r'(?::S(?P<mark>[0-9a-f]{16}))?"$')
_EMPTY_ETAG = 'W/"0"'
_SHAREABLE_TYPES = {None, "highlight", "note"}
_KOBO_COLORS = {"#F6F3B3", "#E8AFCF", "#B2E1E8", "#C6E09E", "#A0A0A0"}
_OPENED_SECONDS = 120
_NAMED_SECONDS = 600
_STARTED = time.monotonic()
_SETTLE_SECONDS = 60
_LIMIT = 4096

_lock = threading.Lock()
_opened = {}     # (device, book) -> when it fetched its place, i.e. opened the book
_unstored = {}   # (device, content id) -> when an upload arrived that isn't stored (yet)
_named = {}      # (device, book) -> (body, etag, when)


def _put(store, key, value):
    with _lock:
        store.pop(key, None)
        store[key] = value
        while len(store) > _LIMIT:
            store.pop(next(iter(store)))


def note_state_request(device_id, book_id, method):
    """An open fetches the reading place; a close stores it."""
    if device_id is None:
        return
    if method == "GET":
        _put(_opened, (int(device_id), int(book_id)), time.monotonic())
    else:
        _opened.pop((int(device_id), int(book_id)), None)


def note_upload(device_id, content_id, *, stored):
    """Called when an upload arrives, before anything can go wrong, and once it is stored."""
    if device_id is None:
        return
    key = (int(device_id), str(content_id).lower())
    if stored:
        _unstored.pop(key, None)
    else:
        _put(_unstored, key, time.monotonic())


def _sharing_origins(device_id):
    """Ids of the devices this Kobo shares with, itself included; empty when off."""
    device = ub.session.get(ub.Device, int(device_id)) if device_id is not None else None
    if device is None or device.kind != "kobo":
        return set()
    return highlight_sharing.shared_origin_ids(device, ub.session)


def _shared_filter(device_id, origins):
    has_web = ub.session.query(ub.Device.id).filter(
        ub.Device.id.in_(sorted(origins)), ub.Device.kind == "webreader").first()

    def shared(row):
        if row.origin_device_id == device_id or not row.highlighted_text:
            return False
        if (row.annotation_type or None) not in _SHAREABLE_TYPES:
            return False
        if row.origin_device_id is None:
            return bool(has_web) and row.source == "webreader"
        return row.origin_device_id in origins
    return shared


def shared_annotation_ids(user_id, book_id, device_id, annotation_ids):
    """Of the ids a Kobo names, those other sharing devices made."""
    ids = [i for i in annotation_ids or () if isinstance(i, str) and i]
    origins = _sharing_origins(device_id) if ids else set()
    if not origins:
        return set()
    shared, found = _shared_filter(device_id, origins), set()
    for start in range(0, len(ids), 500):
        found.update(row.annotation_id for row in ub.session.query(ub.Annotation).filter(
            ub.Annotation.user_id == user_id, ub.Annotation.book_id == book_id,
            ub.Annotation.annotation_id.in_(ids[start:start + 500])) if shared(row))
    return found


def foreign_annotation_ids(user_id, book_id, device_id, annotation_ids):
    """Ids this Kobo may no longer touch: it still shows them from when they were shared.

    Turning sharing off takes them away at the next open, but the Kobo uploads
    first. Only a Kobo that was served shared highlights of the book can hold any.
    """
    ids = [i for i in annotation_ids or () if isinstance(i, str) and i]
    if not ids or device_id is None:
        return set()
    served = ub.session.query(ub.KoboDeviceBookAnnotationState.last_served_etag).join(
        ub.KoboAnnotationBookState,
        ub.KoboAnnotationBookState.id == ub.KoboDeviceBookAnnotationState.book_state_id).filter(
        ub.KoboAnnotationBookState.user_id == user_id,
        ub.KoboAnnotationBookState.book_id == book_id,
        ub.KoboDeviceBookAnnotationState.device_id == device_id).scalar()
    known = _ETAG.match(served or "")
    if not (known and known["mark"]):
        return set()
    others = set()
    for start in range(0, len(ids), 500):
        others.update(annotation_id for (annotation_id,) in ub.session.query(
            ub.Annotation.annotation_id).filter(
            ub.Annotation.user_id == user_id, ub.Annotation.book_id == book_id,
            ub.Annotation.annotation_id.in_(ids[start:start + 500]),
            or_(ub.Annotation.origin_device_id != device_id,
                and_(ub.Annotation.origin_device_id.is_(None), ub.Annotation.source != "kobo"))))
    return others - shared_annotation_ids(user_id, book_id, device_id, others)


def remember_served(state, device_id, etag):
    """Keep what a sharing Kobo was last served, for ``foreign_annotation_ids``."""
    if device_id is None:
        return
    ub.session.flush()
    row = ub.session.query(ub.KoboDeviceBookAnnotationState).filter_by(
        device_id=device_id, book_state_id=state.id).one_or_none()
    if row is None:
        if not _ETAG.match(etag)["mark"]:
            return
        row = ub.KoboDeviceBookAnnotationState(device_id=device_id, book_state_id=state.id)
        ub.session.add(row)
    row.last_served_etag, row.last_served_revision = etag, state.authority_revision


def own_change(payload):
    """What a Kobo may change on a highlight another device made.

    Its place and words stay as the device that made it recorded them.
    """
    change = {key: payload[key] for key in
              ("id", "noteText", "highlightColor", "clientLastModifiedUtc") if key in payload}
    if payload.get("type") == "highlight":
        change.setdefault("noteText", None)  # a note taken off leaves a plain highlight
    return change


def rows_for_kobo(rows, device_id):
    """The other sharing devices' highlights in ``rows``, placed for this Kobo.

    One that can't be placed in the Kobo's file is left out: it would be
    invisible there, and it stays on the server and the other devices.
    """
    origins = _sharing_origins(device_id)
    if not origins:
        return []
    shared = _shared_filter(device_id, origins)
    wanted = [(row, material) for row, material in rows if shared(row)]
    if not wanted:
        return []
    from cps.services.kobo_shared_placement import Placer
    placer = Placer(wanted[0][0].book_id)
    placed = []
    for row, material in wanted:
        if row.source == "kobo" and placer.holds(row):
            placed.append((row, material))
            continue
        location = placer.place(row)
        if location is not None:
            placed.append((_wire_row(row, location), None))
    return placed


def _wire_row(row, location):
    color = to_storage_color(row.highlight_color)
    return SimpleNamespace(
        id=row.id, annotation_id=row.annotation_id, book_id=row.book_id, source=row.source,
        origin_device_id=row.origin_device_id, hidden=row.hidden,
        annotation_type="note" if row.note_text else "highlight",
        highlighted_text=row.highlighted_text, note_text=row.note_text,
        highlight_color=color if color in _KOBO_COLORS else "#F6F3B3",
        client_modified_at=row.client_modified_at, server_modified_at=row.server_modified_at,
        created_at=row.created_at, content_revision=row.content_revision, **location)


def contribution(user_id, book_id, device_id):
    """``contribution_of`` the book's current highlights."""
    return contribution_of([(row, None) for row in ub.session.query(ub.Annotation).filter(
        ub.Annotation.user_id == user_id, ub.Annotation.book_id == book_id,
        ub.Annotation.hidden.isnot(True))], user_id, book_id, device_id)


def contribution_of(rows, user_id, book_id, device_id):
    """A mark for what the other sharing devices contribute to this Kobo's set.

    It covers highlights made on them, and this Kobo's own that were edited or
    deleted on one of them. Empty when there are none or sharing is off.
    ``rows`` are the highlights being served; the deleted ones, which those
    leave out, are read here.
    """
    origins = _sharing_origins(device_id)
    if not origins:
        return ""
    shared, others = _shared_filter(device_id, origins), origins - {device_id}
    parts, rows = [], [row for row, _ in rows]
    served = {row.annotation_id for row in rows}
    rows += [row for row in ub.session.query(ub.Annotation).filter(
        ub.Annotation.user_id == user_id, ub.Annotation.book_id == book_id,
        ub.Annotation.origin_device_id == device_id, ub.Annotation.hidden.is_(True))
        if row.annotation_id not in served]
    for row in rows:
        own = row.origin_device_id == device_id and row.last_editor_device_id in others
        if own or (shared(row) and not row.hidden):
            parts.append([row.annotation_id, bool(row.hidden), row.note_text or "",
                          to_storage_color(row.highlight_color), row.highlighted_text])
    if not parts:
        return ""
    return hashlib.sha256(json.dumps(sorted(parts, key=lambda p: (p[0], p[1]))).encode()).hexdigest()[:16]


def _served_here(user_id, book_id, known):
    """Whether this database gave out the ETag, and not a later one than it knows of."""
    state = ub.session.query(ub.KoboAnnotationBookState).filter_by(
        user_id=user_id, book_id=book_id).one_or_none()
    return (state is not None and state.generation_id == known["generation"]
            and int(known["revision"]) <= (state.authority_revision or 0))


def _uploads_arrive(device_id, content_id):
    if (device_id, str(content_id).lower()) in _unstored:
        return False
    return ub.session.query(ub.KoboDeviceBookRemoval.device_id).filter(
        ub.KoboDeviceBookRemoval.device_id == device_id,
        ub.KoboDeviceBookRemoval.annotation_uploaded_at.isnot(None)).first() is not None


def may_need_new_set(device_id, etag):
    """A cheap first look, so a sync that shares nothing reads nothing more."""
    known = _ETAG.match(etag or "")
    return bool(known and known["mark"]) or (
        bool(known or etag == _EMPTY_ETAG) and bool(_sharing_origins(device_id)))


def needs_new_set(*, user_id, book_id, content_id, device_id, etag, single):
    """Whether this Kobo should be told to fetch the book's highlights again."""
    known = _ETAG.match(etag or "")
    held = (known["mark"] or "") if known else ""
    if known:
        if not _served_here(user_id, book_id, known):
            return False
    else:
        from cps.services.kobo_post_download_restore import annotation_set_is_tracked
        if etag != _EMPTY_ETAG or not _sharing_origins(device_id) \
                or not annotation_set_is_tracked(device_id, book_id):
            return False
    if not held and not _sharing_origins(device_id):
        return False
    if held == contribution(user_id, book_id, device_id):
        return False
    now = time.monotonic()
    if now - _STARTED < _SETTLE_SECONDS:
        return False
    if single and now - _opened.get((device_id, book_id), -_OPENED_SECONDS) >= _OPENED_SECONDS:
        return False
    return _uploads_arrive(device_id, content_id)


def stage(device_id, book_id, rendered):
    _put(_named, (device_id, book_id), (*rendered, time.monotonic()))


def staged(device_id, book_id):
    """The set rendered when the book was named, while the Kobo is fetching it."""
    entry = _named.get((device_id, book_id))
    if entry is None or time.monotonic() - entry[2] > _NAMED_SECONDS:
        return None
    return entry[0], entry[1]
