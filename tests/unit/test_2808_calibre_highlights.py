# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Importing the highlights Calibre's own viewer keeps in metadata.db (#2808).

Rows are stored exactly as Calibre's ``save_annotations_for_book`` writes
them, and go through the real route into a real account and library EPUB.
"""

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from cps import annotations, constants, duplicates, ub
from cps.services import calibre_annotations, koreader_xpointer
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit

BOOK = 41
URL = "/annotations/import/calibre"
MADE = datetime(2026, 3, 1, 9, 30, tzinfo=timezone.utc)
# "the same words" stands twice in each chapter, so only a place tells which.
CHAPTERS = (
    "<p>One <i>fine</i> day.</p><p>Here are the same words, first.</p>"
    "<p>And here are the same words, second.</p>",
    "<p>Only here: a singular sentence.</p><p>Again the same words.</p>",
)


def epub():
    manifest = "".join('<item id="c%d" href="c%d.xhtml" media-type="application/xhtml+xml"/>'
                       % (i, i) for i in range(len(CHAPTERS)))
    spine = "".join('<itemref idref="c%d"/>' % i for i in range(len(CHAPTERS)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", (
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>'
            '</rootfiles></container>'))
        archive.writestr("content.opf", (
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata/><manifest>%s</manifest><spine>%s</spine></package>' % (manifest, spine)))
        for i, body in enumerate(CHAPTERS):
            archive.writestr("c%d.xhtml" % i, (
                '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml">'
                '<head><title>t</title></head><body>%s</body></html>' % body))
    return out.getvalue()


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    w.app.register_blueprint(annotations.annotations_bp)
    for module in (annotations, duplicates):
        monkeypatch.setattr(module, "calibre_db", w.cdb)
    w.add_user("admin").role |= constants.ROLE_ADMIN
    w.add_user("alice")
    w.session.commit()
    w.add_book(BOOK, "Marked")
    w.book_file(BOOK, "EPUB").write_bytes(epub())
    w.library = w.cdb.session
    w.library.execute(text(
        "CREATE TABLE annotations (id INTEGER PRIMARY KEY, book INTEGER NOT NULL, "
        "format TEXT NOT NULL COLLATE NOCASE, user_type TEXT NOT NULL, user TEXT NOT NULL, "
        "timestamp REAL NOT NULL, annot_id TEXT NOT NULL, annot_type TEXT NOT NULL, "
        "annot_data TEXT NOT NULL, searchable_text TEXT NOT NULL DEFAULT '', "
        "UNIQUE(book, user_type, user, format, annot_type, annot_id))"))
    w.library.commit()
    yield w
    w.close()


def mark(world, annot_id, words, cfi=None, *, book=BOOK, fmt="EPUB", spine=0, at=MADE,
         reader=("local", "viewer"), kind="highlight", **fields):
    data = {"type": kind, "uuid": annot_id, "highlighted_text": words,
            "timestamp": at.isoformat(), "spine_index": spine,
            "spine_name": "c%d.xhtml" % spine, "start_cfi": cfi, "end_cfi": cfi,
            "style": {"kind": "color", "type": "builtin", "which": "green"}, **fields}
    world.library.execute(text(
        "INSERT OR REPLACE INTO annotations (book, format, user_type, user, timestamp, annot_id, "
        "annot_type, annot_data) VALUES (:b, :f, :t, :u, :s, :i, :k, :d)"),
        {"b": book, "f": fmt, "t": reader[0], "u": reader[1], "s": at.timestamp(),
         "i": annot_id, "k": kind, "d": json.dumps(data)})
    world.library.commit()


def run(world, reader=("local", "viewer"), who="admin", after=0):
    answer = world.browser(who).post(URL, data={
        "user_type": reader[0], "user": reader[1], "after": after})
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return answer.get_json()


def counts(summary):
    return {k: v for k, v in summary.items()
            if v and k not in ("total_seen", "next_after", "books_left")}


def rows(world):
    world.session.expire_all()
    return {row.highlighted_text: row for row in world.session.query(ub.Annotation)}


def test_a_highlight_arrives_with_its_note_colour_time_and_place(world):
    mark(world, "a", "singular sentence", "/2/4/2/1:13", spine=1, notes="keep this")

    assert counts(run(world)) == {"imported": 1}

    row = rows(world)["singular sentence"]
    assert (row.user_id, row.book_id) == (world.session.query(ub.User.id).filter_by(
        name="admin").scalar(), BOOK)
    assert (row.source, row.note_text, row.annotation_type) == ("calibre", "keep this", "highlight")
    assert row.highlight_color == "#C6E09E"
    assert row.created_at == MADE.replace(tzinfo=None)
    assert row.position_type == "koreader_xpointer"
    assert row.start_xpointer.startswith("/body/DocFragment[2]/body/p[1]/text()")


@pytest.mark.parametrize("cfi, paragraph", [("/2/4/4/1:9", 2), ("/2/4/6/1:13", 3)])
def test_calibres_position_decides_between_repeated_words(world, cfi, paragraph):
    mark(world, "a", "the same words", cfi)
    run(world)
    assert "/p[%d]/" % paragraph in rows(world)["the same words"].start_xpointer


def test_words_made_in_another_format_are_placed_by_their_text(world):
    # A converted format has other files and positions.
    mark(world, "a", "singular sentence", "/2/4/2/2/2/1:4", fmt="AZW3", spine_name="text/part7.html")
    assert counts(run(world)) == {"imported": 1}
    assert rows(world)["singular sentence"].position_type == "koreader_xpointer"


def test_words_that_are_not_in_the_book_or_could_be_either_place_are_kept_unplaced(world):
    mark(world, "a", "words from an older edition", "/2/4/2/1:0")
    mark(world, "b", "the same words")
    assert counts(run(world)) == {"imported": 2, "unplaced": 2}
    for row in rows(world).values():
        assert (row.position_type, row.start_xpointer) == ("text_quote", None)
        assert json.loads(row.text_quote)["exact"] == row.highlighted_text


def test_a_highlight_without_a_place_gets_one_once_the_book_has_the_words(world):
    file = world.book_file(BOOK, "EPUB")
    good = file.read_bytes()
    file.unlink()
    mark(world, "a", "singular sentence", "/2/4/2/1:13", spine=1)
    assert counts(run(world)) == {"imported": 1, "unplaced": 1}
    file.write_bytes(good)
    assert counts(run(world)) == {"updated": 1}
    assert rows(world)["singular sentence"].position_type == "koreader_xpointer"


def test_importing_twice_and_the_same_highlight_under_two_readers_or_formats_is_one(world):
    mark(world, "a", "singular sentence", spine=1)
    mark(world, "a", "singular sentence", spine=1, fmt="AZW3")
    mark(world, "a", "singular sentence", spine=1, reader=("web", "bob"))
    assert counts(run(world)) == {"imported": 1}
    assert counts(run(world)) == {"skipped_existing": 1}
    assert counts(run(world, reader=("web", "bob"))) == {"skipped_existing": 1}
    assert len(rows(world)) == 1


def test_a_later_change_in_calibre_wins_and_a_later_change_here_is_kept(world):
    mark(world, "a", "singular sentence", spine=1, notes="first")
    run(world)
    mark(world, "a", "singular sentence", spine=1, notes="older", at=MADE + timedelta(days=1))
    assert counts(run(world)) == {"skipped_newer_server": 1}
    assert rows(world)["singular sentence"].note_text == "first"
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    mark(world, "a", "singular sentence", spine=1, notes="second", at=later)
    assert counts(run(world)) == {"updated": 1}
    assert rows(world)["singular sentence"].note_text == "second"


def test_a_highlight_deleted_here_stays_deleted(world):
    mark(world, "a", "singular sentence", spine=1)
    run(world)
    rows(world)["singular sentence"].hidden = True
    world.session.commit()
    assert counts(run(world)) == {"skipped_hidden": 1}
    assert rows(world)["singular sentence"].hidden


def test_removed_highlights_bookmarks_and_broken_rows_are_left_out(world):
    mark(world, "gone", "", removed=True)
    mark(world, "spot", "x", kind="bookmark")
    mark(world, "a", "singular sentence", spine=1)
    world.library.execute(text("INSERT INTO annotations (book, format, user_type, user, timestamp, "
                               "annot_id, annot_type, annot_data) VALUES "
                               "(41, 'EPUB', 'local', 'viewer', 1, 'bad', 'highlight', '{')"))
    world.library.commit()
    assert calibre_annotations.readers(world.library) == [
        {"user_type": "local", "user": "viewer", "highlights": 1, "books": 1}]
    assert counts(run(world)) == {"imported": 1}


def test_a_highlight_of_a_book_that_is_gone_is_counted_not_imported(world):
    mark(world, "a", "singular sentence", book=999)
    assert counts(run(world)) == {"skipped_orphan": 1}
    assert not rows(world)


def test_a_long_import_continues_where_the_last_call_stopped(world, monkeypatch):
    for book in (42, 43):
        world.add_book(book, "Book %d" % book)
    for book in (41, 42, 43):
        mark(world, "a", "words of %d" % book, book=book)
    # Every look at the clock finds the time used up: one book per call.
    ticks = iter(range(0, 10000, 100))
    monkeypatch.setattr(calibre_annotations.time, "monotonic", lambda: next(ticks))
    after, left = 0, []
    while after is not None:
        summary = run(world, after=after)
        after = summary["next_after"]
        left.append(summary["books_left"])
    assert left == [2, 1, 0]
    assert len(rows(world)) == 3


def test_a_reader_gets_the_highlight_and_may_send_it_back_but_not_invent_one(world):
    mark(world, "a", "singular sentence", "/2/4/2/1:13", spine=1)
    run(world)
    sync = "/kosync/syncs/annotations"
    headers = world.basic("admin")
    pulled = world.client.get("%s/%d" % (sync, BOOK), headers=headers).get_json()["annotations"]
    assert [(row["source"], row["highlighted_text"]) for row in pulled] == [
        ("calibre", "singular sentence")]

    def push(payload):
        return world.client.put(sync, headers=headers, json={
            "document": str(BOOK), "annotations": [payload]})
    assert push(dict(pulled[0], note_text="from the reader")).status_code == 200
    assert rows(world)["singular sentence"].note_text == "from the reader"
    assert push(dict(pulled[0], annotation_id="invented")).status_code == 400
    assert len(rows(world)) == 1


def test_only_an_admin_can_import(world):
    mark(world, "a", "singular sentence", spine=1)
    names = "/api/annotations/calibre-readers"
    assert world.browser("admin").get(names).get_json()["readers"][0]["user"] == "viewer"
    assert world.browser("alice").get(names).status_code == 403
    answer = world.browser("alice").post(URL, data={"user_type": "local", "user": "viewer"})
    assert answer.status_code == 403
    assert not rows(world)


def test_a_library_calibre_never_gave_the_table_offers_nothing(world):
    world.library.execute(text("DROP TABLE annotations"))
    world.library.commit()
    assert calibre_annotations.readers(world.library) == []


@pytest.mark.parametrize("path", ["", "/2", "/2/4/99/1:0", "/2/4/2/1:9999", "nonsense", "/2/4,/2,/3:1"])
def test_a_calibre_position_that_does_not_fit_the_file_is_no_position(world, path):
    assert koreader_xpointer.solid_index_of_document_cfi(
        world.book_file(BOOK, "EPUB"), "c0.xhtml", path) is None
