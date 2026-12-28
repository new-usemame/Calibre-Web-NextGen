# Calibre-Web-NextGen – fork of Calibre-Web-Automated
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""What an import reads from a file name (#3215)."""

import pytest

from cps.services.filename_metadata import AUTHOR_FIRST, from_filename


@pytest.mark.unit
@pytest.mark.parametrize("stem, expected", [
    ("Dune - Frank Herbert", {"title": "Dune", "authors": "Frank Herbert"}),
    ("The_Hobbit_-_J.R.R._Tolkien (1)", {"title": "The Hobbit", "authors": "J.R.R. Tolkien"}),
    ("Good Omens - Pratchett, Terry & Gaiman, Neil",
     {"title": "Good Omens", "authors": "Terry Pratchett & Neil Gaiman"}),
    ("Dune - Frank Herbert [ISBN 978-0-441-17271-9]",
     {"title": "Dune", "authors": "Frank Herbert", "identifiers": {"isbn": "9780441172719"}}),
    # Nothing to call the book by: the file's own title stays.
    ("9780132350884", {"identifiers": {"isbn": "9780132350884"}}),
    # Thirteen digits that are no ISBN, and hyphens inside words, belong to the title.
    ("Spider-Man 9780132350885", {"title": "Spider-Man 9780132350885"}),
])
def test_file_name_is_read(stem, expected):
    assert from_filename(stem) == expected


@pytest.mark.unit
def test_author_can_come_first():
    assert from_filename("Frank Herbert - Dune - Part One", AUTHOR_FIRST) == {
        "title": "Dune - Part One", "authors": "Frank Herbert"}
