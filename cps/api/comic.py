# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Comic page-extraction endpoints for /api/v1 — let the native React comic
reader show CBZ/CBR/CBT pages as plain <img>s without a client-side archive lib.

Pages are extracted server-side (zipfile for CBZ, tarfile for CBT, rarfile+unrar for CBR) and
served one image at a time, natural-sorted by filename.
"""
import io
import os
import re
import tarfile
import zipfile

from flask import jsonify, send_file, abort, request

from . import api_v1
from .. import calibre_db, config, logger
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano

log = logger.create()

_IMG_EXT = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.avif')
_MIME = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png',
         'gif': 'image/gif', 'webp': 'image/webp', 'bmp': 'image/bmp', 'avif': 'image/avif'}
_COMIC_FORMATS = ('cbz', 'cbr', 'cbt')


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', s)]


def _comic_file(book_id, requested_format):
    """Resolve a specific comic archive, or the first comic for old clients."""
    if requested_format is not None:
        requested_format = requested_format.lower()
        if requested_format not in _COMIC_FORMATS:
            return None, None
    book = calibre_db.get_filtered_book(
        book_id, allow_show_hidden=True, allow_public_shelf_books=True)
    if not book:
        return None, None
    for d in (getattr(book, "data", None) or []):
        fmt = d.format.lower()
        if fmt in _COMIC_FORMATS and requested_format in (None, fmt):
            path = os.path.join(config.get_book_path(), book.path, d.name + "." + fmt)
            return path, fmt
    return None, None


def _is_zip_comic(path, fmt):
    # Older installs could read ZIP archives catalogued with a .cbt extension.
    return fmt == "cbz" or (fmt == "cbt" and zipfile.is_zipfile(path))


def _list_pages(path, fmt):
    if _is_zip_comic(path, fmt):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith(_IMG_EXT)]
    elif fmt == "cbt":
        with tarfile.open(path) as archive:
            names = [member.name for member in archive.getmembers()
                     if member.isfile() and member.name.lower().endswith(_IMG_EXT)]
    elif fmt == "cbr":
        import rarfile  # server ships unrar
        with rarfile.RarFile(path) as r:
            names = [n for n in r.namelist() if n.lower().endswith(_IMG_EXT)]
    else:
        return []
    names.sort(key=_natural_key)
    return names


def _read_entry(path, fmt, name):
    if _is_zip_comic(path, fmt):
        with zipfile.ZipFile(path) as z:
            return z.read(name)
    if fmt == "cbt":
        with tarfile.open(path) as archive:
            member = archive.getmember(name)
            if not member.isfile():
                raise ValueError("Comic page is not a regular file")
            with archive.extractfile(member) as entry:
                return entry.read()
    import rarfile
    with rarfile.RarFile(path) as r:
        return r.read(name)


@api_v1.route("/books/<int:book_id>/comic")
@login_required_if_no_ano
def comic_info(book_id):
    """Page count for the native comic reader."""
    if not current_user.role_viewer():
        abort(403)
    path, fmt = _comic_file(book_id, request.args.get("format"))
    if not path or not os.path.isfile(path):
        return jsonify({"error": {"code": "not_found", "message": "No comic file for this book"}}), 404
    try:
        pages = len(_list_pages(path, fmt))
    except Exception:
        log.error("Could not read comic archive for book %s", book_id, exc_info=True)
        return jsonify({"error": {"code": "unreadable", "message": "Could not read the comic archive"}}), 500
    return jsonify({"pages": pages, "format": fmt})


@api_v1.route("/books/<int:book_id>/comic/<int:page>")
@login_required_if_no_ano
def comic_page(book_id, page):
    """Serve a single comic page as an image."""
    if not current_user.role_viewer():
        abort(403)
    path, fmt = _comic_file(book_id, request.args.get("format"))
    if not path or not os.path.isfile(path):
        abort(404)
    try:
        pages = _list_pages(path, fmt)
    except Exception:
        abort(500)
    if page < 0 or page >= len(pages):
        abort(404)
    name = pages[page]
    try:
        data = _read_entry(path, fmt, name)
    except Exception:
        abort(500)
    ext = name.rsplit(".", 1)[-1].lower()
    resp = send_file(io.BytesIO(data), mimetype=_MIME.get(ext, "application/octet-stream"))
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp
