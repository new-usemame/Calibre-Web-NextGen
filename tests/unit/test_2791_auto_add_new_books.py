# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""New books join My Library by themselves for an account that asks for it (#2791)."""
import pytest

from cps import constants, ub, user_library
from cps.unicode_collation import unicode_sort_key
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path):
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    connection = world.session.connection().connection.driver_connection
    for arguments in (1, 2):
        connection.create_function("ng_sort_key", arguments, unicode_sort_key)
    monkeypatch.setattr("cps.user_library.calibre_db", world.cdb)
    world.add_user("root").role |= constants.ROLE_ADMIN
    world.reader = world.add_user("ada", my_library=True, denied_tags="Adult")
    world.reader.role |= constants.ROLE_BROWSE_GLOBAL
    world.session.commit()
    world.add_book(1, "Atlas")
    yield world
    world.close()


def chosen(world, name="ada"):
    world.session.expire_all()
    user = world.session.query(ub.User).filter(ub.User.name == name).one()
    return {i for (i,) in world.session.query(ub.UserLibraryBook.book_id).filter(
        ub.UserLibraryBook.user_id == user.id)}


def choose(world, enabled, name="ada"):
    return world.browser(name).post("/api/v1/account/library-mode", json={"auto_add_new_books": enabled})


def admin_change(world, **change):
    return world.browser("root").post("/api/v1/admin/users/%d" % world.reader.id, json=change)


def open_site(world, name="ada"):
    assert world.browser(name).get("/api/v1/auth/me").status_code == 200


def on_the_e_reader(world):
    answer = world.client.get("/kosync/syncs/library", headers=world.basic("ada"))
    assert answer.status_code == 200, answer.data
    return [book["title"] for book in answer.json["books"]]


def test_only_books_that_arrive_after_turning_it_on_are_added(world):
    world.add_user("bea", my_library=True)
    assert choose(world, True).json["auto_add_new_books"] is True
    open_site(world)
    assert chosen(world) == set()
    world.add_book(2, "Birds")
    world.add_book(3, "Cellar")
    open_site(world)
    assert chosen(world) == {2, 3}
    assert chosen(world, "bea") == set()
    assert choose(world, False).json["auto_add_new_books"] is False
    world.add_book(4, "Dunes")
    open_site(world)
    assert chosen(world) == {2, 3}


def test_a_removed_book_stays_removed(world):
    choose(world, True)
    world.add_book(2, "Birds")
    open_site(world)
    user_library.remove_book(world.reader, 2)
    world.add_book(3, "Cellar")
    open_site(world)
    open_site(world)
    assert chosen(world) == {3}


def test_a_hidden_book_is_kept_hidden_until_the_restriction_no_longer_fits(world):
    choose(world, True)
    world.add_book(2, "Cellar", tags=("Adult",))
    assert on_the_e_reader(world) == []
    assert chosen(world) == {2}
    world.reader.denied_tags = ""
    world.session.commit()
    assert on_the_e_reader(world) == ["Cellar"]


def test_an_e_reader_gets_the_new_book_without_anyone_opening_the_site(world):
    choose(world, True)
    world.add_book(2, "Birds")
    assert on_the_e_reader(world) == ["Birds"]


def test_switching_back_to_my_library_restores_the_selection_as_it_was(world):
    choose(world, True)
    browser = world.browser("ada")
    browser.post("/api/v1/account/library-mode", json={"mode": "monolibrary"})
    world.add_book(2, "Birds")
    open_site(world)
    answer = browser.post("/api/v1/account/library-mode", json={"mode": "personal_library"})
    assert answer.json["auto_add_new_books"] is True
    world.add_book(3, "Cellar")
    open_site(world)
    assert chosen(world) == {3}


def test_an_account_an_administrator_manages_cannot_turn_it_on(world):
    world.reader.role &= ~constants.ROLE_BROWSE_GLOBAL
    world.session.commit()
    assert choose(world, True).status_code == 403
    assert admin_change(world, auto_add_new_books=True).json["auto_add_new_books"] is True
    world.add_book(2, "Birds")
    open_site(world)
    assert chosen(world) == {2}


def test_taking_away_the_browse_role_ends_the_accounts_own_choice(world):
    choose(world, True)
    assert admin_change(world, roles={"browse_global": False}).json["auto_add_new_books"] is False


@pytest.mark.parametrize("value", ["yes", 1])
def test_other_values_are_refused(world, value):
    assert choose(world, value).status_code == 400
    assert admin_change(world, auto_add_new_books=value).status_code == 400


def test_a_second_caller_with_the_old_state_does_not_bring_a_removed_book_back(world, monkeypatch):
    choose(world, True)
    world.add_book(2, "Birds")
    highest = user_library._highest_book_id

    def another_request_first(cdb=None):
        monkeypatch.setattr(user_library, "_highest_book_id", highest)
        user_library.add_new_books()
        user_library.remove_book(world.reader, 2)
        return highest(cdb)

    monkeypatch.setattr(user_library, "_highest_book_id", another_request_first)
    user_library.add_new_books()
    assert chosen(world) == set()


def test_a_failure_does_not_break_the_page_and_is_made_up_for(world, monkeypatch):
    choose(world, True)
    world.add_book(2, "Birds")
    with monkeypatch.context() as broken:
        broken.setattr(user_library, "_highest_book_id", lambda cdb=None: 1 / 0)
        open_site(world)
    assert chosen(world) == set()
    open_site(world)
    assert chosen(world) == {2}
