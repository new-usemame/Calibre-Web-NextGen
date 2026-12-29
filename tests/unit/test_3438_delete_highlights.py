# SPDX-License-Identifier: GPL-3.0-or-later
"""#3438: the Highlights page deletes an account's own highlights, several at once."""
import pytest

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
