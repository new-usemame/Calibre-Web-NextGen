# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Guests share one account: they can't change read marks, and old ones go (#3337)."""
import pytest

from cps import config, constants, ub
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


def test_a_guest_cannot_mark_a_book_read(monkeypatch, tmp_path):
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    monkeypatch.setattr(config, "config_anonbrowse", 1, raising=False)
    guest = world.browser()
    assert guest.get("/api/v1/auth/me").status_code == 200, "browsing as a guest is on"
    assert guest.post("/api/v1/books/1/read", json={"read": True}).status_code == 403
    assert world.session.query(ub.ReadBook).count() == 0
    world.close()


def test_marks_guests_left_are_removed_and_nobody_elses(monkeypatch, tmp_path):
    world = LibraryWorld(monkeypatch, tmp_path)
    ub.create_anonymous_user(world.session)
    alice = world.add_user("alice")
    guest = world.session.query(ub.User).filter(ub.User.role == constants.ROLE_ANONYMOUS).one()
    for user in (alice, guest):
        world.session.add(ub.ReadBook(user_id=user.id, book_id=1, read_status=1))
    world.session.commit()
    ub.remove_guest_read_marks(world.session)
    assert [row.user_id for row in world.session.query(ub.ReadBook)] == [alice.id]
    world.close()
