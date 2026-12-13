# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""New books join My Library by themselves for an account that asks for it (#2791)."""
import inspect

import pytest

from cps import admin, constants, ub, user_library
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


def classic_form(world, monkeypatch, **form):
    """Save the classic user page, with the boxes it would have posted."""
    for name, value in {"get_sidebar_config": lambda: ([], None), "save_cc_visibility": lambda *_: None,
                        "get_custom_column_visibility_options": lambda _u: []}.items():
        monkeypatch.setattr(admin, name, value)
    form = {"library_mode": "personal_library", "library_auto_add_present": "1", "kindle_mail": "",
            "email": "ada@example.invalid", **form}
    with world.app.test_request_context("/admin/user/1", method="POST", data=form):
        admin._handle_edit_user(form, world.reader, [], [], False)


def classic_table(world, monkeypatch):
    with world.app.test_request_context("/ajax/editlistusers/role", method="POST", data={
            "pk": world.reader.id, "field_index": constants.ROLE_BROWSE_GLOBAL, "value": "false"}):
        inspect.unwrap(admin.edit_list_user)("role")


def is_on(world):
    world.session.expire_all()
    return user_library.auto_adds_new_books(world.reader)


@pytest.mark.parametrize("take_away", [
    lambda world, _m: admin_change(world, roles={"browse_global": False}),
    classic_table,
    lambda world, m: classic_form(world, m, library_auto_add="on"),
], ids=["new interface", "classic table", "classic form"])
def test_taking_away_the_browse_role_ends_the_accounts_own_choice(world, monkeypatch, take_away):
    user_library.add_book(world.reader, 1)  # an account without the role may not have an empty library
    choose(world, True)
    assert is_on(world)
    take_away(world, monkeypatch)
    assert not world.reader.role_browse_global()
    assert not is_on(world)


def test_the_classic_form_turns_it_on_and_off(world, monkeypatch):
    user_library.add_book(world.reader, 1)
    classic_form(world, monkeypatch, browse_global_role="on", library_auto_add="on")
    assert is_on(world)
    classic_form(world, monkeypatch, browse_global_role="on")
    assert not is_on(world)
    # An administrator may still choose it for an account they manage.
    classic_form(world, monkeypatch)
    classic_form(world, monkeypatch, library_auto_add="on")
    assert is_on(world)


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
