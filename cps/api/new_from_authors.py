# SPDX-License-Identifier: GPL-3.0-or-later
"""New works on Find books."""
from flask import Response, jsonify, request, url_for

from . import api_v1
from .acquisition import COVER_RATE, _endpoint, _error
from .. import calibre_db, config, db, ub
from ..cw_login import current_user
from ..services import new_from_authors as service

PATH = "/acquisition/new-from-authors"


def visible_books(book_id=None):
    query = ub.session.query(ub.NewBook)
    if book_id is not None:
        query = query.filter_by(id=book_id)
    query = query.order_by(ub.NewBook.year.desc(), ub.NewBook.id)
    session = calibre_db.session
    allowed = (session.query(db.Authors.id, db.Authors.name).select_from(db.Books)
               .join(db.Books.authors).filter(calibre_db.common_filters()))
    for offset in range(0, 10000, 200):
        rows = query.offset(offset).limit(200).all()
        if not rows:
            break
        authors = db.Authors.id.in_({row.author_id for row in rows})
        visible = {(key, name.replace("|", ",")) for key, name in allowed.filter(authors).distinct()}
        titles = service.owned_titles(service.book_rows(session).filter(authors))
        for row in rows:
            if (row.author_id, row.author) in visible and not service.owned(titles, row.author, row.title):
                yield row
        if len(rows) < 200:
            break


@api_v1.route(PATH, methods=["GET"])
@_endpoint()
def new_from_authors():
    enabled = bool(config.config_new_from_authors)
    state = ub.session.get(ub.NewBookLookup, 1) if enabled else None
    books = []
    if enabled:
        for row in visible_books():
            cover = url_for(".new_from_authors_cover", book_id=row.id) if row.cover_type else None
            books.append(dict(id=row.id, title=row.title, author=row.author, author_id=row.author_id,
                              year=row.year, cover_url=cover))
            if len(books) == 24:
                break
    return jsonify(enabled=enabled, can_enable=current_user.role_admin(),
                   looking=enabled and (service.looking() or state is None),
                   last_error=state.last_error if state else None, books=books)


@api_v1.route(PATH, methods=["POST"])
@_endpoint(admin=True)
def switch_new_from_authors():
    from ..schedule import register_new_from_authors
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
        return _error("invalid_request", 400)
    service.set_enabled(data["enabled"])
    register_new_from_authors()
    return jsonify(enabled=data["enabled"])


@api_v1.route(PATH + "/<int:book_id>/cover", methods=["GET"])
@_endpoint(read=COVER_RATE)
def new_from_authors_cover(book_id):
    row = next(visible_books(book_id), None) if config.config_new_from_authors else None
    if not row or not row.cover_type:
        return _error("not_found", 404)
    return Response(row.cover, mimetype=row.cover_type, headers={
        "Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"})
