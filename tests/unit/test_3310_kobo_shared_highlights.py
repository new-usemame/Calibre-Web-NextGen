# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""#3310: a Kobo with "Share my highlights" ticked, through the reading-services routes.

What it is sent replaces everything it holds for the book, and an upload that got
lost doesn't show (measured on a Clara BW). So these tests are mostly about when
the Kobo must NOT be told to fetch a book again.
"""

import json
import re
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from flask import g

from cps import ub
import cps.readingservices as rs
from cps.services import kobo_removal, kobo_shared_highlights as sharing, kobo_shared_placement
from tests.unit.test_share_place_kobo_device_only_highlights import (  # noqa: F401 - fixtures
    A_OWN, BOOK_ID, BROWSER, KINDLE, KOBO_A, KOBO_B, OWNED, USER_ID, _book_state, _get, _ids,
    _rows, app, session,
)

pytestmark = pytest.mark.unit

LINE = "Paragraph {}: the quiet meadow beside the river. Nobody spoke."
CONTAINER = ('<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             '<rootfiles><rootfile full-path="OEBPS/content.opf" '
             'media-type="application/oebps-package+xml"/></rootfiles></container>')
OPF = ('<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><manifest><item id="c" '
       'href="chapter.xhtml" media-type="application/xhtml+xml"/></manifest>'
       '<spine><itemref idref="c"/></spine></package>')


def _file(path, *, spans):
    body = "".join(
        "<p>%s</p>" % ('<span class="koboSpan" id="kobo.%d.1">%s</span>' % (n, LINE.format(n))
                       if spans else LINE.format(n)) for n in range(1, 6))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", OPF)
        z.writestr("OEBPS/chapter.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                   "<title>t</title></head><body>%s</body></html>" % body)


@pytest.fixture
def kobo(app, session, monkeypatch, tmp_path):  # noqa: F811
    """Kobo A, the Kindle and the web reader share; Kobo B doesn't."""
    (tmp_path / "book").mkdir()
    _file(tmp_path / "book" / "b.epub", spans=False)
    _file(tmp_path / "book" / "b.kepub", spans=True)
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, path="book", data=[
        SimpleNamespace(format="EPUB", name="b"), SimpleNamespace(format="KEPUB", name="b")])
    monkeypatch.setattr(kobo_shared_placement, "_book", lambda _id: book)
    monkeypatch.setattr("cps.config.get_book_path", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(rs.config, "config_kobo_proxy", False, raising=False)
    monkeypatch.setattr(rs, "resolve_entitlement_ownership",
                        lambda content_id: book if content_id == OWNED else None)
    monkeypatch.setattr(rs, "get_book_by_entitlement_id", lambda _id: book)
    monkeypatch.setattr(sharing, "_STARTED", -10_000)
    for store in (sharing._opened, sharing._unstored, sharing._named):
        store.clear()
    _book_state(session, sticky=True)
    _rows(session)
    for name in ("kindle-1", "web-1", "legacy-web"):
        row = _stored(session, name)
        start = LINE.format(3).index("quiet meadow")
        row.highlighted_text, row.note_text = "quiet meadow", "note of " + name
        row.content_id = row.start_container_path = row.end_container_path = None
        row.start_xpointer = "/body/DocFragment[1]/body/p[3]/text().%d" % start
        row.end_xpointer = "/body/DocFragment[1]/body/p[3]/text().%d" % (start + 12)
    row = _stored(session, "b-1")
    row.highlighted_text, row.start_offset = LINE.format(3)[:12], 0
    for device_id in (KOBO_A, KINDLE, BROWSER):
        session.get(ub.Device, device_id).share_highlights = True
    kobo_removal.record_upload(KOBO_A, BOOK_ID)
    session.commit()
    return SimpleNamespace(app=app, session=session, etag=None)


def _stored(session, name):  # noqa: F811
    session.commit()
    session.expire_all()
    return session.query(ub.Annotation).filter_by(annotation_id=name).one()


def _fetch(world):
    response = _get(world.app, KOBO_A)
    world.etag = response.headers["ETag"]
    return {row["id"]: row for row in json.loads(response.get_data())["annotations"]}


def _check(world, *, etag=None, others=0):
    entries = [{"ContentId": OWNED, "etag": etag or world.etag}]
    entries += [{"ContentId": "00000000-0000-0000-0000-%012d" % n, "etag": 'W/"9"'}
                for n in range(others)]
    with world.app.test_request_context("/api/v3/content/checkforchanges", method="POST",
                                        json=entries):
        g.annotation_origin_device_id = KOBO_A
        return rs._handle_check_for_changes().get_json()


def _open(world):
    sharing.note_state_request(KOBO_A, BOOK_ID, "GET")
    return _check(world)


def _close(world):
    sharing.note_state_request(KOBO_A, BOOK_ID, "PUT")
    return _check(world)


def _patch(world, **body):
    with world.app.test_request_context(f"/api/v3/content/{OWNED}/annotations", method="PATCH",
                                        json=body):
        g.annotation_origin_device_id = KOBO_A
        return rs.handle_annotations.__wrapped__(OWNED).status_code


def _note(world, name, text, editor=KINDLE):
    row = _stored(world.session, name)
    row.note_text, row.last_editor_device_id = text, editor
    row.content_revision += 1
    world.session.commit()


def test_it_gets_the_others_highlights_on_the_same_words(kobo):
    rows = _fetch(kobo)

    assert set(rows) == A_OWN | {"kindle-1", "web-1", "legacy-web"}
    span = rows["kindle-1"]["location"]["span"]
    assert span["chapterFilename"] == "OEBPS/chapter.xhtml"
    assert span["startPath"] == span["endPath"] == "span#kobo\\.3\\.1"
    assert LINE.format(3)[span["startChar"]:span["endChar"]] == "quiet meadow"
    assert rows["kindle-1"]["noteText"] == "note of kindle-1"
    assert set(_ids(_get(kobo.app, KOBO_B))) == {"b-1", "legacy-kobo"}


def test_a_highlight_whose_words_are_not_in_the_book_is_left_out(kobo):
    _stored(kobo.session, "kindle-1").highlighted_text = "words of another edition"
    kobo.session.commit()

    assert "kindle-1" not in _fetch(kobo)


def test_the_book_is_named_once_after_a_change_elsewhere(kobo):
    _fetch(kobo)
    assert _open(kobo) == []

    _note(kobo, "kindle-1", "edited")

    assert _open(kobo) == [OWNED]
    assert _fetch(kobo)["kindle-1"]["noteText"] == "edited"
    assert _open(kobo) == []


def test_a_note_added_elsewhere_to_its_own_highlight_is_sent_as_a_note(kobo):
    _note(kobo, "a-1", "added on the Kindle")
    row = _fetch(kobo)["a-1"]
    assert (row["type"], row["noteText"]) == ("note", "added on the Kindle")


def test_its_own_new_highlight_does_not_name_the_book(kobo):
    _fetch(kobo)
    _stored(kobo.session, "a-1").note_text = "written on the Kobo"
    kobo.session.commit()
    assert _open(kobo) == []


def test_its_own_highlight_deleted_elsewhere_goes(kobo):
    _fetch(kobo)
    row = _stored(kobo.session, "a-1")
    row.hidden, row.last_editor_device_id = True, KINDLE
    kobo.session.commit()

    assert _open(kobo) == [OWNED]
    assert "a-1" not in _fetch(kobo)
    assert _open(kobo) == []


def test_it_settles_when_the_books_last_highlight_is_deleted_elsewhere(kobo):
    kobo.session.query(ub.Annotation).filter(ub.Annotation.annotation_id != "a-1").delete()
    kobo.session.commit()
    _fetch(kobo)
    row = _stored(kobo.session, "a-1")
    row.hidden, row.last_editor_device_id = True, KINDLE
    kobo.session.commit()

    assert _open(kobo) == [OWNED]
    assert _fetch(kobo) == {}
    assert _open(kobo) == []


def test_never_at_a_close_when_new_highlights_are_on_their_way(kobo):
    _fetch(kobo)
    _note(kobo, "kindle-1", "edited")

    assert _close(kobo) == []
    assert _open(kobo) == [OWNED]


def test_a_sync_asks_about_every_book_and_needs_no_open(kobo):
    _fetch(kobo)
    _note(kobo, "kindle-1", "edited")
    assert _check(kobo, others=3) == [OWNED]


def test_never_after_an_upload_that_was_not_stored(kobo, monkeypatch):
    _fetch(kobo)
    _note(kobo, "kindle-1", "edited")
    with monkeypatch.context() as broken:
        broken.setattr(rs, "_persist_owned_patch_atomically", lambda *_a, **_k: False)
        assert _patch(kobo, updatedAnnotations=[{"id": "a-new", "type": "highlight"}]) == 503
    assert _open(kobo) == []

    assert _patch(kobo, updatedAnnotations=[
        {"id": "a-new", "type": "highlight", "highlightedText": "x"}]) == 204
    assert _open(kobo) == [OWNED]
    assert "a-new" in _fetch(kobo)


def test_never_after_an_upload_the_server_could_not_even_read(kobo, monkeypatch):
    _fetch(kobo)
    _note(kobo, "kindle-1", "edited")
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _id: rs.OWNERSHIP_UNKNOWN)
    assert _patch(kobo, updatedAnnotations=[{"id": "a-new", "type": "highlight"}]) == 503
    monkeypatch.setattr(rs, "resolve_entitlement_ownership",
                        lambda _id: kobo_shared_placement._book(BOOK_ID))
    assert _open(kobo) == []


@pytest.mark.parametrize("change", [
    lambda state: setattr(state, "generation_id", "11111111-0000-4000-8000-000000000000"),
    lambda state: setattr(state, "authority_revision", 0)], ids=["new database", "older backup"])
def test_never_when_another_database_served_the_kobo(kobo, change):
    _fetch(kobo)
    _note(kobo, "kindle-1", "edited")
    change(kobo.session.query(ub.KoboAnnotationBookState).one())
    kobo.session.commit()
    assert _open(kobo) == []


def test_never_before_one_of_its_uploads_has_arrived(kobo):
    _fetch(kobo)
    _note(kobo, "kindle-1", "edited")
    kobo.session.query(ub.KoboDeviceBookRemoval).delete()
    kobo.session.commit()
    assert _open(kobo) == []


@pytest.mark.parametrize("etag", ['W/"0"', 'W/"A:1408092558-7Uhimw6qgE"', ""])
def test_never_when_the_kobos_set_is_not_one_cwng_knows(kobo, etag):
    sharing.note_state_request(KOBO_A, BOOK_ID, "GET")
    assert _check(kobo, etag=etag or 'W/""') == []


def test_a_book_downloaded_through_cwng_joins_before_it_has_any_highlight(kobo):
    now = datetime.now(timezone.utc)
    kobo.session.add(ub.KoboDeviceBookDownload(
        device_id=KOBO_A, book_id=BOOK_ID, book_format="KEPUB", downloaded_at=now,
        annotation_empty_start_at=now, completed_at=now))
    kobo.session.commit()
    sharing.note_state_request(KOBO_A, BOOK_ID, "GET")
    assert _check(kobo, etag='W/"0"') == [OWNED]


def test_never_in_the_first_minute_after_a_restart(kobo, monkeypatch):
    _fetch(kobo)
    _note(kobo, "kindle-1", "edited")
    monkeypatch.setattr(sharing, "_STARTED", sharing.time.monotonic())
    assert _open(kobo) == []


def test_unticking_takes_the_others_off_at_the_next_sync(kobo):
    _fetch(kobo)
    kobo.session.get(ub.Device, KOBO_A).share_highlights = False
    kobo.session.commit()

    assert _open(kobo) == [OWNED]
    assert set(_fetch(kobo)) == A_OWN
    assert re.fullmatch(r'W/"CWNG:[^:]+:\d+:[0-9a-f]{16}"', kobo.etag)
    assert _open(kobo) == []
    assert not _stored(kobo.session, "kindle-1").hidden


def test_deleting_another_devices_highlight_on_the_kobo(kobo):
    _fetch(kobo)
    assert _patch(kobo, deletedAnnotationIds=["kindle-1", "b-1"]) == 204

    row = _stored(kobo.session, "kindle-1")
    assert (row.hidden, row.last_editor_device_id) == (True, KOBO_A)


def test_once_unticked_what_it_still_shows_is_no_longer_its_to_change(kobo):
    kobo.session.get(ub.Device, KOBO_B).share_highlights = True
    kobo.session.commit()
    assert "b-1" in _fetch(kobo)
    kobo.session.get(ub.Device, KOBO_A).share_highlights = False
    kobo.session.commit()

    assert _patch(kobo, deletedAnnotationIds=["b-1", "a-2"], updatedAnnotations=[
        {"id": "kindle-1", "type": "note", "noteText": "x", "highlightedText": "x"},
        {"id": "a-1", "type": "note", "noteText": "mine",
         "clientLastModifiedUtc": "2026-12-23T23:00:00Z"}]) == 204

    assert not _stored(kobo.session, "b-1").hidden
    assert _stored(kobo.session, "kindle-1").note_text == "note of kindle-1"
    assert _stored(kobo.session, "a-2").hidden
    assert _stored(kobo.session, "a-1").note_text == "mine"


def test_a_note_written_on_the_kobo_leaves_its_place_alone(kobo):
    before = _stored(kobo.session, "kindle-1").start_xpointer
    assert _patch(kobo, updatedAnnotations=[{
        "id": "kindle-1", "type": "note", "noteText": "from the Kobo", "highlightedText": "other",
        "clientLastModifiedUtc": "2026-12-23T23:00:00Z",
        "location": {"span": {"chapterFilename": "OEBPS/x.xhtml", "startPath": "span#kobo\\.9\\.1",
                              "endPath": "span#kobo\\.9\\.1", "startChar": 0, "endChar": 3}}}]) == 204

    row = _stored(kobo.session, "kindle-1")
    assert (row.note_text, row.source, row.origin_device_id) == ("from the Kobo", "koreader", KINDLE)
    assert (row.highlighted_text, row.start_xpointer) == ("quiet meadow", before)
    assert row.start_container_path is None


def test_an_old_web_highlight_stays_the_web_readers_when_edited_on_the_kobo(kobo):
    _patch(kobo, updatedAnnotations=[{"id": "legacy-web", "type": "note", "noteText": "new",
                                      "clientLastModifiedUtc": "2026-12-23T23:00:00Z"}])
    assert _stored(kobo.session, "legacy-web").origin_device_id is None
    assert _fetch(kobo)["legacy-web"]["location"]["span"]["startPath"] == "span#kobo\\.3\\.1"


def test_another_kobos_highlight_is_moved_or_left_out_when_its_position_is_on_other_words(kobo):
    kobo.session.get(ub.Device, KOBO_B).share_highlights = True
    row = _stored(kobo.session, "b-1")
    row.highlighted_text, row.start_container_path = "Paragraph 4:", "span#kobo\\.2\\.1"
    kobo.session.commit()
    assert _fetch(kobo)["b-1"]["location"]["span"]["startPath"] == "span#kobo\\.4\\.1"

    _stored(kobo.session, "b-1").highlighted_text = "words that are gone"
    kobo.session.commit()
    assert "b-1" not in _fetch(kobo)


def test_the_named_book_is_answered_by_cwng_even_if_the_render_fails(kobo, monkeypatch):
    _fetch(kobo)
    _note(kobo, "kindle-1", "edited")
    assert _open(kobo) == [OWNED]

    def broken(**_kwargs):
        raise RuntimeError("database is locked")
    monkeypatch.setattr("cps.services.kobo_annotation_authority.render_authoritative_complete_set",
                        broken)

    assert _fetch(kobo)["kindle-1"]["noteText"] == "edited"


def test_a_kobos_highlight_is_placed_for_koreader(kobo, tmp_path):
    row = _stored(kobo.session, "a-1")
    start = LINE.format(3).index("quiet meadow")
    row.highlighted_text, row.start_offset, row.end_offset = "quiet meadow", start, start + 12

    assert kobo_shared_placement.koreader_range(
        row, kobo_shared_placement._book(BOOK_ID), str(tmp_path / "book" / "b.epub"),
    ) == ("/body/DocFragment/body/p[3]/text().%d" % start,
          "/body/DocFragment/body/p[3]/text().%d" % (start + 12))
