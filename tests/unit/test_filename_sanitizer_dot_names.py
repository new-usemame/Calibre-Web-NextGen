"""A sanitized name is a single path component inside the library.

An author or title that trims to "." or ".." would make the book's folder the
library itself or its parent (#3087 security review).
"""
import pytest

from cps.utils.filename_sanitizer import get_valid_filename_shared


@pytest.mark.parametrize("value", [" .. ", " . ", "..​", "﻿..", "...  ", "a" * 9 + ".  "])
def test_a_name_never_trims_to_a_dot_component(value):
    name = get_valid_filename_shared(value, chars=96)
    assert name not in (".", "..")
    assert not name.endswith(".")


def test_truncation_never_leaves_a_trailing_dot():
    assert not get_valid_filename_shared("abcd." + "x" * 20, chars=5).endswith(".")


def test_ordinary_names_are_unchanged():
    assert get_valid_filename_shared("Alice Smith", chars=96) == "Alice Smith"
    assert get_valid_filename_shared("J.R.R. Tolkien", chars=96) == "J.R.R. Tolkien"
