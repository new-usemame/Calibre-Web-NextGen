# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A new address on the account page counts only once its link is opened."""

import re
import time
from urllib.parse import urlsplit

import pytest

from cps import config, constants, email_change, spa, ub
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path):
    built = LibraryWorld(monkeypatch, tmp_path)
    built.enable_web()
    built.app.register_blueprint(email_change.email_change)
    monkeypatch.setattr(email_change, "_recent_links", {})
    monkeypatch.setattr(config, "get_mail_server_configured", lambda: True, raising=False)
    monkeypatch.setattr(config, "get_mail_settings", lambda: {}, raising=False)
    monkeypatch.setattr(config, "mail_body_text", "", raising=False)
    monkeypatch.setattr(spa, "preferred_spa_html_request", lambda: True)
    built.mails = []
    monkeypatch.setattr(email_change.WorkerThread, "add",
                        classmethod(lambda _cls, _user, task: built.mails.append(task)))
    built.add_user("ann")
    built.add_user("bob")
    yield built
    built.close()


def _save(browser, email):
    return browser.post("/api/v1/account/profile", json={"email": email})


def _email(world, name):
    world.session.expire_all()
    return world.session.query(ub.User).filter(ub.User.name == name).one().email


def _link(mail):
    return urlsplit(re.search(r"http\S+", mail.text).group(0)).path


def _open(browser, link):
    response = browser.get(link)
    assert response.status_code == 302, response.status
    return response.headers["Location"]


def test_old_address_stays_until_the_link_in_the_new_inbox_is_opened(world):
    ann = world.browser("ann")
    saved = _save(ann, "new@example.com")

    assert saved.status_code == 200
    assert saved.json["email"] == "ann@example.invalid"
    assert saved.json["email_confirmation_sent_to"] == "new@example.com"
    assert [mail.recipient for mail in world.mails] == ["new@example.com"]
    assert _email(world, "ann") == "ann@example.invalid"

    assert _open(ann, _link(world.mails[0])) == "/app/account?email=confirmed"
    assert _email(world, "ann") == "new@example.com"
    # A second click is not an error.
    assert _open(ann, _link(world.mails[0])) == "/app/account?email=confirmed"


def test_the_link_needs_the_account_that_asked(world):
    _save(world.browser("ann"), "new@example.com")
    link = _link(world.mails[0])

    assert _open(world.browser("bob"), link) == "/app/account?email=other-account"
    assert world.browser().get(link).status_code in (302, 401)  # signed out, as a mail scanner is
    assert _email(world, "ann") == "ann@example.invalid"
    assert _email(world, "bob") == "bob@example.invalid"


def test_a_link_stops_working_when_it_is_old_tampered_with_or_overtaken(world, monkeypatch):
    ann = world.browser("ann")
    _save(ann, "first@example.com")
    _save(ann, "second@example.com")
    first, second = map(_link, world.mails)

    assert _open(ann, first[:-3] + "abc") == "/app/account?email=expired"
    with monkeypatch.context() as later:
        now = time.time()
        later.setattr(time, "time", lambda: now + email_change.TOKEN_MAX_AGE + 60)
        assert _open(ann, second) == "/app/account?email=expired"
    assert _email(world, "ann") == "ann@example.invalid"

    assert _open(ann, second) == "/app/account?email=confirmed"
    assert _open(ann, first) == "/app/account?email=expired"
    assert _email(world, "ann") == "second@example.com"


def test_an_address_taken_while_the_link_waited_is_refused(world):
    ann = world.browser("ann")
    _save(ann, "wanted@example.com")
    world.session.query(ub.User).filter(ub.User.name == "bob").one().email = "wanted@example.com"
    world.session.commit()

    assert _open(ann, _link(world.mails[0])) == "/app/account?email=taken"
    assert _email(world, "ann") == "ann@example.invalid"


@pytest.mark.parametrize("who", ["no mail server", "admin"])
def test_change_applies_at_once_without_mail_and_for_admins(world, monkeypatch, who):
    if who == "admin":
        world.session.query(ub.User).filter(ub.User.name == "ann").one().role |= constants.ROLE_ADMIN
        world.session.commit()
    else:
        monkeypatch.setattr(config, "get_mail_server_configured", lambda: False, raising=False)

    saved = _save(world.browser("ann"), "new@example.com")

    assert saved.json["email"] == "new@example.com"
    assert "email_confirmation_sent_to" not in saved.json
    assert world.mails == []


def test_links_are_limited_and_other_settings_save_without_one(world):
    ann = world.browser("ann")
    for n in range(email_change.MAX_LINKS_PER_HOUR):
        assert _save(ann, "try%d@example.com" % n).status_code == 200
    assert _save(ann, "more@example.com").status_code == 400
    assert len(world.mails) == email_change.MAX_LINKS_PER_HOUR

    unchanged = ann.post("/api/v1/account/profile",
                         json={"email": "ann@example.invalid", "kindle_mail": "k@example.com"})
    assert unchanged.json["kindle_mail"] == "k@example.com"
    assert len(world.mails) == email_change.MAX_LINKS_PER_HOUR
