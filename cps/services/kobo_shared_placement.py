# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Move a highlight between a Kobo's positions and the other readers' (#3310).

A Kobo names ``kobo.N.M`` spans of its KEPUB; KOReader and the web reader name
places in their own file. The common ground is the chapter and the count of
non-whitespace characters before a point, plus the highlighted words, which must
be what is found there. Anything else is ``None``: never drawn on other words.
"""

import os
from functools import lru_cache

from cps import logger
from cps.services import kobo_annotation_reanchor as kepub

log = logger.create()


@lru_cache(maxsize=2)
def _index(path, _mtime_ns, _size):
    return kepub.KepubIndex(path)


def _kepub_index(path):
    stat = os.stat(path)
    return _index(path, stat.st_mtime_ns, stat.st_size)


def _solid(text):
    return "".join(text.split())


def _book(book_id):
    from cps import calibre_db
    return calibre_db.get_book(book_id)


class Placer:
    """Places highlights of one book in the KEPUB its Kobos hold."""

    def __init__(self, book_id):
        self.book = _book(book_id)
        self.index = None
        path = kepub._kepub_path(self.book) if self.book is not None else None
        if path and os.path.isfile(path):
            try:
                self.index = _kepub_index(path)
            except Exception:
                log.warning("Could not read the KEPUB of book %s to place shared "
                            "highlights", book_id, exc_info=True)

    def holds(self, row):
        """Whether another Kobo's own position is on the same words in this file."""
        if self.index is None:
            return True  # no KEPUB here, so nothing was converted again since
        try:
            name, start = _kobo_start(self.index, row)
            chapter = self.index.chapters.get(name)
            return start is not None and any(
                hit == start for hit, _end in chapter.find(kepub.normalize(row.highlighted_text)))
        except Exception:
            log.warning("Could not check the place of shared highlight %s",
                        row.annotation_id, exc_info=True)
            return False

    def place(self, row):
        """Kobo location columns for ``row``, or ``None``."""
        if self.index is None or not self.index.order:
            return None
        try:
            hit = self._at_its_place(row) or self._only_match(row)
        except Exception:
            log.warning("Could not place shared highlight %s for a Kobo",
                        row.annotation_id, exc_info=True)
            return None
        if hit is None:
            log.info("Shared highlight %s has no place in the Kobo's copy of book %s",
                     row.annotation_id, row.book_id)
            return None
        name, start, end = hit
        chapter = self.index.chapters[name]
        first, last = chapter.locate(start), chapter.locate(end, end=True)
        if first is None or last is None:
            return None
        return {
            "content_id": "{}!!{}".format(self.book.uuid, name),
            "start_container_path": kepub._escape_span_id(first[0]), "start_offset": first[1],
            "end_container_path": kepub._escape_span_id(last[0]), "end_offset": last[1],
            "chapter_progress": start / len(chapter.text),
            "context_string": chapter.text[max(0, start - 60):end + 60],
        }

    def _at_its_place(self, row):
        span = self._solid_span(row)
        if span is None or span[0] not in self.index.chapters:
            return None
        chapter = self.index.chapters[span[0]]
        needle = kepub.normalize(row.highlighted_text)
        near = [(abs(len(_solid(chapter.text[:start])) - span[1]), start, end)
                for start, end in chapter.find(needle)]
        # Two parsers may count a chapter a few characters apart; a repeat of the
        # words further away than that is another passage.
        near = sorted(hit for hit in near if hit[0] <= 32)
        return (span[0], *near[0][1:]) if near else None

    def _solid_span(self, row):
        from cps.annotations import _book_format_path, _cfi_source_path
        from cps.services import koreader_xpointer as kx
        words = kepub.normalize(row.highlighted_text)
        if row.start_xpointer and row.end_xpointer:
            for book_format in ("EPUB", "KEPUB"):
                path = _book_format_path(self.book, book_format)
                if path and kepub.normalize(kx.passage_between(
                        path, row.start_xpointer, row.end_xpointer)) == words:
                    return kx.solid_span_of_xpointers(path, row.start_xpointer, row.end_xpointer)
        if row.cfi_range:
            path = _cfi_source_path(row, self.book)
            pair = path and kx.derive_xpointers(path, row.cfi_range, row.highlighted_text)
            if pair:
                return kx.solid_span_of_xpointers(path, *pair)
        return None

    def _only_match(self, row):
        needle = kepub.normalize(row.highlighted_text)
        if len(needle) < 4:
            return None
        hits = []
        for name in self.index.order:
            hits += [(name, start, end) for start, end in self.index.chapters[name].find(needle)]
            if len(hits) > 1:
                return None
        return hits[0] if hits else None


def _kobo_start(index, row):
    """``(chapter name, position in its text)`` of a Kobo's highlight, or Nones."""
    name = (row.content_id or "").partition("!!")[2].split("#", 1)[0]
    span = (row.start_container_path or "").replace("span#", "").replace("\\.", ".")
    chapter = index.chapters.get(name)
    for span_id, start, _end in chapter.spans if chapter is not None else ():
        if span_id == span:
            return name, start + (row.start_offset or 0)
    return name, None


def koreader_range(row, book, device_path):
    """``(start, end)`` XPointers in ``device_path`` for a Kobo's highlight, or ``None``."""
    from cps.services import text_anchor
    path = kepub._kepub_path(book)
    if not path or not os.path.isfile(path):
        return None
    index = _kepub_index(path)
    name, start = _kobo_start(index, row)
    if start is None:
        return None
    before = len(_solid(index.chapters[name].text[:start]))
    found = text_anchor.place_near_solid_index(device_path, name, before, row.highlighted_text)
    return found[:2] if found else None
