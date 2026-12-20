# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Ask one metadata source for a book we already know something about (#3024).

A title alone finds the wrong book more often than not: "The Crusades" has
dozens of namesakes. The book's ISBN names one edition, and its author settles
nearly every namesake, so a source is asked in that order:

1. the ISBN, if the source can look one up;
2. the title with the first author;
3. the title alone.

Each step runs only when the ones before it didn't find the book, so a book the
library describes wrongly (a converted file that carries another edition's ISBN,
an author field with junk in it) still gets everything a title search gives.
"""
import re

from .isbn import ISBN_IDENTIFIER_TYPES, isbn13, normalize as normalize_isbn

# Lower sorts first.
EXACT_EDITION, SAME_BOOK, OTHER = range(3)


def first_isbn(values):
    """The first checksum-valid ISBN in a comma-separated string, or None."""
    return next((isbn for isbn in map(normalize_isbn, (values or "").split(",")) if isbn), None)


def first_author(authors):
    """The first author as "Given Family", from Calibre's "A & B" form."""
    name = (authors or "").split("&")[0].replace("|", ",").strip()
    if name.lower() == "unknown":
        return ""
    family, comma, given = name.partition(",")
    return f"{given.strip()} {family.strip()}" if comma and given.strip() else family.strip()


def _same_book(record, title, author):
    # metadata_helper imports the provider list, so it can't be imported at load time.
    from cps.metadata_helper import _TITLE_FUZZY_MATCH_MIN, _title_similarity
    return (_title_similarity(title, record.title) >= _TITLE_FUZZY_MATCH_MIN
            and (not author or _by(record, author)))


def _by(record, author):
    from cps.metadata_helper import _authors_agree
    return _authors_agree([author], record.authors)


def _plausible(record, title, author):
    """Whether an ISBN's record could be the book at all.

    Files do carry the wrong ISBN, and then the record shares neither an author
    nor a word of the title with the book. ``title`` is None when the user typed
    the ISBN: they asked for that record, whatever it is.
    """
    def words(text):
        return {word for word in re.findall(r"\w+", (text or "").casefold()) if len(word) > 3}
    return (title is None or _by(record, author) or _same_book(record, title, author)
            or bool(words(title) & words(record.title)))


def closeness(record, title=None, author="", isbn=None):
    """How surely ``record`` is the book: its own edition, the book, or neither."""
    identifiers = record.identifiers or {}
    if isbn and any(identifiers.get(key) and isbn13(identifiers[key]) == isbn13(isbn)
                    for key in ISBN_IDENTIFIER_TYPES):
        return EXACT_EDITION if _plausible(record, title, author) else OTHER
    return SAME_BOOK if title and _same_book(record, title, author) else OTHER


def search(provider, query, static_cover="", locale="en", author="", isbn=None):
    """``provider``'s records for the book, best match first.

    Without an author or ISBN this is the provider's own search, untouched.
    A refusal (quota, block, bad key) is raised at once: asking the same source
    again would only be refused again.
    """
    if not author and not isbn:
        return provider.search(query, static_cover, locale) or []
    # A typed ISBN is the whole query, so there is no title to compare with.
    title = None if normalize_isbn(query) else query

    def rank(record):
        return closeness(record, title, author, isbn)

    found = []
    if isbn and provider.SUPPORTS_ISBN_QUERY:
        # A record that can't be the book is the file's wrong ISBN, or a source
        # that answers a miss with unrelated books. Neither belongs in the list.
        found = [r for r in provider.search(f"isbn:{isbn}", static_cover, locale) or []
                 if r and _plausible(r, title, author)]
        if found or title is None:
            return sorted(found, key=rank)

    queries = [query]
    if author and title and provider.AUTHOR_IN_QUERY and author.casefold() not in title.casefold():
        queries.insert(0, f"{title} {author}")
    for text in queries:
        seen = {r.id for r in found if r.id}
        try:
            records = provider.search(text, static_cover, locale) or []
        except Exception:
            # Keep what the source already gave us over why it then stopped.
            if found:
                break
            raise
        found += [r for r in records if r and r.id not in seen]
        if any(rank(r) != OTHER for r in found):
            break
    return sorted(found, key=rank)
