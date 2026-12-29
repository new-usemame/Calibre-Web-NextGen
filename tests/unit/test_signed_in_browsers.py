# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where an account is signed in, and signing a browser out from another one.

Real routes and the real ``load_user``; two browsers at home share address and
browser version, which is the case where a sign-in is easily mistaken for another.
"""
from datetime import timedelta

import pytest

from cps import config, ub, usermanagement
from cps.services import sign_ins
from tests.unit.test_magic_link_asks_first import FIREFOX, NewBrowser, answer, world  # noqa: F401

pytestmark = pytest.mark.unit


@pytest.fixture
def home(world):  # noqa: F811
    world.app.login_manager.user_loader(usermanagement.load_user)
    return world


def browser(world, name):
    client = world.browser(address="192.168.1.50")
    client.environ_base["HTTP_USER_AGENT"] = FIREFOX
    assert client.post("/test/login/%s" % name).status_code == 200
    return client


def signed_in(client):
    return client.get("/api/v1/auth/me").status_code == 200


def listed(client):
    return client.get("/api/v1/account/sign-ins").get_json()["sign_ins"]


def test_a_browser_is_signed_out_from_another_one(home):
    here, there, bob = browser(home, "alice"), browser(home, "alice"), browser(home, "bob")
    mine, other = listed(here)
    assert (mine["current"], other["current"]) == (True, False)
    assert (other["browser"], other["system"], other["way"]) == ("Firefox", "Windows", "password")

    bob.post("/api/v1/account/sign-ins/%d/end" % other["id"])
    assert signed_in(there), "only the account itself can end its sign-ins"
    assert here.post("/api/v1/account/sign-ins/%d/end" % other["id"]).status_code == 204
    assert not signed_in(there) and signed_in(here) and signed_in(bob)
    assert [row["id"] for row in listed(here)] == [mine["id"]]


def test_logging_out_leaves_the_same_browser_on_another_computer_alone(home):
    here, there = browser(home, "alice"), browser(home, "alice")
    assert here.post("/api/v1/auth/logout").status_code < 300
    assert not signed_in(here) and signed_in(there)


def test_a_new_password_signs_the_other_browsers_out(home, monkeypatch):
    monkeypatch.setattr(config, "config_password_policy", False, raising=False)
    user = home.session.query(ub.User).filter(ub.User.name == "alice").one()
    user.role |= ub.constants.ROLE_PASSWD
    home.session.commit()
    here, there = browser(home, "alice"), browser(home, "alice")
    changed = here.post("/api/v1/account/password",
                        json={"current_password": "secret", "new_password": "Another-secret-1"})
    assert changed.status_code == 204
    assert signed_in(here) and not signed_in(there)


def test_a_browser_in_use_stays_signed_in(home, monkeypatch):
    here = browser(home, "alice")
    before = home.session.query(ub.User_Sessions).one().expiry
    later = sign_ins._now() + timedelta(days=20)
    monkeypatch.setattr(sign_ins, "_now", lambda: later)
    monkeypatch.setattr(sign_ins, "_expiry", lambda: before + 20 * 86400)
    assert signed_in(here)
    assert home.session.query(ub.User_Sessions).one().expiry == before + 20 * 86400


def test_a_kobo_is_one_sign_in_however_often_it_asks(home):
    from cps.cw_login import login_user
    alice = home.session.query(ub.User).filter(ub.User.name == "alice").one()

    @home.app.route("/test/kobo")
    def kobo():
        sign_ins.by(sign_ins.KOBO)
        login_user(alice, nonce=sign_ins.kobo_nonce("its-token"))
        return "ok"

    for _ in range(3):
        assert home.browser(address="192.168.1.60").get("/test/kobo").status_code == 200
    assert home.session.query(ub.User_Sessions).count() == 1
    assert len(listed(browser(home, "alice"))) == 1, "the e-reader is listed as a device, not here"


def test_the_other_browsers_say_once_that_a_magic_link_let_one_in(home):
    approver, desk = browser(home, "alice"), browser(home, "alice")
    new = NewBrowser(home, "new")
    new.client.environ_base["HTTP_USER_AGENT"] = FIREFOX
    answer(approver, approver.get(new.link), "approve")
    assert new.poll() == "success"

    def notices(client):
        return client.get("/api/v1/notices").get_json()["notices"]

    assert notices(approver) == [] and notices(new.client) == []
    notice, = notices(desk)
    assert notice["type"] == "new-sign-in"
    assert (notice["payload"]["browser"], notice["payload"]["system"]) == ("Firefox", "Windows")
    assert notices(browser(home, "alice")) == [], "signed in after it"

    assert desk.post("/api/v1/account/sign-ins/%d/end" % notice["payload"]["sign_in_id"]).status_code == 204
    assert not new.is_signed_in() and notices(desk) == []
