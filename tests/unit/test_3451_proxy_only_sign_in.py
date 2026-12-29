# SPDX-License-Identifier: GPL-3.0-or-later
"""#3451: behind a proxy that signs people in, the password sign-in can be off.

Two things must hold: off is off for everyone, and nobody can lock the admins out.
"""
import pytest

from tests.unit.proxy_sign_in_world import HEADER, PASSWORD, proxied  # noqa: F401

pytestmark = pytest.mark.unit


@pytest.fixture
def only_proxy(proxied):  # noqa: F811
    proxied.monkeypatch.delenv("CWNG_ALLOW_PASSWORD_SIGN_IN", raising=False)
    proxied.monkeypatch.setattr(proxied.config, "config_reverse_proxy_only_sign_in", True, raising=False)
    return proxied


def _sign_in_without_the_proxy(world):
    return world.app.test_client().post(
        "/api/v1/auth/login", json={"username": "boss", "password": PASSWORD}).status_code


def test_no_password_is_accepted_with_or_without_the_proxys_header(only_proxy):
    only_proxy.client.get("/login?local=1", **only_proxy.behind)
    assert only_proxy.who() == "alice"
    assert only_proxy.sign_in("boss", PASSWORD).status_code == 403
    assert _sign_in_without_the_proxy(only_proxy) == 403
    assert only_proxy.who() == "alice"


def test_a_browser_signed_in_with_a_password_goes_back_to_the_proxys_account(proxied):  # noqa: F811
    proxied.client.get("/login?local=1", **proxied.behind)
    proxied.sign_in("boss", PASSWORD)
    assert proxied.who() == "boss"
    proxied.monkeypatch.setattr(proxied.config, "config_reverse_proxy_only_sign_in", True, raising=False)
    assert proxied.who() == "alice"


@pytest.mark.parametrize("name, value", [
    ("config_allow_reverse_proxy_header_login", False), ("config_reverse_proxy_login_header_name", "")])
def test_without_a_working_header_login_the_password_form_is_there(only_proxy, name, value):
    only_proxy.monkeypatch.setattr(only_proxy.config, name, value)
    assert _sign_in_without_the_proxy(only_proxy) == 200


def test_the_environment_variable_brings_the_form_back(only_proxy):
    only_proxy.monkeypatch.setenv("CWNG_ALLOW_PASSWORD_SIGN_IN", "1")
    assert _sign_in_without_the_proxy(only_proxy) == 200


def test_the_older_checkbox_alone_still_changes_nothing_here(proxied):  # noqa: F811
    proxied.monkeypatch.setattr(proxied.config, "config_disable_standard_login", True)
    assert _sign_in_without_the_proxy(proxied) == 200


@pytest.mark.parametrize("sent, changes, allowed", [
    ("boss", {"config_reverse_proxy_only_sign_in": True}, True),
    ("alice", {"config_reverse_proxy_only_sign_in": True}, False),
    ("stranger", {"config_reverse_proxy_only_sign_in": True}, False),
    ("", {"config_reverse_proxy_only_sign_in": True}, False),
    ("boss", {"config_reverse_proxy_only_sign_in": True,
              "config_reverse_proxy_login_header_name": "Remote-Usr"}, False),
    ("", {}, True),  # saving something else
])
def test_it_only_goes_off_where_the_proxy_signs_in_an_admin(proxied, sent, changes, allowed):  # noqa: F811
    from flask import request

    from cps import usermanagement

    proxied.monkeypatch.setattr(usermanagement, "_", lambda text: text)
    with proxied.app.test_request_context("/", headers={HEADER: sent} if sent else {}):
        before = usermanagement.proxy_sign_in_settings()
        problem = usermanagement.proxy_only_sign_in_problem(
            request, before, usermanagement.proxy_sign_in_settings(**changes))
    assert (problem is None) is allowed


def test_the_header_name_cant_be_broken_while_passwords_are_off(only_proxy):
    from flask import request

    from cps import usermanagement

    only_proxy.monkeypatch.setattr(usermanagement, "_", lambda text: text)
    with only_proxy.app.test_request_context("/", headers={HEADER: "boss"}):
        before = usermanagement.proxy_sign_in_settings()
        for name, refused in (("Remote-Usr", True), (HEADER, False)):
            after = usermanagement.proxy_sign_in_settings(config_reverse_proxy_login_header_name=name)
            assert bool(usermanagement.proxy_only_sign_in_problem(request, before, after)) is refused
