# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-book switches that keep a book's reading away from Hardcover.

Both metadata editors go through here. A switch is offered only while the
feature it holds back is on, and a save changes only the switches that were
offered: the other one keeps its value for when its feature comes back.
"""
from sqlalchemy.exc import SQLAlchemyError

from .. import config, logger, ub

log = logger.create()

_COLUMNS = {
    "annotations": "blacklist_annotations",
    "reading_progress": "blacklist_reading_progress",
}


def offered():
    """The switches that have something to hold back on this server.

    Kobo sync is not a condition: KOReader and the web reader report to
    Hardcover too.
    """
    names = []
    if getattr(config, "config_hardcover_annotations_sync", False):
        names.append("annotations")
    if config.hardcover_sync_enabled():
        names.append("reading_progress")
    return names


def _row(book_id):
    return ub.session.query(ub.HardcoverBookBlacklist).filter(
        ub.HardcoverBookBlacklist.book_id == book_id).first()


def for_book(book_id):
    """``{switch: is_on}`` for the offered switches; empty when there are none."""
    names = offered()
    if not names:
        return {}
    row = _row(book_id)
    return {name: bool(row and getattr(row, _COLUMNS[name])) for name in names}


def save(book_id, wanted):
    """Store ``wanted`` for the offered switches. False when it did not land."""
    changes = {name: bool(wanted[name]) for name in offered() if name in wanted}
    if not changes:
        return True
    try:
        row = _row(book_id)
        if row is None:
            if not any(changes.values()):
                return True
            row = ub.HardcoverBookBlacklist(book_id=book_id)
            ub.session.add(row)
        for name, value in changes.items():
            setattr(row, _COLUMNS[name], value)
        if not (row.blacklist_annotations or row.blacklist_reading_progress):
            ub.session.delete(row)
        return ub.session_commit()
    except SQLAlchemyError as ex:
        ub.session.rollback()
        log.error("Could not save the Hardcover switches of book %s: %s", book_id, ex)
        return False
