"""Removing an emptied author folder never deletes a book that arrived meanwhile.

The cleanup checked that the old author folder was empty and then removed it
recursively. A book ingested into that folder between the two steps was
deleted with it (#3087 security review). The folder is now removed only if it
is still empty at the moment of removal.
"""
import os
from types import SimpleNamespace
from unittest.mock import patch

from cps import helper


def test_author_move_keeps_a_book_that_arrives_after_the_empty_check(tmp_path):
    library = tmp_path / "library"
    old_book = library / "Alice" / "Book (7)"
    old_book.mkdir(parents=True)
    (old_book / "Book - Alice.epub").write_bytes(b"moved book")
    new_book = library / "Bob" / "Book (7)"

    old_author = str(library / "Alice")
    arrived = library / "Alice" / "Other (8)" / "Other - Alice.epub"
    real_listdir = os.listdir

    def listdir(path):
        entries = real_listdir(path)
        if os.path.abspath(path) == old_author and not entries:
            # The check sees an empty folder; an ingest lands right after it.
            arrived.parent.mkdir()
            arrived.write_bytes(b"other book")
        return entries

    localbook = SimpleNamespace(id=7, path="Alice/Book (7)")
    with patch.object(helper.os, "listdir", listdir):
        result = helper.move_files_on_change(
            str(library), "Bob", "Book (7)", localbook, None, None, str(old_book))

    assert result is False
    assert (new_book / "Book - Alice.epub").read_bytes() == b"moved book"
    assert arrived.read_bytes() == b"other book"
