# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""#3245: a book KOReader downloads says what the library says about it.

The plugin downloads a book again whenever the manifest names another checksum
than the one it holds, so the tests follow one device through its syncs.
"""

import io
import os
import zipfile

import pytest
from lxml import etree

from cps import config, ub
from cps.progress_syncing.checksums.koreader import calculate_koreader_partial_md5
from cps.services import koreader_copy
from cps.services.koreader_copy import Details, write_copy, write_details
from tests.unit.koreader_library_world import LibraryWorld, epub_bytes, jpeg_bytes

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "0")
    built = LibraryWorld(monkeypatch, tmp_path)
    monkeypatch.setattr(config, "config_embed_metadata", True, raising=False)
    built.add_user("reader")
    built.staged = tmp_path / "staged"
    built.staged.mkdir()
    monkeypatch.setattr(koreader_copy, "get_temp_dir", lambda: str(built.staged))
    yield built
    built.close()


def _manifest(world, device="kindle-1", **params):
    return world.client.get("/kosync/syncs/library", query_string=params,
                            headers=world.device_headers("reader", device_id=device)).get_json()


def _listed(world, device="kindle-1"):
    return _manifest(world, device)["books"][0]


def _fetch(world, tmp_path, device="kindle-1"):
    """What the device ends up with: the bytes and the checksum it works out."""
    response = world.client.get("/kosync/syncs/library/books/1/file",
                                headers=world.device_headers("reader", device_id=device))
    assert response.status_code == 200
    data = response.get_data()
    response.close()
    held = tmp_path / "held.epub"
    held.write_bytes(data)
    checksum = calculate_koreader_partial_md5(str(held))
    assert response.headers["X-CWNG-Checksum"] == checksum
    return data, checksum


def _says(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return etree.fromstring(archive.read("content.opf"))


def _texts(package, name):
    return [element.text for element in package.iter("{http://purl.org/dc/elements/1.1/}" + name)]


def test_the_copy_says_what_the_library_says_and_is_fetched_once(world, tmp_path):
    book = world.add_book(1, "First Light", authors=("Ann Author", "Bo Second"),
                          series="Dawn", series_index=2.5, tags=("Space",))
    original = world.book_file(1, "EPUB")
    revision = _manifest(world)["revision"]

    data, checksum = _fetch(world, tmp_path)

    package = _says(data)
    assert _texts(package, "title") == ["First Light"]
    assert _texts(package, "creator") == ["Ann Author", "Bo Second"]
    assert _texts(package, "subject") == ["Space"]
    assert {meta.get("name"): meta.get("content") for meta in package.iter("{*}meta")} == {
        "calibre:series": "Dawn", "calibre:series_index": "2.5", "cover": "cwng-cover"}
    # The text is the library's, byte for byte, and so is the library's file.
    with zipfile.ZipFile(io.BytesIO(data)) as copy, zipfile.ZipFile(original) as kept:
        assert copy.read("p.xhtml") == kept.read("p.xhtml")
    assert original.read_bytes() == epub_bytes("First Light")
    assert not list(world.staged.iterdir())
    # Progress from the copy finds its book.
    assert world.kosync.get_book_by_checksum(checksum)[0] == 1

    # The plugin plans from the list it kept while the revision stays: it has to change once.
    after = _manifest(world, if_revision=revision)
    assert after["books"][0]["checksum"] == checksum
    assert after["books"][0]["size"] == len(data)
    assert _manifest(world, if_revision=after["revision"])["unchanged"] is True

    # Another reader that holds nothing yet, or the library's file, is told of that file.
    assert _listed(world, "other")["checksum"] == calculate_koreader_partial_md5(str(original))

    book.title = "Second Light"
    world.session.commit()
    assert _listed(world)["checksum"] != checksum
    data, checksum = _fetch(world, tmp_path)
    assert _texts(_says(data), "title") == ["Second Light"]
    assert _listed(world)["checksum"] == checksum


def test_a_file_that_agrees_goes_as_it_is_until_the_library_changes(world, tmp_path):
    book = world.add_book(1, "First Light", cover=False)
    path = world.book_file(1, "EPUB")
    made = write_copy(str(path), Details("First Light", ("Ann Author",), None, None, (), (), None),
                      str(tmp_path))
    os.replace(made, path)

    data, checksum = _fetch(world, tmp_path)
    assert data == path.read_bytes()
    listed = _manifest(world)
    assert listed["books"][0]["checksum"] == checksum

    book.title = "Second Light"
    world.session.commit()
    # The library's file is still the one the device holds, so naming it would change nothing there.
    assert _listed(world)["checksum"] != checksum
    data, checksum = _fetch(world, tmp_path)
    assert _texts(_says(data), "title") == ["Second Light"]
    assert _listed(world)["checksum"] == checksum


def test_another_file_in_the_library_is_named_and_fetched(world, tmp_path):
    world.add_book(1, "First Light")
    _data, checksum = _fetch(world, tmp_path)
    path = world.book_file(1, "EPUB")
    path.write_bytes(epub_bytes("First Light, revised"))
    assert _listed(world)["checksum"] == calculate_koreader_partial_md5(str(path)) != checksum
    data, checksum = _fetch(world, tmp_path)
    assert b"revised" in zipfile.ZipFile(io.BytesIO(data)).read("p.xhtml")
    assert _listed(world)["checksum"] == checksum


def test_with_embedding_off_the_librarys_file_goes_and_nothing_is_fetched_again(
        world, tmp_path, monkeypatch):
    book = world.add_book(1, "First Light")
    _data, embedded = _fetch(world, tmp_path)
    monkeypatch.setattr(config, "config_embed_metadata", False, raising=False)
    book.title = "Second Light"
    world.session.commit()
    assert _listed(world)["checksum"] == embedded
    data, _checksum = _fetch(world, tmp_path, device="other")
    assert data == world.book_file(1, "EPUB").read_bytes()


def test_a_copy_that_cannot_be_made_does_not_keep_the_book_from_the_reader(
        world, tmp_path, monkeypatch):
    world.add_book(1, "First Light")

    def broken(*_args):
        raise zipfile.BadZipFile("damaged")
    monkeypatch.setattr(koreader_copy, "write_copy", broken)
    data, checksum = _fetch(world, tmp_path)
    assert data == world.book_file(1, "EPUB").read_bytes()
    assert _listed(world)["checksum"] == checksum


def test_a_removed_book_leaves_no_record(world, tmp_path):
    from cps import user_book_data
    world.add_book(1, "First Light")
    _fetch(world, tmp_path)
    assert world.session.query(ub.KOReaderSentCopy).count() == 1
    user_book_data.purge_user_book_data(book_id=1, session=world.session)
    assert world.session.query(ub.KOReaderSentCopy).count() == 0


OPF3 = '''<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="u">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="u">urn:uuid:1</dc:identifier>
<dc:title id="t">First Light</dc:title>
<dc:creator id="a">Ann Author</dc:creator><meta refines="#a" property="role" scheme="marc:relators">aut</meta>
<dc:creator id="i">Ivy Painter</dc:creator><meta refines="#i" property="role">ill</meta>
<dc:language>en-GB</dc:language><dc:subject>Space, Dawn</dc:subject>
<meta property="belongs-to-collection" id="c">Dawn</meta>
<meta refines="#c" property="collection-type">series</meta>
<meta refines="#c" property="group-position">2</meta>
</metadata><manifest/><spine/></package>'''


def test_epub3_details_are_read_the_way_koreader_reads_them():
    same = Details("First Light", ("Ann Author",), "Dawn", 2.0, ("Dawn", "Space"), ("eng",), None)
    package = etree.fromstring(OPF3)
    before = etree.tostring(package)
    write_details(package, same)
    assert etree.tostring(package) == before

    other = Details("First Light", ("Ann Author", "Bo Second"), None, None, ("Space",), ("fra",), None)
    write_details(package, other)
    assert _texts(package, "creator") == ["Ann Author", "Bo Second", "Ivy Painter"]
    assert _texts(package, "language") == ["fr"]
    assert _texts(package, "subject") == ["Space"]
    assert [meta.get("refines") for meta in package.iter("{*}meta")] == ["#i"]
    after = etree.tostring(package)
    write_details(package, other)
    assert etree.tostring(package) == after


def test_the_librarys_cover_shows_without_adding_a_page(tmp_path):
    def book(cover):
        path = tmp_path / "book.epub"
        buffer = io.BytesIO(epub_bytes("First Light"))
        with zipfile.ZipFile(buffer) as archive, zipfile.ZipFile(path, "w") as made:
            for name in archive.namelist():
                data = archive.read(name)
                if name == "content.opf" and cover:
                    data = data.replace(b"<manifest>", b'<manifest><item id="cover-image" '
                                        b'href="c.jpg" media-type="image/jpeg"/>')
                made.writestr(name, data)
            if cover:
                made.writestr("c.jpg", cover)
        return str(path)

    library = tmp_path / "cover.jpg"
    library.write_bytes(jpeg_bytes())
    details = Details("First Light", (), None, None, (), (), str(library))
    # The same picture, saved once more by Calibre, is the same cover.
    assert write_copy(book(jpeg_bytes(size=(400, 600))), details, str(tmp_path)) is None
    made = write_copy(book(jpeg_bytes(color=(200, 30, 30))), details, str(tmp_path))
    assert zipfile.ZipFile(made).read("c.jpg") == library.read_bytes()

    # A file without a cover gets the image and no page for it.
    made = write_copy(book(None), details, str(tmp_path))
    with zipfile.ZipFile(made) as archive:
        assert archive.read("cwng-cover.jpg") == library.read_bytes()
        package = etree.fromstring(archive.read("content.opf"))
    assert [item.get("idref") for item in package.iter("{*}itemref")] == ["p"]
    assert write_copy(made, details, str(tmp_path)) is None
