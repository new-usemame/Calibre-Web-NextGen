# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import abc
import dataclasses
import os
import re
from typing import Dict, Generator, Iterable, List, Optional, Union

from cps import constants


@dataclasses.dataclass
class MetaSourceInfo:
    id: str
    description: str
    link: str


@dataclasses.dataclass
class MetaRecord:
    id: Union[str, int]
    title: str
    authors: List[str]
    url: str
    source: MetaSourceInfo
    cover: str = os.path.join(constants.STATIC_DIR, 'generic_cover.svg')
    description: Optional[str] = ""
    series: Optional[str] = None
    series_index: Optional[Union[int, float]] = 0
    identifiers: Dict[str, Union[str, int]] = dataclasses.field(default_factory=dict)
    publisher: Optional[str] = None
    publishedDate: Optional[str] = None
    rating: Optional[int] = 0
    languages: Optional[List[str]] = dataclasses.field(default_factory=list)
    tags: Optional[List[str]] = dataclasses.field(default_factory=list)
    format: Optional[str] = None
    confidence_score: Optional[float] = None
    match_reason: Optional[str] = ""
    page_count: Optional[int] = None


def parse_page_count(value) -> Optional[int]:
    """A source's page count, or None when it isn't a believable one."""
    try:
        pages = int(str(value).strip())
    except ValueError:
        return None
    return pages if 0 < pages < 100000 else None


class ProviderRefused(Exception):
    """The source refused to answer: a rejected key, an exhausted quota or an
    outright block, as opposed to "no such book".

    ``status`` is one of the provider-status values the UI already renders
    (``missing_key`` / ``rate_limited`` / ``blocked`` / ``error``); the message
    is the remedy shown to the user. A provider raises this instead of logging
    and returning ``[]`` so the search surfaces can tell a misconfigured source
    from an empty one (household instance, 2026-09-10: four sources refused
    every search and all four showed "No results for this query").
    """

    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


class Metadata:
    __name__ = "Generic"
    __id__ = "generic"

    #: search() answers "isbn:<isbn>" with that edition, or with nothing.
    SUPPORTS_ISBN_QUERY = False
    #: search() finds a book by "title author" as well as by its title.
    AUTHOR_IN_QUERY = True

    def __init__(self):
        self.active = True

    def set_status(self, state):
        self.active = state

    @abc.abstractmethod
    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        pass

    @staticmethod
    def isbn_lookup(query: str) -> Optional[str]:
        """The ISBN in an "isbn:<isbn>" query, or None for an ordinary search."""
        prefix, colon, isbn = (query or "").partition(":")
        return isbn.strip() if colon and prefix.strip().lower() == "isbn" else None

    @staticmethod
    def category_tags(categories: Iterable[str]) -> List[str]:
        """A store's category names as tags, each listed once.

        A tag can't hold a comma, so "Comics, Graphic Novels, & Manga" becomes
        three tags. The shop's own sections ("Books") say nothing about a book.
        """
        tags: Dict[str, str] = {}
        for category in categories:
            # Amazon marks the section on some names: "Music Techniques (Books)".
            name = re.sub(r"\s*\((?:Books|Kindle Store)\)\s*$", "", category or "")
            for part in name.split(","):
                part = re.sub(r"^(?:&|and\b)\s*", "", " ".join(part.split()))
                if part and part.lower() not in ("books", "ebooks", "kindle store", "kindle ebooks"):
                    tags.setdefault(part.lower(), part)
        return list(tags.values())

    @staticmethod
    def get_title_tokens(
        title: str, strip_joiners: bool = True
    ) -> Generator[str, None, None]:
        """
        Taken from calibre source code
        It's a simplified (cut out what is unnecessary) version of
        https://github.com/kovidgoyal/calibre/blob/99d85b97918625d172227c8ffb7e0c71794966c0/
        src/calibre/ebooks/metadata/sources/base.py#L363-L367
        (src/calibre/ebooks/metadata/sources/base.py - lines 363-398)
        """
        title_patterns = [
            (re.compile(pat, re.IGNORECASE), repl)
            for pat, repl in [
                # Strip apostrophe-class characters so "Winter's" tokenizes to
                # "Winters" (one token, no %27) — catalogs index the
                # apostrophe-free form and miss titles otherwise (issue #217).
                # Covers ASCII (U+0027), curly (U+2018/U+2019), modifier letter
                # (U+02BC, Hawaiian okina), backtick (U+0060), acute accent
                # (U+00B4). Removal, not space-replacement — keep contractions
                # joined.
                (r"['‘’ʼ`´]", ""),
                # Remove things like: (2010) (Omnibus) etc.
                (
                    r"(?i)[({\[](\d{4}|omnibus|anthology|hardcover|"
                    r"audiobook|audio\scd|paperback|turtleback|"
                    r"mass\s*market|edition|ed\.)[\])}]",
                    "",
                ),
                # Remove any strings that contain the substring edition inside
                # parentheses
                (r"(?i)[({\[].*?(edition|ed.).*?[\]})]", ""),
                # Remove commas used a separators in numbers
                (r"(\d+),(\d+)", r"\1\2"),
                # Remove hyphens only if they have whitespace before them
                (r"(\s-)", " "),
                # Replace other special chars with a space. The CJK quotes
                # 《》「」“” live INSIDE the character class — historically
                # they were appended after the bracket, which made them a
                # required literal suffix that never actually matched (so
                # colons/semicolons never split tokens either). Issue #217
                # follow-up.
                (r"""[:,;!@$%^&*(){}.~"\s\[\]/《》「」“”]""", " "),
            ]
        ]

        for pat, repl in title_patterns:
            title = pat.sub(repl, title)

        tokens = title.split()
        for token in tokens:
            token = token.strip().strip('"').strip("'")
            if token and (
                not strip_joiners or token.lower() not in ("a", "and", "the", "&")
            ):
                yield token
