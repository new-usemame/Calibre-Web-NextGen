# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Books and their Hardcover ID: the uncertain matches, and the books without one (#584).

What is stored and what a choice does is shared with the classic pages (cps/admin.py).
"""
import json

from flask import jsonify, request
from flask_babel import gettext as _
from sqlalchemy.orm import selectinload

from . import api_v1
from .. import admin, calibre_db, config, db, logger, ub
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin
from .serializers import cover_url_for

log = logger.create()

SHOWN = 20   # the oldest choices stay for the next round


def _ready():
    return bool(config.hardcover_sync_enabled() and config.resolved_hardcover_token())


def _web(address):
    """Hardcover's addresses come with //, http:// or https://; anything else is no link."""
    address = str(address or "")
    if address.startswith("//"):
        return "https:" + address
    if address.startswith("http://"):
        return "https://" + address[len("http://"):]
    return address if address.startswith("https://") else None


def _candidate(found):
    return {
        "id": str(found["id"]), "title": found.get("title") or "", "authors": found.get("authors") or [],
        "series": found.get("series") or "", "series_index": str(found.get("series_index") or ""),
        "publisher": found.get("publisher") or "", "year": str(found.get("publishedDate") or "")[:4],
        "cover": _web(found.get("cover")), "url": _web(found.get("url")),
    }


def _payload():
    waiting = admin.pending_hardcover_matches()
    ids = [row.book_id for row in waiting]
    books = {}
    for start in range(0, len(ids), 500):
        books.update({book.id: book for book in calibre_db.session.query(db.Books).options(
            selectinload(db.Books.authors)).filter(db.Books.id.in_(ids[start:start + 500]))})
    waiting = [row for row in waiting if row.book_id in books]
    matches = []
    for row in waiting[:SHOWN]:
        book = books[row.book_id]
        try:
            candidates = [_candidate(found) for found in json.loads(row.hardcover_results)]
        except (ValueError, KeyError, TypeError):
            log.warning("Hardcover match %s can't be read", row.id)
            candidates = []
        matches.append({"id": row.id, "candidates": candidates, "book": {
            "id": book.id, "title": book.title, "authors": [a.name.replace("|", ",") for a in book.authors],
            "cover": cover_url_for(book, "sm")}})
    return jsonify({"matches": matches, "waiting": len(waiting), "ready": _ready()})


@api_v1.route("/admin/hardcover")
@login_required_if_no_ano
def hardcover_matches():
    refused = _require_admin()
    return refused or _payload()


@api_v1.route("/admin/hardcover/matches/<int:match_id>", methods=["POST"])
@login_required_if_no_ano
def hardcover_settle(match_id):
    """``take`` is the candidate's id, null for "none of these"; ``undo`` takes back the latter."""
    refused = _require_admin()
    if refused:
        return refused
    asked = request.get_json(silent=True) or {}
    row = ub.session.get(ub.HardcoverMatchQueue, match_id)
    if row is None:
        return _err("not_found", _("Hardcover match not found"), 404)
    if asked.get("undo"):
        if row.review_action == "reject":
            row.reviewed, row.review_action, row.reviewed_at, row.reviewed_by = 0, None, None, None
            ub.session.commit()
        return _payload()
    try:
        if asked.get("take") is None:
            admin.settle_hardcover_match(row, "reject")
        else:
            admin.settle_hardcover_match(row, "accept", asked["take"])
    except LookupError:
        return _err("gone", _("Hardcover match not found"), 404)
    return _payload()


@api_v1.route("/admin/hardcover/missing")
@login_required_if_no_ano
def hardcover_missing():
    refused = _require_admin()
    if refused:
        return refused
    kind = request.args.get("kind", "all")
    if kind not in admin.HARDCOVER_MISSING_STATUSES:
        kind = "all"
    found = admin.books_missing_on_hardcover(kind, request.args.get("page", 1, type=int), limit=50)
    return jsonify({"books": found["rows"], "total": found["total"], "counts": found["counts"],
                    "page": found["page_number"], "pages": found["pages"]})


@api_v1.route("/admin/hardcover/search", methods=["POST"])
@login_required_if_no_ano
def hardcover_search():
    """Look for every book without an ID again, or let one that was turned down take part."""
    refused = _require_admin()
    if refused:
        return refused
    book = (request.get_json(silent=True) or {}).get("book")
    if isinstance(book, int):
        admin.allow_hardcover_retry(book)
    elif not _ready():
        return _err("not_ready", _("Error: Hardcover sync is disabled. Enable it in Basic Configuration or with HARDCOVER_SYNC_ENABLED."), 409)
    else:
        admin._enqueue_hardcover_auto_fetch(include_pending=True)
    return jsonify({"ok": True})
