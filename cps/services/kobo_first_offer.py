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
"""

import time

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from .. import config, logger, ub

log = logger.create()

# A sync must answer before the Kobo gives up. A conversion not finished by
# then carries on in the worker, and the place follows on the next sync.
PREPARE_SECONDS = 8


def books_with_waiting_places(user_id, books):
    """Ids of ``books`` whose KOReader place is not yet one in the current
    library KEPUB, the most recently read first. Writes nothing."""
    by_id = {int(book.id): book for book in books}
    if not by_id:
        return []
    from .kobo_place_gate import _book_paths, _readable_kepub_identity
    state, mark = ub.KoboReadingState, ub.KoboBookmark
    rows = ub.session.execute(
        select(state.book_id, mark.span_kepub_identity)
        .join(mark, mark.kobo_reading_state_id == state.id)
        .where(state.user_id == int(user_id), state.book_id.in_(by_id),
               mark.shared_from_koreader.is_(True),
               mark.progress_percent.is_not(None))
        .order_by(mark.last_modified.desc())
    ).all()
    waiting = []
    for book_id, identity in rows:
        _epub, kepub = _book_paths(by_id[book_id])
        if identity is None or identity != _readable_kepub_identity(kepub):
            waiting.append(book_id)
    return waiting


def prepare_places(device_id, book_ids):
    """Make the KEPUBs and convert the places. The caller must hold no write
    lock on app.db: this takes seconds and saves through its own sessions."""
    from .kobo_place_gate import convert_waiting_koreader_place
    deadline = time.monotonic() + PREPARE_SECONDS
    for book_id in book_ids:
        try:
            if not _have_kepub(book_id, deadline):
                continue
            with sessionmaker(bind=ub.session.get_bind())() as owned:
                convert_waiting_koreader_place(device_id, book_id, session=owned)
                owned.commit()
        except Exception:
            # The offer itself matters more than the place it could have carried.
            log.warning("Could not prepare the KOReader place of book %d for a Kobo sync",
                        book_id, exc_info=True)


def _have_kepub(book_id, deadline):
    from .. import calibre_db
    from ..helper import make_kepub_on_demand
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return False
    if calibre_db.get_book_format(book_id, "KEPUB"):
        return True
    if getattr(config, "config_use_google_drive", False):
        return False
    if not make_kepub_on_demand(book_id, timeout=remaining):
        return False
    # The worker added the format through its own session.
    book = calibre_db.get_book(book_id)
    if book is not None:
        calibre_db.session.expire(book, ["data"])
    return True
