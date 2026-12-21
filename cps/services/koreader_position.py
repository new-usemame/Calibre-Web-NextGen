# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
"""Exact reading positions between KOReader, the web reader and a Kobo (#324).

KOReader reports its place as a crengine XPointer into the file it holds; the
web reader reports an epub.js CFI into the EPUB it renders. Handing only the
percentage across lands each reader pages away from the other, so this module
converts the position itself (``koreader_xpointer``) -- but only when the
two copies have the same document coordinates:

* the file is identified the way KOReader identifies it, by the partial MD5 of
  its bytes (``checksums/koreader.py``): a device's document digest names the
  file it holds, and the library EPUB's own digest (cached per path, size and
  modification time) names the file the web reader renders. A different
  digest can qualify through this book's recorded spine fingerprint;
* a KOReader report is journalled per device with the digest it was sent under
  (``journal_report``), because the shared ``kosync_progress`` row is keyed by
  book id and no longer says which file its XPointer belongs to.

A Kobo's place reaches KOReader the same way (``kobo_position_for_device``):
its ``KoboSpan`` addresses the KEPUB the Kobo holds, and crosses into the
library EPUB through the text the two files share (``kepub_alignment``), when
the span is provably the Kobo's own latest report behind the row and the Kobo
provably holds the library KEPUB as it is now.

Anything short of that proof leaves the hand-off at the percentage, as before.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import func

from .. import logger

log = logger.create()

# ``DeviceReadingPosition.location_type`` of a KOReader report. Its
# ``location_value`` is the XPointer and its ``location_source`` the partial MD5
# of the file that XPointer addresses (the digest the device sent it under).
KOREADER_LOCATION_TYPE = "koreader_xpointer"

# The ``kosync_progress.device`` of a row a Kobo's sync wrote
# (``kobo.share_kobo_progress_with_koreader``).
KOBO_DEVICE = "Kobo"

_MAX_XPOINTER_CHARS = 4096
_SHA256_MAX = 64
_SHA256 = OrderedDict()
_SHA256_LOCK = threading.Lock()


def is_xpointer(progress) -> bool:
    """True for a crengine XPointer (a reflowable-document position).

    KOReader sends a page number instead for fixed-layout documents (PDF,
    CBZ), and the web reader's sentinel is neither.
    """
    return (isinstance(progress, str) and progress.startswith("/body/")
            and len(progress) <= _MAX_XPOINTER_CHARS)


def file_digest(epub_path) -> Optional[str]:
    """KOReader's partial MD5 of a file (lower case), or ``None``."""
    from .koreader_library import file_facts
    try:
        _size, checksum = file_facts(os.fspath(epub_path))
    except (OSError, TypeError):
        return None
    return checksum.lower() if checksum else None


def recorded_fingerprint(book_id, document, connection=None):
    """Read on the session's own thread. Only pass scalar proof to workers."""
    if not document or not isinstance(document, str):
        return None
    sql = """SELECT text_fingerprint FROM book_format_checksums
             WHERE book=:book AND format='EPUB' AND checksum=:digest
             AND version='koreader' AND text_fingerprint IS NOT NULL LIMIT 1"""
    try:
        if connection is None:
            from sqlalchemy import text
            from .. import calibre_db
            connection, sql = calibre_db.session, text(sql)
        row = connection.execute(sql, dict(book=book_id, digest=document.lower())).fetchone()
        return row[0] if row else None
    except Exception:
        return None  # missing table or read-only pre-migration library


def same_text(path, document, fingerprint=None):
    """Position equivalence only. Never use for ownership or annotations."""
    if not isinstance(document, str) or not document:
        return False
    if file_digest(path) == document.lower():
        return True
    if not fingerprint:
        return False
    from .epub_fingerprint import text_fingerprint
    return text_fingerprint(path) == fingerprint


def _identity(path):
    stat = os.stat(path)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _sha256(path, identity) -> str:
    """SHA-256 of the whole file, cached per file identity."""
    key = (path,) + identity
    with _SHA256_LOCK:
        cached = _SHA256.get(key)
        if cached is not None:
            _SHA256.move_to_end(key)
            return cached
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    value = digest.hexdigest()
    with _SHA256_LOCK:
        _SHA256[key] = value
        while len(_SHA256) > _SHA256_MAX:
            _SHA256.popitem(last=False)
    return value


def web_resume(epub_path, xpointer: str, device_digests: Iterable[str], *, fingerprint=None) -> Optional[dict]:
    """``{"cfi", "epub_sha256"}`` for a KOReader XPointer, or ``None``.

    ``device_digests`` are the partial MD5s the XPointer was reported under;
    one must identify the same spine. The whole-file SHA-256 lets the web
    reader confirm it renders these same bytes (``readerResume.ts``).
    """
    if not is_xpointer(xpointer):
        return None
    from .koreader_xpointer import xpointer_to_cfi
    try:
        path = os.fspath(epub_path)
        before = _identity(path)
        wanted = {d.lower() for d in device_digests if isinstance(d, str) and d}
        if not any(same_text(path, d, fingerprint) for d in wanted):
            return None
        cfi = xpointer_to_cfi(path, xpointer)
        if cfi is None:
            return None
        archive_hash = _sha256(path, before)
        if _identity(path) != before:
            return None  # replaced while we read it
    except (OSError, TypeError):
        return None
    return {"cfi": cfi, "epub_sha256": archive_hash}


def device_xpointer(epub_path, cfi: str, device_digest: str, *, fingerprint=None) -> Optional[str]:
    """The XPointer of a web-reader CFI in the file a device holds, or ``None``.

    The device must address the same spine as the web reader.
    """
    if not isinstance(device_digest, str) or not device_digest:
        return None
    from .koreader_xpointer import cfi_to_xpointer
    try:
        path = os.fspath(epub_path)
        before = _identity(path)
        if not same_text(path, device_digest, fingerprint):
            return None
        xpointer = cfi_to_xpointer(path, cfi)
        if xpointer is None or _identity(path) != before:
            return None
    except (OSError, TypeError):
        return None
    return xpointer


def web_position_for_device(*, user_id, book_id, record, document) -> Optional[str]:
    """The XPointer, in the requesting device's file, of the web reader's place.

    ``record`` is the ``kosync_progress`` row about to be served. It qualifies
    only when the web reader wrote it (a percentage-only row) and stored that
    report's EPUB CFI in the same conditional write. A current private bookmark
    cannot supply or replace it, even at the same percentage. Retain the existing
    fallback to percentage when the local bookmark no longer matches that shared
    CFI (including deletion). Historical rows have no binding and also fall back.
    The XPointer is then derived per request against the
    library EPUB, and only if ``document`` -- the digest the device asked with
    -- addresses that EPUB's spine (``device_xpointer``).
    """
    from .. import calibre_db, ub
    from ..annotations import _book_format_path
    from ..progress_syncing.protocols.kosync import (PERCENTAGE_ONLY_LOCATOR,
                                                     WEB_READER_DEVICE)
    from .parallel import run_blocking

    if (record is None or record.progress != PERCENTAGE_ONLY_LOCATOR
            or record.device != WEB_READER_DEVICE or record.percentage is None):
        return None
    cfi = getattr(record, "web_cfi", None)
    if not cfi:
        return None
    saved_cfi = ub.session.query(ub.Bookmark.bookmark_key).filter(
        ub.Bookmark.user_id == int(user_id),
        ub.Bookmark.book_id == int(book_id),
        ub.Bookmark.format == "epub",
    ).scalar()
    if saved_cfi != cfi:
        return None
    book = calibre_db.get_book(int(book_id))
    epub_path = _book_format_path(book, "EPUB") if book is not None else None
    if not epub_path:
        return None
    proof = recorded_fingerprint(book_id, document)
    return run_blocking(lambda: device_xpointer(epub_path, cfi, document, fingerprint=proof))


def kobo_device_xpointer(epub_path, kepub_path, source: str, span_id: str,
                         device_digest: str, *, fingerprint=None) -> Optional[str]:
    """The XPointer, in the file a KOReader device holds, of a Kobo span.

    ``kepub_path`` is the KEPUB the Kobo holds and ``source``/``span_id`` its
    ``Location``; the span reaches ``epub_path`` through the text the two
    books share (``kepub_alignment``), and only if ``device_digest`` addresses
    the same spine as ``epub_path``.
    """
    if not isinstance(device_digest, str) or not device_digest:
        return None
    from .kepub_alignment import span_to_xpointer
    try:
        path, kepub = os.fspath(epub_path), os.fspath(kepub_path)
        before = (_identity(path), _identity(kepub))
        if not same_text(path, device_digest, fingerprint):
            return None
        xpointer = span_to_xpointer(path, kepub, source, span_id)
        if xpointer is None or (_identity(path), _identity(kepub)) != before:
            return None
    except (OSError, TypeError):
        return None
    return xpointer


def kobo_span_percent(epub_path, kepub_path, source: str, span_id: str) -> Optional[float]:
    """CrossPoint's percentage (0-100) of a Kobo span, or ``None``.

    Computed on ``epub_path`` (``kepub_alignment.span_book_percent``), and
    only if neither file changed while it was read.
    """
    from .kepub_alignment import span_book_percent
    try:
        path, kepub = os.fspath(epub_path), os.fspath(kepub_path)
        before = (_identity(path), _identity(kepub))
        percent = span_book_percent(path, kepub, source, span_id)
        if percent is None or (_identity(path), _identity(kepub)) != before:
            return None
    except (OSError, TypeError):
        return None
    return percent


def kobo_share_percent(*, book_id, device_id, location) -> Optional[float]:
    """The percentage CrossPoint would show at a Kobo's reported place, or ``None``.

    A Kobo reports a whole percentage, measured on its own KEPUB. The span
    in ``location`` gives a finer one, measured as CrossPoint measures the
    library EPUB, so the two readers compare and show like values. Only when
    device ``device_id`` holds the library KEPUB as it is now
    (``_holds_library_kepub``), so the span is this file's.
    """
    from .. import calibre_db
    from ..annotations import _book_format_path
    from .parallel import run_blocking

    if (device_id is None or not isinstance(location, dict)
            or location.get("Type") != "KoboSpan"):
        return None
    source, span_id = location.get("Source"), location.get("Value")
    if not source or not span_id:
        return None
    book = calibre_db.get_book(int(book_id))
    if book is None:
        return None
    epub_path = _book_format_path(book, "EPUB")
    kepub_path = _book_format_path(book, "KEPUB")
    if not epub_path or not kepub_path:
        return None
    if not _holds_library_kepub([device_id], book_id, kepub_path):
        return None
    return run_blocking(lambda: kobo_span_percent(epub_path, kepub_path, source, span_id))


def _holds_library_kepub(device_ids, book_id, kepub_path) -> bool:
    """True when one of the Kobos downloaded the book as a KEPUB no earlier
    than the library KEPUB was last written, so its span ids are this file's."""
    from .. import ub
    try:
        written = datetime.fromtimestamp(os.stat(kepub_path).st_mtime, timezone.utc)
    except OSError:
        return False
    downloads = ub.session.query(ub.KoboDeviceBookDownload.downloaded_at).filter(
        ub.KoboDeviceBookDownload.device_id.in_(device_ids),
        ub.KoboDeviceBookDownload.book_id == int(book_id),
        func.lower(ub.KoboDeviceBookDownload.book_format) == "kepub",
    ).all()
    return any(_utc(at) >= written for (at,) in downloads if at is not None)


def kobo_position_for_device(*, user_id, book_id, record, document) -> Optional[str]:
    """The XPointer, in the requesting device's file, of a Kobo's place.

    ``record`` is the ``kosync_progress`` row about to be served. It
    qualifies only when a Kobo wrote it (a percentage-only row) and the span
    behind it is known for certain:

    * the user's Kobo bookmark is a ``KoboSpan``, and it is the latest
      report of one of the user's Kobos (that device's journal row holds the
      same location and percentage), so the span is the place the row was
      made from, not a place the server re-placed since (a re-anchored book
      arms a latch and moves the bookmark away from the device's own report);
    * that Kobo downloaded the book as a KEPUB no earlier than the library
      KEPUB was last written, so the span ids it reports are this file's;
    * the row holds the bookmark's own percentage, or the CrossPoint
      percentage of the bookmark's span (``kobo_share_percent`` wrote it
      from that span, and the same files give the same value).

    The XPointer is then derived per request, and only if ``document`` -- the
    digest the device asked with -- is the library EPUB's
    (``kobo_device_xpointer``).
    """
    from .. import calibre_db, ub
    from ..annotations import _book_format_path
    from ..progress_syncing.protocols.kosync import PERCENTAGE_ONLY_LOCATOR
    from .parallel import run_blocking

    if (record is None or record.progress != PERCENTAGE_ONLY_LOCATOR
            or record.device != KOBO_DEVICE or record.percentage is None):
        return None
    bookmark = ub.session.query(ub.KoboBookmark).join(
        ub.KoboReadingState,
        ub.KoboReadingState.id == ub.KoboBookmark.kobo_reading_state_id,
    ).filter(
        ub.KoboReadingState.user_id == int(user_id),
        ub.KoboReadingState.book_id == int(book_id),
    ).first()
    if (bookmark is None or bookmark.location_type != "KoboSpan"
            or not bookmark.location_source or not bookmark.location_value
            or bookmark.progress_percent is None):
        return None
    reporters = [device_id for (device_id,) in ub.session.query(
        ub.DeviceReadingPosition.device_id,
    ).join(
        ub.Device, ub.Device.id == ub.DeviceReadingPosition.device_id,
    ).filter(
        ub.Device.user_id == int(user_id),
        ub.Device.kind == "kobo",
        ub.DeviceReadingPosition.book_id == int(book_id),
        ub.DeviceReadingPosition.location_type == bookmark.location_type,
        ub.DeviceReadingPosition.location_source == bookmark.location_source,
        ub.DeviceReadingPosition.location_value == bookmark.location_value,
        ub.DeviceReadingPosition.progress_percent == bookmark.progress_percent,
    )]
    if not reporters:
        return None
    book = calibre_db.get_book(int(book_id))
    if book is None:
        return None
    epub_path = _book_format_path(book, "EPUB")
    kepub_path = _book_format_path(book, "KEPUB")
    if not epub_path or not kepub_path:
        return None
    if not _holds_library_kepub(reporters, book_id, kepub_path):
        return None
    source, span_id = bookmark.location_source, bookmark.location_value
    shared, own = record.percentage, bookmark.progress_percent

    proof = recorded_fingerprint(book_id, document)

    def place():
        if shared != own and shared != kobo_span_percent(epub_path, kepub_path, source, span_id):
            return None
        return kobo_device_xpointer(epub_path, kepub_path, source, span_id, document, fingerprint=proof)

    return run_blocking(place)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def journal_report(session, *, device_id, book_id, document, progress, percentage,
                   observed_at, named_as=None) -> None:
    """Record a KOReader progress report in the per-device journal.

    The caller commits. ``document`` is the digest the device sent, kept as
    the report's ``location_source`` so a later reader can tell which file the
    XPointer addresses. ``named_as`` is the document it asked with, when that
    was a file name.
    """
    from .device_reading_position import stage_position
    stage_position(
        device_id=device_id,
        book_id=book_id,
        progress_percent=percentage,
        location_source=document,
        # A percentage-only report (no ``progress``) names no place at all.
        location_type=(KOREADER_LOCATION_TYPE if is_xpointer(progress)
                       else None if progress is None else "koreader_page"),
        location_value=progress,
        location_document=named_as,
        client_modified_at=observed_at,
        session=session,
    )
