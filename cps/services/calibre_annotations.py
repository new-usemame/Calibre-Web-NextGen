# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Highlights made in Calibre's own e-book viewer, read from the library (#2808).

Calibre keeps them in the ``annotations`` table of the library's own
``metadata.db``, so a library that came from Calibre already holds them. Each
row belongs to a reader: ``local``/``viewer`` is the viewer on a computer, and
``web``/<user name> a user of Calibre's content server. Those are not accounts
here, so an admin imports one reader's highlights into their own account.

A highlight names its place with a CFI inside one spine file. It is placed in
the library EPUB by its words, because the viewer may have shown another format
of the book; the CFI says which place is meant when the words repeat.

Only reads ``metadata.db``. Safe to repeat: see ``import_highlights``.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import NamedTuple, Optional

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .. import logger, ub
from . import koreader_xpointer as kx
from . import text_anchor
from .annotation_colors import to_storage_color
from .parallel import run_blocking

log = logger.create()

SOURCE = "calibre"
COUNTS = ("imported", "updated", "skipped_existing", "skipped_newer_server",
          "skipped_hidden", "skipped_orphan", "skipped_empty", "unplaced",
          "failed", "total_seen")

# A highlight removed in Calibre keeps its row, marked ``removed``.
_LIVE = ("annot_type = 'highlight' AND CASE WHEN json_valid(annot_data) "
         "THEN json_extract(annot_data, '$.removed') IS NULL ELSE 0 END")


class Highlight(NamedTuple):
    annotation_id: str
    text: str
    note: Optional[str]
    color: Optional[str]
    modified_at: Optional[datetime]
    member: Optional[str]
    start_cfi: Optional[str]


def readers(session) -> list:
    """Who has highlights in this library, most first. Empty when the library
    has no such table (one no recent Calibre has opened) or can't be read."""
    try:
        rows = session.execute(text(
            "SELECT user_type, user, count(*), count(DISTINCT book) FROM annotations "
            "WHERE " + _LIVE + " GROUP BY user_type, user ORDER BY count(*) DESC, user")).all()
    except SQLAlchemyError as error:
        log.info("No Calibre highlights to offer: %s", error)
        session.rollback()
        return []
    return [{"user_type": kind, "user": name, "highlights": count, "books": books}
            for kind, name, count, books in rows]


def _string(value) -> Optional[str]:
    return value if isinstance(value, str) and value.strip() else None


def _color(style) -> Optional[str]:
    """Calibre's colour name, or a custom colour's hex. An underline or
    strike-through has no colour, which stays unknown."""
    if not isinstance(style, dict) or style.get("kind") != "color":
        return None
    return to_storage_color(_string(style.get("which") or style.get("light")
                                    or style.get("background-color")))


def parse(book_id, annot_id, seconds, data) -> Highlight:
    raw = json.loads(data)
    try:
        modified = datetime.fromtimestamp(float(seconds), timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError, OSError):
        modified = None
    return Highlight(
        # Calibre's id is unique only within a book, and other code here
        # expects ids shaped like the web reader's. Always the same for one
        # highlight, so importing again finds it.
        annotation_id=str(uuid.uuid5(uuid.NAMESPACE_URL, "calibre:%s:%s" % (book_id, annot_id))),
        text=_string(raw.get("highlighted_text")) or "",
        note=_string(raw.get("notes")),
        color=_color(raw.get("style")),
        modified_at=modified,
        member=_string(raw.get("spine_name")),
        start_cfi=_string(raw.get("start_cfi")),
    )


def place(epub_path, highlight: Highlight):
    """``(start, end, passage)`` of the highlight in the library EPUB, or None."""
    if highlight.member and highlight.start_cfi:
        index = kx.solid_index_of_document_cfi(epub_path, highlight.member, highlight.start_cfi)
        # Exactly there when the viewer showed this same file; a little apart
        # when the book's text was polished since.
        for slack in (0, 32) if index is not None else ():
            found = text_anchor.place_near_solid_index(
                epub_path, highlight.member, index, highlight.text, slack)
            if found:
                return found
    if highlight.member:
        found = text_anchor.place_once_in_member(epub_path, highlight.member, highlight.text)
        if found:
            return found
    quote = text_anchor.parse_quote({"exact": highlight.text})
    found = text_anchor.place_quote(epub_path, quote) if quote else None
    return found[:3] if found else None


def _place_all(epub_path, highlights) -> dict:
    found = {}
    for highlight in highlights:
        try:
            found[highlight.annotation_id] = place(epub_path, highlight)
        except Exception:
            log.warning("Could not place a highlight in %s", epub_path, exc_info=True)
    return found


def _set_place(row, highlight, found):
    """Returns whether the row got a place it did not have."""
    if found:
        row.position_type = "koreader_xpointer"
        row.start_xpointer, row.end_xpointer, row.highlighted_text = found
        row.text_quote = None
        return True
    row.position_type = "text_quote"
    row.highlighted_text = highlight.text
    quote = text_anchor.parse_quote({"exact": highlight.text[:text_anchor.MAX_QUOTE_CHARS]})
    row.text_quote = json.dumps(quote, ensure_ascii=False, sort_keys=True) if quote else None
    return False


def _merge(row, highlight, found, now) -> str:
    """Bring one earlier imported row up to date; returns the count it adds to."""
    from ..annotations import _device_edit_is_newer
    if row.hidden:
        return "skipped_hidden"
    same = (row.note_text or None, row.highlight_color) == (highlight.note, highlight.color)
    newer = not same and _device_edit_is_newer(highlight.modified_at, row)
    # Not found the last time, for example because the book had no EPUB yet.
    placed = (row.position_type == "text_quote" and bool(found)
              and _set_place(row, highlight, found))
    if newer:
        row.note_text, row.highlight_color = highlight.note, highlight.color
        row.client_modified_at = highlight.modified_at
    if newer or placed:
        row.server_modified_at = now
        row.content_revision = (row.content_revision or 1) + 1
        return "updated"
    return "skipped_existing" if same else "skipped_newer_server"


def import_book(book, highlights, *, source=SOURCE, user_id, epub_path, session, commit) -> dict:
    counts = dict.fromkeys(COUNTS, 0)
    highlights = [h for h in highlights if text_anchor.fold(h.text) or h.note]
    existing = {row.annotation_id: row for row in session.query(ub.Annotation).filter(
        ub.Annotation.user_id == user_id, ub.Annotation.book_id == book.id,
        ub.Annotation.source == source)}
    wanted = [h for h in highlights if h.annotation_id not in existing
              or existing[h.annotation_id].position_type == "text_quote"]
    # Reading the book's text is file work; keep it off the request greenlet.
    found = run_blocking(lambda: _place_all(epub_path, wanted)) if epub_path and wanted else {}
    now = datetime.now(timezone.utc)
    for highlight in highlights:
        at = found.get(highlight.annotation_id)
        row = existing.get(highlight.annotation_id)
        if row is not None:
            counts[_merge(row, highlight, at, now)] += 1
            continue
        row = ub.Annotation(
            user_id=user_id, book_id=book.id, annotation_id=highlight.annotation_id,
            source=source, annotation_type="highlight", hidden=False,
            note_text=highlight.note, highlight_color=highlight.color,
            # Calibre keeps one time, that of the last change.
            created_at=highlight.modified_at or now,
            client_modified_at=highlight.modified_at, server_modified_at=now)
        if not _set_place(row, highlight, at):
            counts["unplaced"] += 1
        session.add(row)
        counts["imported"] += 1
    from ..annotations import _commit_required
    try:
        _commit_required(commit)
    except Exception:
        log.error("Importing %s highlights of book %s failed", source, book.id, exc_info=True)
        session.rollback()
        counts["failed"] = counts["imported"] + counts["updated"]
        counts["imported"] = counts["updated"] = counts["unplaced"] = 0
    return counts


def import_highlights(*, library, user_type, user, user_id, book_lookup, epub_lookup,
                      session, commit, after=0, seconds=8.0) -> dict:
    """Copy one Calibre reader's highlights into account ``user_id``.

    Works through the books in id order from ``after`` and stops after about
    ``seconds``: placing highlights reads every book's text, and a reverse
    proxy gives up on a long request. The answer's ``next_after`` is where to
    go on, or None when done.

    Importing again adds only what is new. A note or colour changed in Calibre
    since replaces the one here, unless it was changed here later; a highlight
    deleted here stays deleted.
    """
    who = {"kind": user_type, "name": user}
    where = " FROM annotations WHERE user_type = :kind AND user = :name AND " + _LIVE
    book_ids = [row[0] for row in library.execute(
        text("SELECT DISTINCT book" + where + " AND book > :after ORDER BY book"),
        {**who, "after": after})]
    totals = dict.fromkeys(COUNTS, 0)
    started, done = time.monotonic(), 0
    for book_id in book_ids:
        if done and time.monotonic() - started > seconds:
            break
        rows = library.execute(
            text("SELECT annot_id, timestamp, annot_data" + where + " AND book = :book ORDER BY id"),
            {**who, "book": book_id}).all()
        # The same highlight can be stored for two formats of one book.
        highlights = list({h.annotation_id: h for h in (
            parse(book_id, *row) for row in rows)}.values())
        totals["total_seen"] += len(highlights)
        book = book_lookup(book_id)
        if book is None:
            totals["skipped_orphan"] += len(highlights)
        else:
            counts = import_book(book, highlights, user_id=user_id,
                                  epub_path=epub_lookup(book), session=session, commit=commit)
            for name, count in counts.items():
                totals[name] += count
            totals["skipped_empty"] += len(highlights) - sum(
                counts[name] for name in COUNTS if name not in ("unplaced", "skipped_empty", "total_seen"))
        done, after = done + 1, book_id
    return {**totals, "next_after": after if done < len(book_ids) else None,
            "books_left": len(book_ids) - done}
