# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Apps written for KOReader's own sync server can sign in and find books (#2258).

They send the account name and the MD5 of the password as X-Auth-User and
X-Auth-Key, and a reading tracker such as Floppy asks for a document list to
match books by title.
"""

import hashlib
import re
from datetime import datetime, timezone

import pytest

from cps import duplicates, ub
from cps.services import app_passwords
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit

AT = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    monkeypatch.setattr(duplicates, "calibre_db", w.cdb)
    w.alice = w.add_user("alice", password="alice-password")
    yield w
    w.close()


def _app_password(world, user):
    row, cleartext = app_passwords.mint(user.id, "Floppy", session=world.session)
    world.session.commit()
    return row, cleartext


def _stock(name, password):
    return {"X-Auth-User": name, "X-Auth-Key": hashlib.md5(password.encode()).hexdigest()}


def _auth(world, headers):
    return world.client.get("/kosync/users/auth", headers=headers).status_code


def _documents(world, headers):
    answer = world.client.get("/kosync/syncs/documents", headers=headers)
    assert answer.status_code == 200, answer.get_json()
    return answer.get_json()["documents"]


def test_an_app_password_signs_in_with_the_stock_headers(world):
    row, password = _app_password(world, world.alice)
    assert _auth(world, _stock("Alice", password)) == 200
    assert world.session.get(ub.UserAppPassword, row.id).last_used_at is not None
    row.revoked = True
    world.session.commit()
    assert _auth(world, _stock("alice", password)) == 401


def test_nothing_else_signs_in_with_them(world):
    bob = world.add_user("bob")
    _row, bobs = _app_password(world, bob)
    row, password = _app_password(world, world.alice)
    assert _auth(world, _stock("alice", "alice-password")) == 401
    assert _auth(world, _stock("alice", bobs)) == 401
    # What app.db holds is not itself a key.
    assert _auth(world, {"X-Auth-User": "alice", "X-Auth-Key": row.kosync_key_digest}) == 401
    assert _auth(world, {"X-Auth-User": "alice", "X-Auth-Key": password}) == 401
    assert _auth(world, {"X-Auth-Key": hashlib.md5(password.encode()).hexdigest()}) == 401


def test_an_app_password_from_an_earlier_release_works_after_one_ordinary_sign_in(world):
    row, password = _app_password(world, world.alice)
    row.kosync_key_digest = None
    row.last_used_at = app_passwords.utcnow()  # used moments ago: no stamp is due
    world.session.commit()
    assert _auth(world, _stock("alice", password)) == 401
    assert _auth(world, world.basic("alice", password)) == 200
    assert _auth(world, _stock("alice", password)) == 200


def test_the_document_list_names_the_books_the_reader_has_a_place_in(world):
    _row, password = _app_password(world, world.alice)
    bob = world.add_user("bob")
    world.add_book(1, "Emma", authors=("Jane Austen", "Keith| Jr."))
    world.add_book(2, "Bob's Book")
    world.add_book(3, "Not Opened")
    world.add_book(4, "Hidden")
    world.carrier_position(world.alice, 1, 25.0, AT)
    world.carrier_position(world.alice, 4, 25.0, AT)
    world.carrier_position(bob, 2, 50.0, AT)
    world.session.add(ub.UserHiddenBook(user_id=world.alice.id, book_id=4))
    world.session.commit()

    listed = _documents(world, _stock("alice", password))

    assert [entry["title"] for entry in listed] == ["Emma"]
    assert sorted(listed[0]["authors"]) == ["Jane Austen", "Keith, Jr."]
    assert listed[0]["percentage"] == pytest.approx(0.25)
    assert listed[0]["timestamp"] == int(AT.timestamp())


def test_a_listed_book_keeps_answering_however_it_is_read(world):
    """A tracker lists a book once, then asks for it by the listed name."""
    _row, password = _app_password(world, world.alice)
    world.add_book(1, "Emma")
    headers = _stock("alice", password)
    world.carrier_position(world.alice, 1, 25.0, AT)
    name = _documents(world, headers)[0]["document"]
    assert re.fullmatch("[a-f0-9]{32}", name)

    def place():
        return world.client.get("/kosync/syncs/progress/" + name, headers=headers).get_json()

    assert (place()["document"], place()["percentage"]) == (name, pytest.approx(0.25))
    # Reading on in the web reader or on a Kobo leaves a bare percentage.
    world.kosync.record_percentage_only_progress(world.alice.id, 1, 40.0, "Web reader")
    world.session.commit()
    assert (place()["document"], place()["percentage"]) == (name, pytest.approx(0.40))
    assert _documents(world, headers)[0]["document"] == name


def test_the_document_list_needs_a_sign_in_and_the_sync_switch(world):
    assert world.client.get("/kosync/syncs/documents").status_code == 401
    world.sync_switch(False)
    blocked = world.client.get("/kosync/syncs/documents", headers=world.basic("alice", "alice-password"))
    assert blocked.status_code == 503
