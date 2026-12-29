# SPDX-License-Identifier: GPL-3.0-or-later
"""Highlights in the order of the book, and how far into it each one is (#3438).

A row says where it is in the vocabulary of whatever made it: a CFI from the
browser, a chapter file and a share of that chapter from a Kobo, an XPointer
from KOReader, a page in a PDF or comic. What they share is the chapter's place
in the book, so rows are put in chapter order first and compared inside it.
"""
from functools import lru_cache
from pathlib import Path
import os
import re
import zipfile

from .. import logger

log = logger.create()

_NUMBER = re.compile(r"\d+")
_FRAGMENT = re.compile(r"DocFragment(?:\[(\d+)\])?")


def _cfi_place(cfi):
    """(chapter, steps inside it) of a CFI's start, or None."""
    if not cfi or not cfi.startswith("epubcfi(") or "!" not in cfi:
        return None
    parts = re.sub(r"\[[^\]]*\]", "", cfi[8:].rstrip(")")).split(",")
    package, _, inside = (parts[0] + (parts[1] if len(parts) > 1 else "")).partition("!")
    steps = _NUMBER.findall(package)
    if len(steps) < 2:
        return None
    return int(steps[1]) // 2 - 1, tuple(int(step) for step in _NUMBER.findall(inside))


def _xpointer_place(xpointer):
    match = _FRAGMENT.search(xpointer or "")
    if not match:
        return None
    return int(match[1] or 1) - 1, tuple(int(step) for step in _NUMBER.findall(xpointer[match.end():]))


@lru_cache(maxsize=256)
def _chapters(path, _mtime):
    """The chapter files in reading order, and where each starts and ends (0-1)."""
    from .kobo_position import parse_spine
    spine = parse_spine(Path(path))
    with zipfile.ZipFile(path) as book:
        sizes = {entry.filename: entry.file_size for entry in book.infolist()}
    lengths = [sizes.get(name, 0) for name in spine]
    total, start, spans = sum(lengths) or 1, 0, []
    for length in lengths:
        spans.append((start / total, (start + length) / total))
        start += length
    return spine, spans


class ReadingOrder:
    """One book's order. ``find_file`` gives its EPUB, and is only asked when a row needs it."""

    def __init__(self, find_file):
        self._find_file, self._loaded = find_file, None

    def _book(self):
        if self._loaded is None:
            self._loaded = ([], [])
            path = self._find_file()
            if path:
                try:
                    self._loaded = _chapters(path, os.stat(path).st_mtime_ns)
                except Exception as error:      # a damaged file still has its highlights
                    log.debug("No chapter order for %s: %s", path, error)
        return self._loaded

    def _place(self, row):
        """(chapter, steps or None), or None when the chapter is unknown."""
        place = _cfi_place(getattr(row, "cfi_range", None)) or _xpointer_place(getattr(row, "start_xpointer", None))
        if place:
            return place
        content_id = getattr(row, "content_id", None) or ""
        if "!!" in content_id:
            from .kobo_position import _resolve_spine_index
            chapter = _resolve_spine_index(self._book()[0], content_id.split("!!", 1)[1])
            if chapter is not None:
                return chapter, None
        return None

    def sort(self, rows):
        """Notes about the whole book, then everything by place, then what has none."""
        keyed, precise = [], {}
        for row in rows:
            page = row.pdf_page if row.pdf_page is not None else row.comic_page
            place = (page, ()) if page is not None else self._place(row)
            if place:
                precise[place[0]] = precise.get(place[0], True) and bool(place[1])
            keyed.append((row, place))

        def key(item):
            row, place = item
            created = row.created_at.timestamp() if row.created_at else float("inf")
            progress = row.chapter_progress if row.chapter_progress is not None else 2.0
            if place is None:
                whole_book = getattr(row, "position_type", None) == "unanchored"
                return (0 if whole_book else 2, 0, (), progress, created, row.annotation_id)
            # Steps only compare with steps; a chapter with one Kobo row goes by share.
            steps = place[1] if precise[place[0]] else ()
            return (1, place[0], steps, progress, created, row.annotation_id)
        return [row for row, _place in sorted(keyed, key=key)]

    def percent(self, row):
        """How far into the book a row is (0-100), or None when that isn't known."""
        if row.pdf_page is not None or row.comic_page is not None or row.chapter_progress is None:
            return None
        place, spans = self._place(row), self._book()[1]
        if not place or not 0 <= place[0] < len(spans):
            return None
        start, end = spans[place[0]]
        return round(100 * (start + (end - start) * min(max(row.chapter_progress, 0), 1)))
