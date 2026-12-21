# SPDX-License-Identifier: GPL-3.0-or-later
"""A shared shelf shows other readers what is on it, not only the books they
already have (#2719). Real routes, permissions and queries; only covers and
other per-row decoration are left out."""

import pytest

from cps import constants, db, magic_shelf, ub

from .test_1939_public_shelf_listing import (  # noqa: F401
    opds_library, shelf_route_client,
)

pytestmark = pytest.mark.unit

ALL_BOOKS = {"condition": "AND", "rules": [
    {"id": "title", "field": "title", "operator": "not_equal", "value": "no such title"}]}
READING = {"condition": "AND", "rules": [
    {"id": "read_status", "field": "read_status", "operator": "equal",
     "value": ub.ReadBook.STATUS_IN_PROGRESS}]}


@pytest.fixture
def world(shelf_route_client, opds_library, monkeypatch):  # noqa: F811
    from cps.api import magicshelves

    app_session, cdb, viewer, public_shelf, _private = opds_library
    client = shelf_route_client[0]
    monkeypatch.setattr(magicshelves, "calibre_db", cdb)
    monkeypatch.setattr(magicshelves, "_rows_to_items", lambda entries: [
        {"id": getattr(entry, "Books", entry).id} for entry in entries])
    monkeypatch.setattr(magicshelves, "_list_custom_column_data", lambda _entries: ({}, {}))
    monkeypatch.setattr(db, "CalibreDB", lambda *_a, **_kw: cdb)

    class World:
        shelf_page = public_shelf.id

        def may_browse_everything(self):
            viewer.role = (viewer.role or 0) | constants.ROLE_BROWSE_GLOBAL
            app_session.commit()

        def smart_shelf(self, rules=ALL_BOOKS, **fields):
            shelf = ub.MagicShelf(**{"name": "Theirs", "user_id": 99, "is_public": 1,
                                     "rules": rules, **fields})
            app_session.add(shelf)
            app_session.commit()
            return shelf

        def reading(self, user_id, book_id):
            app_session.add(ub.ReadBook(user_id=user_id, book_id=book_id,
                                        read_status=ub.ReadBook.STATUS_IN_PROGRESS))
            app_session.commit()

        def open(self, shelf):
            response = client.get(f"/api/v1/magicshelf/{shelf.id}")
            assert response.status_code == 200, response.get_json()
            return {row["id"]: row.get("in_my_library") for row in response.get_json()["items"]}

    World.viewer, World.client, World.session = viewer, client, app_session
    return World()


def test_a_shared_smart_shelf_shows_the_books_the_reader_does_not_have(world):
    world.may_browse_everything()

    assert world.open(world.smart_shelf()) == {1: True, 2: False, 3: False}


def test_without_global_access_a_shared_smart_shelf_gives_nothing_extra(world):
    assert world.open(world.smart_shelf()) == {1: None}


def test_a_private_smart_shelf_keeps_to_the_readers_own_library(world):
    world.may_browse_everything()

    assert world.open(world.smart_shelf(user_id=world.viewer.id, is_public=0)) == {1: None}


def test_the_readers_own_content_rules_still_apply(world):
    world.may_browse_everything()
    world.viewer.allowed_tags = "a tag no book has"
    world.session.commit()

    assert world.open(world.smart_shelf()) == {}


def test_a_shared_currently_reading_shelf_is_what_its_owner_reads(world):
    world.may_browse_everything()
    world.reading(99, 2)
    world.reading(world.viewer.id, 1)

    assert world.open(world.smart_shelf(READING)) == {2: False}


@pytest.mark.parametrize("owner, rules, seen", [
    (99, READING, []), ("the reader", READING, [2]), ("the reader", ALL_BOOKS, [])])
def test_only_the_readers_own_reading_lifts_the_language_filter(
        world, monkeypatch, owner, rules, seen):
    # #461 shows a reader their own book whatever its language. On another
    # reader's shelf that would show languages this account leaves out.
    world.may_browse_everything()
    world.viewer.default_language = "eng"
    owner = world.viewer.id if owner == "the reader" else owner
    world.reading(owner, 2)
    monkeypatch.setattr(magic_shelf, "current_user", world.viewer)
    monkeypatch.setattr(db, "current_user", world.viewer)
    shelf = world.smart_shelf(rules, user_id=owner)

    books, _total = magic_shelf.get_books_for_magic_shelf(
        shelf.id, browsing=True, bypass_cache=True)

    assert [book.id for book in books] == seen


@pytest.mark.parametrize("browsing, own_library", [(False, True), (True, False)])
def test_feeds_and_whole_library_accounts_keep_their_language_rule(
        world, monkeypatch, browsing, own_library):
    # Nothing is added for these two, so nothing may be taken away either.
    world.may_browse_everything()
    world.viewer.default_language = "eng"
    world.viewer.has_own_library = own_library
    world.reading(99, 1)
    monkeypatch.setattr(magic_shelf, "current_user", world.viewer)
    monkeypatch.setattr(db, "current_user", world.viewer)
    shelf = world.smart_shelf(READING)

    query, _shelf = magic_shelf.build_book_query_for_magic_shelf(shelf.id, browsing=browsing)

    assert [book.id for book in query] == [1]


def test_a_guest_never_gets_past_the_shelf_edge(world):
    world.may_browse_everything()
    shelf = world.smart_shelf()
    assert magic_shelf.shows_whole_library(shelf, world.viewer)

    world.viewer.role |= constants.ROLE_ANONYMOUS

    assert not magic_shelf.shows_whole_library(shelf, world.viewer)


def test_browsing_a_shared_shelf_does_not_change_what_kobo_sync_compares(world, monkeypatch):
    world.may_browse_everything()
    monkeypatch.setattr(magic_shelf, "current_user", world.viewer)
    monkeypatch.setattr(db, "current_user", world.viewer)
    monkeypatch.setattr(type(world.viewer), "is_authenticated", True, raising=False)
    shelf = world.smart_shelf(user_id=world.viewer.id)

    synced, _count = magic_shelf.get_book_ids_for_magic_shelf(shelf.id)
    kept = [row.book_ids for row in world.session.query(ub.MagicShelfCache).all()]
    browsed, _total = magic_shelf.get_books_for_magic_shelf(shelf.id, browsing=True)

    assert synced == [1] and kept == [[1]]
    assert {book.id for book in browsed} == {1, 2, 3}
    assert [row.book_ids for row in world.session.query(ub.MagicShelfCache).all()] == kept
    assert magic_shelf.get_book_count_for_magic_shelf(shelf.id) == 3


def test_a_shared_ordinary_shelf_says_which_books_can_be_added(world):
    url = f"/api/v1/shelves/{world.shelf_page}"
    assert world.client.get(url).get_json()["items"] == [{"id": 2}]

    world.may_browse_everything()

    assert world.client.get(url).get_json()["items"] == [
        {"id": 2, "in_my_library": False, "accessible_via_public_shelf": True}]
