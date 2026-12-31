# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""CrossPoint bookmarks belong to the account and document, across devices."""

import re
import time

from flask import request
from sqlalchemy.exc import SQLAlchemyError

from ... import csrf, ub
from ...services.koreader_xpointer import xpointer_to_cfi
from ...services.parallel import run_blocking
from .crosspoint_clippings import (
    MAX_CURSOR, MAX_ID_CHARS, MAX_PUT_BYTES, MAX_PUT_ITEMS, UINT16, UINT32,
    _cursor_arg, _limit_arg, _start, _uint, _utf8_bytes, next_revision,
)
from .koreader_annotations import _book_for_document
from .kosync import _readable_epub, create_sync_response, kosync

Bookmark = ub.CrossPointBookmark


def _string(value, limit):
    if not isinstance(value, str) or "\0" in value:
        return False
    size = _utf8_bytes(value)
    return size is not None and size <= limit


def _valid(item):
    if not isinstance(item, dict):
        return False
    key = item.get("id")
    if (not isinstance(key, str) or not 1 <= len(key) <= MAX_ID_CHARS
            or any(not "!" <= ch <= "~" for ch in key)):
        return False
    deleted = item.get("deleted", 0)
    if not isinstance(deleted, int) or deleted not in (0, 1):
        return False
    if deleted:
        return True
    percent = item.get("percentage")
    summary = item.get("summary", "")
    return (bool(item.get("xpath")) and _string(item["xpath"], 512)
            and type(percent) in (int, float) and 0 <= percent <= 1
            and _string(summary, 4 * 256) and len(summary) <= 256
            and (item.get("name") is None or _string(item["name"], 128))
            and (item.get("vo") is None or _uint(item["vo"], UINT32))
            and all(item.get(k) is None or _uint(item[k], UINT16) for k in ("si", "pc", "pp")))


def _rows(user_id, document):
    return ub.session.query(Bookmark).filter_by(user_id=user_id, document=document)


def _attach(user, document):
    book_id, _ = _book_for_document(document, user)
    if book_id:
        _rows(user.id, document).filter_by(book_id=None).update({Bookmark.book_id: book_id})
    return book_id


def _stamp(rows):
    # A since-only client has no tie breaker, even within one batch.
    last = rows.order_by(Bookmark.updated_at.desc()).first()
    return max(int(time.time()), last.updated_at + 1 if last else 0)


def _push(user, document, items):
    rows = _rows(user.id, document)
    # Take the clipping clock's write lock before reading any prior state.
    revision = next_revision(ub.session, user.id)
    book_id = _attach(user, document)
    now = _stamp(rows)
    for i, item in enumerate(items):
        if i:
            revision = next_revision(ub.session, user.id)
        row = rows.filter_by(item_id=item["id"]).first()
        if row is None:
            row = Bookmark(user_id=user.id, book_id=book_id, document=document,
                           item_id=item["id"], layout=dict(xpath="", percentage=0, summary="",
                                                           si=None, pc=None, pp=None, name=""))
            ub.session.add(row)
        # The id comes from the place in the book, so one that is removed and set
        # again has the same id: readers send the deletion first, then the new one.
        row.deleted = bool(item.get("deleted"))
        if not row.deleted:
            layout = dict(row.layout, xpath=item["xpath"], percentage=item["percentage"],
                          summary=item.get("summary", ""), si=item.get("si"),
                          pc=item.get("pc"), pp=item.get("pp"))
            for key in ("name", "vo"):
                if item.get(key) is not None:
                    layout[key] = item[key]
            row.layout = layout
        row.revision = revision
        row.updated_at = now + i
    ub.session.commit()
    return create_sync_response({"accepted": len(items), "until": now + len(items) - 1})


def _pull(user, document):
    cursor = _cursor_arg()
    if cursor is None:
        return create_sync_response({"error": "invalid_cursor"}, 400)
    rows = _rows(user.id, document)
    if rows.filter_by(book_id=None).first() and _attach(user, document):
        ub.session.commit()
    if "cursor" in request.args:
        query = rows.filter(Bookmark.revision > cursor).order_by(Bookmark.revision)
    else:
        since = request.args.get("since", 0, type=int)
        query = rows.filter(Bookmark.updated_at > min(MAX_CURSOR, max(0, since))).order_by(Bookmark.updated_at)
    limit = _limit_arg()
    page = query.limit(limit + 1).all()
    more = len(page) > limit
    items = [dict(row.layout, id=row.item_id, revision=row.revision,
                  deleted=int(row.deleted), updated_at=row.updated_at) for row in page[:limit]]
    until = items[-1]["updated_at"] if items else 0
    return create_sync_response(dict(document=document, sync_version=2, more=more, items=items,
                                     cursor=items[-1]["revision"] if items else cursor,
                                     until=until if more else max(until, int(time.time()))))


@csrf.exempt
@kosync.route("/kosync/api/v1/bookmarks/<document>", methods=["GET", "PUT"])
def sync_bookmarks(document):
    user, refused = _start(document)
    if refused:
        return refused
    try:
        if request.method != "PUT":
            return _pull(user, document)
        if (request.content_length or 0) > MAX_PUT_BYTES:
            return create_sync_response({"error": "invalid_payload"}, 400)
        try:
            data = request.get_json(silent=True)
        except RecursionError:
            data = None
        items = data.get("items") if isinstance(data, dict) else None
        if (not isinstance(items, list) or not 1 <= len(items) <= MAX_PUT_ITEMS
                or not all(map(_valid, items))):
            return create_sync_response({"error": "invalid_items"}, 400)
        return _push(user, document, items)
    except (RuntimeError, SQLAlchemyError):
        ub.session.rollback()
        return create_sync_response({"error": "database_error"}, 503)


def _place(path, layout):
    xpath = layout["xpath"]
    cfi = xpointer_to_cfi(path, xpath)
    if cfi:
        return cfi
    chapter = re.match(r"/body/DocFragment\[([0-9]+)\]", xpath)
    if chapter:
        return xpointer_to_cfi(path, chapter.group() + ".0")
    if layout["si"] is not None:
        return xpointer_to_cfi(path, "/body/DocFragment[%d].0" % (layout["si"] + 1))


def web_bookmarks(user, book_id):
    rows = ub.session.query(Bookmark).filter_by(user_id=user.id)
    pending = rows.filter_by(book_id=None).with_entities(Bookmark.document).distinct().all()
    attached = [_attach(user, document) for document, in pending]
    if any(attached):
        ub.session.commit()
    saved = rows.filter_by(book_id=book_id, deleted=False).all()
    if not saved:
        return
    path = _readable_epub(book_id, user)
    if path:
        for row in saved:
            data = row.layout
            cfi = run_blocking(lambda: _place(path, data))
            if cfi:
                # Negative ids keep reader deletes separate from native PageBookmark ids.
                yield dict(id=-row.id, cfi=cfi, chapter=data.get("name", ""),
                           excerpt=data["summary"], percentage=data["percentage"] * 100)


def delete_web_bookmark(user_id, book_id, row_id):
    if row_id > MAX_CURSOR:
        return
    row = ub.session.query(Bookmark).filter_by(
        user_id=user_id, book_id=book_id, id=row_id, deleted=False).first()
    if row:
        row.revision = next_revision(ub.session, user_id)
        row.updated_at = _stamp(_rows(user_id, row.document))
        row.deleted = True
