# SPDX-License-Identifier: GPL-3.0-or-later
"""New works on Find books."""
from flask import Response, jsonify, request, url_for

from . import api_v1
from .acquisition import COVER_RATE, _endpoint, _error, _run_private_blocking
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
    return _picture(row.cover, row.cover_type)


def _picture(body, kind):
    return Response(body, mimetype=kind, headers={
        "Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"})


@api_v1.route("/acquisition/authors/<int:author_id>/missing", methods=["GET"])
@_endpoint(read="20/minute")
def missing_by_author(author_id):
    from collections import Counter
    from ..services.acquisition import wishes

    session = calibre_db.session
    match = db.Authors.id == author_id
    row = (session.query(db.Authors.name).select_from(db.Books).join(db.Books.authors)
           .filter(match, calibre_db.common_filters()).first())
    if not row:
        return _error("not_found", 404)
    author = row[0].replace("|", ",")
    languages = (session.query(db.Languages.lang_code).select_from(db.Books)
                 .join(db.Books.authors).join(db.Books.languages).filter(match))
    counts = Counter(service.language_code(code) for code, in languages)
    counts.pop(None, None)
    language = max(counts, key=counts.get) if counts else current_user.locale
    titles = service.owned_titles(service.book_rows(session).filter(match))
    try:
        books = _run_private_blocking(lambda: service.missing(author, language, titles), timeout=20)
    except Exception:
        return _error("source_unavailable", 502)
    asked = wishes.asked(current_user.id)
    for book in books:
        book["requested"] = wishes.wish_key(book["title"], author) in asked
    return jsonify(author=author, books=books)


@api_v1.route("/acquisition/authors/cover/<int:cover_id>", methods=["GET"])
@_endpoint(read=COVER_RATE)
def missing_by_author_cover(cover_id):
    try:
        picture = _run_private_blocking(lambda: service.missing_cover(cover_id))
    except Exception:
        picture = None
    if not picture:
        return _error("not_found", 404)
    return _picture(*picture)
