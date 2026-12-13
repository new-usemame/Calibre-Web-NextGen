# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
"""What an administrator can see and change in another account's My Library (#2352)."""

from flask import jsonify, request
from sqlalchemy import func, or_
from sqlalchemy.orm import selectinload

from .. import calibre_db, constants, db, ub, user_library
from ..usermanagement import login_required_if_no_ano
from . import api_v1
from .actions import membership_batch
from .admin import _err, _require_admin
from .books import MAX_SELECT_ALL_BOOKS, _requested_order, _rows_to_items, _selection_response

SCOPES = ("chosen", "available")
SORTS = ("new", "old", "abc", "authaz", "seriesaz")


def _managed_account(user_id):
    """``(account, None)``, or ``(None, error response)``."""
    guard = _require_admin()
    if guard:
        return None, guard
    target = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
    if target is None:
        return None, _err("not_found", "User not found", 404)
    if user_library.mode_for_user(target) != constants.LIBRARY_MODE_PERSONAL:
        return None, _err("library_not_personal", "This user does not use My Library.", 409)
    return target, None


def _matching_books(target, scope, term):
    """The account's chosen books, or the others it would be allowed to have.

    Chosen books are listed whatever the account's restrictions hide from it,
    so that the administrator sees, and can remove, everything chosen. The
    others follow the same rule that adding one is checked against.
    """
    chosen = scope == "chosen"
    query = (calibre_db.session.query(db.Books)
             .outerjoin(db.books_series_link, db.Books.id == db.books_series_link.c.book)
             .outerjoin(db.Series, db.Series.id == db.books_series_link.c.series)
             .filter(db.user_library_membership_filter(
                 ub.session, calibre_db.session, target.id, include=chosen)))
    if not chosen:
        query = query.filter(calibre_db.common_filters(allow_show_global=True, user=target))
    if term:
        like = "%" + term + "%"
        matches = [
            func.lower(db.Books.title).ilike(func.lower(like)),
            db.Books.authors.any(func.lower(db.Authors.name).ilike(func.lower(like))),
            db.Series.name.ilike(like),
            db.Books.tags.any(func.lower(db.Tags.name).ilike(func.lower(like))),
        ]
        if term.isascii() and term.isdigit() and len(term) < 19:
            matches.append(db.Books.id == int(term))
        query = query.filter(or_(*matches))
    return query


@api_v1.route("/admin/users/<int:user_id>/my-library")
@login_required_if_no_ano
def admin_list_user_library(user_id):
    target, error = _managed_account(user_id)
    if error:
        return error
    scope = request.args.get("scope", "chosen")
    sort = request.args.get("sort", "new")
    if scope not in SCOPES or sort not in SORTS:
        return _err("invalid_request", "Unsupported scope or sort", 400)
    page = min(max(1, request.args.get("page", 1, type=int)), 1_000_000)
    per_page = max(1, min(200, request.args.get("per_page", 24, type=int)))
    user_library.mark_response_user_specific()

    query = _matching_books(target, scope, (request.args.get("search") or "").strip()[:512])
    total = query.with_entities(func.count(db.Books.id)).scalar() or 0
    # The id settles the order of equal titles and dates, so that no book is
    # missed or repeated between pages.
    ordered = query.order_by(*_requested_order(sort), db.Books.id)
    if request.args.get("select_all") == "1":
        ids = ([] if total > MAX_SELECT_ALL_BOOKS
               else [book_id for (book_id,) in ordered.with_entities(db.Books.id)])
        return _selection_response(ids, total)
    books = (ordered.options(selectinload(db.Books.authors), selectinload(db.Books.series),
                             selectinload(db.Books.tags), selectinload(db.Books.ratings),
                             selectinload(db.Books.data))
             .offset((page - 1) * per_page).limit(per_page).all())
    return jsonify({
        "user": {"id": int(target.id), "name": target.name,
                 "browse_global": bool(target.role_browse_global())},
        "items": _rows_to_items(books),
        "page": page,
        "per_page": per_page,
        "total": total,
    })


@api_v1.route("/admin/users/<int:user_id>/my-library/batch", methods=["POST"])
@login_required_if_no_ano
def admin_change_user_library(user_id):
    target, error = _managed_account(user_id)
    if error:
        return error
    return membership_batch(
        lambda book_id: user_library.admin_add_book(target, book_id, return_result=True),
        lambda book_id: user_library.remove_book(target, book_id, return_result=True),
    )
