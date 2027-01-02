# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Highlights page: everything an account marked or noted, book by book (#3438)."""
from collections import defaultdict
from functools import partial

from flask import jsonify, request
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError

from . import api_v1
from .annotations import _iso, _visible_books
from .serializers import cover_url_for
from .. import calibre_db, db, logger, ub
from ..annotations import (_observe_webreader_request_device, _resolve_epub_path,
                           delete_annotation_everywhere, is_page_bookmark)
from ..cw_login import current_user
from ..services.annotation_colors import to_display_name
from ..services.annotation_order import ReadingOrder
from ..services.highlight_sharing import shared_origin_ids, shared_rows
from ..usermanagement import login_required_if_no_ano

log = logger.create()

_BOOKS_PER_PAGE = 10
_COVERS_PER_PAGE = 60
_DELETED_AT_ONCE = 100          # each may also be deleted at Hardcover
_SHOWN = 4                      # of each book, until it is opened


def _live(*columns):
    return (ub.session.query(*columns)
            .filter(ub.Annotation.user_id == int(current_user.id), ub.Annotation.hidden.isnot(True)))


def _matching(query, books):
    """The ids of rows whose words, note, book or author hold ``query``.

    Compared here and not in the database, whose lower() only knows English."""
    needle = query.casefold()
    named = {book_id for book_id, book in books.items()
             if needle in " ".join([book["title"], *book["authors"]]).casefold()}
    return {row.id: row.book_id for row in _live(
                ub.Annotation.id, ub.Annotation.book_id, ub.Annotation.highlighted_text, ub.Annotation.note_text)
            if row.book_id in named or needle in ((row.highlighted_text or "") + "\n" + (row.note_text or "")).casefold()}


def _row(row, order):
    return {"annotation_id": row.annotation_id, "highlighted_text": row.highlighted_text,
            "note_text": row.note_text, "highlight_color": to_display_name(row.highlight_color),
            "position_type": row.position_type, "bookmark": is_page_bookmark(row), "book_percent": order.percent(row),
            "pdf_page": row.pdf_page, "comic_page": row.comic_page, "source": row.source,
            "created_at": _iso(row.created_at)}


@api_v1.route("/annotations/books")
@login_required_if_no_ano
def highlights_by_book():
    """One page of books with highlights, each with its first few in reading order.

    ``q`` searches words, notes, titles and authors. ``sort``: ``recent``
    (default), ``oldest``, ``title``, ``author`` or ``count``. ``book``: that book
    alone, in full. Books outside the account's own library, which the reader
    doesn't open, are only counted (``outside``); ``outside=1`` lists them and
    nothing else. ``view=covers``: more books a page, without their highlights.
    """
    if current_user.is_anonymous:
        return jsonify({"error": {"code": "unauthorized", "message": "Sign in to see highlights"}}), 401
    query = (request.args.get("q") or "").strip()[:200]
    only = request.args.get("book", type=int)
    page = max(request.args.get("page", 1, type=int), 1)
    covers = request.args.get("view") == "covers"
    per_page = _COVERS_PER_PAGE if covers else _BOOKS_PER_PAGE

    when = func.max(func.coalesce(ub.Annotation.created_at, ub.Annotation.last_synced))
    totals = {book_id: [count, latest] for book_id, count, latest in
              _live(ub.Annotation.book_id, func.count(ub.Annotation.id), when).group_by(ub.Annotation.book_id)
              if only is None or book_id == only}
    books = _visible_books(set(totals))
    # Their highlights are kept and still exported; only this page leaves them out.
    own = set(_visible_books(set(books), allow_show_global=False))
    matches = _matching(query, books) if query else None
    found = defaultdict(int)
    for book_id in (matches or {}).values():
        found[book_id] += 1
    counts = {book_id: found[book_id] if query else totals[book_id][0]
              for book_id in books if not query or found[book_id]}
    outside = sum(count for book_id, count in counts.items() if book_id not in own)
    if only is None:
        inside = request.args.get("outside") != "1"
        counts = {book_id: count for book_id, count in counts.items() if (book_id in own) is inside}

    title = lambda book_id: (books[book_id]["title"].casefold(), book_id)
    order = sorted(counts, key=title)
    sort = request.args.get("sort", "recent")
    if sort == "count":
        order.sort(key=lambda book_id: -counts[book_id])
    elif sort == "author":
        order.sort(key=lambda book_id: " ".join(books[book_id]["authors"]).casefold())
    elif sort != "title":           # by the latest highlight; one without a date is the oldest
        order.sort(key=lambda book_id: (totals[book_id][1] is not None, totals[book_id][1] or 0),
                   reverse=sort != "oldest")
    shown = order[(page - 1) * per_page:page * per_page]

    rows = defaultdict(list)
    for row in () if covers else _live(ub.Annotation).filter(ub.Annotation.book_id.in_(shown)):
        if matches is None or row.id in matches:
            rows[row.book_id].append(row)
    records = {book.id: book for book in
               calibre_db.session.query(db.Books).filter(db.Books.id.in_(shown))} if shown else {}
    items = []
    for book_id in shown:
        book = records[book_id]
        place = ReadingOrder(partial(_resolve_epub_path, book))
        ordered = place.sort(rows[book_id])
        items.append({"id": book_id, "title": books[book_id]["title"], "authors": books[book_id]["authors"],
                      "series": books[book_id]["series"], "series_index": books[book_id]["series_index"],
                      "cover_url": cover_url_for(book, "md" if covers else "sm"), "formats": [entry.format for entry in book.data],
                      "count": counts[book_id], "in_library": book_id in own,
                      "highlights": [_row(row, place) for row in (ordered if only else ordered[:_SHOWN])]})
    response = jsonify({"items": items, "books": len(order), "highlights": sum(counts.values()), "outside": outside,
                        "next_page": page + 1 if page * per_page < len(order) else None})
    response.headers["Cache-Control"] = "private, no-store"
    return response


def _chosen(most=None):
    """The ``items`` of the request as (book id, annotation id), or None."""
    items = (request.get_json(silent=True) or {}).get("items")
    if not (isinstance(items, list) and 0 < len(items) <= (most or len(items)) and all(
            isinstance(item, dict) and type(item.get("book_id")) is int
            and isinstance(item.get("annotation_id"), str) for item in items)):
        return None
    return [(item["book_id"], item["annotation_id"]) for item in items]


@api_v1.route("/annotations/staying", methods=["POST"])
@login_required_if_no_ano
def staying_highlights():
    """What deleting these highlights here leaves on an e-reader: how many
    (``staying``), on which (``devices``), and whether the e-readers that share
    highlights delete them too (``shared``). Takes the items of ``/annotations/delete``."""
    if current_user.is_anonymous:
        return jsonify({"error": {"code": "unauthorized", "message": "Sign in to see highlights"}}), 401
    chosen = _chosen()
    if not chosen:
        return jsonify({"error": {"code": "invalid_request", "message": "Send the highlights"}}), 400
    devices = {device.id: device for device in
               ub.session.query(ub.Device).filter(ub.Device.user_id == int(current_user.id))}
    # Deleting here is done as the web reader: it reaches an e-reader when both share.
    web = next((device for device in devices.values() if device.kind == "webreader"), None)
    sharing = [devices[device_id] for device_id in shared_origin_ids(web, ub.session)
               if devices[device_id].active and devices[device_id].kind != "webreader"]
    goes = {row.id for row in _live(ub.Annotation.id).filter(shared_rows(web, ub.session))}
    chosen = set(chosen)
    staying, names, shared = 0, set(), False
    for row in _live(ub.Annotation.id, ub.Annotation.book_id, ub.Annotation.annotation_id,
                     ub.Annotation.origin_device_id, ub.Annotation.source):
        if (row.book_id, row.annotation_id) not in chosen:
            continue
        if row.id in goes:
            shared = shared or bool(sharing)
            continue
        if row.source == "crosspoint":      # its reader follows a delete, shared or not
            continue
        device = devices.get(row.origin_device_id)
        if device is not None:
            if device.kind == "webreader" or not device.active:
                continue
            name = device.display_name
        else:       # from before the device was noted
            name = {"kobo": "Kobo", "koreader": "KOReader"}.get(row.source)
            if name is None:
                continue
        staying += 1
        names.add(name)
    return jsonify({"staying": staying, "devices": sorted(names, key=str.casefold), "shared": shared})


@api_v1.route("/annotations/delete", methods=["POST"])
@login_required_if_no_ano
def delete_highlights():
    """Delete the account's own highlights: ``{"items": [{"book_id", "annotation_id"}]}``.

    Answers the ids that could not be deleted. One already gone is not among them."""
    if current_user.is_anonymous:
        return jsonify({"error": {"code": "unauthorized", "message": "Sign in to delete highlights"}}), 401
    chosen = _chosen(_DELETED_AT_ONCE)
    if not chosen:
        return jsonify({"error": {"code": "invalid_request",
                                  "message": "Send 1 to %d highlights" % _DELETED_AT_ONCE}}), 400
    editor = _observe_webreader_request_device()
    failed = []
    for book_id, annotation_id in chosen:
        try:
            delete_annotation_everywhere(annotation_id, book_id, editor)
        except (RuntimeError, SQLAlchemyError) as error:
            ub.session.rollback()
            log.error("Could not delete highlight %r: %s", annotation_id, error)
            failed.append(annotation_id)
    return jsonify({"failed": failed})
