# SPDX-License-Identifier: GPL-3.0-or-later
"""#3438: the Highlights page deletes an account's own highlights, several at once."""
import pytest

from cps import ub
from tests.unit.test_2589_highlights_export import highlight, world  # noqa: F401

pytestmark = pytest.mark.unit


def test_only_the_accounts_own_picked_highlights_go(world):  # noqa: F811
    mine = [highlight(world, world.alice, book, name) for book, name in ((1, "a1"), (1, "a2"), (2, "a3"))]
    theirs = highlight(world, world.bob, 1, "b1")
    answer = world.browser("alice").post("/api/v1/annotations/delete", json={"items": [
        {"book_id": 1, "annotation_id": "a1"}, {"book_id": 2, "annotation_id": "a3"},
        {"book_id": 1, "annotation_id": "b1"}]})
    assert answer.get_json() == {"failed": []}
    world.session.expire_all()
    assert [bool(row.hidden) for row in mine] == [True, False, True]
    assert not theirs.hidden


@pytest.mark.parametrize("items", [None, [], ["a1"], [{"book_id": "1", "annotation_id": "a1"}],
                                   [{"book_id": 1, "annotation_id": "a1"}] * 101])
def test_a_malformed_request_deletes_nothing(world, items):  # noqa: F811
    row = highlight(world, world.alice, 1, "a1")
    answer = world.browser("alice").post("/api/v1/annotations/delete", json={"items": items})
    assert answer.status_code == 400
    world.session.expire_all()
    assert not row.hidden


def test_books_outside_the_personal_library_are_counted_apart(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr("cps.api.highlights.calibre_db", world.cdb)
    carol = world.add_user("carol", my_library=True)
    world.session.add(ub.UserLibraryBook(user_id=carol.id, book_id=1))
    highlight(world, carol, 1, "in"), highlight(world, carol, 2, "out1"), highlight(world, carol, 2, "out2")
    browser = world.browser("carol")
    page = browser.get("/api/v1/annotations/books").get_json()
    assert ([book["id"] for book in page["items"]], page["highlights"], page["outside"]) == ([1], 1, 2)
    page = browser.get("/api/v1/annotations/books?outside=1").get_json()
    assert [(book["id"], book["in_library"]) for book in page["items"]] == [(2, False)]


def test_a_page_bookmark_is_not_a_highlight(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr("cps.api.highlights.calibre_db", world.cdb)
    highlight(world, world.alice, 1, "words")
    for name, kind in (("dogear", "dogear"), ("before types", None)):
        row = highlight(world, world.alice, 1, name, annotation_type=kind)
        row.source, row.highlighted_text = "kobo", ""
    for name, end in (("koreader page", None), ("koreader words", "/body/p[2]/text().9")):
        row = highlight(world, world.alice, 1, name)
        row.source, row.highlighted_text, row.position_type = "koreader", "in Chapter 6", "koreader_xpointer"
        row.start_xpointer, row.end_xpointer = "/body/p[2]/text().1", end
    world.session.commit()
    browser = world.browser("alice")
    rows = browser.get("/api/v1/annotations/books?book=1").get_json()["items"][0]["highlights"]
    assert {row["annotation_id"]: row["bookmark"] for row in rows} == {
        "words": False, "dogear": True, "before types": True, "koreader page": True, "koreader words": False}
    text = browser.get("/api/v1/annotations?format=markdown").get_data(as_text=True)
    assert text.count("> Bookmark") == 3 and text.count("> Bookmark in Chapter 6") == 1


def test_the_question_names_the_ereader_a_highlight_stays_on(world):  # noqa: F811
    def device(kind, name, share):
        row = ub.Device(user_id=world.alice.id, kind=kind, display_name=name, share_highlights=share)
        world.session.add(row)
        world.session.flush()
        return row
    web, clara, libra = device("webreader", "Web reader", True), device("kobo", "Clara", True), device("kobo", "Libra", False)
    for name, origin, source in (("web", web, "webreader"), ("clara", clara, "kobo"), ("libra", libra, "kobo"),
                                 ("old", None, "koreader")):
        row = highlight(world, world.alice, 1, name)
        row.source, row.highlighted_text, row.origin_device_id = source, "words", origin.id if origin else None
    world.session.commit()
    browser = world.browser("alice")

    def ask(*names):
        answer = browser.post("/api/v1/annotations/staying", json={
            "items": [{"book_id": 1, "annotation_id": name} for name in names]}).get_json()
        return answer["staying"], answer["devices"], answer["shared"]
    assert ask("web") == ask("clara") == (0, [], True)
    assert ask("web", "libra") == (1, ["Libra"], True)
    assert ask("libra", "old") == (2, ["KOReader", "Libra"], False)
    web.share_highlights = False        # then nothing deleted here reaches an e-reader
    world.session.commit()
    assert ask("web") == (0, [], False)
    assert ask("clara", "web") == (1, ["Clara"], False)
