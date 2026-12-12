"""A book move that can't fully apply leaves the book readable where the catalog says it is (#3135)."""
import shutil
from types import SimpleNamespace
from unittest.mock import patch

from cps import helper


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
