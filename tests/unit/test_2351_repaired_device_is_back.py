# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""#2351: re-pairing a soft-deleted KOReader device turns it back on."""

import pytest

from cps import ub
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit
KINDLE_ID, DOCUMENT = "kindle-paperwhite-2351", "a" * 32


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setattr(LibraryWorld, "on_disk", True)
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "0")
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    w.freeze_pairing_clock()
    w.add_user("alice", password="alice-password")
    w.add_user("bob", password="bob-password")
    yield w
    w.close()


def _pair(w, user, *, device="Kindle Paperwhite"):
    started = w.client.post("/kosync/pair/start", json={"device": device, "device_id": KINDLE_ID},
                            environ_base={"REMOTE_ADDR": "192.168.1.23"}).get_json()
    assert w.browser(user).post(f"/api/v1/devices/koreader/pair/{started['user_code']}/approve").status_code == 200
    w.advance(5)
    claimed = w.client.post("/kosync/pair/poll", json={"device_code": started["device_code"]})
    assert claimed.status_code == 200
    return claimed.get_json()["password"]


def _inv(w, user, pw, device="Kindle Paperwhite"):
    return w.client.put("/kosync/syncs/inventory", json={"device": device, "device_id": KINDLE_ID, "inventory": []},
                        headers=w.basic(user, pw))


def _prog(w, user, pw, pct, device="Kindle Paperwhite"):
    return w.client.put("/kosync/syncs/progress", headers=w.basic(user, pw), json={
        "document": DOCUMENT, "progress": f"/body/DocFragment[{int(pct * 100)}]",
        "percentage": pct, "device": device, "device_id": KINDLE_ID})


def test_repairing_soft_deleted_device_reactivates_it_and_resumes_sync(world):
    old_pw = _pair(world, "alice")
    assert _inv(world, "alice", old_pw).status_code == 200
    assert _prog(world, "alice", old_pw, 0.2).status_code == 200
    device = world.session.query(ub.Device).filter_by(kind="koreader").one()
    device_id = device.id
    device.active, device.display_name = False, "By my bed"
    world.session.commit()

    assert _inv(world, "alice", old_pw).status_code == 409
    assert _prog(world, "alice", old_pw, 0.4).get_json()["error"] == "device_inactive"

    new_pw = _pair(world, "alice", device="Kindle Paperwhite 2026")
    world.session.expire_all()
    rows = world.session.query(ub.Device).filter_by(kind="koreader").all()
    assert len(rows) == 1 and rows[0].id == device_id and rows[0].active is True
    assert rows[0].display_name == "By my bed", "the name its owner gave it stays"
    assert _inv(world, "alice", new_pw, "Kindle Paperwhite 2026").status_code == 200
    assert _prog(world, "alice", new_pw, 0.6, "Kindle Paperwhite 2026").status_code == 200


def test_unrepaired_removed_device_still_rejected_with_old_credential(world):
    pw = _pair(world, "alice")
    assert _inv(world, "alice", pw).status_code == 200
    device = world.session.query(ub.Device).filter_by(kind="koreader").one()
    device.active = False
    world.session.commit()

    for res in (_inv(world, "alice", pw), _prog(world, "alice", pw, 0.5)):
        assert res.status_code == 409 and res.get_json()["error"] == "device_inactive"
    world.session.expire_all()
    assert world.session.get(ub.Device, device.id).active is False


def test_pairing_same_device_id_under_another_user_never_reactivates_owner_a(world):
    alice_pw = _pair(world, "alice")
    assert _inv(world, "alice", alice_pw).status_code == 200
    alice_device = world.session.query(ub.Device).filter_by(kind="koreader").one()
    alice_id = alice_device.id
    alice_device.active = False
    world.session.commit()

    bob_pw = _pair(world, "bob")
    assert _inv(world, "bob", bob_pw).status_code == 200
    world.session.expire_all()
    assert world.session.get(ub.Device, alice_id).active is False
    assert _inv(world, "alice", alice_pw).status_code == 409
