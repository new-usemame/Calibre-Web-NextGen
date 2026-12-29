# -*- coding: utf-8 -*-
# Calibre-Web-NextGen – fork of Calibre-Web-Automated
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Title, author and ISBN from a book's file name, for formats whose own
metadata is often wrong (#3215)."""

import re

FORMATS_SETTING = "auto_ingest_filename_formats"
ORDER_SETTING = "auto_ingest_filename_order"
TITLE_FIRST = "title_author"
AUTHOR_FIRST = "author_title"

_SEPARATOR = re.compile(r"\s+[-–—]\s+")
_ISBN = re.compile(r"(?<!\d)(97[89](?:[- ]?\d){10}|\d{9}[\dXx])(?!\d)")
# A browser adds these to a second download.
_COPY_NUMBER = re.compile(r"\s*\(\d{1,2}\)\s*$")
_EMPTY_BRACKETS = re.compile(r"[\[({]\s*(?:isbn)?[\s:_-]*[\])}]", re.IGNORECASE)


def _valid_isbn(digits):
    if len(digits) == 13:
        return sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(digits)) % 10 == 0
    values = [10 if digit == "X" else int(digit) for digit in digits]
    return sum((10 - place) * value for place, value in enumerate(values)) % 11 == 0


def _take_isbn(name):
    for match in _ISBN.finditer(name):
        digits = re.sub(r"[- ]", "", match.group()).upper()
        if _valid_isbn(digits):
            return name[:match.start()] + name[match.end():], digits
    return name, None


def _authors(text):
    """Names joined by "&", as Calibre wants them, with "Tolkien, J. R. R." turned round."""
    names = []
    for name in re.split(r"\s*[;&]\s*", text):
        last, comma, first = name.partition(",")
        if comma and first.strip() and "," not in first:
            name = f"{first.strip()} {last.strip()}"
        if name.strip():
            names.append(name.strip())
    return " & ".join(names)


def from_filename(stem, order=TITLE_FIRST):
    """What a file name says, in the shape of an import's metadata override.

    A part the name doesn't have is left out, so that the file's own stays.
    """
    name, isbn = _take_isbn(_COPY_NUMBER.sub("", stem))
    if " " not in name:
        name = name.replace("_", " ")
    name = _EMPTY_BRACKETS.sub(" ", name)
    parts = [part.strip() for part in _SEPARATOR.split(" " + name + " ")]
    parts = [part.strip(" -–—_") for part in parts if part.strip(" -–—_")]
    found = {}
    if len(parts) > 1:
        author = parts.pop(0) if order == AUTHOR_FIRST else parts.pop()
        found["authors"] = _authors(author)
    title = re.sub(r"\s+", " ", " - ".join(parts))
    if any(character.isalnum() for character in title):
        found["title"] = title
    if isbn:
        found["identifiers"] = {"isbn": isbn}
    return found
