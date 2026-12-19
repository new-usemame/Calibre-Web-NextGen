# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Administrator endpoints for books whose files are not where the catalog says (#2073).

The scan only reads, and answers in parts: send ``next_after`` back as ``after``
until it is null. The repair looks at the disk again and changes a book only if
it finds what the admin was shown.
"""
from __future__ import annotations

from flask import jsonify, request

from . import api_v1
from .cover_flags import _err, _google_drive_guard, _require_admin
from .. import calibre_db, config, helper, logger
from ..services import moved_files_repair as repair
from ..services.calibre_db_lock import metadata_db_write_lock
from ..services.parallel import run_blocking
from ..usermanagement import login_required_if_no_ano

log = logger.create()

SCAN_SECONDS = 8
SCAN_BOOKS = 5000


def _payload(finding: repair.Finding) -> dict:
    book = finding.book
    return {
        "id": book.book_id,
        "title": book.title,
        "state": finding.state,
        "recorded_folder": book.path,
        "folder": finding.folder,
        "names": dict(finding.names),
        "lost": list(finding.lost),
        "certain": finding.certain,
    }


def _library_unavailable(ex: OSError):
    log.error("Could not look for moved book files: %s", ex)
    return _err("library_unavailable", "The books folder can't be read right now", 503)


@api_v1.route("/admin/moved-files/scan", methods=["POST"])
@login_required_if_no_ano
def admin_moved_files_scan():
    guard = _require_admin() or _google_drive_guard()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    after = data.get("after", 0) if isinstance(data, dict) else None
    if type(after) is not int or after < 0:
        return _err("invalid_request", "after must be a book id", 400)
    books = repair.catalog_books(calibre_db.session, after=after, limit=SCAN_BOOKS)
    findings, checked = [], 0
    if books:
        books_root = config.get_book_path()
        try:
            findings, checked = run_blocking(
                lambda: repair.scan(books, books_root, seconds=SCAN_SECONDS))
        except repair.LibraryUnavailable as ex:
            return _library_unavailable(ex)
    findings = repair.without_shared_folders(calibre_db.session, findings)
    more = checked < len(books) or len(books) == SCAN_BOOKS
    response = jsonify({
        "books": [_payload(finding) for finding in findings],
        "checked": checked,
        "next_after": books[checked - 1].book_id if more else None,
    })
    response.headers["Cache-Control"] = "no-store"
    return response


@api_v1.route("/admin/moved-files/repair", methods=["POST"])
@login_required_if_no_ano
def admin_moved_files_repair():
    guard = _require_admin() or _google_drive_guard()
    if guard:
        return guard
    data = request.get_json(silent=True)
    wanted = {}
    try:
        for item in data["books"]:
            if type(item["id"]) is not int:
                raise TypeError("id")
            wanted[item["id"]] = (str(item["folder"]), dict(item["names"]))
    except (KeyError, TypeError, ValueError):
        return _err("invalid_request", "Send the selected books as the scan listed them", 400)
    if not wanted or len(wanted) > 500:
        return _err("invalid_request", "Send between 1 and 500 books", 400)
    books = repair.catalog_books(calibre_db.session, ids=wanted)
    books_root = config.get_book_path()
    try:
        findings, __ = run_blocking(lambda: repair.scan(books, books_root))
    except repair.LibraryUnavailable as ex:
        return _library_unavailable(ex)
    findings = [finding for finding in repair.without_shared_folders(calibre_db.session, findings)
                if wanted[finding.book.book_id] == (finding.folder, dict(finding.names))]
    try:
        fixed = repair.apply(calibre_db.session, findings,
                             write_lock=metadata_db_write_lock,
                             on_fixed=helper.clear_cover_thumbnail_cache)
    except Exception as ex:
        log.error_or_exception(ex)
        return _err("write_failed", "Could not update the library database. No books were changed.", 500)
    for finding in findings:
        if finding.book.book_id in fixed:
            log.info("Book %s found again in %s (the catalog said %s)",
                     finding.book.book_id, finding.folder, finding.book.path)
    return jsonify({"fixed": len(fixed), "skipped": len(wanted) - len(fixed)})
