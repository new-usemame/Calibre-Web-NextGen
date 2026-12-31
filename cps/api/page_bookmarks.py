# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pages marked in the web reader (#325), private to the account."""
from flask import jsonify, request

from . import api_v1
from .reader import _can_browse_global, _err, _require_real_user
from .. import calibre_db, ub
from ..cw_login import current_user
from ..services import reading_position
from ..usermanagement import login_required_if_no_ano

MAX_PER_BOOK = 500


def _guard(book_id):
    """An error response unless a signed-in user can open this book."""
    guard = _require_real_user()
    if guard:
        return guard
    # The same scope as the reader itself; see get_reading_sources.
    book = calibre_db.get_filtered_book(
        book_id,
        allow_show_archived=True,
        allow_show_hidden=True,
        allow_show_global=_can_browse_global(),
        allow_public_shelf_books=True,
    )
    return None if book is not None else _err("not_found", "Book not found", 404)


def _rows(book_id):
    return ub.session.query(ub.PageBookmark).filter(
        ub.PageBookmark.user_id == int(current_user.id),
        ub.PageBookmark.book_id == book_id)


def _json(row):
    return {"id": row.id, "cfi": row.cfi, "chapter": row.chapter or "",
            "excerpt": row.excerpt or "", "percentage": row.percentage}


def _text(value, limit):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


@api_v1.route("/books/<int:book_id>/page-bookmarks")
@login_required_if_no_ano
def list_page_bookmarks(book_id):
    guard = _guard(book_id)
    if guard:
        return guard
    from ..progress_syncing.protocols.crosspoint_bookmarks import web_bookmarks
    items = [_json(row) for row in _rows(book_id).order_by(ub.PageBookmark.id)]
    items.extend(web_bookmarks(current_user, book_id))
    return jsonify({"items": items})


@api_v1.route("/books/<int:book_id>/page-bookmarks", methods=["POST"])
@login_required_if_no_ano
def add_page_bookmark(book_id):
    guard = _guard(book_id)
    if guard:
        return guard
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    cfi = data.get("cfi")
    if not isinstance(cfi, str) or not cfi.startswith("epubcfi(") or len(cfi) > 2000:
        return _err("invalid_request", "cfi must be a place in the book", 400)
    # Marking the same page twice, from two tabs say, is still one bookmark.
    row = _rows(book_id).filter(ub.PageBookmark.cfi == cfi).first()
    if row is None:
        if _rows(book_id).count() >= MAX_PER_BOOK:
            return _err("limit_reached", "This book has too many bookmarks", 409)
        row = ub.PageBookmark(
            user_id=int(current_user.id), book_id=book_id, cfi=cfi,
            chapter=_text(data.get("chapter"), 200), excerpt=_text(data.get("excerpt"), 200),
            percentage=reading_position.coerce_percentage(data.get("percentage")))
        ub.session.add(row)
        if not ub.session_commit("Page bookmark in book {}".format(book_id)):
            return _err("server_error", "The bookmark could not be saved", 500)
    return jsonify(_json(row)), 201


@api_v1.route("/books/<int:book_id>/page-bookmarks/<int(signed=True):bookmark_id>", methods=["DELETE"])
@login_required_if_no_ano
def delete_page_bookmark(book_id, bookmark_id):
    guard = _guard(book_id)
    if guard:
        return guard
    if bookmark_id < 0:
        from ..progress_syncing.protocols.crosspoint_bookmarks import delete_web_bookmark
        delete_web_bookmark(int(current_user.id), book_id, -bookmark_id)
    else:
        _rows(book_id).filter(ub.PageBookmark.id == bookmark_id).delete()
    if not ub.session_commit("Page bookmark removed from book {}".format(book_id)):
        return _err("server_error", "The bookmark could not be removed", 500)
    return "", 204
