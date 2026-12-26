# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""EPUBs a CrossPoint reader downloads get pictures it can show (#3170)."""
import io
import random
import time
import tracemalloc
import zipfile

import pytest
from PIL import Image

from cps import config, opds
from cps.progress_syncing.checksums import calculate_koreader_partial_md5
from cps.services import small_screen_epub
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit

CROSSPOINT = {"User-Agent": "CrossPoint-ESP32-2.0.0"}
PROSE = "<p>Save it as <b>photo.webp</b>, then see url(photo.webp).</p>"
PAGE = (
    '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
    "<head><style>.a { background: url('../img/photo.webp') }</style></head><body>" + PROSE +
    '<p><img alt="x" src="../img/photo.webp"/><img src="../img/big%20one.jpg"/>'
    '<img src="../img/line.png"/><img src="../img/broken.jpg"/></p></body></html>')


def picture(size, image_format, mode="RGB", **options):
    noise = random.Random(7).randbytes(64 * 96)
    image = Image.frombytes("L", (64, 96), noise).resize(size).convert(mode)
    out = io.BytesIO()
    image.save(out, image_format, **options)
    return out.getvalue()


@pytest.fixture(scope="module")
def members():
    return {
        "mimetype": b"application/epub+zip",
        "META-INF/container.xml": b'<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>',
        "OPS/book.opf": (
            b'<package><manifest><item id="w" href="img/photo.webp" media-type="image/webp"/>'
            b'<item id="b" href="img/big%20one.jpg" media-type="image/jpeg"/></manifest></package>'),
        "OPS/text/page.xhtml": PAGE.encode(),
        "OPS/text/plain.xhtml": b"<html><body><p>caf\xe9 in Latin-1</p></body></html>",
        "OPS/img/photo.webp": picture((300, 400), "WEBP"),
        # Taken already, so the WebP picture can't become photo.jpg.
        "OPS/img/photo.jpg": picture((100, 100), "JPEG", "L"),
        "OPS/img/big one.jpg": picture((3000, 4000), "JPEG", progressive=True),
        "OPS/img/line.png": picture((200, 100), "PNG", "L"),
        "OPS/img/broken.jpg": b"not a picture",
    }


def write_epub(path, members):
    with zipfile.ZipFile(path, "w") as book:
        for name, data in members.items():
            book.writestr(name, data)
    return path


def read_epub(source):
    with zipfile.ZipFile(source) as book:
        assert book.testzip() is None
        return {name: book.read(name) for name in book.namelist()}


def opened(data):
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def test_pictures_fit_the_screen_and_the_rest_of_the_book_is_untouched(members, tmp_path):
    source = write_epub(tmp_path / "in.epub", members)
    assert small_screen_epub.rewrite(source, tmp_path / "out.epub")
    result = read_epub(tmp_path / "out.epub")

    assert next(iter(result)) == "mimetype"
    big = opened(result["OPS/img/big one.jpg"])
    assert (big.format, big.mode, big.size) == ("JPEG", "L", (540, 720))
    assert not big.info.get("progressive")

    # WebP is a format the reader can't decode, so it is a new file, and only
    # the links to it follow; the same name in the text stays.
    assert "OPS/img/photo.webp" not in result
    assert opened(result["OPS/img/photo-2.jpg"]).size == (300, 400)
    page = result["OPS/text/page.xhtml"].decode()
    assert page == PAGE.replace("../img/photo.webp", "../img/photo-2.jpg")
    assert PROSE in page
    assert b'href="img/photo-2.jpg" media-type="image/jpeg"' in result["OPS/book.opf"]

    for name in ("META-INF/container.xml", "OPS/text/plain.xhtml", "OPS/img/photo.jpg",
                 "OPS/img/line.png", "OPS/img/broken.jpg"):
        assert result[name] == members[name], name


def test_the_same_book_gives_the_same_file(members, tmp_path):
    """The reader resumes a broken download, so both halves must match."""
    source = write_epub(tmp_path / "in.epub", members)
    for name in ("one.epub", "two.epub"):
        assert small_screen_epub.rewrite(source, tmp_path / name)
    assert (tmp_path / "one.epub").read_bytes() == (tmp_path / "two.epub").read_bytes()


@pytest.mark.parametrize("size, expected", [
    ((2000, 1000), (960, 480)),   # wide: sharp when the reader is turned
    ((1000, 2000), (480, 960)),
])
def test_a_picture_fills_the_screen_either_way_up(size, expected):
    data, _format = small_screen_epub.convert_picture(picture(size, "JPEG"))
    assert opened(data).size == expected


def test_transparency_becomes_white_and_a_camera_turn_is_applied():
    out = io.BytesIO()
    Image.new("RGBA", (1200, 1200), (0, 0, 0, 0)).save(out, "PNG")
    data, _format = small_screen_epub.convert_picture(out.getvalue())
    assert opened(data).getextrema() == (255, 255)

    exif = Image.Exif()
    exif[0x0112] = 6
    data, _format = small_screen_epub.convert_picture(picture((1600, 800), "JPEG", exif=exif))
    assert opened(data).size == (480, 960)


def test_stylesheet_links_follow_the_picture():
    css = b"a{background:url(i/a(1).webp)} b{background:url( \"i/a(1).webp\" )} c{background:url(i/b.webp)}"
    changed = small_screen_epub._with_new_links(
        "OPS/main.css", css, {"OPS/i/a(1).webp": "OPS/i/a(1).jpg", "OPS/i/b.webp": "OPS/i/b.jpg"})
    assert changed == (b"a{background:url(i/a(1).webp)} b{background:url( \"i/a%281%29.jpg\" )}"
                       b" c{background:url(i/b.jpg)}")


@pytest.mark.parametrize("text", ["<style>", "url(", "url('", "<a ", ' src="', "url(  "])
def test_a_hostile_page_does_not_hold_up_the_server(text):
    page = ("<a" + text * 400_000 + ">").encode()
    started = time.process_time()
    for name in ("p.xhtml", "p.css"):
        small_screen_epub._with_new_links(name, page, {"a.webp": "a.jpg"})
    assert time.process_time() - started < 10


def test_a_picture_too_big_to_decode_is_left_alone():
    out = io.BytesIO()
    Image.new("1", (8000, 8000)).save(out, "PNG")
    assert small_screen_epub.convert_picture(out.getvalue()) is None


def test_a_page_too_big_to_relink_leaves_the_book_as_it_is(members, tmp_path, monkeypatch):
    monkeypatch.setattr(small_screen_epub, "MAX_MARKUP_BYTES", 100)
    assert not small_screen_epub.rewrite(write_epub(tmp_path / "in.epub", members), tmp_path / "out.epub")


def test_a_member_larger_than_it_claims_is_not_unpacked_whole(members, tmp_path):
    source = write_epub(tmp_path / "in.epub", members)
    with zipfile.ZipFile(source, "a", zipfile.ZIP_DEFLATED) as book:
        book.writestr("OPS/img/bomb.jpg", bytes(200 * 1024 * 1024))
        # The claim is written to the zip's directory on closing.
        book.getinfo("OPS/img/bomb.jpg").file_size = 1000
    tracemalloc.start()
    try:
        with pytest.raises(zipfile.BadZipFile):
            small_screen_epub.rewrite(source, tmp_path / "out.epub")
        assert tracemalloc.get_traced_memory()[1] < 100 * 1024 * 1024
    finally:
        tracemalloc.stop()


def test_a_book_packed_in_a_way_epub_does_not_allow_is_left_alone(members, tmp_path):
    source = write_epub(tmp_path / "in.epub", members)
    with zipfile.ZipFile(source, "a", zipfile.ZIP_LZMA) as book:
        book.writestr("OPS/extra.txt", b"x")
    assert small_screen_epub.rewrite(source, tmp_path / "out.epub") is False


def test_old_copies_make_room_for_new_ones(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(small_screen_epub, "CACHE_LIMIT_BYTES", 250)
    for age, name in enumerate(("new", "middle", "old")):
        (tmp_path / (name + ".epub")).write_bytes(b"x" * 100)
        os.utime(tmp_path / (name + ".epub"), (1000 - age, 1000 - age))
    small_screen_epub._trim_cache(str(tmp_path), keep=str(tmp_path / "new.epub"))
    assert sorted(path.stem for path in tmp_path.iterdir()) == ["middle", "new"]


@pytest.fixture
def world(monkeypatch, tmp_path, members):
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    world.app.register_blueprint(opds.opds)
    monkeypatch.setattr(opds, "calibre_db", world.cdb)
    for name, value in (("config_embed_metadata", False), ("config_binariesdir", ""),
                        ("config_crosspoint_pictures", True), ("config_unicode_filename", False)):
        monkeypatch.setattr(config, name, value, raising=False)
    monkeypatch.setattr(small_screen_epub.FileSystem, "_cache_dir", str(tmp_path / "cache"))
    registered = world.registered = {}
    monkeypatch.setattr(
        "cps.progress_syncing.calculate_and_store_checksum",
        lambda *, book_id, file_path, **_: registered.setdefault(
            calculate_koreader_partial_md5(file_path), book_id))
    world.add_user("ada")
    world.add_book(1, "Atlas")
    write_epub(world.book_file(1, "EPUB"), members)
    yield world
    world.close()


def download(world, **headers):
    response = world.app.test_client().get(
        "/opds/download/1/epub/", headers={**world.basic("ada"), **headers})
    assert response.status_code == 200
    return response.data


def test_only_a_crosspoint_reader_gets_the_small_copy(world, monkeypatch, tmp_path):
    original = world.book_file(1, "EPUB").read_bytes()
    assert download(world) == original

    small = download(world, **CROSSPOINT)
    assert "OPS/img/photo-2.jpg" in read_epub(io.BytesIO(small))
    assert world.book_file(1, "EPUB").read_bytes() == original

    # Progress sync finds the book by the file the reader holds.
    (tmp_path / "held.epub").write_bytes(small)
    assert world.registered[calculate_koreader_partial_md5(str(tmp_path / "held.epub"))] == 1

    # The second download is the stored copy, not a second conversion.
    monkeypatch.setattr(small_screen_epub, "rewrite", lambda *_: pytest.fail("converted again"))
    assert download(world, **CROSSPOINT) == small

    monkeypatch.setattr(config, "config_crosspoint_pictures", False)
    assert download(world, **CROSSPOINT) == original


@pytest.mark.parametrize("user_agent", [
    "CrossInk-ESP32-2.0.0",
    "InkPoint-ESP32-1.0.0",
    "CrossMux-X4-1.3.0",
    "CrossPlay-ESP32-0.4.1",
    "WitchReader-ESP32-1.2.0",
    "Biscuit-ESP32-1.0.0",
])
def test_a_crosspoint_fork_gets_the_small_copy_too(world, user_agent):
    small = download(world, **{"User-Agent": user_agent})
    assert "OPS/img/photo-2.jpg" in read_epub(io.BytesIO(small))


@pytest.mark.parametrize("user_agent", [
    None, "", "KOReader/2024.11", "Mozilla/5.0 (CrossPoint-ESP32-2.0.0)", "CrossInkwell/1.0"])
def test_other_readers_are_not_taken_for_crosspoint(user_agent):
    assert not small_screen_epub.wanted_by(user_agent)


def test_a_cut_download_continues_with_the_same_file(world):
    def get(**headers):
        return world.app.test_client().get("/opds/download/1/epub/", headers={
            **world.basic("ada"), **CROSSPOINT, **headers})

    original = world.book_file(1, "EPUB").read_bytes()
    assert get(Range="bytes=1000-").data == original[1000:]

    first = get()
    rest = get(**{"Range": "bytes=1000-", "If-Range": first.headers["ETag"]})
    assert rest.status_code == 206
    assert first.data[:1000] + rest.data == first.data


def test_a_replaced_book_is_converted_again(world, members):
    first = download(world, **CROSSPOINT)
    write_epub(world.book_file(1, "EPUB"), {**members, "OPS/text/new.xhtml": b"<p>new</p>"})
    second = download(world, **CROSSPOINT)
    assert second != first
    assert "OPS/text/new.xhtml" in read_epub(io.BytesIO(second))


def test_the_original_is_sent_when_the_copy_takes_too_long_or_fails(world, monkeypatch):
    original = world.book_file(1, "EPUB").read_bytes()

    def late(*_args, **_kwargs):
        raise TimeoutError

    monkeypatch.setattr(small_screen_epub.parallel, "run_blocking", late)
    assert download(world, **CROSSPOINT) == original


def test_a_damaged_book_is_sent_as_it_is(world):
    world.book_file(1, "EPUB").write_bytes(b"not a zip")
    assert download(world, **CROSSPOINT) == b"not a zip"
