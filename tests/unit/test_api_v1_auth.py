import inspect
import json
from datetime import datetime
import pytest
import flask
from unittest.mock import patch, MagicMock
from werkzeug.exceptions import BadRequest

import cps.api.auth
import cps.logout


def _app(*, rate_limits=False):
    from cps.api import api_v1
    app = flask.Flask(__name__)
    app.testing = True
    app.config["WTF_CSRF_ENABLED"] = False
    app.config["SECRET_KEY"] = "test"
    app.config["RATELIMIT_ENABLED"] = rate_limits
    if rate_limits:
        from cps import limiter
        app.config["RATELIMIT_STORAGE_URI"] = "memory://"
        limiter.init_app(app)
        limiter.reset()
    app.register_blueprint(api_v1)
    return app


@pytest.mark.unit
def test_csrf_returns_token_key():
    resp = _app().test_client().get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    assert "csrf_token" in resp.get_json()


@pytest.mark.unit
def test_me_anonymous_401():
    app = _app()
    with patch("cps.api.auth.current_user") as cu:
        cu.is_authenticated = False
        resp = app.test_client().get("/api/v1/auth/me")
    assert resp.status_code == 401


@pytest.mark.unit
def test_me_authenticated_returns_user():
    app = _app()
    from cps import ub, constants
    u = ub.User()
    u.id, u.name, u.locale, u.theme = 5, "alice", "en", 1
    u.role = constants.ROLE_USER
    with patch("cps.api.auth.current_user", u):
        resp = app.test_client().get("/api/v1/auth/me")
    assert resp.status_code == 200
    assert resp.get_json()["name"] == "alice"


@pytest.mark.unit
def test_login_success():
    app = _app()
    from cps import ub, constants
    u = ub.User()
    u.id, u.name, u.password, u.locale, u.theme = 1, "admin", "hash", "en", 1
    u.role = constants.ROLE_ADMIN
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = u
    with patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.check_password_hash", return_value=True), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True), \
         patch("cps.api.auth.login_user") as lu:
        resp = app.test_client().post("/api/v1/auth/login", json={"username": "admin", "password": "x"})
    assert resp.status_code == 200
    # M3: assert login_user called with the exact user object and remember=False
    lu.assert_called_once_with(u, remember=False)
    assert resp.get_json()["name"] == "admin"


@pytest.mark.unit
def test_login_bad_password_401():
    app = _app()
    from cps import ub, constants
    u = ub.User()
    u.name, u.password = "admin", "hash"
    u.role = constants.ROLE_ADMIN
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = u
    with patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.check_password_hash", return_value=False), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True), \
         patch("cps.api.auth.login_user") as lu:
        resp = app.test_client().post("/api/v1/auth/login", json={"username": "admin", "password": "x"})
    assert resp.status_code == 401
    assert not lu.called
    # M3: assert the response body carries the expected error code
    body = resp.get_json()
    assert body["error"]["code"] == "invalid_credentials"


@pytest.mark.unit
def test_logout_204_uses_shared_cleanup():
    app = _app()
    with patch("cps.api.auth.cleanup_local_logout") as cleanup:
        resp = app.test_client().post("/api/v1/auth/logout")
    assert resp.status_code == 204
    cleanup.assert_called_once_with()


@pytest.mark.unit
def test_shared_logout_cleanup_deletes_session_and_oauth_state():
    app = _app()
    user = MagicMock()
    user.id = 73
    user.is_authenticated = True
    with app.test_request_context("/logout"):
        flask.session["_id"] = "session-key"
        flask.session["_login_redirect_count"] = 2
        flask.session[
            cps.logout.oauth_auto_redirect.AUTO_REDIRECT_STATES_KEY
        ] = {"state-1": {"provider": "generic", "next": "/book/7"}}
        with patch("cps.logout.current_user", user), \
             patch("cps.logout.config.config_login_type", 2, create=True), \
             patch("cps.oauth_bb.logout_oauth_user") as oauth_logout, \
             patch("cps.logout.ub.delete_user_session") as delete_session, \
             patch("cps.logout.logout_user") as logout_user:
            cps.logout.cleanup_local_logout()

        oauth_logout.assert_called_once_with()
        delete_session.assert_called_once_with(73, "session-key")
        logout_user.assert_called_once_with()
        assert "_login_redirect_count" not in flask.session
        assert (
            cps.logout.oauth_auto_redirect.AUTO_REDIRECT_STATES_KEY
            not in flask.session
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("anonbrowse", "request_path", "location"),
    [(False, "/logout", "/login"), (True, "/logout?next=/", "/")],
)
def test_classic_logout_redirects_and_uses_shared_cleanup(anonbrowse, request_path, location):
    import cps.web

    app = flask.Flask(__name__)
    app.config["SECRET_KEY"] = "test"
    app.register_blueprint(cps.web.web)
    with app.test_request_context(request_path):
        with patch("cps.web.cleanup_local_logout") as cleanup, \
             patch("cps.web.config.config_login_type", cps.web.constants.LOGIN_STANDARD, create=True), \
             patch("cps.web.config.config_anonbrowse", anonbrowse, create=True):
            # Bypass only the authentication decorator; this directly exercises
            # the classic route's cleanup + redirect behavior.
            response = cps.web.logout.__wrapped__()

    cleanup.assert_called_once_with()
    assert response.status_code == 302
    assert response.location == location


# ── Regression: I1 — rate-limit decorator is present on auth_login ────────────

@pytest.mark.unit
def test_auth_login_has_rate_limit_decorator():
    """Source-pin: auth_login must carry flask_limiter rate-limit decorators.

    We inspect the source of the module-level function (before Flask unwraps it)
    to confirm both limit strings are present.  This will fail if the @limiter.limit
    decorators are removed.
    """
    # The decorator stacks are on auth_login's own source lines.
    # Since limiter.limit wraps it, getsource returns the inner function; check the module.
    module_src = inspect.getsource(cps.api.auth)
    assert "40/day" in module_src, "40/day rate limit missing from cps.api.auth"
    assert "3/minute" in module_src, "3/minute rate limit missing from cps.api.auth"
    assert "_login_key_func" in module_src, "key_func helper missing from cps.api.auth"


@pytest.mark.unit
def test_auth_login_enforces_declared_per_minute_limit():
    """The fourth bad password for one username is a JSON 429, not another 401."""
    app = _app(rate_limits=True)
    from cps import ub, constants
    user = ub.User()
    user.name, user.password = "admin", "hash"
    user.role = constants.ROLE_ADMIN
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = user

    with patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.check_password_hash", return_value=False), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True):
        client = app.test_client()
        responses = [
            client.post("/api/v1/auth/login", json={"username": "admin", "password": "bad"})
            for _ in range(4)
        ]

    assert [response.status_code for response in responses] == [401, 401, 401, 429]
    assert responses[-1].get_json() == {
        "error": {
            "code": "rate_limit_exceeded",
            "message": "Too many requests: limit is 3 per 1 minute. Try again after that window resets.",
        }
    }


@pytest.mark.unit
@pytest.mark.parametrize(
    ("path", "config_attr", "disabled_value"),
    [
        ("/api/v1/auth/login", "config_disable_standard_login", True),
        ("/api/v1/auth/magic-link/start", "config_remote_login", False),
        ("/api/v1/auth/magic-link/poll", "config_remote_login", False),
        ("/api/v1/auth/register", "config_public_reg", False),
    ],
)
def test_disabled_auth_routes_check_limit_before_returning(path, config_attr, disabled_value):
    """Feature gates cannot become an unmetered path around a decorated endpoint."""
    app = _app()
    with patch.object(cps.api.auth.config, config_attr, disabled_value, create=True), \
         patch("cps.api.auth._check_rate_limit") as check:
        check.side_effect = lambda: cps.api.auth._err(
            "rate_limit_exceeded", "Too many requests", 429
        )
        response = app.test_client().post(path, json={})

    assert response.status_code == 429
    assert response.get_json()["error"]["code"] == "rate_limit_exceeded"
    check.assert_called_once_with()


@pytest.mark.unit
def test_auth_login_malformed_username_is_counted_by_ip_bucket():
    """A request-controlled JSON type cannot raise in the key function and fail open."""
    app = _app(rate_limits=True)
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = None

    with patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True):
        client = app.test_client()
        responses = [
            client.post("/api/v1/auth/login", json={"username": ["admin"]})
            for _ in range(4)
        ]

    assert [response.status_code for response in responses] == [401, 401, 401, 429]


@pytest.mark.unit
def test_auth_login_missing_username_variants_share_one_client_bucket():
    """Missing, blank, and malformed usernames cannot mint fresh limiter keys."""
    app = _app(rate_limits=True)
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = None

    with patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True):
        client = app.test_client()
        responses = [
            client.post("/api/v1/auth/login", json=payload)
            for payload in ({}, {"username": None}, {"username": "   "}, {"username": {}})
        ]

    assert [response.status_code for response in responses] == [401, 401, 401, 429]


@pytest.mark.unit
def test_rate_limit_payload_is_account_agnostic_and_secret_free():
    """The 429 envelope must not reveal account existence or submitted secrets."""
    app = _app(rate_limits=True)
    from cps import ub, constants
    existing_user = ub.User()
    existing_user.name, existing_user.password = "KnownUser", "hash"
    existing_user.role = constants.ROLE_USER
    mock_session = MagicMock()
    first = mock_session.query.return_value.filter.return_value.first
    first.return_value = existing_user

    def exhaust(username, password, remote_addr):
        client = app.test_client()
        return [
            client.post(
                "/api/v1/auth/login",
                json={"username": username, "password": password},
                environ_overrides={"REMOTE_ADDR": remote_addr},
            )
            for _ in range(4)
        ][-1]

    with patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.check_password_hash", return_value=False), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True):
        known = exhaust("KnownUser", "known-secret", "192.0.2.30")
        first.return_value = None
        unknown = exhaust("MissingUser", "missing-secret", "198.51.100.40")

    assert known.status_code == unknown.status_code == 429
    assert known.get_json() == unknown.get_json()
    response_text = known.get_data(as_text=True) + unknown.get_data(as_text=True)
    for secret in ("KnownUser", "MissingUser", "known-secret", "missing-secret"):
        assert secret not in response_text


@pytest.mark.unit
def test_auth_login_bucket_is_scoped_to_client_and_normalized_username():
    """One remote client cannot fill or clear another client's username bucket."""
    app = _app(rate_limits=True)
    from cps import limiter, ub, constants
    user = ub.User()
    user.id, user.name, user.password, user.locale, user.theme = 1, "victim", "hash", "en", 1
    user.role = constants.ROLE_USER
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = user

    def post(client, remote_addr, username, password):
        return client.post(
            "/api/v1/auth/login",
            json={"username": username, "password": password},
            environ_overrides={"REMOTE_ADDR": remote_addr},
        )

    with patch.object(limiter.limiter.storage, "clear",
                      wraps=limiter.limiter.storage.clear) as storage_clear, \
         patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.check_password_hash",
               side_effect=lambda _stored, supplied: supplied == "correct"), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True), \
         patch("cps.api.auth.login_user"):
        attacker = app.test_client()
        victim = app.test_client()
        attacker_responses = [
            post(attacker, "192.0.2.10", username, "bad")
            for username in (" Victim ", "VICTIM", "victim")
        ]
        victim_response = post(victim, "198.51.100.20", "victim", "correct")
        attacker_limited = post(attacker, "192.0.2.10", "vIcTiM", "bad")

    assert [response.status_code for response in attacker_responses] == [401, 401, 401]
    assert victim_response.status_code == 200
    assert attacker_limited.status_code == 429
    assert storage_clear.call_count == 2


@pytest.mark.unit
def test_auth_login_reraises_non_rate_limit_http_exceptions():
    """Fail-open storage handling must not swallow Werkzeug control-flow errors."""
    app = _app()
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = None

    with patch.object(cps.api.auth.limiter, "check", side_effect=BadRequest("bad limiter request")), \
         patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True):
        response = app.test_client().post(
            "/api/v1/auth/login", json={"username": "admin", "password": "bad"}
        )

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "bad_request"


@pytest.mark.unit
def test_auth_forgot_enforces_declared_per_minute_limit():
    """Explicit checks enforce decorated limits beyond the password-login route."""
    app = _app(rate_limits=True)
    client = app.test_client()
    responses = [client.post("/api/v1/auth/forgot", json={}) for _ in range(4)]

    assert [response.status_code for response in responses] == [200, 200, 200, 429]
    assert responses[-1].get_json()["error"]["code"] == "rate_limit_exceeded"


@pytest.mark.unit
def test_auth_login_success_clears_current_login_buckets():
    """A successful third request clears both login windows for the next attempt."""
    app = _app(rate_limits=True)
    from cps import limiter, ub, constants
    user = ub.User()
    user.id, user.name, user.password, user.locale, user.theme = 1, "admin", "hash", "en", 1
    user.role = constants.ROLE_ADMIN
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = user

    with patch.object(limiter.limiter.storage, "clear",
                      wraps=limiter.limiter.storage.clear) as storage_clear, \
         patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.check_password_hash", side_effect=[False, False, True, False]), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True), \
         patch("cps.api.auth.login_user"):
        client = app.test_client()
        responses = [
            client.post("/api/v1/auth/login", json={"username": "admin", "password": password})
            for password in ("bad-1", "bad-2", "correct", "bad-3")
        ]

    assert [response.status_code for response in responses] == [401, 401, 200, 401]
    assert storage_clear.call_count == 2
    assert len({call.args[0] for call in storage_clear.call_args_list}) == 2


@pytest.mark.unit
def test_auth_login_fails_open_when_limiter_storage_raises():
    """An unavailable limiter backend cannot block a correct SPA login."""
    app = _app(rate_limits=True)
    from cps import limiter, ub, constants
    user = ub.User()
    user.id, user.name, user.password, user.locale, user.theme = 1, "admin", "hash", "en", 1
    user.role = constants.ROLE_ADMIN
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = user

    with patch.object(limiter.limiter.storage, "incr",
                      side_effect=ConnectionError("limiter storage unavailable")) as storage_incr, \
         patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.check_password_hash", return_value=True), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True), \
         patch("cps.api.auth.login_user") as login:
        response = app.test_client().post(
            "/api/v1/auth/login", json={"username": "admin", "password": "correct"}
        )

    assert response.status_code == 200
    storage_incr.assert_called()
    login.assert_called_once_with(user, remember=False)


@pytest.mark.unit
def test_auth_login_fails_open_when_limiter_extension_is_unavailable():
    """The optional limiter guard leaves password login usable without the extension."""
    app = _app()
    from cps import ub, constants
    user = ub.User()
    user.id, user.name, user.password, user.locale, user.theme = 1, "admin", "hash", "en", 1
    user.role = constants.ROLE_ADMIN
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.first.return_value = user

    with patch("cps.api.auth.limiter", None), \
         patch("cps.api.auth.ub.session", mock_session), \
         patch("cps.api.auth.check_password_hash", return_value=True), \
         patch("cps.api.auth.config.config_disable_standard_login", False, create=True), \
         patch("cps.api.auth.login_user") as login:
        response = app.test_client().post(
            "/api/v1/auth/login", json={"username": "admin", "password": "correct"}
        )

    assert response.status_code == 200
    login.assert_called_once_with(user, remember=False)


# ── Regression: I2 — standard_login_disabled returns 403 ────────────────────

@pytest.mark.unit
def test_login_standard_login_disabled_returns_403():
    """When standard login is disabled on an OAuth instance with a provider to
    sign in with, auth_login must return 403 with code='standard_login_disabled'
    and must NOT call login_user. (#2272 covers the settings where it may not.)"""
    from cps import constants
    app = _app()
    with patch("cps.api.auth.config.config_disable_standard_login", True, create=True), \
         patch("cps.api.auth.config.config_login_type", constants.LOGIN_OAUTH, create=True), \
         patch.dict("cps.oauth_bb.oauth_check", {3: "generic"}, clear=True), \
         patch("cps.api.auth.login_user") as lu:
        resp = app.test_client().post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "x"},
        )
    assert resp.status_code == 403
    body = resp.get_json()
    assert body["error"]["code"] == "standard_login_disabled"
    lu.assert_not_called()


# ── register / forgot / config (#22) ─────────────────────────────────────────

@pytest.mark.unit
def test_auth_config_is_public_and_shaped():
    app = _app()
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "_oauth_providers", return_value=[]):
        cfg.config_public_reg = True
        cfg.config_register_email = False
        cfg.get_mail_server_configured.return_value = True
        cfg.standard_login_disabled.return_value = False
        cfg.config_calibre_web_title = "Calibre-Web NextGen"
        resp = app.test_client().get("/api/v1/auth/config")
    assert resp.status_code == 200
    d = resp.get_json()
    assert d["public_registration"] is True
    assert d["mail_configured"] is True
    assert d["oauth_providers"] == []
    assert d["instance_name"] == "Calibre-Web NextGen"


@pytest.mark.unit
def test_register_disabled_returns_403():
    app = _app()
    with patch.object(cps.api.auth, "config") as cfg:
        cfg.config_public_reg = False
        resp = app.test_client().post("/api/v1/auth/register",
                                      json={"name": "x", "email": "y@z.com"})
    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "registration_disabled"


@pytest.mark.unit
def test_register_requires_mail_configured():
    app = _app()
    with patch.object(cps.api.auth, "config") as cfg:
        cfg.config_public_reg = True
        cfg.get_mail_server_configured.return_value = False
        resp = app.test_client().post("/api/v1/auth/register",
                                      json={"name": "x", "email": "y@z.com"})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "mail_not_configured"


@pytest.mark.unit
def test_forgot_always_ok_even_for_unknown_user():
    app = _app()
    with patch.object(cps.api.auth, "ub") as ub:
        ub.session.query.return_value.filter.return_value.first.return_value = None
        resp = app.test_client().post("/api/v1/auth/forgot", json={"username": "ghost"})
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True


@pytest.mark.unit
def test_oauth_providers_hidden_unless_login_type_oauth():
    """REGRESSION: OAuth buttons must only appear when the instance login type is
    OAuth — matching the classic login page. Otherwise they'd show + error on a
    standard/LDAP-login instance where OAuth isn't configured."""
    from cps import constants
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.dict("cps.oauth_bb.oauth_check", {1: "GitHub", 3: "Generic"}, clear=True):
        cfg.config_login_type = constants.LOGIN_STANDARD
        assert cps.api.auth._oauth_providers() == []


@pytest.mark.unit
def test_oauth_providers_maps_ids_to_urls_when_oauth():
    from cps import constants
    # oauth_check stores the *internal* provider name ("github"/"google"); the SPA
    # button must render the human-facing label that classic renders, not that.
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "url_for", side_effect=lambda ep: "/" + ep.replace(".", "/")), \
         patch.dict("cps.oauth_bb.oauth_check", {1: "github", 2: "google"}, clear=True):
        cfg.config_login_type = constants.LOGIN_OAUTH
        provs = cps.api.auth._oauth_providers()
    by_id = {p["id"]: p for p in provs}
    assert by_id[1]["url"] == "/oauth/github_login"
    assert by_id[1]["name"] == "Login with GitHub"
    assert by_id[2]["name"] == "Login with Google"


@pytest.mark.unit
def test_oauth_providers_generic_uses_configured_button_label():
    """REGRESSION (#807): the SPA generic/OIDC button must show the admin-configured
    "Button label" (OAuthProvider.login_button) — exactly what the classic login
    page shows — not the internal provider name "generic". Pre-fix, _oauth_providers
    returned oauth_check[3] == "generic"; this asserts the configured label instead."""
    from cps import constants
    generic_bp = {"provider_name": "generic", "login_button": "Continue with Acme Identity",
                  "oauth_client_id": "acme-client-id", "oauth_client_secret": "acme-super-secret"}
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "url_for", side_effect=lambda ep: "/" + ep.replace(".", "/")), \
         patch.dict("cps.oauth_bb.oauth_check", {3: "generic"}, clear=True), \
         patch("cps.oauth_bb.oauthblueprints", [{"provider_name": "github"},
                                                {"provider_name": "google"}, generic_bp]):
        cfg.config_login_type = constants.LOGIN_OAUTH
        provs = cps.api.auth._oauth_providers()
    by_id = {p["id"]: p for p in provs}
    assert by_id[3]["name"] == "Continue with Acme Identity"
    assert by_id[3]["url"] == "/oauth/generic_login"


@pytest.mark.unit
def test_oauth_providers_generic_falls_back_to_openid_connect():
    """When no custom button label is configured, the generic button reads
    "OpenID Connect" — the same fallback the classic page uses."""
    from cps import constants
    generic_bp = {"provider_name": "generic", "login_button": None}
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "url_for", side_effect=lambda ep: "/" + ep.replace(".", "/")), \
         patch.dict("cps.oauth_bb.oauth_check", {3: "generic"}, clear=True), \
         patch("cps.oauth_bb.oauthblueprints", [{"provider_name": "github"},
                                                {"provider_name": "google"}, generic_bp]):
        cfg.config_login_type = constants.LOGIN_OAUTH
        provs = cps.api.auth._oauth_providers()
    by_id = {p["id"]: p for p in provs}
    assert by_id[3]["name"] == "OpenID Connect"


@pytest.mark.unit
def test_oauth_providers_payload_never_leaks_secrets():
    """SECURITY (#807): _oauth_providers feeds the UNAUTHENTICATED /auth/config
    endpoint. Each provider descriptor must expose ONLY {id, name, url} and never a
    client secret / client id or any other OIDC config, even when those values live
    on the source blueprint dict."""
    from cps import constants
    generic_bp = {"provider_name": "generic", "login_button": "Continue with Acme",
                  "oauth_client_id": "acme-client-id", "oauth_client_secret": "acme-super-secret",
                  "oauth_token_url": "https://idp.example/token", "metadata_url": "https://idp.example/.well-known"}
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "url_for", side_effect=lambda ep: "/" + ep.replace(".", "/")), \
         patch.dict("cps.oauth_bb.oauth_check", {1: "github", 3: "generic"}, clear=True), \
         patch("cps.oauth_bb.oauthblueprints", [{"provider_name": "github"},
                                                {"provider_name": "google"}, generic_bp]):
        cfg.config_login_type = constants.LOGIN_OAUTH
        provs = cps.api.auth._oauth_providers()
    assert provs, "expected providers"
    for p in provs:
        assert set(p.keys()) == {"id", "name", "url"}, p
    blob = json.dumps(provs)
    for leak in ("acme-super-secret", "acme-client-id", "client_secret", "client_id",
                 "oauth_client_secret", "metadata_url", "token_url"):
        assert leak not in blob, f"leaked {leak!r} into public payload: {blob}"


@pytest.mark.unit
def test_auth_config_endpoint_never_leaks_oauth_secrets():
    """End-to-end at the route level: GET /api/v1/auth/config (public) must not
    contain any OAuth secret material anywhere in its JSON body."""
    from cps import constants
    app = _app()
    generic_bp = {"provider_name": "generic", "login_button": "Continue with Acme",
                  "oauth_client_id": "acme-client-id", "oauth_client_secret": "acme-super-secret"}
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "url_for", side_effect=lambda ep: "/" + ep.replace(".", "/")), \
         patch.dict("cps.oauth_bb.oauth_check", {3: "generic"}, clear=True), \
         patch("cps.oauth_bb.oauthblueprints", [{"provider_name": "github"},
                                                {"provider_name": "google"}, generic_bp]):
        cfg.config_login_type = constants.LOGIN_OAUTH
        cfg.get_mail_server_configured.return_value = False
        cfg.config_public_reg = False
        cfg.config_register_email = False
        cfg.standard_login_disabled.return_value = False
        cfg.config_remote_login = False
        cfg.config_calibre_web_title = "Calibre-Web NextGen"
        with app.test_client() as c:
            r = c.get("/api/v1/auth/config")
            assert r.status_code == 200
            body = r.get_data(as_text=True)
    assert "Continue with Acme" in body  # the label IS exposed (intended)
    for leak in ("acme-super-secret", "acme-client-id", "client_secret"):
        assert leak not in body, f"leaked {leak!r}: {body}"


# ── Magic-link (remote) login ────────────────────────────────────────────────

@pytest.mark.unit
def test_magic_link_start_disabled_returns_403():
    app = _app()
    with patch.object(cps.api.auth, "config") as cfg:
        cfg.config_remote_login = False
        resp = app.test_client().post("/api/v1/auth/magic-link/start")
    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "magic_link_disabled"


@pytest.mark.unit
def test_magic_link_start_mints_token():
    app = _app()
    fake_token = MagicMock()
    fake_token.auth_token = "abc123"
    anon = MagicMock()
    anon.is_authenticated = False
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "ub") as ub, \
         patch.object(cps.api.auth, "current_user", anon), \
         patch.object(cps.api.auth, "url_for", return_value="http://x/verify/abc123"), \
         patch.object(cps.api.auth, "_build_qr_data_url", return_value="data:image/jpeg;base64,QR"):
        cfg.config_remote_login = True
        ub.RemoteAuthToken.return_value = fake_token
        d = app.test_client().post("/api/v1/auth/magic-link/start").get_json()
    assert d["token"] == "abc123"
    assert d["verify_url"] == "http://x/verify/abc123"
    assert d["qrcode"] == "data:image/jpeg;base64,QR"
    assert d["expires_in_minutes"] == 10


@pytest.mark.unit
def test_magic_link_poll_not_found_for_unknown_token():
    app = _app()
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "ub") as ub:
        cfg.config_remote_login = True
        ub.session.query.return_value.filter.return_value.first.return_value = None
        d = app.test_client().post("/api/v1/auth/magic-link/poll",
                                   json={"token": "nope"}).get_json()
    assert d["status"] == "not_found"


@pytest.mark.unit
def test_magic_link_poll_not_verified():
    app = _app()
    tok = MagicMock()
    tok.verified = False
    tok.expiration = datetime(2999, 1, 1)
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "ub") as ub:
        cfg.config_remote_login = True
        ub.session.query.return_value.filter.return_value.first.return_value = tok
        d = app.test_client().post("/api/v1/auth/magic-link/poll",
                                   json={"token": "t"}).get_json()
    assert d["status"] == "not_verified"


@pytest.mark.unit
def test_magic_link_poll_allows_four_sessions_and_enforces_hourly_ceiling():
    """Four full sessions fit, but request 1001 from the same IP is throttled."""
    app = _app(rate_limits=True)
    polls_per_session = (10 * 60) // 3
    sessions_per_shared_address = 4

    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "ub") as ub:
        cfg.config_remote_login = True
        ub.session.query.return_value.filter.return_value.first.return_value = None
        client = app.test_client()

        def poll():
            return client.post(
                "/api/v1/auth/magic-link/poll",
                json={"token": "unknown-token"},
                environ_overrides={"REMOTE_ADDR": "203.0.113.50"},
            )

        for poll_number in range(1, polls_per_session * sessions_per_shared_address + 1):
            response = poll()
            assert response.status_code == 200, (
                f"shared-IP magic-link poll {poll_number} was throttled: "
                f"{response.get_json()}"
            )
        for poll_number in range(801, 1001):
            response = poll()
            assert response.status_code == 200, f"poll {poll_number} was throttled early"

        response = poll()
        assert response.status_code == 429
        assert response.get_json()["error"]["code"] == "rate_limit_exceeded"


@pytest.mark.unit
def test_magic_link_poll_success_logs_in_and_consumes_token():
    """A verified token logs the waiting device in, returns the serialized user,
    and the token is deleted (consumed)."""
    app = _app()
    from cps import constants
    tok = MagicMock()
    tok.verified = True
    tok.expiration = datetime(2999, 1, 1)
    tok.user_id = 7
    user = MagicMock()
    user.id, user.name, user.locale, user.theme = 7, "alice", "en", 1
    user.role = constants.ROLE_USER
    user.role_anonymous.return_value = False
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "ub") as ub, \
         patch.object(cps.api.auth, "login_user") as lu, \
         patch.object(cps.api.auth, "serialize_user", return_value={"name": "alice"}), \
         patch.object(cps.api.auth, "_server_features", return_value={}), \
         patch.object(cps.api.auth, "_user_avatar", return_value=None):
        cfg.config_remote_login = True
        cfg.config_calibre_web_title = "Calibre-Web NextGen"
        # token lookup, then user lookup
        q = ub.session.query.return_value.filter.return_value
        q.first.side_effect = [tok, user]
        d = app.test_client().post("/api/v1/auth/magic-link/poll",
                                   json={"token": "t"}).get_json()
    assert d["status"] == "success"
    assert d["user"]["name"] == "alice"
    # #668: magic-link now returns the same me-shape as /me and login (built by
    # the shared _me_payload), so instance_name + avatar are present.
    assert d["user"]["instance_name"] == "Calibre-Web NextGen"
    assert d["user"]["avatar"] is None
    lu.assert_called_once_with(user)
    ub.session.delete.assert_called_once_with(tok)


@pytest.mark.unit
def test_magic_link_endpoints_are_public():
    """The before_request gate must let the magic-link endpoints through while
    logged out — they're for the unauthenticated device by definition."""
    from cps.api import _PUBLIC_ENDPOINTS
    assert "api_v1.auth_magic_link_start" in _PUBLIC_ENDPOINTS
    assert "api_v1.auth_magic_link_poll" in _PUBLIC_ENDPOINTS


@pytest.mark.unit
def test_auth_config_exposes_remote_login():
    """Magic-link (remote) login is surfaced for the SPA login when enabled."""
    app = _app()
    with patch.object(cps.api.auth, "config") as cfg, \
         patch.object(cps.api.auth, "_oauth_providers", return_value=[]), \
         patch.object(cps.api.auth, "url_for", return_value="/remote/login"):
        cfg.config_public_reg = False
        cfg.config_register_email = False
        cfg.get_mail_server_configured.return_value = True
        cfg.standard_login_disabled.return_value = False
        cfg.config_remote_login = True
        cfg.config_calibre_web_title = "Calibre-Web NextGen"
        d = app.test_client().get("/api/v1/auth/config").get_json()
    assert d["remote_login"] is True
    assert d["remote_login_url"] == "/remote/login"
