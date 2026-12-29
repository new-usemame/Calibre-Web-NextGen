# SPDX-License-Identifier: GPL-3.0-or-later
"""#2559: changing only the letter case of a title must not delete the book file.

On a case-insensitive filesystem (default APFS on macOS, NTFS, exFAT, SMB) the
new-case folder and file names already "exist" because they are the old ones.
The folder went down the merge-into-existing branch, and the file rename then
removed the "existing destination" -- the only copy of the book -- before moving
a source that was no longer there.
"""
import os
from types import SimpleNamespace

import pytest

from cps import helper


def _filesystem_is_case_insensitive(directory):
    probe = os.path.join(directory, "CaseProbe")
    open(probe, "w").close()
    try:
        return os.path.exists(os.path.join(directory, "caseprobe"))
    finally:
        os.remove(probe)


def _library(tmp_path, title):
    """A one-book library laid out the way Calibre stores it."""
    book_dir = tmp_path / "Holly Black" / f"{title} (237)"
    book_dir.mkdir(parents=True)
    file_name = f"{title} - Holly Black"
    (book_dir / f"{file_name}.epub").write_bytes(b"the only copy of the book")
    (book_dir / "cover.jpg").write_bytes(b"cover")
    data = SimpleNamespace(name=file_name, format="EPUB")
    book = SimpleNamespace(id=237, title=title, path=f"Holly Black/{title} (237)", data=[data])
    return book, data


def _retitle(monkeypatch, tmp_path, book, new_title):
    book.title = new_title
    monkeypatch.setattr(helper.calibre_db, "get_book", lambda _id: book)
    monkeypatch.setattr(helper, "config", SimpleNamespace(config_unicode_filename=False))
    return helper.update_dir_structure_file(book.id, str(tmp_path), "", None, None)


def _files_under(tmp_path):
    return sorted(
        os.path.relpath(os.path.join(root, name), tmp_path)
        for root, _dirs, names in os.walk(tmp_path)
        for name in names
    )


@pytest.mark.unit
def test_case_only_retitle_keeps_the_file_on_a_case_insensitive_filesystem(tmp_path, monkeypatch):
    if not _filesystem_is_case_insensitive(str(tmp_path)):
        pytest.skip("needs a case-insensitive filesystem (the reporter's macOS APFS library)")
    book, data = _library(tmp_path, "The Folk of the Air trilogy")

    error = _retitle(monkeypatch, tmp_path, book, "The Folk of the Air Trilogy")

    assert error is False
    expected = "Holly Black/The Folk of the Air Trilogy (237)/The Folk of the Air Trilogy - Holly Black.epub"
    # os.walk reports names exactly as stored, so this also proves the
    # folder and file took the new case rather than keeping the old one.
    assert expected in _files_under(tmp_path)
    with open(tmp_path / expected, "rb") as handle:
        assert handle.read() == b"the only copy of the book"
    assert book.path == "Holly Black/The Folk of the Air Trilogy (237)"
    assert data.name == "The Folk of the Air Trilogy - Holly Black"


@pytest.mark.unit
def test_case_only_retitle_renames_folder_and_file_on_any_filesystem(tmp_path, monkeypatch):
    book, data = _library(tmp_path, "The Folk of the Air trilogy")

    error = _retitle(monkeypatch, tmp_path, book, "The Folk of the Air Trilogy")

    assert error is False
    assert _files_under(tmp_path) == [
        "Holly Black/The Folk of the Air Trilogy (237)/The Folk of the Air Trilogy - Holly Black.epub",
        "Holly Black/The Folk of the Air Trilogy (237)/cover.jpg",
    ]
    assert data.name == "The Folk of the Air Trilogy - Holly Black"


@pytest.mark.unit
def test_a_different_existing_destination_file_is_still_replaced(tmp_path, monkeypatch):
    """A genuinely different file at the destination keeps the old overwrite behaviour."""
    book, data = _library(tmp_path, "Old Title")
    stale = tmp_path / "Holly Black" / "Old Title (237)" / "New Title - Holly Black.epub"
    stale.write_bytes(b"stale leftover")

    error = _retitle(monkeypatch, tmp_path, book, "New Title")

    assert error is False
    moved = tmp_path / "Holly Black" / "New Title (237)" / "New Title - Holly Black.epub"
    assert moved.read_bytes() == b"the only copy of the book"
    assert data.name == "New Title - Holly Black"


@pytest.mark.unit
def test_case_only_retitle_keeps_the_file_when_the_mount_hides_that_both_names_are_one_file(tmp_path, monkeypatch):
    """#3249: some mounts give each spelling of a name its own inode number (a
    CIFS share mounted with ``noserverino``, some FUSE filesystems), so
    ``os.path.samefile`` says "different" for the old and new case of one file.
    The book then went down the merge branch and the file rename removed the
    "identical file in the way", which was the only copy."""
    if not _filesystem_is_case_insensitive(str(tmp_path)):
        pytest.skip("needs a case-insensitive filesystem (the reporter's library)")
    monkeypatch.setattr(helper.os.path, "samefile", lambda first, second: first == second)
    book, data = _library(tmp_path, "WHITE AS SNOW")

    error = _retitle(monkeypatch, tmp_path, book, "White as Snow")

    assert error is False
    expected = "Holly Black/White as Snow (237)/White as Snow - Holly Black.epub"
    assert expected in _files_under(tmp_path)
    with open(tmp_path / expected, "rb") as handle:
        assert handle.read() == b"the only copy of the book"
    assert book.path == "Holly Black/White as Snow (237)"
    assert data.name == "White as Snow - Holly Black"


@pytest.mark.unit
def test_an_identical_file_in_the_way_is_replaced_not_removed_first(tmp_path, monkeypatch):
    """If two spellings of one file are ever taken for two identical files, the
    rename still keeps the book: the move replaces the "copy" instead of the
    copy being deleted before the move (#3249)."""
    if not _filesystem_is_case_insensitive(str(tmp_path)):
        pytest.skip("needs a case-insensitive filesystem")
    monkeypatch.setattr(helper, "_same_filesystem_entry", lambda first, second: False)
    book, data = _library(tmp_path, "WHITE AS SNOW")
    folder = str(tmp_path / "Holly Black" / "WHITE AS SNOW (237)")

    helper.rename_all_files_on_change(book, folder, folder, "White as Snow - Holly Black")

    epubs = [name for name in _files_under(tmp_path) if name.endswith(".epub")]
    assert len(epubs) == 1
    with open(tmp_path / epubs[0], "rb") as handle:
        assert handle.read() == b"the only copy of the book"
    assert data.name == "White as Snow - Holly Black"
