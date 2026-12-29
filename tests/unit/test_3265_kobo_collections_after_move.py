# SPDX-License-Identifier: GPL-3.0-or-later
"""A Kobo gets the account's collections after a move or a full sync (#3265)."""

import pytest

from cps import kobo, ub
from tests.unit import kobo_removal_world as krw

pytestmark = pytest.mark.unit

SYNC_SHELVES = kobo.sync_shelves


@pytest.fixture
def world(monkeypatch):
    world = krw.KoboRemovalWorld(monkeypatch)
    monkeypatch.setattr(kobo, "sync_shelves", SYNC_SHELVES)
    yield world
    world.close()


def _collections(responses):
    return [(kind, item[kind]["Tag"]["Id"])
            for response in responses for item in response.get_json()
            for kind in ("NewTag", "ChangedTag", "DeletedTag") if kind in item]


def _token_newer_than_every_shelf(world):
    return kobo.SyncToken.SyncToken(
        books_last_created=krw.FAR_FUTURE, books_last_modified=krw.FAR_FUTURE,
        archive_last_modified=krw.FAR_FUTURE, reading_state_last_modified=krw.FAR_FUTURE,
        tags_last_modified=krw.FAR_FUTURE, books_last_id=max(krw.ALL_BOOKS),
    ).build_sync_token()


def test_a_full_sync_sends_every_kobo_its_collections_again(world):
    from cps.admin import reset_kobo_sync_state

    for device in (world.a, world.b):
        world.settle(device)
        assert _collections(world.settle(device)) == []

    reset_kobo_sync_state(world.user.id)

    for device in (world.a, world.b):
        sent = _collections(world.settle(device))
        assert set(sent) == {("ChangedTag", "shelf-to-read")}
        assert _collections(world.settle(device)) == []


def test_a_kobo_from_another_account_gets_this_accounts_collections(world):
    world.settle(world.a)  # the account already has a Kobo that is up to date
    world.tokens[world.b.id] = _token_newer_than_every_shelf(world)

    sent = _collections(world.settle(world.b))

    assert set(sent) == {("ChangedTag", "shelf-to-read")}
    assert _collections(world.settle(world.b)) == []


def test_a_book_dated_after_its_shelf_does_not_resend_the_collection_forever(world):
    from datetime import timedelta

    link = world.session.query(ub.BookShelf).first()
    shelf = world.session.query(ub.Shelf).filter_by(id=link.shelf).one()
    link.date_added = shelf.last_modified + timedelta(seconds=2)
    world.session.commit()

    assert _collections(world.settle(world.a))
    assert _collections(world.settle(world.a)) == []


def test_a_shelf_left_off_the_kobo_is_removed_once_not_on_every_sync(world):
    """The shelf changed last is one the Kobo doesn't get; the cursor stayed behind it."""
    from datetime import timedelta

    world.kindle.last_modified = world.to_read.last_modified + timedelta(seconds=2)
    world.session.commit()

    assert ("DeletedTag", "shelf-kindle") in _collections(world.settle(world.a))
    assert _collections(world.settle(world.a)) == []
