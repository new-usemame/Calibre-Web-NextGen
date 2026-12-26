# SPDX-License-Identifier: GPL-3.0-or-later
"""Who an email to the accounts goes to, and that it arrives as it was typed (#584)."""
import pytest

from cps import constants
from cps.api import admin_broadcast
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    w.people = {}
    for name, email in (("admin", "me@example.com"), ("alice", "alice@example.com"), ("bob", "")):
        w.people[name] = w.add_user(name)
        w.people[name].email = email
    w.people["admin"].role |= constants.ROLE_ADMIN
    w.session.commit()
    w.sent = []
    monkeypatch.setattr(admin_broadcast.config, "get_mail_server_configured", lambda: True, raising=False)
    monkeypatch.setattr(admin_broadcast, "send_broadcast_email",
                        lambda subject, html, to, _name: (w.sent.append((subject, html, sorted(to))), (len(to), 0))[1])
    yield w
    w.close()


def write(world, to, who="admin", body="Hello all,\n\nthe library\nmoves <3"):
    return world.browser(who).post("/api/v1/admin/broadcast", json={"subject": "News", "body": body, "to": to})


def test_only_the_chosen_get_it_and_only_an_admin_can_send(world):
    alice = world.people["alice"].id
    assert write(world, "all").status_code == write(world, [alice, 9999]).status_code == write(world, "me").status_code == 200
    assert [to for _s, _h, to in world.sent] == [
        ["alice@example.com", "me@example.com"], ["alice@example.com"], ["me@example.com"]]
    assert world.sent[0][1] == "<p>Hello all,</p><p>the library<br>moves &lt;3</p>"

    assert write(world, "all", who="alice").status_code == 403
    assert write(world, ["alice@example.com"]).status_code == write(world, []).status_code == 400
    assert len(world.sent) == 3
