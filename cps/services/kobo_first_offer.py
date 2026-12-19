# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Have the exact reading place ready when a Kobo is first offered a book.

Nickel opens a first download at the place its offer (``NewEntitlement``)
carried and does not ask for the state again before opening it. A place that
is only worked out during or after the download therefore reaches the Kobo one
sync too late: the reader who taps the new book sees page one (measured on a
Clara BW, firmware 4.46).

A place saved by KOReader needs the library KEPUB to become a Kobo location,
and CWNG normally makes that file when the Kobo downloads it. For the few
books that have such a place waiting, make it now instead.

The same step finishes a place whose conversion took too long when KOReader
sent it (``finish_later``): KOReader gives up on a push after two seconds.
"""

import time

from sqlalchemy import String, and_, cast, or_, select
from sqlalchemy.orm import sessionmaker

from .. import config, logger, ub

log = logger.create()

# A sync must answer before the Kobo gives up. A KEPUB not finished by then
# carries on in the worker, and the place follows on the next sync.
PREPARE_SECONDS = 8

# What was tried before and still has no exact place, so that a book that can
# never be converted does not slow down every sync.
_tried = {}

# ``(user, book)`` of places saved without waiting for their conversion. Lost
# on a restart, after which that place stays a percentage until the next push.
_late = set()


def finish_later(user_id, book_id):
    """The exact place of this book is still being worked out; have the next
    Kobo sync store it before it sends the book's reading state."""
    if len(_late) > 1000:
        _late.clear()
    _late.add((int(user_id), int(book_id)))


def prepare_places(user_id, device_id):
    """Make KEPUBs and convert places for books this Kobo was never offered,
    and convert the places that were late when KOReader sent them.

    Call before the sync stages anything in ``ub.session``.
    """
    from . import kobo_place_gate
    from ..tasks.kepub_backfill import is_kepub_backfill_pending
    if not device_id or _app_db_is_locked_here():
        return
    deadline = time.monotonic() + PREPARE_SECONDS
    try:
        if kobo_place_gate.kobo_place_mode(user_id, device_id) != kobo_place_gate.CHECKED:
            return
        waiting = _waiting_books(user_id, device_id)
    except Exception:
        log.warning("Could not look for KOReader places before a Kobo sync", exc_info=True)
        return
    for book, attempt in waiting:
        try:
            made = _have_kepub(book, deadline)
            # Being late or locked out says nothing about the next sync.
            if time.monotonic() >= deadline or _app_db_is_locked_here():
                break
            converted = False
            if made:
                with sessionmaker(bind=ub.session.get_bind())() as owned:
                    converted = kobo_place_gate.convert_waiting_koreader_place(
                        device_id, book.id, session=owned,
                        wait=max(deadline - time.monotonic(), 0))
                    owned.commit()
            _late.discard((int(user_id), book.id))
            if not converted and not is_kepub_backfill_pending():
                if len(_tried) > 1000:
                    _tried.clear()
                _tried[int(user_id), book.id] = attempt
        except TimeoutError:
            break
        except Exception:
            # The offer itself matters more than the place it could have carried.
            log.warning("Could not prepare the KOReader place of book %s for a Kobo sync",
                        book.id, exc_info=True)


def _waiting_books(user_id, device_id):
    """``(book, attempt)`` for books whose shared place came from KOReader and
    is not yet one in the current library KEPUB, most recently read first."""
    from .. import calibre_db, db
    from ..progress_syncing.models import KOSyncProgress
    from . import ereader_scope
    from .device_registry import find_koreader_device
    from .kobo_place_gate import _book_paths, _readable_kepub_identity
    state, mark = ub.KoboReadingState, ub.KoboBookmark
    offered = select(ub.KoboDeviceBookEntitlement.book_id).where(
        ub.KoboDeviceBookEntitlement.device_id == int(device_id))
    downloaded = select(ub.KoboDeviceBookDownload.book_id).where(
        ub.KoboDeviceBookDownload.device_id == int(device_id))
    rows = ub.session.execute(
        select(state.book_id, mark.span_kepub_identity, mark.server_modified_at,
               mark.shared_from_koreader, KOSyncProgress.device_id)
        .join(mark, mark.kobo_reading_state_id == state.id)
        # A report that had no KEPUB to convert to, from an app without the
        # CWNG plugin, left only its receipt to say that it came from KOReader.
        .outerjoin(KOSyncProgress, and_(
            KOSyncProgress.user_id == state.user_id,
            KOSyncProgress.document == cast(state.book_id, String),
            KOSyncProgress.timestamp == mark.server_modified_at))
        .where(state.user_id == int(user_id), mark.progress_percent.is_not(None),
               or_(mark.shared_from_koreader.is_(True),
                   and_(mark.location_value.is_(None), KOSyncProgress.device_id.is_not(None))),
               or_(state.book_id.in_([book for user, book in _late if user == int(user_id)]),
                   and_(state.book_id.not_in(offered), state.book_id.not_in(downloaded))))
        .order_by(mark.last_modified.desc())
    ).all()
    if not rows:
        return []
    user = ub.session.get(ub.User, int(user_id))
    device = ub.session.get(ub.Device, int(device_id))
    scope = ereader_scope.membership(user, device=device, session=ub.session)
    books = {book.id: book for book in calibre_db.session.query(db.Books).filter(
        db.Books.id.in_({row.book_id for row in rows}), calibre_db.common_filters(user=user))}
    waiting, seen = [], set()
    for book_id, identity, received, shared, reader in rows:
        if (book_id in seen or book_id not in books
                or (scope.book_ids is not None and book_id not in scope.book_ids)):
            continue
        if not shared and find_koreader_device(user_id=user_id, device_id=reader) is None:
            continue
        seen.add(book_id)
        book = books[book_id]
        kepub = _readable_kepub_identity(_book_paths(book)[1])
        attempt = (kepub, received)
        if (identity is None or identity != kepub) and _tried.get((int(user_id), book_id)) != attempt:
            waiting.append((book, attempt))
    return waiting


def _app_db_is_locked_here():
    """Another request's unsaved work in the shared session would make our own
    session wait for a lock that cannot be released meanwhile."""
    return bool(ub.session.connection().connection.driver_connection.in_transaction)


def _have_kepub(book, deadline):
    from .. import calibre_db
    from ..helper import make_kepub_on_demand
    if calibre_db.get_book_format(book.id, "KEPUB"):
        return True
    if getattr(config, "config_use_google_drive", False):
        return False
    if not make_kepub_on_demand(book.id, timeout=max(deadline - time.monotonic(), 0)):
        return False
    # The worker added the format through its own session.
    calibre_db.session.expire(book, ["data"])
    return True
