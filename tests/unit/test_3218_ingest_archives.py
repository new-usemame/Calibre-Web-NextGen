# SPDX-License-Identifier: GPL-3.0-or-later
"""The books inside an archive in the ingest folder are imported one by one (#3218)."""

import json
import zipfile

import pytest

import ingest_archives
from tests.unit.test_2802_ingest_results import ingest_processor, world  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit

FORMATS = {"epub", "mobi", "pdf", "txt", "cbz"}


def _zip(path, *names, content=b"book"):
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, content)
    return path


def _drop(tmp_path, *names, **options):
    folder = tmp_path / "ingest"
    folder.mkdir()
    (tmp_path / "work").mkdir()
    archive = _zip(folder / "pack.zip", *names)
    books, left_out = ingest_archives.unpack(archive, FORMATS, tmp_path / "work", **options)
    assert not list(folder.glob("*.part"))
    return sorted(book.name for book in books), left_out


def test_a_series_becomes_several_books(tmp_path):
    assert _drop(tmp_path, "Saga/1/book.epub", "Saga/2/book.epub", "Saga/3.pdf", "Saga/readme.txt",
                 "Saga/cover.jpg", "__MACOSX/Saga/._3.pdf") == (["3.pdf", "book (2).epub", "book.epub"], False)


def test_nothing_is_written_outside_the_ingest_folder(tmp_path):
    assert _drop(tmp_path, "../../evil.epub", "/etc/other.epub")[0] == ["evil.epub", "other.epub"]
    assert not list(tmp_path.glob("*.epub"))


@pytest.mark.parametrize("target, taken", [
    (None, ["Dune.epub", "Dune.mobi"]), ("epub", ["Dune.epub"]), ("mobi", ["Dune.mobi"]), ("pdf", ["Dune.epub"])])
def test_one_book_in_two_formats_is_not_converted_into_two_books(tmp_path, target, taken):
    assert _drop(tmp_path, "Dune.epub", "Dune.mobi", target=target)[0] == taken


def test_an_archive_cut_short_is_not_taken_for_the_book_inside_it(tmp_path):
    book = _zip(tmp_path / "book.epub", "mimetype", "META-INF/container.xml").read_bytes()
    whole = _zip(tmp_path / "pack.zip", "1.epub", "2.epub", content=book)
    cut = tmp_path / "cut.zip"
    cut.write_bytes(whole.read_bytes()[:len(book) + 60])
    assert zipfile.is_zipfile(cut)
    with pytest.raises(ingest_archives.ArchiveError, match="damaged"):
        ingest_archives.unpack(cut, FORMATS, tmp_path)


def test_an_archive_of_pictures_is_a_comic(tmp_path):
    assert _drop(tmp_path, "01.jpg", "02.jpg", "ComicInfo.xml") == (["pack.cbz"], False)


@pytest.mark.parametrize("on, names, result, left", [
    (True, ["a.epub", "b.epub"], ["unpacked"], ["a.epub", "a.epub.cwa.json", "b.epub", "b.epub.cwa.json"]),
    (True, ["notes.nfo"], ["failed"], []),
    (False, ["a.epub"], [], ["Pack.zip", "Pack.zip.cwa.json"]),
])
def test_the_importer(world, tmp_path, on, names, result, left):  # noqa: F811
    folder = tmp_path / "ingest"
    folder.mkdir(exist_ok=True)
    source = _zip(folder / "Pack.zip", *names)
    (folder / "Pack.zip.cwa.json").write_text(json.dumps(
        {"action": "import", "original_filename": "Pack.zip", "uploader_user_id": 7, "tags": ["new"]}))
    world.filepath, world.filename, world.input_format = str(source), source.name, "zip"
    world.is_target_format = world.can_convert = False
    world.extra_formats, world.supported_audiobook_formats = [], set()
    world.supported_book_formats = FORMATS
    world.staging_dir = str(tmp_path)
    world.cwa_settings["auto_ingest_unpack_archives"] = on
    world.delete_current_file = lambda: source.unlink(missing_ok=True)

    world.module.main(str(source))

    assert [row["result"] for row in world.db.results] == result
    assert sorted(path.name for path in folder.iterdir()) == left
    if "a.epub.cwa.json" in left:
        details = json.loads((folder / "a.epub.cwa.json").read_text())
        assert (details["original_filename"], details["uploader_user_id"], details["tags"]) == ("a.epub", 7, ["new"])
