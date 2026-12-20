# Calibre-Web NextGen
# Copyright (C) 2026 Calibre-Web NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Where a fetched page count is saved (#2605).

Calibre has no page count of its own, so people keep one in a custom column of
their own making. The admin names that column once; fetching metadata then
fills it.
"""

from sqlalchemy import and_
from sqlalchemy.exc import SQLAlchemyError

from .. import config, db, logger

log = logger.create()


def whole_number_columns(cdb):
    """The library's custom columns that can hold a page count.

    None without a library, or with one that can't be read: the settings page
    asks for this list, and that is where an admin puts a broken library right.
    """
    if cdb.session is None:
        return []
    try:
        return (cdb.session.query(db.CustomColumns)
                .filter(and_(db.CustomColumns.datatype == 'int', db.CustomColumns.mark_for_delete == 0))
                .order_by(db.CustomColumns.name).all())
    except SQLAlchemyError as ex:
        cdb.session.rollback()
        log.warning("Custom columns could not be read for the page count setting: %s", ex)
        return []


def is_choice(cdb, column_id):
    """Whether an admin may save this choice; 0 switches the feature off.

    The current choice always passes. Its column may be deleted or the library
    unreachable, and neither should stop the other settings from saving.
    """
    return column_id in (0, _chosen()) or _exists(cdb, column_id)


def _exists(cdb, column_id):
    return any(column.id == column_id for column in whole_number_columns(cdb))


def _chosen():
    return getattr(config, "config_page_count_column", 0) or 0


def editor_key(cdb):
    """The form field both editors fill, or None when there is none to fill:
    nothing chosen, the column is gone, or the editors don't show it."""
    chosen = _chosen()
    if not chosen:
        return None
    for column in cdb.get_cc_columns(config, filter_config_custom_read=False):
        if column.id == chosen and column.datatype == 'int':
            return 'custom_column_' + str(chosen)
    return None


def fill_if_empty(cdb, book, pages):
    """Save ``pages`` for a book that has no page count yet. The caller commits."""
    chosen = _chosen()
    if not (pages and chosen and chosen in db.cc_classes and _exists(cdb, chosen)):
        return False
    if getattr(book, 'custom_column_' + str(chosen)):
        return False
    cdb.session.add(db.cc_classes[chosen](value=pages, book=book.id))
    return True
