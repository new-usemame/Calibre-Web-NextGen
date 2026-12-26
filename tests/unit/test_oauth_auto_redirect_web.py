# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

import flask
import pytest

import cps.web


pytestmark = pytest.mark.unit


class _Anonymous:
    is_authenticated = False


class _Authenticated:
    is_authenticated = True


def _app():
    app = flask.Flask(__name__)
    app.testing = True
    app.config["SECRET_KEY"] = "test"
    app.register_blueprint(cps.web.web)
    # ``web.login`` redirects straight to the Flask-Dance endpoint. The
    # endpoint-resolution suite pins the real blueprints separately; this
    # route keeps these tests focused on the actual /login wiring and session.
    app.add_url_rule(
        "/login/generic",
        endpoint="generic.login",
        view_func=lambda: "provider",
    )
    return app


@pytest.fixture(autouse=True)
def _server_has_a_library():
    with patch("cps.web.config.db_configured", True, create=True):
        yield


def _oauth_only_patches(*, spa_preferred=False, standard_login_disabled=True):
    # ``config_login_type`` and ``config_disable_standard_login`` are separate
    # settings: the first picks the mechanism, the second decides whether the
    # local form is still offered. Auto-start requires both, so every case here
    # has to state which combination it is exercising.
    return (
        patch("cps.web.current_user", _Anonymous()),
        patch(
            "cps.web.config.config_login_type",
            cps.web.constants.LOGIN_OAUTH,
            create=True,
        ),
        patch(
            "cps.web.config.config_disable_standard_login",
            standard_login_disabled,
            create=True,
        ),
        patch.dict(cps.web.feature_support, {"oauth": True}),
        patch.object(
            cps.web.oauth_bb,
            "oauthblueprints",
            [{"provider_name": "generic", "active": True}],
        ),
        patch(
            "cps.web.spa.preferred_spa_html_request",
            return_value=spa_preferred,
        ),
    )


def test_login_route_starts_provider_and_forwards_relative_next():
    app = _app()
    client = app.test_client()

    p1, p2, p3, p4, p5, p6 = _oauth_only_patches()
    with p1, p2, p3, p4, p5, p6:
        response = client.get("/login?next=/book/7")

    assert response.status_code == 302
    parsed = urlparse(response.location)
    assert parsed.path == "/login/generic"
    assert parse_qs(parsed.query) == {
        cps.web.oauth_auto_redirect.AUTO_REDIRECT_PARAMETER: [
            cps.web.oauth_auto_redirect.AUTO_REDIRECT_VALUE,
        ],
        "next": ["/book/7"],
    }
    with client.session_transaction() as session_store:
        assert session_store[
            cps.web.oauth_auto_redirect.LOGIN_REDIRECT_COUNT_KEY
        ] == 1

@pytest.mark.parametrize("standard_login_disabled", [False, True])
@pytest.mark.parametrize("prefix", ["", "/books"])
@pytest.mark.parametrize("guest_return", [False, True])
def test_logout_does_not_start_the_provider_again(standard_login_disabled, prefix, guest_return):
    """A user who signs out must reach the login screen before starting OAuth again."""
    from flask_babel import Babel

    from cps.cw_login import LoginManager, UserMixin

    class User(UserMixin):
        id = 42

    app = _app()
    Babel(app)
    manager = LoginManager(app)
    manager.session_protection = None
    manager.login_view = "web.login"
    manager.user_loader(lambda _user_id, _random, _session_key: User())
    client = app.test_client()
    with client.session_transaction() as session_store:
        session_store.update(_user_id="42", _random="test", _id="test")

    p1, p2, p3, p4, p5, p6 = _oauth_only_patches(
        standard_login_disabled=standard_login_disabled,
    )
    with p1, p2, p3, p4, p5, p6, \
            patch.object(cps.web.config, "config_anonbrowse", guest_return, create=True), \
            patch.object(cps.web.config, "config_enable_oauth_auto_forward",
                         not standard_login_disabled, create=True), \
            patch.object(cps.web.config, "config_allow_reverse_proxy_header_login",
                         False, create=True), \
            patch("cps.logout.ub.delete_user_session"), \
            patch.object(cps.web.config, "get_mail_server_configured", return_value=False), \
            patch("cps.web.render_title_template", return_value="classic"):
        mount = {"SCRIPT_NAME": prefix, "HTTP_X_SCRIPT_NAME": prefix}
        requested = {"next": prefix + "/me"} if guest_return else {}
        signed_out = client.get("/logout", query_string=requested, environ_overrides=mount)
        assert signed_out.status_code == 302
        with client.session_transaction() as session_store:
            assert "_user_id" not in session_store

        destination = urlparse(signed_out.location)
        if guest_return:
            assert destination.path == prefix + "/me"
            challenge = client.get("/me", environ_overrides=mount)
            assert challenge.status_code == 302
            destination = urlparse(challenge.location)
        assert destination.path == prefix + "/login"
        login = client.get("/login", query_string=destination.query, environ_overrides=mount)
        assert login.status_code == 200
        assert login.get_data(as_text=True) == "classic"

        if guest_return:
            # The same protected page can arrive with a differently encoded
            # query after the authentication challenge or a refresh.
            for _ in range(3):
                reload_login = client.get(
                    "/login", query_string={"next": prefix + "/me?search=" + "café" * 200},
                    environ_overrides=mount,
                )
                assert reload_login.status_code == 200

        normal_login = client.get("/login", environ_overrides={"SCRIPT_NAME": prefix})
        assert urlparse(normal_login.location).path == prefix + "/login/generic"


def test_no_javascript_fallback_renders_classic_with_auto_forward():
    app = _app()
    p1, p2, p3, p4, p5, p6 = _oauth_only_patches(spa_preferred=True)

    with p1, p2, p3, p4, p5, p6, \
            patch("cps.web.render_login", return_value="classic"):
        response = app.test_client().get(
            "/login", query_string={"next": "/books/?cwng_feedback=newui"},
            environ_overrides={"SCRIPT_NAME": "/books"},
        )

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "classic"


def test_local_parameter_falls_through_to_spa_preference():
    app = _app()
    p1, p2, p3, p4, p5, p6 = _oauth_only_patches(spa_preferred=True)

    with p1, p2, p3, p4, p5, p6, \
            patch("cps.web.spa.spa_shell_url", return_value="/app"), \
            patch("cps.web.render_login") as render_login:
        response = app.test_client().get("/login?local=1")

    assert response.status_code == 302
    assert response.location.endswith("/app")
    render_login.assert_not_called()


@pytest.mark.parametrize("library, answer", [(True, 302), (False, 200)])
def test_without_a_library_sign_in_does_not_lead_in_circles(library, answer):
    """No library: /app/ leads to the setup page, that one to /login, and /login must stop there."""
    with patch("cps.web.current_user", _Anonymous()), \
            patch("cps.web.config.config_login_type", cps.web.constants.LOGIN_STANDARD, create=True), \
            patch("cps.web.config.db_configured", library, create=True), \
            patch("cps.web.spa.preferred_spa_html_request", return_value=True), \
            patch("cps.web.spa.spa_shell_url", return_value="/app/"), \
            patch("cps.web.render_login", return_value="the form"):
        response = _app().test_client().get("/login?next=/admin/dbconfig")

    assert response.status_code == answer


def test_local_parameter_falls_through_to_classic_login():
    app = _app()
    client = app.test_client()
    with client.session_transaction() as session_store:
        session_store[
            cps.web.oauth_auto_redirect.AUTO_REDIRECT_STATES_KEY
        ] = {"state-from-other-tab": {"provider": "generic", "next": "/book/3"}}

    p1, p2, p3, p4, p5, p6 = _oauth_only_patches(spa_preferred=False)
    with p1, p2, p3, p4, p5, p6, \
            patch("cps.web.render_login", return_value="classic") as render_login:
        response = client.get("/login?local=1")

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "classic"
    render_login.assert_called_once_with()
    with client.session_transaction() as session_store:
        assert session_store[
            cps.web.oauth_auto_redirect.AUTO_REDIRECT_STATES_KEY
        ] == {"state-from-other-tab": {"provider": "generic", "next": "/book/3"}}


def test_login_route_stops_auto_start_after_existing_limit():
    app = _app()
    client = app.test_client()
    with client.session_transaction() as session_store:
        session_store[
            cps.web.oauth_auto_redirect.LOGIN_REDIRECT_COUNT_KEY
        ] = 4

    p1, p2, p3, p4, p5, p6 = _oauth_only_patches(spa_preferred=False)
    with p1, p2, p3, p4, p5, p6, \
            patch("cps.web.render_login", return_value="classic"):
        response = client.get("/login")

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "classic"
    with client.session_transaction() as session_store:
        assert session_store[
            cps.web.oauth_auto_redirect.LOGIN_REDIRECT_COUNT_KEY
        ] == 4
        assert cps.web.oauth_auto_redirect.AUTO_REDIRECT_STATES_KEY not in session_store


def test_no_auto_start_while_standard_login_is_still_enabled():
    # OAuth as the mechanism does not by itself retire the local form:
    # ``config_disable_standard_login`` defaults to False and is set in its own
    # admin section. ``login_post`` still accepts local credentials in that
    # state, so ``GET /login`` has to keep rendering the form to submit them.
    # Auto-starting here strands an admin at the canonical URL whenever the
    # provider is unreachable.
    app = _app()
    client = app.test_client()

    p1, p2, p3, p4, p5, p6 = _oauth_only_patches(
        spa_preferred=False, standard_login_disabled=False
    )
    with p1, p2, p3, p4, p5, p6, \
            patch("cps.web.render_login", return_value="classic") as render_login:
        response = client.get("/login")

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "classic"
    render_login.assert_called_once_with()


def test_explicit_auto_forward_starts_provider_with_standard_login_enabled():
    app = _app()
    client = app.test_client()
    p1, p2, p3, p4, p5, p6 = _oauth_only_patches(
        spa_preferred=False, standard_login_disabled=False
    )
    with p1, p2, p3, p4, p5, p6, \
            patch("cps.web.config.config_enable_oauth_auto_forward", True, create=True), \
            patch("cps.web.render_login") as render_login:
        response = client.get("/login")

    assert response.status_code == 302
    assert urlparse(response.location).path == "/login/generic"
    render_login.assert_not_called()


def test_local_parameter_breaks_glass_under_explicit_auto_forward():
    # The whole safety argument for auto-forwarding while standard login is
    # still enabled is that ``?local=1`` remains a way back to a form whose
    # handler still accepts local credentials. The other two ``?local=1``
    # cases run with standard login disabled, so they cannot pin it: they
    # would stay green even if this branch stopped honouring the parameter.
    app = _app()
    client = app.test_client()
    p1, p2, p3, p4, p5, p6 = _oauth_only_patches(
        spa_preferred=False, standard_login_disabled=False
    )
    with p1, p2, p3, p4, p5, p6, \
            patch("cps.web.config.config_enable_oauth_auto_forward", True, create=True), \
            patch("cps.web.render_login", return_value="classic") as render_login:
        response = client.get("/login?local=1")

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "classic"
    render_login.assert_called_once_with()


def test_authenticated_login_route_clears_auto_attempts():
    app = _app()
    client = app.test_client()
    with client.session_transaction() as session_store:
        session_store[
            cps.web.oauth_auto_redirect.AUTO_REDIRECT_STATES_KEY
        ] = {"state-1": {"provider": "generic", "next": "/book/7"}}

    with patch("cps.web.current_user", _Authenticated()):
        response = client.get("/login")

    assert response.status_code == 302
    with client.session_transaction() as session_store:
        assert cps.web.oauth_auto_redirect.AUTO_REDIRECT_STATES_KEY not in session_store
