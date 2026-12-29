# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""A rule fills My Library, and may take books out of it again (#3271)."""
import pytest

from cps import constants, db, ub, user_library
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
    world.reader = world.add_user("ada", my_library=True)
    world.reader.role |= constants.ROLE_BROWSE_GLOBAL
    world.session.commit()
    world.add_book(1, "Atlas", tags=("Kids",))
    world.add_book(2, "Birds", tags=("Kids", "Dads"))
    world.add_book(3, "Cellar", tags=("Dads",))
    yield world
    world.close()


def rule(tag="Kids", **more):
    return {"rules": {"condition": "AND", "rules": [{"id": "tag", "operator": "equal", "value": tag}]}, **more}


def save(world, body, name="ada"):
    address = "account" if name == "ada" else "admin/users/%d" % world.reader.id
    return world.browser(name).post("/api/v1/%s/library-rule" % address, json=body)


def chosen(world):
    assert world.browser("ada").get("/api/v1/auth/me").status_code == 200
    world.session.expire_all()
    return {i for (i,) in world.session.query(ub.UserLibraryBook.book_id).filter(
        ub.UserLibraryBook.user_id == world.reader.id)}


def untag(world, book_id, tag="Kids"):
    book = world.session.get(db.Books, book_id)
    book.tags = [kept for kept in book.tags if kept.name != tag]
    world.session.commit()


def test_books_join_when_they_match_and_a_book_taken_out_by_hand_stays_out(world):
    preview = save(world, rule(preview=True)).json
    assert (preview["adds"], preview["takes_out"]["count"]) == ({"count": 2, "titles": ["Atlas", "Birds"]}, 0)
    assert chosen(world) == set()
    assert save(world, rule()).json["matches"] == 2
    assert chosen(world) == {1, 2}
    user_library.remove_book(world.reader, 1)
    dunes = world.add_book(4, "Dunes")
    assert chosen(world) == {2}
    dunes.tags.append(world._tags["Kids"])
    world.session.commit()
    assert chosen(world) == {2, 4}
    untag(world, 2)  # a rule only adds, unless asked for more
    assert chosen(world) == {2, 4}


def test_books_that_stop_matching_leave_when_that_is_chosen(world):
    user_library.add_book(world.reader, 1)
    user_library.add_book(world.reader, 3)
    shelf = world.shelf(world.reader, "Bedtime", [1, 2, 3])
    save(world, rule(removes=True))
    assert chosen(world) == {1, 2, 3}
    untag(world, 1)
    untag(world, 3, "Dads")  # never matched: it was added by hand
    assert chosen(world) == {2, 3}
    assert {link.book_id for link in world.session.query(ub.BookShelf).filter_by(shelf=shelf.id)} == {2, 3}


def test_a_library_file_that_is_empty_for_a_moment_forgets_nothing(world, monkeypatch):
    save(world, rule(removes=True))
    user_library.remove_book(world.reader, 1)
    with monkeypatch.context() as away:
        away.setattr(user_library.db, "Books", ub.Bookmark)  # a table without these books
        away.setattr("cps.magic_shelf.build_strict_query", lambda *_a, **_k: ub.Bookmark.id < 0)
        assert chosen(world) == {2}
    assert chosen(world) == {2}


def test_a_rule_that_can_no_longer_be_used_changes_nothing(world):
    save(world, rule(removes=True))
    gone = {"condition": "OR", "rules": [{"id": "custom_column_99", "operator": "equal", "value": "Kids"}]}
    world.reader.library_rule = {**world.reader.library_rule, "rules": gone}
    world.session.commit()
    assert chosen(world) == {1, 2}
    assert save(world, {"rules": gone}).status_code == 400
    assert world.browser("ada").get("/api/v1/account/library-rule").json["matches"] is None


@pytest.mark.parametrize("rules", [
    {"condition": "AND", "rules": []},
    {"condition": "AND", "rules": [{"id": "title", "operator": "contains", "value": " "}]},
    "everything", {"condition": "AND", "rules": ["x"]},
])
def test_an_unfinished_rule_is_refused_because_it_would_match_every_book(world, rules):
    assert save(world, {"rules": rules}).status_code == 400
    assert chosen(world) == set()


def test_an_administrators_rule_outlives_the_browse_role_and_the_accounts_own_does_not(world):
    save(world, rule())
    world.reader.role &= ~constants.ROLE_BROWSE_GLOBAL
    world.session.commit()
    assert world.reader.library_rule is None
    assert save(world, rule()).status_code == 403
    assert save(world, rule(), name="root").status_code == 200
    world.reader.role |= constants.ROLE_BROWSE_GLOBAL
    world.reader.role &= ~constants.ROLE_BROWSE_GLOBAL
    world.session.commit()
    world.add_book(4, "Dunes", tags=("Kids",))
    assert chosen(world) == {1, 2, 4}


def test_every_new_book_and_a_rule_replace_each_other(world):
    choose = lambda on: world.browser("ada").post("/api/v1/account/library-mode", json={"auto_add_new_books": on}).json
    choose(True)
    save(world, rule())
    state = choose(False)
    assert (state["auto_add_new_books"], state["library_rule"]) == (False, False)
    save(world, rule())
    assert world.browser("ada").get("/api/v1/account").json["library_rule"] is True
    assert choose(True)["library_rule"] is False


def test_a_book_added_by_hand_gets_the_value_and_loses_it_again(world, monkeypatch):
    written = []

    def write(field, change):
        written.append((field, change["pk"], change["value"]))
        book = world.session.get(db.Books, change["pk"])
        book.tags = [world._tags[name] for name in change["value"].split(", ")]
        world.session.commit()
    monkeypatch.setattr("cps.editbooks.change_book_param", write)
    assert save(world, rule(writes=True)).json["writes"] is False  # may not edit books
    assert save(world, rule(writes=True, removes=True), name="root").json["writes"] is True
    assert (chosen(world), written) == ({1, 2}, [])  # what the rule adds has the value already
    user_library.add_book(world.reader, 3)
    assert written == [("tags", 3, "Dads, Kids")]
    user_library.remove_book(world.reader, 2)
    assert written[1:] == [("tags", 2, "Dads")]
    assert chosen(world) == {1, 3}
