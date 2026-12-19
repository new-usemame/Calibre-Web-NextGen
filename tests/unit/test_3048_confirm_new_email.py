# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A new address on the account page counts only once its emailed code is typed."""

import re
import time

import pytest

from cps import config, constants, email_change, ub
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path):
    built = LibraryWorld(monkeypatch, tmp_path)
    built.enable_web()
    monkeypatch.setattr(email_change, "_waiting", {})
    monkeypatch.setattr(email_change, "_recent_codes", {})
    monkeypatch.setattr(config, "get_mail_server_configured", lambda: True, raising=False)
    monkeypatch.setattr(config, "get_mail_settings", lambda: {}, raising=False)
    monkeypatch.setattr(config, "mail_body_text", "", raising=False)
    built.mails = []
    monkeypatch.setattr(email_change.WorkerThread, "add",
                        classmethod(lambda _cls, _user, task: built.mails.append(task)))
    built.add_user("ann")
    built.add_user("bob")
    yield built
    built.close()


def _save(browser, email):
    return browser.post("/api/v1/account/profile", json={"email": email})


def _enter(browser, code):
    return browser.post("/api/v1/account/email-code", json={"code": code})


def _email(world, name):
    world.session.expire_all()
    return world.session.query(ub.User).filter(ub.User.name == name).one().email


def _code(mail):
    return re.search(r"^\d{8}\r?$", mail.text, re.M).group(0).strip()


def _wrong(code):
    return "%08d" % ((int(code) + 1) % 10 ** 8)


def test_old_address_stays_until_the_code_is_typed(world):
    ann = world.browser("ann")
    saved = _save(ann, "new@example.com")

    assert saved.status_code == 200
    assert saved.json["email"] == "ann@example.invalid"
    assert saved.json["email_to_confirm"] == "new@example.com"
    assert [mail.recipient for mail in world.mails] == ["new@example.com"]
    assert "http" not in world.mails[0].text
    assert _email(world, "ann") == "ann@example.invalid"

    code = _code(world.mails[0])
    done = _enter(ann, " %s %s " % (code[:4], code[4:]))
    assert done.status_code == 200
    assert (done.json["email"], done.json["email_to_confirm"]) == ("new@example.com", "")
    assert _email(world, "ann") == "new@example.com"
    assert _enter(ann, code).status_code == 400  # used up


def test_the_code_works_only_for_the_account_that_asked(world):
    _save(world.browser("ann"), "new@example.com")
    code = _code(world.mails[0])

    assert _enter(world.browser("bob"), code).status_code == 400
    assert _enter(world.browser(), code).status_code in (302, 401)
    assert _email(world, "ann") == "ann@example.invalid"
    assert _email(world, "bob") == "bob@example.invalid"


def test_wrong_codes_run_out_and_then_the_right_one_is_refused(world):
    ann = world.browser("ann")
    _save(ann, "new@example.com")
    code = _code(world.mails[0])

    assert [_enter(ann, _wrong(code)).status_code for _ in range(email_change.MAX_TRIES)] \
        == [400] * email_change.MAX_TRIES
    assert _enter(ann, code).status_code == 400
    assert _email(world, "ann") == "ann@example.invalid"


def test_only_the_latest_code_works_and_not_after_an_hour(world, monkeypatch):
    ann = world.browser("ann")
    _save(ann, "first@example.com")
    _save(ann, "second@example.com")
    first, second = map(_code, world.mails)

    assert _enter(ann, first).status_code == 400
    with monkeypatch.context() as later:
        now = time.monotonic()
        later.setattr(email_change.time, "monotonic", lambda: now + email_change.CODE_MAX_AGE + 60)
        assert _enter(ann, second).status_code == 400
    assert _email(world, "ann") == "ann@example.invalid"


def test_a_code_is_void_once_the_address_changed_another_way(world):
    ann = world.browser("ann")
    _save(ann, "new@example.com")
    world.session.query(ub.User).filter(ub.User.name == "ann").one().email = "admin-set@example.com"
    world.session.commit()

    assert _enter(ann, _code(world.mails[0])).status_code == 400
    assert _email(world, "ann") == "admin-set@example.com"


def test_an_address_taken_while_the_code_waited_is_refused(world):
    ann = world.browser("ann")
    _save(ann, "wanted@example.com")
    world.session.query(ub.User).filter(ub.User.name == "bob").one().email = "wanted@example.com"
    world.session.commit()

    assert _enter(ann, _code(world.mails[0])).status_code == 400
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
    assert saved.json["email_to_confirm"] == ""
    assert world.mails == []


def test_codes_are_limited_and_other_settings_save_without_one(world):
    ann = world.browser("ann")
    for n in range(email_change.MAX_CODES_PER_HOUR):
        assert _save(ann, "try%d@example.com" % n).status_code == 200
    assert _save(ann, "more@example.com").status_code == 400
    assert len(world.mails) == email_change.MAX_CODES_PER_HOUR

    unchanged = ann.post("/api/v1/account/profile",
                         json={"email": "ann@example.invalid", "kindle_mail": "k@example.com"})
    assert unchanged.json["kindle_mail"] == "k@example.com"
    assert len(world.mails) == email_change.MAX_CODES_PER_HOUR
