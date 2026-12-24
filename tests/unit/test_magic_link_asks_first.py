# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The magic link asks a signed-in person before it lets a new browser in.

Driven through the real routes: a new browser starts in either interface, a
signed-in one opens the link, and the first polls.
"""
import logging
import re

import pytest

from cps import config, ub
from cps.services import browser_sign_in
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit

FIREFOX = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0"


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web(rate_limits=True)
    from cps import remotelogin
    monkeypatch.setattr(config, "config_remote_login", True, raising=False)
    monkeypatch.setattr(config, "config_calibre_web_title", "Library", raising=False)
    # The classic waiting page needs the whole site's layout; its values are what matter here.
    monkeypatch.setattr(remotelogin, "render_title_template",
                        lambda _template, **values: "TOKEN=%(token)s CODE=%(user_code)s LINK=%(verify_url)s" % values)
    w.app.jinja_env.globals.setdefault("csrf_token", lambda: "csrf")
    w.app.jinja_env.globals.setdefault("_", lambda text, **kw: text % kw if kw else text)
    w.app.jinja_loader = __import__("jinja2").FileSystemLoader("cps/templates")
    w.app.register_blueprint(remotelogin.remotelogin)
    w.app.add_url_rule("/", "web.index", lambda: "library")
    w.app.add_url_rule("/login", "web.login", lambda: "sign in")
    w.app.login_manager.login_view = "web.login"
    w.freeze_pairing_clock()
    monkeypatch.setattr(browser_sign_in, "utcnow", lambda: w.pairing_now)
    w.sync_switch(True)
    w.add_user("alice")
    w.add_user("bob")
    yield w
    w.close()


class NewBrowser:
    """A browser that is not signed in, in the new or the classic interface."""

    def __init__(self, world, interface, address="192.168.1.23"):
        self.client, self.interface = world.browser(address=address), interface
        headers = {"User-Agent": FIREFOX}
        if interface == "new":
            started = self.client.post("/api/v1/auth/magic-link/start", headers=headers).get_json()
            self.token, self.code, self.link = started["token"], started["user_code"], started["verify_url"]
        else:
            page = self.client.get("/remote/login", headers=headers).get_data(as_text=True)
            self.token, self.code, self.link = re.match(r"TOKEN=(\S+) CODE=(\S+) LINK=(\S+)", page).groups()

    def poll(self):
        if self.interface == "new":
            return self.client.post("/api/v1/auth/magic-link/poll", json={"token": self.token}).get_json()["status"]
        answer = self.client.post("/ajax/verify_token", data={"token": self.token}).get_json()
        return answer["status"]

    def is_signed_in(self):
        return self.client.get("/api/v1/auth/me").status_code == 200


def answer(browser, page, choice):
    """Press a button on the page as shown."""
    html = page.get_data(as_text=True)
    action = re.search(r'<form method="post" action="([^"]+)"', html).group(1)
    account = re.search(r'name="account" value="(\d+)"', html).group(1)
    return browser.post(action, data={"account": account, "answer": choice})


@pytest.mark.parametrize("interface", ["new", "classic"])
def test_opening_the_link_only_asks_and_yes_signs_in_once(world, interface):
    new, alice = NewBrowser(world, interface), world.browser("alice", address="192.168.1.50")
    assert new.token not in new.link

    for _ in range(2):
        page = alice.get(new.link)
        assert page.status_code == 200
        assert new.poll() == "not_verified"
    html = page.get_data(as_text=True)
    assert new.code in html and "Firefox on Windows wants to sign in as alice." in html
    assert "different network" not in html
    assert page.headers["X-Frame-Options"] == "DENY"

    assert answer(alice, page, "approve").status_code == 200
    assert not NewBrowser(world, interface).is_signed_in()
    assert new.poll() == "success"
    assert new.is_signed_in()
    assert new.poll() != "success"


@pytest.mark.parametrize("interface,ended", [("new", "denied"), ("classic", "error")])
def test_no_ends_the_request(world, interface, ended):
    new, alice = NewBrowser(world, interface), world.browser("alice")
    page = alice.get(new.link)
    answer(alice, page, "deny")
    assert new.poll() == ended
    assert answer(alice, page, "approve").status_code == 404
    assert new.poll() == ended and not new.is_signed_in()


def test_only_the_account_on_the_page_can_say_yes(world):
    new = NewBrowser(world, "new")
    page = world.browser("alice").get(new.link)
    again = answer(world.browser("bob"), page, "approve")
    assert "sign in as bob" in again.get_data(as_text=True)
    assert new.poll() == "not_verified"
    assert world.browser().get(new.link).status_code == 302, "signed out: sign in first"


def test_the_code_can_be_typed_for_ten_minutes(world):
    new, alice = NewBrowser(world, "new", address="8.8.8.8"), world.browser("alice", address="192.168.1.50")
    typed = alice.get("/pair", follow_redirects=True).get_data(as_text=True)
    assert 'name="code"' in typed
    page = alice.get("/verify", query_string={"code": new.code.lower().replace("-", " ")})
    assert new.code in page.get_data(as_text=True)
    assert "different network" in page.get_data(as_text=True)
    world.advance(601)
    assert answer(alice, page, "approve").status_code == 404
    assert new.poll() == "expired"


def test_an_e_reader_code_still_reaches_the_e_readers_page(world):
    device = world.client.post("/kosync/pair/start", json={"device": "Kindle", "device_id": "k"}).get_json()
    page = "account/devices?pair=1&code=%s" % device["user_code"].replace("-", "")
    for address in ("/pair", "/verify"):  # scanned from the e-reader, typed on the code page
        response = world.browser("alice").get(address, query_string={"code": device["user_code"]})
        assert response.headers["Location"].endswith(page)


def test_few_wrong_tries_and_no_secret_in_the_log(world, caplog):
    with caplog.at_level(logging.DEBUG):
        new, alice = NewBrowser(world, "classic"), world.browser("alice")
        right = [alice.get(new.link).status_code for _ in range(12)]
        tries = [alice.get("/verify/BBBB-222%d" % n).status_code for n in range(2, 10)] \
            + [alice.get("/verify/CCCC-2222").status_code for _ in range(4)]
        answer(world.browser("bob"), world.browser("bob").get(new.link), "approve")
        assert new.poll() == "success"
    assert right == [200] * 12, "a right code isn't a try"
    assert tries == [404] * 10 + [429] * 2
    assert new.token not in caplog.text and new.code.replace("-", "") not in caplog.text


def test_switching_the_feature_off_drops_what_was_waiting(world, monkeypatch):
    new, alice = NewBrowser(world, "new"), world.browser("alice")
    browser_sign_in.drop_all()
    ub.session.commit()
    assert new.poll() == "not_found"
    monkeypatch.setattr(config, "config_remote_login", False, raising=False)
    assert alice.get(new.link).status_code == 403


@pytest.mark.parametrize("user_agent,expected", [
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/140.0 Safari/537.36 Edg/140.0", ("Edge", "Mac")),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1 Version/26.0 Safari/604.1", ("Safari", "iPhone")),
    ("Mozilla/5.0 (Linux; U; Android 2.0; en-us;) AppleWebKit/538.1 Version/4.0 Mobile Safari/538.1 (Kobo Touch 0377/4.38)", ("Safari", "Kobo")),
    ("curl/8.7", (None, None)), (None, (None, None)),
])
def test_what_the_page_says_is_asking(user_agent, expected):
    assert browser_sign_in.describe(user_agent) == expected
