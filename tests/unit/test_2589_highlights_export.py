# SPDX-License-Identifier: GPL-3.0-or-later
"""#2589: a script can fetch all of an account's highlights with an app
password, and later only what changed, deletions included."""
from datetime import datetime, timedelta

import pytest

from cps import db, ub
from cps.services import app_passwords
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit

URL = "/api/v1/annotations"
OLD = datetime(2026, 9, 1, 8, 0, 0)


@pytest.fixture
def world(monkeypatch, tmp_path):
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    import cps.api.annotations as module
    monkeypatch.setattr(module, "calibre_db", world.cdb)
    world.alice = world.add_user("alice")
    world.bob = world.add_user("bob")
    world.add_book(1, "Dune", authors=("Frank Herbert", "Ann| Other"), series="Dune", series_index=1.0)
    world.add_book(2, "Emma", authors=("Jane Austen",))
    _row, world.token = app_passwords.mint(world.alice.id, "notes", session=world.session)
    yield world
    world.close()


def highlight(world, user, book_id, name, changed=OLD, **fields):
    row = ub.Annotation(user_id=user.id, book_id=book_id, annotation_id=name, source="webreader",
                        highlighted_text="text of " + name, created_at=OLD,
                        last_synced=changed, **fields)
    world.session.add(row)
    world.session.commit()
    return row


def set_authors(world, book_id, *names):
    """Link the authors in this order, which is the order Calibre credits them in."""
    link = db.books_authors_link
    world.session.execute(link.delete().where(link.c.book == book_id))
    for name in names:
        author = world.session.query(db.Authors).filter(db.Authors.name == name).one()
        world.session.execute(link.insert().values(book=book_id, author=author.id))
    world.session.commit()


def fetch(world, query="", password=None, name="alice"):
    return world.client.get(URL + query, headers=world.basic(name, password or world.token))


def ids(answer):
    assert answer.status_code == 200, answer.get_json()
    return [row["annotation_id"] for row in answer.get_json()["annotations"]]


def test_an_app_password_reads_the_accounts_own_highlights_with_their_books(world):
    highlight(world, world.alice, 1, "a1", note_text="spice", highlight_color="#A0A0A0",
              chapter_progress=0.5)
    highlight(world, world.alice, 2, "a2")
    highlight(world, world.bob, 1, "b1")
    set_authors(world, 1, "Frank Herbert", "Ann| Other")
    answer = fetch(world)
    assert ids(answer) == ["a1", "a2"]
    body = answer.get_json()
    assert body["count"] == 2
    assert body["books"]["1"] == {"title": "Dune", "authors": ["Frank Herbert", "Ann, Other"],
                                  "series": "Dune", "series_index": body["books"]["1"]["series_index"],
                                  "uuid": "uuid-1"}
    assert body["books"]["2"]["series"] is None
    first = body["annotations"][0]
    assert (first["highlighted_text"], first["note_text"], first["highlight_color"],
            first["deleted"], first["changed_at"]) == (
        "text of a1", "spice", "grey", False, "2026-09-01T08:00:00Z")


@pytest.mark.parametrize("names", [("Frank Herbert", "Ann| Other"), ("Ann| Other", "Frank Herbert")])
def test_authors_come_in_the_order_the_book_credits_them(world, names):
    highlight(world, world.alice, 1, "a1")
    set_authors(world, 1, *names)
    assert fetch(world).get_json()["books"]["1"]["authors"] == [n.replace("|", ",") for n in names]


def test_wrong_credentials_and_guests_get_nothing(world, monkeypatch):
    from cps import config
    highlight(world, world.alice, 1, "a1")
    assert fetch(world, password="wrong").status_code == 401
    assert world.client.get(URL).status_code == 401
    monkeypatch.setattr(config, "config_anonbrowse", 1, raising=False)
    assert world.client.get(URL).status_code == 401


def test_since_returns_only_changes_and_names_deleted_highlights(world):
    highlight(world, world.alice, 1, "untouched")
    edited = highlight(world, world.alice, 1, "edited")
    gone = highlight(world, world.alice, 2, "gone")
    cursor = fetch(world).get_json()["next_since"]
    assert ids(fetch(world, "?since=" + cursor)) == []

    edited.note_text = "added later"
    gone.hidden = True      # as KOReader's delete does: no revision, no server_modified_at
    world.session.commit()

    answer = fetch(world, "?since=" + cursor)
    assert ids(answer) == ["edited", "gone"]
    rows = {row["annotation_id"]: row for row in answer.get_json()["annotations"]}
    assert rows["edited"]["note_text"] == "added later"
    assert rows["gone"]["deleted"] is True
    assert "highlighted_text" not in rows["gone"]
    assert ids(fetch(world)) == ["untouched", "edited"]     # a full export holds live ones only


def test_next_since_overlaps_so_a_change_committed_meanwhile_is_not_missed(world):
    stamped = datetime.utcnow()
    cursor = fetch(world).get_json()["next_since"]
    highlight(world, world.alice, 1, "slow", changed=stamped - timedelta(seconds=30))
    assert ids(fetch(world, "?since=" + cursor)) == ["slow"]


@pytest.mark.parametrize("since, found", [
    ("2026-09-01T08:00:00Z", True),
    ("2026-09-01T08:00:01Z", False),
    ("2026-09-01", True),
    ("2026-09-02", False),
    ("2026-09-01T10:00:00%2B02:00", True),
    ("2026-09-01T10:00:00+02:00", True),    # the plus sign sent as it is
    ("2026-09-01T10:00:01+02:00", False),
])
def test_since_accepts_dates_and_zones(world, since, found):
    highlight(world, world.alice, 1, "a1")
    assert bool(ids(fetch(world, "?since=" + since))) is found


@pytest.mark.parametrize("query", ["?since=yesterday", "?since=1757000000", "?format=xml"])
def test_a_wrong_parameter_is_explained(world, query):
    answer = fetch(world, query)
    assert answer.status_code == 400
    assert "must be" in answer.get_json()["error"]["message"]


def test_books_the_account_may_not_open_are_left_out(world):
    world.add_book(3, "Secret", tags=("adult",))
    highlight(world, world.alice, 3, "secret")
    highlight(world, world.alice, 1, "a1")
    world.alice.denied_tags = "adult"
    world.session.commit()
    answer = fetch(world)
    assert ids(answer) == ["a1"]
    assert list(answer.get_json()["books"]) == ["1"]


def test_a_book_taken_out_of_my_library_keeps_its_highlights(world):
    highlight(world, world.alice, 1, "a1")
    world.alice.has_own_library = True
    world.session.commit()
    assert ids(fetch(world)) == ["a1"]


def test_the_markdown_download_groups_by_book(world):
    highlight(world, world.alice, 2, "e1", note_text="witty")
    highlight(world, world.alice, 1, "d2", chapter_progress=0.9)
    highlight(world, world.alice, 1, "d1", chapter_progress=0.1)
    highlight(world, world.alice, 1, "gone", hidden=True)
    set_authors(world, 1, "Frank Herbert", "Ann| Other")
    answer = world.browser("alice").get(URL + "?format=markdown&download=1")
    assert answer.mimetype == "text/markdown"
    assert answer.headers["Content-Disposition"].startswith('attachment; filename="highlights-')
    assert "no-store" in answer.headers["Cache-Control"]
    text = answer.get_data(as_text=True)
    order = [text.index(part) for part in (
        "# Dune (Frank Herbert, Ann, Other)", "> text of d1", "> text of d2",
        "# Emma (Jane Austen)", "> text of e1", "note: witty")]
    assert order == sorted(order)
    assert "gone" not in text
