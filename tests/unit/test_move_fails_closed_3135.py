"""A book move that can't fully apply leaves the book readable where the catalog says it is (#3135)."""
import shutil
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from cps import helper


@pytest.fixture(autouse=True)
def _local_library(monkeypatch):
    monkeypatch.setattr(helper.config, "config_use_google_drive", False, raising=False)


def test_a_file_that_cannot_move_keeps_the_whole_book_and_its_path(tmp_path):
    library = tmp_path / "library"
    old_book = library / "Alice" / "Book (7)"
    old_book.mkdir(parents=True)
    (old_book / "Book - Alice.epub").write_bytes(b"epub")
    (old_book / "Book - Alice.pdf").write_bytes(b"pdf")
    # A destination left by an earlier interrupted move: the merge path.
    (library / "Bob" / "Book (7)").mkdir(parents=True)

    real_move = shutil.move

    def move(src, dest):
        if str(src).endswith(".pdf") and "Alice" in str(src):
            raise OSError("permission denied")
        return real_move(src, dest)

    def copy(src, dest):
        raise OSError("permission denied")

    localbook = SimpleNamespace(id=7, path="Alice/Book (7)")
    with patch.object(helper.shutil, "move", move), \
            patch.object(helper, "copy_with_metadata_fallback", copy):
        error = helper.move_files_on_change(
            str(library), "Bob", "Book (7)", localbook, None, None, str(old_book))

    assert error
    assert localbook.path == "Alice/Book (7)"
    assert (old_book / "Book - Alice.epub").read_bytes() == b"epub"
    assert (old_book / "Book - Alice.pdf").read_bytes() == b"pdf"


def test_gdrive_rename_keeps_the_name_when_drive_has_no_such_file():
    book = SimpleNamespace(data=[SimpleNamespace(name="Book - Alice", format="EPUB")])
    gd = SimpleNamespace(getFileFromEbooksFolder=lambda folder, name: None,
                         moveGdriveFileRemote=lambda *a: None, updateDatabaseOnEdit=lambda *a: None)
    with patch.object(helper, "gd", gd):
        helper.rename_all_files_on_change(book, "Bob/Book (7)", "Bob/Book (7)", "Book - Bob", gdrive=True)
    assert book.data[0].name == "Book - Alice"


def test_a_subfolder_that_cannot_be_created_moves_the_moved_files_back(tmp_path):
    library = tmp_path / "library"
    old_book = library / "Alice" / "Book (7)"
    (old_book / "extra").mkdir(parents=True)
    (old_book / "Book - Alice.epub").write_bytes(b"epub")
    (old_book / "extra" / "note.txt").write_bytes(b"note")
    (library / "Bob" / "Book (7)").mkdir(parents=True)
    real_makedirs = helper.os.makedirs

    def makedirs(path, *args, **kwargs):
        if str(path).endswith("extra"):
            raise OSError("read-only")
        return real_makedirs(path, *args, **kwargs)

    localbook = SimpleNamespace(id=7, path="Alice/Book (7)")
    with patch.object(helper.os, "makedirs", makedirs):
        error = helper.move_files_on_change(
            str(library), "Bob", "Book (7)", localbook, None, None, str(old_book))

    assert error
    assert localbook.path == "Alice/Book (7)"
    assert (old_book / "Book - Alice.epub").read_bytes() == b"epub"
    assert (old_book / "extra" / "note.txt").read_bytes() == b"note"


def _moved_book(tmp_path):
    library = tmp_path / "library"
    moved = library / "Bob" / "Book (7)"
    moved.mkdir(parents=True)
    (moved / "Book - Bob.epub").write_bytes(b"epub")
    (moved / "cover.jpg").write_bytes(b"cover")
    book = SimpleNamespace(id=7, path="Alice/Book (7)",
                           data=[SimpleNamespace(id=1, name="Book - Alice", format="EPUB")])
    return library, book


def test_restore_puts_the_files_back_under_the_catalog_names(tmp_path):
    library, book = _moved_book(tmp_path)
    assert helper.restore_book_files(str(library), book, "Bob/Book (7)", {1: "Book - Bob"}) is False
    assert (library / "Alice" / "Book (7)" / "Book - Alice.epub").read_bytes() == b"epub"
    assert (library / "Alice" / "Book (7)" / "cover.jpg").read_bytes() == b"cover"
    assert not (library / "Bob").exists()


def test_restore_never_overwrites_a_file_already_at_the_old_place(tmp_path):
    library, book = _moved_book(tmp_path)
    old = library / "Alice" / "Book (7)"
    old.mkdir(parents=True)
    (old / "Book - Alice.epub").write_bytes(b"newer")

    error = helper.restore_book_files(str(library), book, "Bob/Book (7)", {1: "Book - Bob"})

    assert error
    assert (old / "Book - Alice.epub").read_bytes() == b"newer"
    assert (old / "Book - Bob.epub").read_bytes() == b"epub"


def test_restore_reports_a_rename_it_could_not_make(tmp_path):
    library, book = _moved_book(tmp_path)
    real_rename = helper.os.rename

    def rename(src, dest):
        if str(src).endswith(".epub"):
            raise OSError("permission denied")
        return real_rename(src, dest)

    with patch.object(helper.os, "rename", rename):
        assert helper.restore_book_files(str(library), book, "Bob/Book (7)", {1: "Book - Bob"})


def _two_format_book(library, moved_dir, moved_name):
    moved = library / moved_dir
    moved.mkdir(parents=True)
    for ext in ("epub", "pdf"):
        (moved / f"{moved_name}.{ext}").write_bytes(ext.encode())
    return SimpleNamespace(id=7, path="Alice/Book (7)", data=[
        SimpleNamespace(id=1, name="Book - Alice", format="EPUB"),
        SimpleNamespace(id=2, name="Book - Alice", format="PDF")])


def test_restore_undoes_a_case_only_rename(tmp_path):
    library = tmp_path / "library"
    book = _two_format_book(library, "Alice/BOOK (7)", "BOOK - Alice")

    assert helper.restore_book_files(
        str(library), book, "Alice/BOOK (7)", {1: "BOOK - Alice", 2: "BOOK - Alice"}) is False
    assert sorted(p.name for p in (library / "Alice").iterdir()) == ["Book (7)"]
    assert sorted(p.name for p in (library / "Alice" / "Book (7)").iterdir()) == [
        "Book - Alice.epub", "Book - Alice.pdf"]


def test_restore_keeps_going_after_one_format_fails(tmp_path):
    library = tmp_path / "library"
    book = _two_format_book(library, "Bob/Book (7)", "Book - Bob")
    real_rename = helper.os.rename

    def rename(src, dest):
        if str(src).endswith(".epub"):
            raise OSError("permission denied")
        return real_rename(src, dest)

    with patch.object(helper.os, "rename", rename):
        error = helper.restore_book_files(
            str(library), book, "Bob/Book (7)", {1: "Book - Bob", 2: "Book - Bob"})

    assert error and "epub" in error
    assert (library / "Alice" / "Book (7)" / "Book - Alice.pdf").read_bytes() == b"pdf"


def test_a_move_keeps_a_different_file_already_in_the_new_folder(tmp_path):
    library = tmp_path / "library"
    old_book = library / "Alice" / "Book (7)"
    old_book.mkdir(parents=True)
    (old_book / "Book - Alice.epub").write_bytes(b"current")
    (old_book / "cover.jpg").write_bytes(b"cover")
    left = library / "Bob" / "Book (7)"
    left.mkdir(parents=True)
    (left / "Book - Alice.epub").write_bytes(b"same name")
    (left / "Book - Bob.epub").write_bytes(b"same target")
    (left / "cover.jpg").write_bytes(b"cover")
    book = SimpleNamespace(id=7, path="Alice/Book (7)",
                           data=[SimpleNamespace(id=1, name="Book - Alice", format="EPUB")])

    assert not helper.move_files_on_change(
        str(library), "Bob", "Book (7)", book, None, None, str(old_book))
    helper.rename_all_files_on_change(book, str(left), str(left), "Book - Bob")

    assert book.data[0].name == "Book - Bob"
    assert {f.name: f.read_bytes() for f in left.iterdir()} == {
        "Book - Bob.epub": b"current",
        "Book - Alice (kept).epub": b"same name",
        "Book - Bob (kept).epub": b"same target",
        "cover.jpg": b"cover",
    }
