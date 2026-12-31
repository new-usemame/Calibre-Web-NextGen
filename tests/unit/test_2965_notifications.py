# SPDX-License-Identifier: GPL-3.0-or-later
import json

import pytest

from cps import ub
from cps.services import event_hooks, notification_file
from .test_2857_notifications import calls, read, world  # noqa: F401

pytestmark = pytest.mark.unit
ENTRY = dict(id="phone", account="ALICE", url="ntfy.example.org/books", events=["finished"])


@pytest.fixture
def start(tmp_path, monkeypatch, calls):
    path = tmp_path / "notifications.yaml"
    monkeypatch.setenv("NOTIFICATIONS_FILE", str(path))
    monkeypatch.setattr(notification_file, "waiting", None)

    def load(*entries):
        path.write_text(json.dumps({"notifications": entries}))
        event_hooks.start()
    return load


def test_restart_preserves_progress_and_leaves_manual_copy(world, start):
    browser = world.browser("alice")
    manual = browser.post("/api/v1/notifications", json=ENTRY).get_json()
    start(ENTRY)
    row = world.session.query(ub.EventHook).filter_by(config_id="phone").one()
    row.seen = '{"book_added": 7}'
    event_hooks.note_result(world.session, row, None)
    before = row.id, row.seen, row.last_at
    start(ENTRY)
    assert (row.id, row.seen, row.last_at) == before
    start()
    assert world.session.query(ub.EventHook).one().id == manual["id"]


def test_wait_for_first_login(world, calls, start):
    start(dict(ENTRY, account="Anna", events=["finished", "book_added"]))
    assert event_hooks.step(0) <= 60
    anna = world.add_user("anna")
    event_hooks.step(30)
    assert world.session.query(ub.EventHook).one().events == "finished"
    read(world, anna, 1, ub.ReadBook.STATUS_FINISHED)
    event_hooks.step(31)
    assert len(calls.sent) == 1
    anna.name = "other"
    world.session.commit()
    assert not world.session.query(ub.EventHook).count()


def test_locked_and_preserved_on_bad_input(world, start, tmp_path, caplog, monkeypatch):
    secret = tmp_path / "token"
    secret.write_text("private-value\n")
    start(dict(ENTRY, token_file=str(secret)))
    browser = world.browser("alice")
    url = "/api/v1/notifications"
    response = browser.get(url)
    assert b"private-value" not in response.data
    row, = response.get_json()["items"]
    assert row["managed"] and row["token_saved"]
    target = f'{url}/{row["id"]}'
    assert browser.post(target, json={"enabled": False}).status_code == 409
    assert browser.delete(target).status_code == 409
    assert browser.post(target + "/test").status_code == 200
    start(dict(ENTRY, id="bad", url="https://user:password@example.org/x", token="private-value"))
    assert "notifications[1].url" in caplog.text
    assert "private-value" not in caplog.text and "password@" not in caplog.text
    assert browser.delete(target).status_code == 409
    monkeypatch.delenv("NOTIFICATIONS_FILE")
    event_hooks.start()
    assert browser.delete(target).status_code == 204
