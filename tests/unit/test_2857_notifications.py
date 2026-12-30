# SPDX-License-Identifier: GPL-3.0-or-later
"""#2857: an address is called when something happens."""
from collections import deque
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from cps import config, ub, user_book_data
from cps.services import event_hooks, library_events
from tests.unit.test_2589_highlights_export import world  # noqa: F401

pytestmark = pytest.mark.unit
BOOKS = {1: ("Dune", ["Frank Herbert"]), 2: ("Emma", ["Jane Austen"])}


@pytest.fixture
def calls(world, monkeypatch):  # noqa: F811
    """What was posted, as (address, JSON). ``calls.answer`` is what comes back."""
    @contextmanager
    def owned():
        yield world.session

    calls = SimpleNamespace(sent=[], answer=200)

    @contextmanager
    def post(url, json, **_options):
        calls.sent.append((url, json))
        if isinstance(calls.answer, Exception):
            raise calls.answer
        yield SimpleNamespace(status_code=calls.answer)

    monkeypatch.setattr(ub, "owned_session", owned)
    monkeypatch.setattr(event_hooks.requests, "post", post)
    monkeypatch.setattr(event_hooks, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(event_hooks, "_run", lambda: None)
    monkeypatch.setattr(event_hooks, "starting_point", lambda: {name: 0 for name in event_hooks.SERVER + ("request_arrived",)})
    monkeypatch.setattr(event_hooks, "_books", lambda ids, base: {
        i: {"id": i, "title": BOOKS[i][0], "authors": BOOKS[i][1], "url": base + "/app/book/%d" % i} for i in ids if i in BOOKS})
    monkeypatch.setattr(config, "config_reader_notifications", True, raising=False)
    for name, value in (("_events", deque()), ("_outbox", {}), ("_due", {}), ("_newest", {}), ("_watched", frozenset()),
                        ("_polling", False), ("_next_poll", 0.0)):
        monkeypatch.setattr(event_hooks, name, value)
    return calls


def add(world, user, *events, kind="json", url="http://tracker/hook"):  # noqa: F811
    row = ub.EventHook(user_id=user.id, kind=kind, url=url, events=" ".join(events), enabled=True,
                       link_base="http://library", seen="{}")
    world.session.add(row)
    world.session.commit()
    event_hooks.refresh()
    return row


def read(world, user, book_id, status):  # noqa: F811
    row = world.session.query(ub.ReadBook).filter_by(user_id=user.id, book_id=book_id).first()
    if row is None:
        row = ub.ReadBook(user_id=user.id, book_id=book_id)
        world.session.add(row)
    row.read_status = status
    world.session.commit()


def test_only_the_readers_own_chosen_changes_are_told(world, calls):  # noqa: F811
    add(world, world.alice, "finished", "rated")
    read(world, world.alice, 1, ub.ReadBook.STATUS_IN_PROGRESS)
    read(world, world.alice, 1, ub.ReadBook.STATUS_FINISHED)
    read(world, world.alice, 1, ub.ReadBook.STATUS_FINISHED)
    read(world, world.bob, 2, ub.ReadBook.STATUS_FINISHED)
    from cps.personal_ratings import set_personal_rating
    set_personal_rating(world.session, world.alice.id, 1, 9)
    world.session.rollback()                                    # never saved
    set_personal_rating(world.session, world.alice.id, 2, 7)
    world.session.commit()
    event_hooks.step(1), event_hooks.step(2)
    told = [(body["event"], body["user"], body["book"]["title"], body.get("rating")) for _url, body in calls.sent]
    assert told == [("finished", "alice", "Dune", None), ("rated", "alice", "Emma", 3.5)]


def test_merging_two_copies_of_a_book_tells_nobody(world, calls):  # noqa: F811
    read(world, world.alice, 1, ub.ReadBook.STATUS_FINISHED)
    read(world, world.alice, 2, ub.ReadBook.STATUS_IN_PROGRESS)
    add(world, world.alice, "started", "finished")
    user_book_data.migrate_user_book_data(1, 2, world.session)
    world.session.commit()
    assert event_hooks.step(1) is None and not calls.sent
    read(world, world.alice, 2, ub.ReadBook.STATUS_IN_PROGRESS)
    event_hooks.step(2)
    assert len(calls.sent) == 1


def test_an_import_is_one_phone_message_once_it_stops(world, calls, monkeypatch):  # noqa: F811
    world.alice.role |= 1  # admin
    add(world, world.alice, "book_added", kind="ntfy", url="https://ntfy.example/my-books")
    newest = {"book_added": 1, "import_failed": 0}
    monkeypatch.setattr(event_hooks, "starting_point", lambda: dict(newest))
    monkeypatch.setattr(library_events, "_books", lambda _s, after, until, user: [
        library_events._event("book_added", event_hooks.datetime.now(event_hooks.timezone.utc), user, i)
        for i in range(after + 1, until + 1)])
    hook = world.session.query(ub.EventHook).one()
    hook.seen = '{"book_added": 0}'
    world.session.commit()
    event_hooks.step(0)
    newest["book_added"] = 2
    event_hooks.step(30)
    assert not calls.sent                                       # still coming in
    event_hooks.step(60)
    event_hooks.step(90)
    assert calls.sent == [("https://ntfy.example/", {
        "topic": "my-books", "title": "2 new books in the library",
        "message": "Dune · Frank Herbert\nEmma · Jane Austen", "click": "http://library/app"})]


def test_an_address_that_is_down_is_tried_three_times_and_then_said(world, calls):  # noqa: F811
    hook = add(world, world.alice, "finished")
    calls.answer = 503
    read(world, world.alice, 1, ub.ReadBook.STATUS_FINISHED)
    pause = event_hooks.step(0)
    assert pause == 15 and hook.last_error == "http_503"
    event_hooks.step(5)
    assert len(calls.sent) == 1
    event_hooks.step(15), event_hooks.step(200), event_hooks.step(900)
    assert len(calls.sent) == 3 and not event_hooks._outbox
    calls.answer = 200
    read(world, world.alice, 2, ub.ReadBook.STATUS_FINISHED)
    event_hooks.step(901)
    assert hook.last_error is None


def test_a_reader_gets_only_what_the_admin_allows(world, calls, monkeypatch):  # noqa: F811
    browser = world.browser("alice")
    new = {"kind": "ntfy", "url": "ntfy.sh/mine", "events": ["finished", "book_added"], "link_base": "http://library"}
    monkeypatch.setattr(config, "config_reader_notifications", False)
    assert browser.post("/api/v1/notifications", json=new).status_code == 403
    monkeypatch.setattr(config, "config_reader_notifications", True)
    row = browser.post("/api/v1/notifications", json={**new, "token": "secret"}).get_json()
    assert (row["url"], row["events"], row["token_saved"]) == ("https://ntfy.sh/mine", ["finished"], True)
    assert "secret" not in browser.get("/api/v1/notifications").get_data(as_text=True)
    assert world.browser("bob").delete("/api/v1/notifications/%d" % row["id"]).status_code == 404
    assert browser.post("/api/v1/notifications", json={**new, "url": "ntfy.sh"}).status_code == 400
    # Allowed once, then not any more: what was set up goes quiet too.
    monkeypatch.setattr(config, "config_reader_notifications", False)
    read(world, world.alice, 1, ub.ReadBook.STATUS_FINISHED)
    event_hooks.step(1)
    assert not calls.sent
