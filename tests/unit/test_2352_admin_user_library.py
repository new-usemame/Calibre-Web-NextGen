# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""An administrator sees and changes another account's My Library (#2352)."""
import pytest

from cps import constants, ub
from cps.api import books as api_books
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
    monkeypatch.setattr("cps.api.admin_libraries.calibre_db", world.cdb)
    monkeypatch.setattr("cps.user_library.calibre_db", world.cdb)
    admin = world.add_user("root")
    admin.role |= constants.ROLE_ADMIN
    world.reader = world.add_user("ada", my_library=True, denied_tags="Adult")
    world.add_user("everything")
    world.add_book(1, "Atlas", authors=("Zoe Zed",))
    world.add_book(2, "Birds", tags=("Nature",))
    world.add_book(3, "Cellar", tags=("Adult",))
    world.add_book(4, "Dunes", series="Desert")
    world.choose = lambda *ids: (
        world.session.add_all(ub.UserLibraryBook(user_id=world.reader.id, book_id=i) for i in ids),
        world.session.commit())
    world.chosen = lambda: {i for (i,) in world.session.query(ub.UserLibraryBook.book_id).filter(
        ub.UserLibraryBook.user_id == world.reader.id)}
    yield world
    world.close()


def url(world, suffix="", name="ada"):
    user = world.session.query(ub.User).filter(ub.User.name == name).one()
    return "/api/v1/admin/users/%d/my-library%s" % (user.id, suffix)


def listed(world, **params):
    response = world.browser("root").get(url(world), query_string=params)
    assert response.status_code == 200, response.json
    return [item["title"] for item in response.json["items"]]


def change(world, operation, ids, name="root", of="ada"):
    return world.browser(name).post(
        url(world, "/batch", of), json={"operation": operation, "book_ids": ids})


def test_chosen_books_are_listed_even_when_a_restriction_hides_them(world):
    world.choose(1, 3)
    assert listed(world, sort="abc") == ["Atlas", "Cellar"]
    assert listed(world, sort="abc", per_page=1, page=2) == ["Cellar"]


def test_only_books_the_account_may_have_are_offered(world):
    world.choose(1)
    assert listed(world, scope="available", sort="abc") == ["Birds", "Dunes"]


@pytest.mark.parametrize("term, titles", [
    ("bir", ["Birds"]), ("zed", ["Atlas"]), ("DESERT", ["Dunes"]), ("nature", ["Birds"]),
    ("2", ["Birds"]), ("nothing", [])])
def test_search_looks_at_title_author_series_tag_and_number(world, term, titles):
    assert listed(world, scope="available", search=term) == titles


def test_select_all_names_every_match(world, monkeypatch):
    world.choose(1, 2, 4)
    client = world.browser("root")
    query = {"select_all": "1", "sort": "abc", "per_page": 1}
    assert client.get(url(world), query_string=query).json == {"ids": [1, 2, 4], "total": 3}
    monkeypatch.setattr("cps.api.admin_libraries.MAX_SELECT_ALL_BOOKS", 2)
    monkeypatch.setattr(api_books, "MAX_SELECT_ALL_BOOKS", 2)
    assert client.get(url(world), query_string=query).status_code == 413


def test_adding_follows_the_accounts_restrictions_and_reports_each_book(world):
    result = change(world, "add", [2, 3, 4]).json
    assert (result["succeeded_ids"], result["failed_ids"]) == ([2, 4], [3])
    assert world.chosen() == {2, 4}


def test_removing_keeps_the_last_book_of_an_account_that_cannot_add_its_own(world):
    world.choose(1, 2)
    result = change(world, "remove", [1, 2]).json
    assert (result["succeeded_ids"], result["failed_ids"]) == ([1], [2])
    assert world.chosen() == {2}

    world.reader.role |= constants.ROLE_BROWSE_GLOBAL
    world.session.commit()
    assert change(world, "remove", [2]).json["succeeded_ids"] == [2]
    assert world.chosen() == set()


def test_only_an_administrator_gets_in(world):
    world.choose(1)
    reader = world.browser("ada")
    assert reader.get(url(world)).status_code == 403
    assert change(world, "remove", [1], name="ada").status_code == 403
    assert world.browser().get(url(world)).status_code == 401
    assert world.chosen() == {1}


def test_an_account_that_sees_the_whole_library_has_no_selection(world):
    assert world.browser("root").get(url(world, name="everything")).status_code == 409
    assert change(world, "add", [1], of="everything").status_code == 409
    assert world.browser("root").get("/api/v1/admin/users/999/my-library").status_code == 404
