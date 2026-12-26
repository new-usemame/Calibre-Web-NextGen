# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Highlights and notes from a Kindle's ``My Clippings.txt`` (#883).

KOReader and CrossPoint readers write the same file. One entry is

    The Hobbit (J. R. R. Tolkien)
    - Your Highlight on page 12 | Location 180-182 | Added on Monday, March 3, 2014 9:12:34 AM

    the words
    ==========

The second line is in the language of the device. Read from it are only numbers,
the month, and whether it is a note; an entry without words is a bookmark. A
Kindle only ever adds to the file: a highlight made longer is there twice, and a
note stands apart from its passage, at the same location.

The file doesn't say which book here is meant. Title and author decide, and when
they leave a doubt, whether the words are in the book.
"""

from __future__ import annotations

import functools
import re
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import NamedTuple, Optional

from babel.dates import get_month_names

from .. import ub
from . import calibre_annotations, text_anchor
from .parallel import run_blocking

SOURCE = "clippings"
MAX_BYTES = 30 * 1024 * 1024

_NOTE = re.compile(r"\b(?:note|notiz|nota|notitie|заметка)\b|メモ|笔记|筆記|备注|備註", re.IGNORECASE)
_RANGE = re.compile(r"(\d+)(?:\s*(?:-|–|t/m)\s*(\d+))?")
_LIMIT = re.compile(r"\s*<[^<>]*(?:limit|limite|límite|лимит|限制|上限)[^<>]*>\s*$", re.IGNORECASE)


class Clip(NamedTuple):
    title: str
    author: str
    note: bool
    start: int
    end: int
    added: Optional[datetime]
    text: str


class Book(NamedTuple):
    id: int
    title: str
    author_sort: str


def parse(raw: bytes) -> list:
    """Every highlight and note in the file, as they stand there."""
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    clips = []
    for block in re.split(r"(?m)^={10}[ \t\r]*$", raw.decode(encoding, "replace").replace("\0", "")):
        lines = block.replace("\ufeff", "").strip().splitlines()
        if len(lines) < 2 or lines[1].lstrip()[:1] not in ("-", "–"):
            continue
        where, _bar, when = lines[1].rpartition("|")
        if not where:      # nothing but the date after the dash, or no date at all
            where, when = lines[1], ""
        numbers = _RANGE.findall(where)
        start = int(numbers[-1][0]) if numbers else 0
        end = numbers[-1][1] if numbers else ""
        if end and int(end) < start:            # "2153-55", as the first Kindles wrote it
            end = str(start)[:-len(end)] + end
        title, author = _heading(lines[0])
        text = "\n".join(lines[2:]).strip()
        clips.append(Clip(title, author, bool(_NOTE.search(where)), start, max(int(end or 0), start),
                          _date(when), text))
    return clips


def _heading(line: str) -> tuple:
    """``Title (Author)``; the author can hold brackets, and so can the title."""
    line = line.strip()
    if line.endswith(")"):
        depth = 0
        for at in range(len(line) - 1, 0, -1):
            depth += {")": 1, "(": -1}.get(line[at], 0)
            if depth == 0:
                return line[:at].strip(), line[at + 1:-1].strip()
    return line, ""


@functools.lru_cache(maxsize=1)
def _months() -> dict:
    names = {}
    for language in ("en", "de", "fr", "es", "it", "nl", "pt", "ru"):
        for context in ("format", "stand-alone"):
            names.update({name.lower(): month for month, name in
                          get_month_names("wide", context, language).items()})
    return names


def _date(text: str) -> Optional[datetime]:
    """When it was added, by the Kindle's own clock. None when it can't be told."""
    clock = re.search(r"(\d{1,2}):(\d\d)(?::(\d\d))?", text)
    day_text = text[:clock.start()] if clock else text
    asian = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", day_text)
    if asian:
        year, month, day = map(int, asian.groups())
    else:
        month = next((_months()[word] for word in re.findall(r"[^\W\d_]+", day_text.lower())
                      if word in _months()), 0)
        numbers = [int(number) for number in re.findall(r"\d+", day_text)]
        year = next((number for number in numbers if number > 1000), 0)
        day = next((number for number in numbers if number <= 31), 0)
    hour, minute, second = (int(part or 0) for part in clock.groups()) if clock else (0, 0, 0)
    if re.search(r"\bp\.?\s?m\b|下午|午後", text, re.IGNORECASE) and hour < 12:
        hour += 12
    elif re.search(r"\ba\.?\s?m\b|上午|午前", text, re.IGNORECASE) and hour == 12:
        hour = 0
    try:
        return min(datetime(year, month, day, hour, minute, second),
                   datetime.now(timezone.utc).replace(tzinfo=None))
    except ValueError:
        return None


def by_book(clips) -> list:
    """``[((title, author), clips)]`` in the order of the file."""
    books = {}
    for clip in clips:
        books.setdefault((clip.title, clip.author), []).append(clip)
    return list(books.items())


def highlights(clips) -> tuple:
    """What one book's entries amount to: ``([(text, note, clip)], cut_off)``.

    Notes are joined to their passage, and of a passage marked again only the
    last one stays. ``cut_off`` counts those of which the publisher's limit left
    no words."""
    marks, notes, cut_off = [], [], 0
    for clip in clips:
        if not clip.text:
            continue
        if clip.note:
            notes.append(clip)
            continue
        text = _LIMIT.sub("", clip.text)
        if not text:
            cut_off += 1
            continue
        clip, words = clip._replace(text=text), text_anchor.fold(text)
        marks = [(old, was) for old, was in marks
                 if not (old.start <= clip.end and clip.start <= old.end and (was in words or words in was))]
        marks.append((clip, words))
    joined, alone = {}, []
    for note in notes:
        home = [index for index, (mark, _words) in enumerate(marks) if mark.start <= note.start <= mark.end]
        if home:
            # A Kindle puts the note at the end of the passage it was written for.
            joined[min(home, key=lambda index: marks[index][0].end - note.start)] = note
        else:
            alone = [other for other in alone if other.start != note.start] + [note]
    found = [(mark.text, joined[index].text if index in joined else None,
              max((clip for clip in (mark, joined.get(index)) if clip and clip.added),
                  key=lambda clip: clip.added, default=mark))
             for index, (mark, _words) in enumerate(marks)]
    return found + [("", note.text, note) for note in alone], cut_off


def _as_rows(book_id, found) -> list:
    rows = []
    for text, note, clip in found:
        words = text_anchor.fold(text)
        # Short words can be marked twice in a book; longer ones stay the same
        # highlight when the book was sent again and its locations moved.
        key = words if len(words) >= 24 else "%s@%s" % (words, clip.start)
        rows.append(calibre_annotations.Highlight(
            annotation_id=str(uuid.uuid5(uuid.NAMESPACE_URL, "clippings:%s:%s" % (book_id, key))),
            text=text, note=note, color=None, modified_at=clip.added, member=None, start_cfi=None))
    return list({row.annotation_id: row for row in rows}.values())


def _words(text) -> list:
    plain = "".join(char for char in unicodedata.normalize("NFKD", text or "")
                    if not unicodedata.combining(char))
    return re.findall(r"\w+", plain.casefold())


def _title(text) -> str:
    """For comparing. What shops add in brackets, a series or an edition, doesn't count."""
    words = _words(re.sub(r"\([^()]*\)|\[[^][]*\]", " ", text or "")) or _words(text)
    if len(words) > 1 and words[0] in {"the", "a", "an", "de", "het", "een", "der", "die", "das", "le", "la", "les", "el", "il"}:
        words = words[1:]
    return " ".join(words)


def _short(text) -> str:
    """The title without a subtitle, which can also tell two books apart."""
    return _title(re.split(r":| - | – ", text.strip(), maxsplit=1)[0])


def index(library) -> dict:
    """Title, whole and short -> the books that have it."""
    found = {}
    for book in library:
        for key in {_title(book.title), _short(book.title)} - {""}:
            found.setdefault(key, []).append(book)
    return found


def candidates(heading, indexed) -> tuple:
    """``(book, maybe)``: the book it is going by title and author, if any, and
    those among which the words have to tell."""
    title, author = heading
    named = set(word for word in _words(author) if len(word) > 1)

    def by_author(book):
        names = [part.partition(",")[0] for part in (book.author_sort or "").split("&")]
        return not named or bool(named & {word for name in names for word in _words(name)})

    whole = [book for book in indexed.get(_title(title), []) if _title(book.title) == _title(title)]
    exact = [book for book in whole if by_author(book)]
    if len(exact) == 1 and named:
        return exact[0].id, []
    # Two copies of one book: either will do when the words can't tell.
    likely = exact[0].id if exact and named else None
    others = exact or whole + [book for book in indexed.get(_short(title), []) + indexed.get(_title(title), [])
                               if by_author(book)]
    return likely, list(dict.fromkeys(book.id for book in others))[:5]


def _share_found(epub_path, rows) -> float:
    """How much of what was marked is in this book."""
    quotes = [text_anchor.parse_quote({"exact": row.text}) for row in rows if len(row.text) >= 20][:30]
    quotes = [quote for quote in quotes if quote]
    return sum(text_anchor.contains(epub_path, quote["exact"]) for quote in quotes) / len(quotes) if quotes else 0.0


def import_clippings(clips, *, user_id, library, book_lookup, epub_lookup, session, commit,
                     only=None, after=0, seconds=8.0) -> dict:
    """Copy the file's highlights and notes into account ``user_id``.

    Goes through the file's books from the one numbered ``after`` and stops after
    about ``seconds``; ``next_after`` says where to go on. ``only`` is ``(heading,
    book id)``: somebody said which book that one is. ``unmatched`` lists the
    books that were not found, for exactly that. Safe to repeat, as
    ``calibre_annotations.import_highlights`` is.
    """
    books = by_book(clips)
    if only:
        books = [book for book in books if book[0] == only[0]]
    indexed = {} if only else index(library())
    totals = dict.fromkeys((*calibre_annotations.COUNTS, "skipped_limit"), 0)
    unmatched, started, done = [], time.monotonic(), after
    for heading, entries in books[after:]:
        if done > after and time.monotonic() - started > seconds:
            break
        done += 1
        found, cut_off = highlights(entries)
        totals["skipped_limit"] += cut_off
        totals["total_seen"] += len(found) + cut_off
        if not found:
            continue
        sure, maybe = (only[1], []) if only else candidates(heading, indexed)
        if maybe:
            paths = {book_id: epub_lookup(book) for book_id in maybe for book in [book_lookup(book_id)] if book}
            shares = run_blocking(lambda: {book_id: _share_found(path, _as_rows(book_id, found))
                                           for book_id, path in paths.items() if path})
            best = max(shares, key=shares.get, default=None)
            sure = best if best is not None and shares[best] >= 0.5 else sure
        book = book_lookup(sure) if sure is not None else None
        if book is None:
            unmatched.append({"title": heading[0], "author": heading[1], "highlights": len(found)})
            continue
        # The same passage can have come from the device itself, by its sync.
        elsewhere = {text_anchor.fold(text) for (text,) in session.query(ub.Annotation.highlighted_text).filter(
            ub.Annotation.user_id == user_id, ub.Annotation.book_id == book.id,
            ub.Annotation.source != SOURCE, ub.Annotation.hidden.isnot(True)) if text}
        rows = _as_rows(book.id, found)
        new = [row for row in rows if not row.text or text_anchor.fold(row.text) not in elsewhere]
        totals["skipped_existing"] += len(rows) - len(new)
        for name, count in calibre_annotations.import_book(
                book, new, source=SOURCE, user_id=user_id, epub_path=epub_lookup(book),
                session=session, commit=commit).items():
            totals[name] += count
    return {**totals, "unmatched": unmatched, "books_left": len(books) - done,
            "next_after": done if done < len(books) else None}
