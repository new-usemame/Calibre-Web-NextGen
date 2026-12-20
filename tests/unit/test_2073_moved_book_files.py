# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later

"""A book whose files moved while the catalog did not can be found again (#2073)."""

import contextlib
import errno

import pytest

from cps import constants, db
from cps.services import moved_files_repair as repair
from tests.unit.koreader_library_world import LibraryWorld


@pytest.fixture
def world(monkeypatch, tmp_path):
    from cps.api import cover_flags, moved_files

    library = LibraryWorld(monkeypatch, tmp_path)
    library.enable_web()
    admin = library.add_user("admin")
    admin.role |= constants.ROLE_ADMIN
    library.add_user("reader")
    from cps import ub
    ub.session.commit()
    library.cleared = []
    monkeypatch.setattr(moved_files, "calibre_db", library.cdb)
    monkeypatch.setattr(moved_files, "metadata_db_write_lock", contextlib.nullcontext)
    monkeypatch.setattr(moved_files.helper, "clear_cover_thumbnail_cache", library.cleared.append)
    monkeypatch.setattr(moved_files.config, "get_book_path", lambda: str(library.root))
    monkeypatch.setattr(cover_flags.config, "config_use_google_drive", False, raising=False)
    yield library
    library.close()


def _post(world, action, body=None, user="admin"):
    return world.browser(user).post("/api/v1/admin/moved-files/" + action, json=body or {})


def _scan(world):
    answer = _post(world, "scan")
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return {book["id"]: book for book in answer.get_json()["books"]}


def _repair(world, *books):
    answer = _post(world, "repair", {"books": [
        {key: book[key] for key in ("id", "folder", "names", "certain", "evidence")} for book in books]})
    assert answer.status_code == 200, answer.get_data(as_text=True)
    world.session.expire_all()
    return answer.get_json()


def _move(world, book, title, *, stem=None, author=None):
    """Rename the folder and files on disk only, as a rename that was never saved leaves them."""
    old = world.root / book.path
    new = world.root / (author or book.path.split("/")[0]) / ("%s (%d)" % (title, book.id))
    new.parent.mkdir(exist_ok=True)
    old.rename(new)
    for file in list(new.iterdir()):
        if stem and file.name != "cover.jpg":
            file.rename(new / (stem + file.suffix))
    return new


def _opf(folder, uuid):
    (folder / "metadata.opf").write_text(
        '<package xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">'
        '<metadata><dc:identifier opf:scheme="calibre" id="c">7</dc:identifier>'
        '<dc:identifier opf:scheme="uuid" id="uuid_id">%s</dc:identifier></metadata></package>' % uuid)


def test_a_renamed_folder_is_found_and_the_book_opens_again(world):
    book = world.add_book(7, "The Club. A Novel", formats=("EPUB", "PDF"))
    world.add_book(8, "Untouched")
    folder = _move(world, book, "The Club", stem="The Club - Ann Author")
    _opf(folder, book.uuid)

    found = _scan(world)

    assert list(found) == [7]
    assert found[7]["state"] == "found"
    assert found[7]["certain"] is True
    assert found[7]["folder"] == "Ann Author/The Club (7)"
    before = world.session.get(db.Books, 7).last_modified
    assert _repair(world, found[7]) == {"fixed": 1, "skipped": 0}
    assert world.book_file(7, "EPUB").is_file()
    assert world.book_file(7, "PDF").is_file()
    assert world.session.get(db.Books, 7).last_modified != before
    assert world.cleared == [7]
    assert _scan(world) == {}


def test_a_book_moved_to_another_author_is_found(world):
    book = world.add_book(7, "Dune")
    _move(world, book, "Dune", author="Frank Herbert")
    found = _scan(world)
    assert found[7]["folder"] == "Frank Herbert/Dune (7)"
    assert found[7]["certain"] is False, "nothing in the folder says whose it is"


def test_only_the_file_name_differs(world):
    book = world.add_book(7, "Dune", formats=("EPUB", "PDF"))
    (world.root / book.path / "Dune - Ann Author.epub").rename(world.root / book.path / "Dune.epub")
    found = _scan(world)
    assert found[7]["names"] == {"EPUB": "Dune", "PDF": "Dune - Ann Author"}
    _repair(world, found[7])
    assert world.book_file(7, "EPUB").name == "Dune.epub"
    assert world.book_file(7, "PDF").is_file()


def test_a_leftover_folder_of_another_book_with_the_same_id_is_not_offered(world):
    book = world.add_book(7, "New Book")
    folder = _move(world, book, "Deleted Long Ago")
    _opf(folder, "another-uuid")
    found = _scan(world)
    assert found[7]["state"] == "missing"
    assert found[7]["lost"] == ["EPUB"]


def test_the_folder_with_the_books_own_uuid_wins_and_two_unknown_ones_are_not_guessed(world):
    book = world.add_book(7, "Dune")
    first = _move(world, book, "First")
    second = first.parent / "Second (7)"
    second.mkdir()
    (second / "x.epub").write_bytes(b"x")
    assert _scan(world)[7]["state"] == "several"
    _opf(second, book.uuid)
    assert _scan(world)[7]["folder"] == "Ann Author/Second (7)"


def test_a_folder_another_book_uses_is_not_offered(world):
    book = world.add_book(7, "Dune")
    folder = _move(world, book, "Shared")
    other = world.add_book(9, "Other")
    other.path = "Ann Author/" + folder.name
    world.session.commit()
    assert _scan(world)[7]["state"] == "several"


def test_files_that_are_really_gone_are_listed_without_an_offer(world):
    book = world.add_book(7, "Dune", formats=("EPUB", "PDF"))
    (world.root / book.path / "Dune - Ann Author.pdf").unlink()
    found = _scan(world)
    assert (found[7]["state"], found[7]["lost"]) == ("missing", ["PDF"])


def test_a_book_without_files_in_the_catalog_is_not_a_problem(world):
    world.add_book(8, "Untouched")
    book = world.add_book(7, "On Paper", formats=())
    (world.root / book.path / "cover.jpg").unlink()
    (world.root / book.path).rmdir()
    assert _scan(world) == {}


def test_a_name_the_drive_opens_under_another_spelling_is_fine(world, monkeypatch):
    world.add_book(7, "Dune")
    real = repair._Disk.files
    monkeypatch.setattr(repair._Disk, "files", lambda self, folder: {
        name.upper() if name.endswith(".epub") else name for name in real(self, folder)})
    assert _scan(world) == {}


@pytest.mark.parametrize("how", ["empty", "gone", "error"])
def test_nothing_is_said_about_books_while_the_drive_is_away(world, monkeypatch, tmp_path, how):
    world.add_book(7, "Dune")
    from cps.api import moved_files
    if how == "error":
        def broken(self, folder):
            raise repair.LibraryUnavailable(errno.EIO, "Input/output error")
        monkeypatch.setattr(repair._Disk, "files", broken)
    else:
        away = tmp_path / "away"
        if how == "empty":
            away.mkdir()
        monkeypatch.setattr(moved_files.config, "get_book_path", lambda: str(away))
    answer = _post(world, "scan")
    assert answer.status_code == 503
    assert answer.get_json()["error"]["code"] == "library_unavailable"


def test_a_drive_that_goes_away_during_the_scan_stops_it(world, monkeypatch):
    world.add_book(7, "Dune")
    real = repair._folders
    reads = []

    def folders(path):
        reads.append(path)
        if len(reads) > 1:
            raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")
        return real(path)
    monkeypatch.setattr(repair, "_folders", folders)
    assert _post(world, "scan").status_code == 503


def test_a_book_that_changed_since_the_scan_is_left_alone(world):
    book = world.add_book(7, "Dune")
    folder = _move(world, book, "Dune Two")
    found = _scan(world)
    folder.rename(folder.parent / "Dune Three (7)")
    assert _repair(world, found[7]) == {"fixed": 0, "skipped": 1}
    assert world.session.get(db.Books, 7).path == "Ann Author/Dune (7)"


def test_an_edit_between_the_look_and_the_write_is_kept(world):
    book = world.add_book(7, "Dune")
    _move(world, book, "Dune Two")
    findings, __ = repair.scan(repair.catalog_books(world.session), str(world.root))
    book.path = "Ann Author/Edited (7)"
    world.session.commit()
    assert repair.apply(world.session, findings, write_lock=contextlib.nullcontext,
                        on_fixed=lambda _id: None) == []
    assert world.session.get(db.Books, 7).path == "Ann Author/Edited (7)"


def test_a_long_scan_goes_on_where_it_stopped(world, monkeypatch):
    from cps.api import moved_files
    for book_id in (5, 6, 7):
        _move(world, world.add_book(book_id, "Book %d" % book_id), "Moved %d" % book_id)
    monkeypatch.setattr(moved_files, "SCAN_SECONDS", -1)
    seen, after, calls = [], 0, 0
    while after is not None:
        part = _post(world, "scan", {"after": after}).get_json()
        seen += [book["id"] for book in part["books"]]
        after, calls = part["next_after"], calls + 1
    assert (seen, calls) == ([5, 6, 7], 3)


def test_only_an_admin_may_scan_or_repair(world):
    book = world.add_book(7, "Dune")
    _move(world, book, "Dune Two")
    found = _scan(world)
    assert _post(world, "scan", user="reader").status_code == 403
    assert _post(world, "repair", {"books": [found[7]]}, user="reader").status_code == 403
    assert world.session.get(db.Books, 7).path == "Ann Author/Dune (7)"


def test_conflicting_opf_blocks_same_folder_repair(world):
    book = world.add_book(7, "Dune")
    folder = world.root / book.path
    (folder / "Dune - Ann Author.epub").rename(folder / "Other.epub")
    _opf(folder, "a-different-book")
    assert _scan(world)[7]["state"] != "found"


@pytest.mark.parametrize("part", ["author", "folder", "file", "metadata"])
def test_repair_does_not_follow_external_symlinks(world, tmp_path, part):
    book = world.add_book(7, "Dune")
    world.add_book(8, "Untouched")
    folder = _move(world, book, "Moved", author="New Author")
    _opf(folder, book.uuid)
    link = {"author": folder.parent, "folder": folder, "file": next(folder.glob("*.epub")),
            "metadata": folder / "metadata.opf"}[part]
    outside = tmp_path / "external"
    link.rename(outside)
    link.symlink_to(outside)
    assert _scan(world)[7]["state"] != "found"


def test_confirmation_cannot_lose_identity_evidence(world):
    book = world.add_book(7, "Dune")
    folder = _move(world, book, "Moved")
    _opf(folder, book.uuid)
    preview = _scan(world)[7]
    assert preview["certain"]
    (folder / "metadata.opf").unlink()
    result = _post(world, "repair", {"books": [preview]})
    assert result.get_json()["fixed"] == 0
    assert result.get_json()["skipped"] == 1


@pytest.mark.parametrize("comment", [True, False])
def test_only_real_metadata_identifiers_can_confirm_a_repair(world, comment):
    book = world.add_book(7, "Dune")
    folder = _move(world, book, "Moved")
    _opf(folder, "different-book")
    opf = folder / "metadata.opf"
    xml = opf.read_text().replace('scheme="uuid"', 'scheme = "uuid"')
    if comment:
        xml = xml.replace('<metadata>', '<metadata><!-- <dc:identifier opf:scheme="uuid">'
                          + book.uuid + '</dc:identifier> -->')
    opf.write_text(xml)
    assert _scan(world)[7]["state"] != "found"


def test_conflicting_uuid_with_padded_scheme_is_not_ignored(world):
    book = world.add_book(7, "Dune")
    folder = _move(world, book, "Moved")
    _opf(folder, book.uuid)
    opf = folder / "metadata.opf"
    opf.write_text(opf.read_text().replace(
        '</metadata>', '<dc:identifier opf:scheme=" UUID ">another-book</dc:identifier></metadata>'))
    assert _scan(world)[7]["state"] != "found"
