# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Every highlight and note of one account, in one answer (#2589).

Made for a script that keeps a notes app up to date, so it reads with an app
password like the other library reads, and can ask for only what changed. The
same answer, as Markdown or JSON, is the account page's download.

How to use it: docs/highlights-export.md.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from flask import Response, jsonify, request
from sqlalchemy import func, literal_column

from . import api_v1
from .. import calibre_db, db, ub
from ..annotations import render_markdown
from ..cw_login import current_user
from ..services.annotation_colors import to_display_name
from ..usermanagement import login_required_if_no_ano

# A change is stamped before it is committed, and a Kobo's batch can take a
# while in between. The next request starts this much earlier than this one did,
# so such a change is sent twice rather than never.
_OVERLAP = timedelta(seconds=60)
_BOOK_CHUNK = 500

# ``last_synced`` is the one clock every writer moves, deletions included, and
# it is the server's own. ``server_modified_at`` stays put when KOReader deletes.
_CHANGED = func.coalesce(ub.Annotation.last_synced, ub.Annotation.created_at,
                         type_=ub.Annotation.last_synced.type)


def _iso(value):
    """A stored (UTC, zone-less) time as ISO 8601 ending in Z."""
    return value.replace(tzinfo=None).isoformat() + "Z" if value else None


def _parse_since(raw):
    """The ``since`` value as a naive UTC time, or ValueError.

    A value without a zone is UTC. A plus sign that was not escaped in the
    address arrives as a space, so ``...T10:00:00 02:00`` is read as +02:00.
    """
    text = raw.strip()
    if "T" in text and " " in text:
        text = text.replace(" ", "+")
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _visible_books(book_ids, *, allow_show_global=True):
    """``{id: details}`` for the books this account may open.

    The rule of the per-book export: a book outside the account's own library
    still counts (unless ``allow_show_global`` is off), one its language, tag or hidden-book rules leave out does not.
    """
    calibre_db.ensure_session()
    session = calibre_db.session
    books = {}
    ids = sorted(book_ids)
    for start in range(0, len(ids), _BOOK_CHUNK):
        chunk = ids[start:start + _BOOK_CHUNK]
        found = (session.query(db.Books.id, db.Books.title, db.Books.uuid, db.Books.series_index)
                 .filter(db.Books.id.in_(chunk))
                 .filter(calibre_db.common_filters(allow_show_archived=True,
                                                   allow_show_global=allow_show_global))
                 .all())
        for book_id, title, uuid, series_index in found:
            books[book_id] = {"title": title, "authors": [], "series": None,
                              "series_index": series_index, "uuid": uuid}
        link = db.books_authors_link.c
        for book_id, name in (session.query(link.book, db.Authors.name)
                              .join(db.Authors, db.Authors.id == link.author)
                              .filter(link.book.in_(chunk))
                              .order_by(literal_column("books_authors_link.rowid"))):
            if book_id in books:
                books[book_id]["authors"].append(name.replace("|", ","))
        link = db.books_series_link.c
        for book_id, name in (session.query(link.book, db.Series.name)
                              .join(db.Series, db.Series.id == link.series)
                              .filter(link.book.in_(chunk))):
            if book_id in books:
                books[book_id]["series"] = name
    for book in books.values():
        if book["series"] is None:
            book["series_index"] = None
    return books


def _payload(row):
    out = {"annotation_id": row.annotation_id, "book_id": row.book_id,
           "deleted": bool(row.hidden), "changed_at": _iso(row.changed_at)}
    if row.hidden:
        return out      # what was deleted is not handed out again
    out.update({
        "highlighted_text": row.highlighted_text,
        "note_text": row.note_text,
        "highlight_color": to_display_name(row.highlight_color),
        "type": row.annotation_type,
        "chapter_progress": row.chapter_progress,
        "pdf_page": row.pdf_page,
        "comic_page": row.comic_page,
        "source": row.source,
        "created_at": _iso(row.created_at),
    })
    return out


def _bad_request(message):
    return jsonify({"error": {"code": "invalid_request", "message": message}}), 400


@api_v1.route("/annotations")
@login_required_if_no_ano
def export_annotations():
    """The signed-in account's highlights and notes from every book.

    ``since``: only what changed at or after that time, deletions included.
    ``format``: ``json`` (default) or ``markdown``. ``download=1`` names a file.
    """
    if current_user.is_anonymous:
        return jsonify({"error": {"code": "unauthorized",
                                  "message": "Sign in with an account to read its highlights"}}), 401
    output = request.args.get("format", "json")
    if output not in ("json", "markdown"):
        return _bad_request("format must be json or markdown")
    since = None
    if request.args.get("since"):
        try:
            since = _parse_since(request.args["since"])
        except (ValueError, OverflowError):
            return _bad_request("since must be an ISO 8601 time, for example "
                                "2026-12-01T00:00:00Z, or the next_since of an earlier answer")

    started = datetime.now(timezone.utc).replace(tzinfo=None)
    columns = ub.Annotation
    query = (ub.session.query(
        columns.annotation_id, columns.book_id, columns.hidden, columns.highlighted_text,
        columns.note_text, columns.highlight_color, columns.annotation_type,
        columns.chapter_progress, columns.pdf_page, columns.comic_page, columns.source,
        columns.position_type, columns.end_xpointer,
        columns.created_at, _CHANGED.label("changed_at"))
        .filter(columns.user_id == int(current_user.id)))
    if since is None or output == "markdown":
        query = query.filter(columns.hidden.isnot(True))
    if since is not None:
        query = query.filter(_CHANGED >= since)
    rows = query.order_by(columns.book_id, columns.chapter_progress.asc().nullslast(),
                          columns.created_at.asc().nullslast(), columns.id).all()
    books = _visible_books({row.book_id for row in rows})
    rows = [row for row in rows if row.book_id in books]

    if output == "markdown":
        by_book = defaultdict(list)
        for row in rows:
            by_book[row.book_id].append(row)
        order = sorted(by_book, key=lambda book_id: (books[book_id]["title"].casefold(), book_id))
        response = Response("\n".join(render_markdown(_heading(books[book_id]), by_book[book_id])
                                      for book_id in order), mimetype="text/markdown")
    else:
        response = jsonify({
            "count": len(rows),
            "next_since": _iso(started - _OVERLAP),
            "books": {str(book_id): books[book_id] for book_id in {row.book_id for row in rows}},
            "annotations": [_payload(row) for row in rows],
        })
    response.headers["Cache-Control"] = "private, no-store"
    if request.args.get("download"):
        name = "highlights-%s.%s" % (started.date().isoformat(),
                                     "md" if output == "markdown" else "json")
        response.headers["Content-Disposition"] = 'attachment; filename="%s"' % name
    return response


def _heading(book):
    authors = ", ".join(book["authors"])
    return "%s (%s)" % (book["title"], authors) if authors else book["title"]
