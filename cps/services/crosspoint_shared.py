# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Highlights from a person's other devices, on a CrossPoint reader (#3494).

With ``Share my highlights`` ticked for the reader and the device that made them
(``highlight_sharing``), its clipping pull also serves the highlights of the
other. Like any clipping each has a ``CrossPointClipping`` row, which here holds
where the highlight is in the library EPUB: the spine item and the count of text
characters before it. Both firmwares, CrossPoint 2.1 and CrossInk 2.1, draw a
clipping by those two and ignore the page and word fields of another layout;
CrossInk uses ``start_page`` of ``pages`` to find the page in the chapter.

A highlight is only given to a reader whose file holds the same text, and only
when its words are found at the place computed for it. ``given_to`` names the
readers that got one: they, and no others, are told when it goes away, because
the firmware fetches every item, a removal too, with a request of its own.
"""

import os
import posixpath
import threading
import time
import zipfile
from collections import OrderedDict
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import unquote

from sqlalchemy import and_, false, or_

from .. import logger, ub
from . import highlight_sharing

log = logger.create()

SOURCE = "crosspoint"
# The firmware keeps 256 clippings of a book and fails every sync beyond that.
# What is left is for highlights still to be made on the reader.
MOST = 160
# Placing takes time the first time; the rest waits for the reader's next request.
_SECONDS = 4
_PAGES = 1001           # a place in the chapter, in thousandths
# CrossInk looks for the highlight on the page this leads to, then on those around
# it, nearest first: from a page or so too early it meets the beginning first.
_EARLY = 800
_MAX_TEXT_BYTES = 4096

_unplaced = OrderedDict()       # (annotation id, file) -> the revision that had no place
_lock = threading.Lock()


def shares(device) -> bool:
    return device is not None and bool(device.share_highlights)


def shared(device, session):
    """SQL condition for the highlights of other devices this reader may have."""
    if not shares(device):
        return false()
    return and_(highlight_sharing.shared_rows(device, session),
                or_(ub.Annotation.origin_device_id.is_(None),
                    ub.Annotation.origin_device_id != device.id),
                # Another CrossPoint reader's offsets count in its own file: only
                # when its words were found there in the library EPUB too.
                or_(ub.Annotation.source != SOURCE, ub.Annotation.start_xpointer.isnot(None)))


def given(device):
    return ub.CrossPointClipping.given_to.contains(",%d," % device.id)


def concerns(session, device, book_id) -> bool:
    """Whether this reader shares, or still has something from when it did."""
    return shares(device) or session.query(ub.CrossPointClipping.id).join(
        ub.CrossPointClipping.annotation).filter(
        ub.Annotation.user_id == device.user_id, ub.Annotation.book_id == book_id, given(device)).first() is not None


def note_given(sidecar, device) -> bool:
    if ",%d," % device.id in (sidecar.given_to or ""):
        return False
    sidecar.given_to = "%s%d," % (sidecar.given_to or ",", device.id)
    return True


def renew(session, user_id) -> None:
    """New revisions after the sharing choice changed: CrossInk asks only for
    what is newer than it has seen. Does not commit."""
    from ..progress_syncing.protocols.crosspoint_clippings import next_revision
    for sidecar in session.query(ub.CrossPointClipping).filter(
            ub.CrossPointClipping.user_id == user_id,
            ub.CrossPointClipping.deleted.is_(False)).order_by(ub.CrossPointClipping.sync_revision).all():
        sidecar.sync_revision = next_revision(session, user_id)


def same_text(session, device, book_id, document) -> str:
    """The library EPUB's path when the reader's file holds the same text, else ``""``."""
    from .. import calibre_db
    from ..annotations import _book_format_path
    from . import koreader_position
    from .parallel import run_blocking
    book = calibre_db.get_book(book_id)
    path = _book_format_path(book, "EPUB") if book is not None else None
    if not path:
        return ""
    proof = koreader_position.recorded_fingerprint(book_id, document)
    texts = _texts_of_that_name(calibre_db.session, book_id, document)
    own = [tuple(row) for row in session.query(
        ub.CrossPointClipping.spine, ub.CrossPointClipping.start_offset, ub.CrossPointClipping.text)
        .join(ub.CrossPointClipping.annotation).filter(
            ub.Annotation.user_id == device.user_id, ub.Annotation.book_id == book_id,
            ub.Annotation.source == SOURCE, ub.Annotation.origin_device_id == device.id,
            ub.CrossPointClipping.start_offset.isnot(None), ub.CrossPointClipping.deleted.is_(False))
        .order_by(ub.CrossPointClipping.updated_at.desc()).limit(5)] if texts is not None else []
    if run_blocking(lambda: koreader_position.same_text(path, document, proof)
                    or texts is not None and _same_by_name(path, texts, own)):
        return path
    log.info("The CrossPoint reader's file of book %s isn't the library's EPUB, so it gets "
             "no highlights from other devices", book_id)
    return ""


def _texts_of_that_name(connection, book_id, document):
    """The texts the library's EPUBs of this file name have had, or ``None``.

    Both firmwares name a book by its file name unless told otherwise, and that
    says nothing of what is in the file."""
    from sqlalchemy import text
    try:
        rows = connection.execute(text("""
            SELECT book, version, checksum, text_fingerprint FROM book_format_checksums
            WHERE format='EPUB' AND book IN (SELECT book FROM book_format_checksums
                WHERE checksum=:name AND version='koreader_filename' AND format='EPUB')"""),
            {"name": document.lower()}).fetchall()
    except Exception:
        return None     # missing table or read-only library from before the migration
    if not any(row[0] == book_id and row[2] == document.lower() for row in rows):
        return None
    return {row[3] for row in rows if row[1] == "koreader" and row[3]}


def _same_by_name(path, texts, own) -> bool:
    """Whether a file known by name only may be taken for the library's EPUB: the
    words of the reader's own clippings are where it says, or it has none yet and
    the library never had another text of that name."""
    from . import koreader_xpointer as kx, text_anchor
    from .epub_fingerprint import text_fingerprint
    if not own:
        return texts <= {text_fingerprint(path)}
    for spine, offset, words in own:
        found = kx.solid_index_of_visible_offset(path, spine + 1, offset)
        if found and text_anchor.place_near_solid_index(path, *found, words):
            return True
    return False


def prepare(session, *, user_id, book_id, device, document, path, room) -> bool:
    """Find the places of up to ``room`` shared highlights that have none yet.

    Commits what it found. True when some are left for the next request."""
    from .. import calibre_db
    from ..progress_syncing.protocols.crosspoint_clippings import next_revision
    from .parallel import run_blocking
    mine = and_(ub.Annotation.user_id == user_id, ub.Annotation.book_id == book_id,
                ub.Annotation.hidden.isnot(True), shared(device, session))
    # One that was deleted and then came back from the device that made it.
    back = session.query(ub.CrossPointClipping).join(ub.CrossPointClipping.annotation).filter(
        mine, ub.Annotation.source != SOURCE, ub.CrossPointClipping.deleted.is_(True)).all()
    for sidecar in back:
        sidecar.sync_revision, sidecar.deleted = next_revision(session, user_id), False
    if back:
        session.commit()
    if room <= 0:
        return False
    rows = [row for row in session.query(ub.Annotation).outerjoin(
                ub.CrossPointClipping, ub.CrossPointClipping.annotation_id == ub.Annotation.id)
            .filter(mine, ub.CrossPointClipping.id.is_(None), ub.Annotation.source != SOURCE,
                    ub.Annotation.highlighted_text.isnot(None), ub.Annotation.highlighted_text != "")
            .order_by(ub.Annotation.created_at.desc(), ub.Annotation.id.desc())
            if _known_id(row.annotation_id) and _unplaced.get((row.id, path)) != row.content_revision]
    if not rows:
        return False
    book = calibre_db.get_book(book_id)
    for entry in book.data:     # read here: the thread below must not use the database
        entry.format, entry.name

    def place_all():
        until, places = time.monotonic() + _SECONDS, []
        for row in rows:
            if time.monotonic() > until or sum(place is not None for _row, place in places) >= room:
                break
            try:
                places.append((row, _place(row, book, path)))
            except Exception:
                log.warning("Could not place shared highlight %s for a CrossPoint reader",
                            row.annotation_id, exc_info=True)
                places.append((row, None))
        return places
    # Reading the book's text is file work; keep it off the request greenlet.
    places = run_blocking(place_all)
    found = [(row, place) for row, place in places if place is not None]
    with _lock:
        for row, place in places:
            if place is None:
                log.info("Shared highlight %s has no place in the EPUB of book %s", row.annotation_id, book_id)
                _unplaced[(row.id, path)] = row.content_revision
        while len(_unplaced) > 4096:
            _unplaced.popitem(last=False)
    for row, place in found:
        made = row.created_at or datetime.now(timezone.utc)
        if made.tzinfo is None:
            made = made.replace(tzinfo=timezone.utc)
        session.add(ub.CrossPointClipping(
            annotation_id=row.id, user_id=user_id, document=document,
            sync_revision=next_revision(session, user_id),
            start_word=0, end_word=0, pages=_PAGES, para=None, layout_signature=0,
            created_epoch=max(0, int(made.timestamp())), deleted=False,
            updated_at=datetime.now(timezone.utc), **place))
    if found:
        session.commit()
    return len(places) < len(rows) and len(found) < room


def _known_id(clip_id) -> bool:
    """Whether the firmware accepts this id."""
    return bool(clip_id) and len(clip_id) <= 64 and all("!" <= char <= "~" for char in clip_id)


def _place(row, book, path):
    """The fields of ``row``'s clipping that say where it is, or ``None``."""
    from ..annotations import _cfi_source_path
    from . import koreader_xpointer as kx
    from .kobo_annotation_reanchor import normalize
    from .kobo_shared_placement import koreader_range
    if row.start_xpointer and row.end_xpointer:
        pair = (row.start_xpointer, row.end_xpointer)
    elif row.cfi_range and _cfi_source_path(row, book) == path:
        pair = kx.derive_xpointers(path, row.cfi_range, row.highlighted_text)
    else:
        pair = koreader_range(row, book, path) if row.source == "kobo" else None
    # An anchor from another copy of the book must not mark other words.
    if not pair or normalize(kx.passage_between(path, *pair) or "") != normalize(row.highlighted_text):
        return None
    span = kx.solid_span_of_xpointers(path, *pair)
    found = kx.visible_offsets_of_solid_span(path, *span) if span else None
    if found is None:
        return None
    spine, start, end, length, anchors = found
    text = _cut(" ".join(row.highlighted_text.split()), _MAX_TEXT_BYTES)
    title = ""
    for anchor, name in _contents(path, _mtime(path)).get(span[0], ()):
        if anchors.get(anchor, 0) <= start:
            title = name
    at = lambda offset: min(_PAGES - 1, round(offset / max(1, length) * (_PAGES - 1)))
    return {"spine": spine, "start_offset": start, "end_offset": end, "text": text,
            "start_page": at(max(0, start - _EARLY)), "end_page": at(end), "words": min(0xFFFF, max(1, len(text.split()))),
            "chapter": _cut(title, 64)} if text else None


def _cut(text, size):
    return text.replace("\x00", "").encode("utf-8", "ignore")[:size].decode("utf-8", "ignore")


def _mtime(path):
    return os.stat(path).st_mtime_ns


@lru_cache(maxsize=8)
def _contents(path, _mtime_ns):
    """Zip member of each spine item -> the ``(anchor, title)`` the book's contents
    have in it, in order; one without any has the last title before it."""
    from . import koreader_xpointer as kx
    titles = {}
    try:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                base = name.rsplit("/", 1)[-1].lower()
                if not (base.endswith(".ncx") or base.endswith((".xhtml", ".html", ".htm")) and (
                        "nav" in base or "toc" in base)) or archive.getinfo(name).file_size > 4 * 1024 * 1024:
                    continue
                try:
                    root = kx._xml(archive.read(name))
                except Exception:
                    continue
                entries = [(point.xpath("string(*[local-name()='navLabel'])"),
                            point.xpath("string(*[local-name()='content']/@src)"))
                           for point in root.xpath("//*[local-name()='navPoint']")]
                entries += [(link.xpath("string()"), link.get("href") or "") for link in root.xpath(
                    "//*[local-name()='nav'][@*[local-name()='type']='toc']//*[local-name()='a']")]
                for title, target in entries:
                    file, _, anchor = target.partition("#")
                    member = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(file)))
                    if title.strip():
                        titles.setdefault(member, []).append((unquote(anchor), " ".join(title.split())))
                if entries:
                    break
    except (OSError, zipfile.BadZipFile):
        return {}
    contents, last = {}, []
    for member, _text in kx.spine_solid_texts(path) or ():
        contents[member] = last + titles.get(member, [])
        last = [("", contents[member][-1][1])] if contents[member] else []
    return contents
