# SPDX-License-Identifier: GPL-3.0-or-later
"""#3289: with reverse-proxy header login on, one browser can sign in with a password.

The choice may only ever take the proxy's sign-in away. Every test that makes it
checks that the browser is nobody until a right password arrives.
"""
import flask
import pytest

from tests.unit.proxy_sign_in_world import HEADER, PASSWORD, proxied  # noqa: F401

pytestmark = pytest.mark.unit


def test_the_proxy_signs_in_until_the_browser_asks_for_the_password_form(proxied):  # noqa: F811
    assert proxied.who() == "alice"
    answer = proxied.client.get("/login?local=1", **proxied.behind)
    assert answer.location == "/app/login"
    assert proxied.who() is None
    assert proxied.sign_in("boss", "wrong").status_code == 401
    assert proxied.who() is None
    assert proxied.sign_in("boss", PASSWORD).status_code == 200
    assert proxied.who() == "boss"
    # Another browser behind the same proxy is untouched.
    assert proxied.app.test_client().get(
        "/api/v1/auth/me", **proxied.behind).get_json()["name"] == "alice"


def test_an_older_session_under_the_proxys_is_not_resumed(proxied):  # noqa: F811
    proxied.monkeypatch.setattr(proxied.config, "config_allow_reverse_proxy_header_login", False)
    proxied.sign_in("boss", PASSWORD)
    assert proxied.who() == "boss"
    proxied.monkeypatch.setattr(proxied.config, "config_allow_reverse_proxy_header_login", True)
    assert proxied.who() == "alice"
    proxied.client.get("/login?local=1", **proxied.behind)
    assert proxied.who() is None
    assert proxied.who() is None  # nor by a remember-me cookie on the next request


@pytest.mark.parametrize("way_back", ["/login?local=0", "/logout"])
def test_both_ways_back_return_to_the_proxys_account(proxied, way_back):  # noqa: F811
    proxied.client.get("/login?local=1", **proxied.behind)
    config = proxied.client.get("/api/v1/auth/config", **proxied.behind).get_json()
    assert config["proxy_account"] == "alice"
    proxied.sign_in("boss", PASSWORD)
    proxied.client.get(way_back, **proxied.behind)
    assert proxied.who() == "alice"


def test_the_choice_is_not_offered_or_kept_without_a_password_form(proxied):  # noqa: F811
    proxied.client.get("/login?local=1", **proxied.behind)
    assert proxied.who() is None
    proxied.monkeypatch.setattr(proxied.config, "standard_login_disabled", lambda: True)
    assert proxied.who() == "alice"
    me = proxied.client.get("/api/v1/auth/me", **proxied.behind).get_json()
    assert me["can_choose_local_sign_in"] is False


def test_without_header_login_the_address_changes_nothing(proxied):  # noqa: F811
    proxied.monkeypatch.setattr(proxied.config, "config_allow_reverse_proxy_header_login", False)
    proxied.sign_in("boss", PASSWORD)
    proxied.client.get("/login?local=1", **proxied.behind)
    assert proxied.who() == "boss"
    config = proxied.client.get("/api/v1/auth/config", **proxied.behind).get_json()
    assert config["proxy_account"] is None


@pytest.mark.parametrize("sent, auto_create, kept", [
    ("alice", False, "alice"),   # an account, but no admin
    ("boss", False, None),       # an admin: the proxy can take over
    ("stranger", False, None),   # nobody by that name, so nothing takes over
    ("stranger", True, "stranger"),
    ("", False, None),           # this request didn't come through the proxy
])
def test_turning_header_login_on_keeps_an_admin_signed_in(proxied, sent, auto_create, kept):  # noqa: F811
    from flask import g, request, session

    from cps import usermanagement

    proxied.monkeypatch.setattr(proxied.config, "config_reverse_proxy_auto_create_users", auto_create)
    with proxied.app.test_request_context("/", headers={HEADER: sent} if sent else {}):
        g.flask_httpauth_user = None
        assert usermanagement.keep_admin_signed_in_locally() == kept
        assert usermanagement.local_sign_in_chosen() is bool(kept)
        if kept:
            assert usermanagement.load_user_from_reverse_proxy_header(
                request) is None
        assert set(session) <= {usermanagement.LOCAL_SIGN_IN_KEY}


def _me_as(proxied, name, cookie=None):  # noqa: F811
    client = proxied.client
    if cookie:
        client = proxied.app.test_client()
        client.set_cookie("session", cookie)
    answer = client.get("/api/v1/auth/me", headers={HEADER: name} if name else {})
    return answer.get_json()["name"] if answer.status_code == 200 else None


@pytest.mark.parametrize("next_person", ["boss", "stranger"])
def test_the_choice_ends_when_the_proxy_names_someone_else(proxied, next_person):  # noqa: F811
    """A shared browser: the next person at the proxy must not find the last one's
    password sign-in, whether or not they have an account here."""
    proxied.database.add(proxied.ub.User(name="carol", email="carol@example.invalid", role=0,
                                         password=proxied.database.query(proxied.ub.User).first().password))
    proxied.database.commit()
    proxied.client.get("/login?local=1", **proxied.behind)
    proxied.sign_in("carol", PASSWORD)
    assert proxied.who() == "carol"
    assert _me_as(proxied, next_person) == ("boss" if next_person == "boss" else None)
    assert proxied.who() == "alice"


def test_going_back_ends_the_password_session(proxied):  # noqa: F811
    proxied.client.get("/login?local=1", **proxied.behind)
    proxied.sign_in("boss", PASSWORD)
    proxied.client.get("/login?local=0", **proxied.behind)
    assert _me_as(proxied, "stranger") is None
    assert _me_as(proxied, None) is None


@pytest.mark.parametrize("ends_it", ["/login?local=1", "/logout"])
def test_a_copied_cookie_of_the_older_session_stops_working(proxied, ends_it):  # noqa: F811
    proxied.monkeypatch.setattr(proxied.config, "config_allow_reverse_proxy_header_login", False)
    proxied.sign_in("boss", PASSWORD)
    copy = proxied.client.get_cookie("session").value
    assert _me_as(proxied, None, copy) == "boss"
    proxied.monkeypatch.setattr(proxied.config, "config_allow_reverse_proxy_header_login", True)
    proxied.client.get(ends_it, **proxied.behind)
    assert _me_as(proxied, None, copy) is None


def test_signing_out_returns_to_the_proxy_with_sso_auto_forward(proxied):  # noqa: F811
    from cps import web

    proxied.monkeypatch.setattr(web, "_oauth_auto_forward_enabled", lambda: True)
    proxied.monkeypatch.setattr(web.oauth_auto_redirect, "single_active_oauth_endpoint",
                                lambda _blueprints: "generic.login")
    proxied.client.get("/login?local=1", **proxied.behind)
    proxied.sign_in("boss", PASSWORD)
    answer = proxied.client.get("/logout", **proxied.behind)
    proxied.client.get(answer.location, **proxied.behind)
    assert proxied.who() == "alice"


def test_someone_on_the_classic_interface_stays_there(proxied):  # noqa: F811
    from cps import spa, web

    with proxied.client.session_transaction() as stored:
        stored[spa.CLASSIC_SESSION_KEY] = True
    proxied.monkeypatch.setattr(web, "render_login", lambda *_args: "classic form")
    proxied.monkeypatch.setattr(spa, "preferred_spa_html_request",
                                lambda: not flask.session.get(spa.CLASSIC_SESSION_KEY))
    assert proxied.client.get("/login?local=1", **proxied.behind).text == "classic form"
    with proxied.client.session_transaction() as stored:
        assert stored.get(spa.CLASSIC_SESSION_KEY)
