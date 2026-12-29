# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""What became of the files people uploaded or dropped in the ingest folder.

scripts/ingest_results.py writes the records; this reads the ones a person may
see and puts them into words.
"""

from flask_babel import gettext as _

from .. import calibre_db, db, logger
from ..cw_login import current_user

log = logger.create()

SHOWN = 50


def _rows(uploader_user_id):
    from ..cwa_db_loader import load_cwa_db
    cwa_db = load_cwa_db().CWA_DB()
    try:
        return cwa_db.get_ingest_results(SHOWN, uploader_user_id)
    finally:
        cwa_db.con.close()


def _explain(row):
    """One plain sentence for a result."""
    result = row["result"]
    if result == "imported":
        return _("Added to the library.")
    if result == "imported_unconverted":
        return _("Added in its original format, because converting it did not work.")
    if result == "imported_large_scan":
        return _("Added as a PDF. It was not converted, because its scanned pages are too large.")
    if result == "format_added":
        return _("Added to a book as another format.")
    if result in ("kept_existing", "already_imported"):
        if result == "kept_existing":
            text = _("Not added: the library already has this book, "
                     "and the duplicate setting keeps the existing copy.")
        else:
            text = _("Not added: this exact file was imported before.")
        if row["saved_to"]:
            return f"{text} {_('A copy of your file was kept.')}"
        return f"{text} {_('No copy of your file was kept.')}"
    if result == "unpacked":
        return _("Unpacked. Its books are imported one by one.")
    if result == "retrying":
        return _("Not added yet. The file is still in the ingest folder and will be tried again.")
    if result == "retained":
        return _("Not added. The file is still in the ingest folder.")
    if result == "timed_out":
        return _("Not added: it took longer than the ingest timeout. A copy of your file was kept.")
    return _("Not added. A copy of your file was kept.")


def _visible_titles(book_ids):
    """Titles of the books this person can open; a deleted one is left out."""
    if not book_ids:
        return {}
    calibre_db.ensure_session()
    rows = (calibre_db.session.query(db.Books.id, db.Books.title)
            .filter(db.Books.id.in_(book_ids))
            .filter(calibre_db.common_filters(allow_show_archived=True))
            .all())
    return {row[0]: row[1] for row in rows}


def recent():
    """The newest results: every file for an admin, their own uploads for anyone else."""
    if not current_user.is_authenticated or current_user.is_anonymous:
        return []
    is_admin = current_user.role_admin()
    rows = _rows(None if is_admin else int(current_user.id))
    titles = _visible_titles({row["book_id"] for row in rows if row["book_id"]})
    return [{
        "id": row["id"],
        "time": row["timestamp"],
        "filename": row["filename"],
        "result": row["result"],
        "added": row["result"] in (
            "imported", "imported_unconverted", "imported_large_scan", "format_added", "unpacked"),
        "message": _explain(row),
        "book": ({"id": row["book_id"], "title": titles[row["book_id"]]}
                 if row["book_id"] in titles else None),
        # Server paths and raw errors are for whoever runs the server.
        "saved_to": row["saved_to"] if is_admin else None,
        "detail": row["detail"] if is_admin else None,
    } for row in rows]
