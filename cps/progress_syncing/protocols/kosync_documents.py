# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""``GET /kosync/syncs/documents``: every book the account has a place in.

KOReader's own sync server has no such list. Reading trackers that import from
a KOSync server (Floppy, #2258) ask for it to find books by title instead of
having each file's checksum typed in.

    {"documents": [{
        "document": "<32 hex digits>",   # for GET /kosync/syncs/progress/<document>
        "percentage": 0.4567,
        "timestamp": 1699564800,
        "device": "...",
        "title": "...",
        "authors": ["..."],
        "calibre_book_id": 42
    }]}

Only library books the account may see are listed. ``document`` names the book,
not one of its files: a place from the web reader or a Kobo is often only a
percentage, which is withheld from a reader asking with its file's checksum
because it can't open there. Asked with this name, the place is always answered.
"""

from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException

from ... import csrf, logger, ub
from ..models import KOSyncProgress
from .kosync import (
    ERROR_INTERNAL,
    ERROR_UNAUTHORIZED_USER,
    KOSyncError,
    _aware_datetime,
    _is_ascii_book_id,
    _require_kosync_enabled,
    authenticate_user,
    create_sync_response,
    handle_sync_error,
    kosync,
    listed_document,
    visible_book_details,
)

log = logger.create()

@csrf.exempt
@kosync.route("/kosync/syncs/documents", methods=["GET"])
def list_documents():
    """List the account's reading places with each book's title and authors."""
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    try:
        user = authenticate_user()
        if not user:
            raise KOSyncError(ERROR_UNAUTHORIZED_USER, "Unauthorized")

        places = {
            int(row.document): row
            for row in ub.session.query(KOSyncProgress).filter(
                KOSyncProgress.user_id == user.id).order_by(KOSyncProgress.timestamp)
            if _is_ascii_book_id(row.document)
        }
        books = visible_book_details(user, sorted(places))
        return create_sync_response({"documents": [{
            "document": listed_document(book_id),
            "percentage": place.percentage / 100.0,
            "timestamp": int(_aware_datetime(place.timestamp).timestamp()),
            "device": place.device,
            "title": books[book_id]["title"],
            "authors": [name.replace("|", ",") for name in books[book_id]["authors"]],
            "calibre_book_id": book_id,
        } for book_id, place in places.items() if book_id in books]})
    except KOSyncError as error:
        return handle_sync_error(error)
    except HTTPException:
        raise
    except SQLAlchemyError as error:
        log.error("list_documents: database error: %s", error)
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Database error"))
    except Exception as error:
        log.error("list_documents: unexpected error: %s", error)
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Internal server error"))
