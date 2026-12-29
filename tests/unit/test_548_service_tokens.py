# SPDX-License-Identifier: GPL-3.0-or-later
"""#548: a scoped service token lets an invitation service (Wizarr) manage
ordinary accounts through /api/v1 without a session, an admin password or an
app password.

Real pieces (tests/unit/api_basic_auth_world.py): the api_v1 blueprint and its
before_request hooks, the project's own CSRFProtect instance, cw_login sessions,
and SQLite rows for users and tokens. Nothing on the auth path is substituted,
so a request that slipped past the gate, ran as the wrong caller, or touched an
account it must not reach shows up in the database.
"""
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, inspect as sa_inspect
from sqlalchemy.orm import sessionmaker
from werkzeug.security import check_password_hash, generate_password_hash

from cps import config, constants, ub
from cps.services import service_tokens
from tests.unit.api_basic_auth_world import build_api_app

pytestmark = pytest.mark.unit

ADMIN_PW = "Admin-account-pw1!"
ALICE_PW = "Alice-account-pw1!"
NEW_PW = "Fresh-Passw0rd!"


def _bearer(token):
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def api(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    ub.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr(ub, "session", session)
    settings = {
        "config_login_type": constants.LOGIN_STANDARD,
        "config_anonbrowse": 0,
        "config_allow_reverse_proxy_header_login": False,
        "config_reverse_proxy_login_header_name": "X-Remote-User",
        "config_disable_standard_login": False,
        "config_default_locale": "en",
        "config_default_language": "all",
        "config_default_role": constants.ROLE_DOWNLOAD,
        "config_default_show": 1,
        "config_theme": 1,
        "config_password_policy": True,
        "config_password_min_length": 8,
        "config_password_number": True,
        "config_password_lower": True,
        "config_password_upper": True,
        "config_password_character": True,
        "config_password_special": True,
        "config_allowed_tags": "",
        "config_denied_tags": "",
        "config_allowed_column_value": "",
        "config_denied_column_value": "",
    }
    for key, value in settings.items():
        monkeypatch.setattr(config, key, value, raising=False)
    monkeypatch.setattr("cps.cw_login.utils.CWA_DB", Mock())

    root = ub.User(name="root", email="root@example.invalid",
                   password=generate_password_hash(ADMIN_PW),
                   role=constants.ROLE_ADMIN | constants.ROLE_DOWNLOAD)
    alice = ub.User(name="alice", email="alice@example.invalid",
                    password=generate_password_hash(ALICE_PW),
                    role=constants.ROLE_DOWNLOAD)
    guest = ub.User(name="Guest", email="guest@example.invalid", password="",
                    role=constants.ROLE_ANONYMOUS)
    session.add_all([root, alice, guest])
    _, token = service_tokens.mint("Wizarr", session=session)
    session.commit()

    app = build_api_app(session, secret_key="service-token-548")
    client = app.test_client()

    def sign_in(name, password, **headers):
        csrf = client.get("/api/v1/auth/csrf", headers=headers).json["csrf_token"]
        response = client.post("/api/v1/auth/login",
                               json={"username": name, "password": password},
                               headers={"X-CSRFToken": csrf, **headers})
        assert response.status_code == 200, response.data
        return client.get("/api/v1/auth/csrf", headers=headers).json["csrf_token"]

    def user(name):
        session.expire_all()
        return session.query(ub.User).filter(ub.User.name == name).first()

    yield SimpleNamespace(client=client, session=session, token=token,
                          root=root, alice=alice, guest=guest,
                          sign_in=sign_in, user=user, app=app)
    session.close()
    engine.dispose()


# ── storage ─────────────────────────────────────────────────────────────────

def test_cleartext_is_never_stored(api):
    row = api.session.query(ub.ServiceToken).one()
    assert api.token.startswith(service_tokens.PREFIX)
    assert row.token_digest == service_tokens.token_digest(api.token)
    assert api.token not in (row.token_digest, row.label, row.scopes)
    assert row.scopes == service_tokens.SCOPE_USERS_PROVISION


def test_unknown_scope_and_bad_label_are_refused():
    with pytest.raises(ValueError):
        service_tokens.clean_scopes(["admin:everything"])
    with pytest.raises(ValueError):
        service_tokens.clean_scopes([])
    with pytest.raises(ValueError):
        service_tokens.mint("  ", session=Mock())


def test_migration_creates_the_table_on_an_upgraded_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    ub.Base.metadata.create_all(engine)
    ub.ServiceToken.__table__.drop(engine)
    assert "service_token" not in sa_inspect(engine).get_table_names()
    ub.migrate_service_token_table(engine, None)
    ub.migrate_service_token_table(engine, None)        # idempotent
    assert "service_token" in sa_inspect(engine).get_table_names()
    engine.dispose()


# ── what a token can do ─────────────────────────────────────────────────────

def test_token_lists_only_ordinary_accounts(api):
    response = api.client.get("/api/v1/admin/users", headers=_bearer(api.token))
    assert response.status_code == 200, response.data
    assert [u["name"] for u in response.json["items"]] == ["alice"]


def test_token_creates_a_user_with_the_invitees_password(api):
    response = api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                               json={"name": "invitee", "password": NEW_PW,
                                     "email": "invitee@example.invalid"})
    assert response.status_code == 201, response.data
    created = api.user("invitee")
    assert created is not None
    assert check_password_hash(created.password, NEW_PW)
    assert not created.role & constants.ROLE_ADMIN


def test_token_create_still_enforces_the_password_policy(api):
    response = api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                               json={"name": "weak", "password": "weak"})
    assert response.status_code == 400
    assert api.user("weak") is None


def test_token_cannot_create_an_admin(api):
    response = api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                               json={"name": "sneaky", "password": NEW_PW,
                                     "roles": {"admin": True, "download": True}})
    assert response.status_code == 403
    assert api.user("sneaky") is None


def test_token_user_never_inherits_admin_from_the_default_role(api, monkeypatch):
    monkeypatch.setattr(config, "config_default_role",
                        constants.ROLE_ADMIN | constants.ROLE_DOWNLOAD, raising=False)
    response = api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                               json={"name": "invitee", "password": NEW_PW})
    assert response.status_code == 201, response.data
    created = api.user("invitee")
    assert not created.role & constants.ROLE_ADMIN
    assert created.role & constants.ROLE_DOWNLOAD


def test_token_sets_an_ordinary_users_password(api):
    response = api.client.post(f"/api/v1/admin/users/{api.alice.id}",
                               headers=_bearer(api.token), json={"password": NEW_PW})
    assert response.status_code == 200, response.data
    assert check_password_hash(api.user("alice").password, NEW_PW)


def test_token_password_change_enforces_the_policy(api):
    response = api.client.post(f"/api/v1/admin/users/{api.alice.id}",
                               headers=_bearer(api.token), json={"password": "short"})
    assert response.status_code == 400
    assert check_password_hash(api.user("alice").password, ALICE_PW)


def test_token_cannot_grant_admin_on_update(api):
    response = api.client.post(f"/api/v1/admin/users/{api.alice.id}",
                               headers=_bearer(api.token),
                               json={"roles": {"admin": True}})
    assert response.status_code == 403
    assert not api.user("alice").role & constants.ROLE_ADMIN


def test_token_deletes_an_ordinary_user(api):
    response = api.client.post(f"/api/v1/admin/users/{api.alice.id}/delete",
                               headers=_bearer(api.token))
    assert response.status_code == 204, response.data
    assert api.user("alice") is None


def test_token_reset_password_reaches_ordinary_users(api, monkeypatch):
    from cps.api import admin as admin_api
    monkeypatch.setattr(admin_api.config, "get_mail_server_configured", lambda: True)
    calls = []
    monkeypatch.setattr(admin_api, "reset_password",
                        lambda uid: calls.append(uid) or (1, "alice"))
    response = api.client.post(f"/api/v1/admin/users/{api.alice.id}/reset-password",
                               headers=_bearer(api.token))
    assert response.status_code == 202, response.data
    assert calls == [api.alice.id]


@pytest.mark.parametrize("who", ["root", "Guest"])
@pytest.mark.parametrize("action", ["update", "password", "delete", "reset"])
def test_admins_and_guest_do_not_exist_for_a_token(api, monkeypatch, who, action):
    from cps.api import admin as admin_api
    monkeypatch.setattr(admin_api.config, "get_mail_server_configured", lambda: True)
    monkeypatch.setattr(admin_api, "reset_password",
                        lambda uid: pytest.fail("reset reached a hidden account"))
    target = api.user(who)
    before = (target.password, target.role, target.email)
    path, body = {
        "update": (f"/api/v1/admin/users/{target.id}", {"email": "x@example.invalid"}),
        "password": (f"/api/v1/admin/users/{target.id}", {"password": NEW_PW}),
        "delete": (f"/api/v1/admin/users/{target.id}/delete", None),
        "reset": (f"/api/v1/admin/users/{target.id}/reset-password", None),
    }[action]
    response = api.client.post(path, headers=_bearer(api.token), json=body)
    assert response.status_code == 404
    after = api.user(who)
    assert after is not None
    assert (after.password, after.role, after.email) == before


TRUSTED_ROLES = [
    ("upload", constants.ROLE_UPLOAD),
    ("edit", constants.ROLE_EDIT),
    ("delete_books", constants.ROLE_DELETE_BOOKS),
]


@pytest.mark.parametrize("role,bit", TRUSTED_ROLES)
def test_token_cannot_grant_a_trusted_role(api, role, bit):
    # A token knows the password of every account it makes, so a role it could
    # grant is a right it would hold.
    created = api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                              json={"name": "mallory", "password": NEW_PW,
                                    "roles": {role: True, "viewer": True}})
    assert created.status_code == 403, created.data
    assert api.user("mallory") is None
    updated = api.client.post(f"/api/v1/admin/users/{api.alice.id}",
                              headers=_bearer(api.token),
                              json={"password": NEW_PW, "roles": {role: True}})
    assert updated.status_code == 403, updated.data
    alice = api.user("alice")
    assert not alice.role & bit
    assert check_password_hash(alice.password, ALICE_PW)


def test_token_user_never_inherits_a_trusted_default_role(api, monkeypatch):
    trusted = constants.ROLE_UPLOAD | constants.ROLE_EDIT | constants.ROLE_DELETE_BOOKS
    monkeypatch.setattr(config, "config_default_role", trusted | constants.ROLE_DOWNLOAD)
    response = api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                               json={"name": "bob", "password": NEW_PW})
    assert response.status_code == 201, response.data
    assert api.user("bob").role == constants.ROLE_DOWNLOAD


@pytest.mark.parametrize("role,bit", TRUSTED_ROLES)
def test_trusted_accounts_do_not_exist_for_a_token(api, monkeypatch, role, bit):
    from cps.api import admin as admin_api
    monkeypatch.setattr(admin_api.config, "get_mail_server_configured", lambda: True)
    monkeypatch.setattr(admin_api, "reset_password",
                        lambda uid: pytest.fail("reset reached a hidden account"))
    api.alice.role |= bit
    api.session.commit()
    url = f"/api/v1/admin/users/{api.alice.id}"
    listed = api.client.get("/api/v1/admin/users", headers=_bearer(api.token))
    assert listed.status_code == 200 and listed.json["items"] == []
    for path, body in ((url, {"password": NEW_PW}), (url, {"roles": {role: False}}),
                       (url + "/reset-password", None), (url + "/delete", None)):
        response = api.client.post(path, headers=_bearer(api.token), json=body)
        assert response.status_code == 404, (path, response.data)
    alice = api.user("alice")
    assert alice.role & bit
    assert check_password_hash(alice.password, ALICE_PW)


def test_a_token_never_reaches_book_request_approval(api, monkeypatch):
    """An account with this role imports books without anyone approving them."""
    approver = constants.ROLE_ACQUISITION_AUTO_APPROVE
    monkeypatch.setattr(config, "config_default_role", approver | constants.ROLE_DOWNLOAD)
    created = api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                              json={"name": "bob", "password": NEW_PW})
    assert created.status_code == 201, created.data
    assert api.user("bob").role == constants.ROLE_DOWNLOAD

    api.alice.role |= approver
    api.session.commit()
    response = api.client.post(f"/api/v1/admin/users/{api.alice.id}",
                               headers=_bearer(api.token), json={"password": NEW_PW})
    assert response.status_code == 404
    assert check_password_hash(api.user("alice").password, ALICE_PW)


@pytest.mark.parametrize("action", ["", "/reset-password", "/delete"])
def test_a_role_given_by_another_connection_counts_at_once(api, monkeypatch, action):
    from cps.api import admin as admin_api
    monkeypatch.setattr(admin_api.config, "get_mail_server_configured", lambda: True)
    monkeypatch.setattr(admin_api, "reset_password",
                        lambda uid: pytest.fail("reset reached a hidden account"))
    alice = api.alice  # held, so this session keeps its loaded copy
    url = f"/api/v1/admin/users/{alice.id}"
    assert alice.role == constants.ROLE_DOWNLOAD
    api.session.expire_on_commit = False
    api.session.commit()
    with api.session.get_bind().begin() as other:
        other.execute(ub.User.__table__.update().where(ub.User.id == alice.id)
                      .values(role=constants.ROLE_ADMIN))

    response = api.client.post(url + action, headers=_bearer(api.token),
                               json={"password": NEW_PW})

    assert response.status_code == 404, response.data
    assert check_password_hash(api.user("alice").password, ALICE_PW)


def test_admin_session_can_still_grant_trusted_roles(api):
    csrf = api.sign_in("root", ADMIN_PW)
    response = api.client.post(f"/api/v1/admin/users/{api.alice.id}",
                               headers={"X-CSRFToken": csrf},
                               json={"roles": {"upload": True, "edit": True}})
    assert response.status_code == 200, response.data
    assert api.user("alice").role & constants.ROLE_UPLOAD
    assert api.user("alice").role & constants.ROLE_EDIT


def test_token_use_is_stamped(api):
    api.client.get("/api/v1/admin/users", headers=_bearer(api.token))
    api.session.expire_all()
    assert api.session.query(ub.ServiceToken).one().last_used_at is not None


# ── where a token is refused ────────────────────────────────────────────────

@pytest.mark.parametrize("method,path", [
    ("GET", "/api/v1/auth/me"),
    ("GET", "/api/v1/books"),
    ("GET", "/api/v1/admin/service-tokens"),
    ("POST", "/api/v1/admin/service-tokens"),
    ("GET", "/api/v1/admin/display"),
    ("POST", "/api/v1/admin/my-library/migrate"),
])
def test_token_is_refused_outside_its_scope(api, method, path, monkeypatch):
    from cps.api import admin as admin_api
    monkeypatch.setattr(admin_api, "user_library",
                        Mock(side_effect=AssertionError("route ran")))
    response = api.client.open(path, method=method, headers=_bearer(api.token),
                               json={"label": "x", "user_id": api.alice.id})
    # A write outside the scope meets the global CSRF check first (400); a read
    # meets the token gate (403). Either way the route never runs.
    assert response.status_code == (403 if method == "GET" else 400)
    assert api.session.query(ub.ServiceToken).count() == 1


def test_token_without_the_scope_is_refused(api):
    row = api.session.query(ub.ServiceToken).one()
    row.scopes = ""
    api.session.commit()
    response = api.client.get("/api/v1/admin/users", headers=_bearer(api.token))
    assert response.status_code == 403


def test_revoked_and_unknown_tokens_are_refused(api):
    unknown = api.client.get("/api/v1/admin/users",
                             headers=_bearer(service_tokens.PREFIX + "not-a-real-token"))
    assert unknown.status_code == 401
    assert unknown.headers["WWW-Authenticate"].startswith("Bearer")
    row = api.session.query(ub.ServiceToken).one()
    row.revoked = True
    api.session.commit()
    revoked = api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                              json={"name": "late", "password": NEW_PW})
    assert revoked.status_code == 401
    assert api.user("late") is None


def test_bad_token_never_falls_back_to_the_session(api):
    """A client holding both an admin cookie and a wrong token gets the 401,
    not a write as the cookie's admin."""
    api.sign_in("root", ADMIN_PW)
    response = api.client.post("/api/v1/admin/users",
                               headers=_bearer(service_tokens.PREFIX + "wrong"),
                               json={"name": "late", "password": NEW_PW})
    assert response.status_code == 401
    assert api.user("late") is None


# ── the session path is unchanged ───────────────────────────────────────────

def test_session_write_without_csrf_is_still_refused(api):
    api.sign_in("root", ADMIN_PW)
    response = api.client.post("/api/v1/admin/users",
                               json={"name": "csrfless", "password": NEW_PW})
    assert response.status_code == 400
    assert api.user("csrfless") is None


def test_a_proxys_own_bearer_header_is_ignored(api):
    """oauth2-proxy and similar forward their own Bearer token; the browser
    behind them keeps its session, and still needs the CSRF token."""
    proxy = {"Authorization": "Bearer eyJhbGciOiJSUzI1NiJ9.proxy-id-token"}
    csrf = api.sign_in("root", ADMIN_PW, **proxy)
    listed = api.client.get("/api/v1/admin/users", headers=proxy)
    assert listed.status_code == 200
    assert {u["name"] for u in listed.json["items"]} == {"root", "alice"}
    created = api.client.post("/api/v1/admin/users", headers={**proxy, "X-CSRFToken": csrf},
                              json={"name": "viaproxy", "password": NEW_PW})
    assert created.status_code == 201, created.data
    refused = api.client.post("/api/v1/admin/users", headers=proxy,
                              json={"name": "nocsrf", "password": NEW_PW})
    assert refused.status_code == 400
    assert api.user("nocsrf") is None


def test_admin_session_can_set_a_password(api):
    csrf = api.sign_in("root", ADMIN_PW)
    response = api.client.post(f"/api/v1/admin/users/{api.alice.id}",
                               headers={"X-CSRFToken": csrf}, json={"password": NEW_PW})
    assert response.status_code == 200, response.data
    assert check_password_hash(api.user("alice").password, NEW_PW)


def test_guest_password_cannot_be_set(api):
    csrf = api.sign_in("root", ADMIN_PW)
    response = api.client.post(f"/api/v1/admin/users/{api.guest.id}",
                               headers={"X-CSRFToken": csrf}, json={"password": NEW_PW})
    assert response.status_code == 409


def test_non_admin_session_cannot_use_the_admin_api(api):
    csrf = api.sign_in("alice", ALICE_PW)
    response = api.client.post("/api/v1/admin/service-tokens",
                               headers={"X-CSRFToken": csrf}, json={"label": "x"})
    assert response.status_code == 403


# ── making and revoking tokens ──────────────────────────────────────────────

def test_admin_makes_lists_and_revokes_a_token(api):
    csrf = api.sign_in("root", ADMIN_PW)
    made = api.client.post("/api/v1/admin/service-tokens",
                           headers={"X-CSRFToken": csrf}, json={"label": "Invites"})
    assert made.status_code == 201, made.data
    assert made.headers["Cache-Control"] == "no-store"
    secret = made.json["token"]
    assert secret.startswith(service_tokens.PREFIX)
    assert made.json["scopes"] == [service_tokens.SCOPE_USERS_PROVISION]

    listed = api.client.get("/api/v1/admin/service-tokens")
    assert listed.status_code == 200
    assert {t["label"] for t in listed.json["items"]} == {"Wizarr", "Invites"}
    assert secret not in listed.get_data(as_text=True)

    service = api.app.test_client()
    assert service.get("/api/v1/admin/users", headers=_bearer(secret)).status_code == 200
    revoked = api.client.delete(f"/api/v1/admin/service-tokens/{made.json['id']}",
                                headers={"X-CSRFToken": csrf})
    assert revoked.status_code == 204
    assert service.get("/api/v1/admin/users", headers=_bearer(secret)).status_code == 401
    listed = api.client.get("/api/v1/admin/service-tokens")
    assert {t["label"] for t in listed.json["items"]} == {"Wizarr"}


def test_token_creation_needs_csrf(api):
    api.sign_in("root", ADMIN_PW)
    response = api.client.post("/api/v1/admin/service-tokens", json={"label": "x"})
    assert response.status_code == 400
    assert api.session.query(ub.ServiceToken).count() == 1


def test_token_creation_rejects_unknown_scopes(api):
    csrf = api.sign_in("root", ADMIN_PW)
    response = api.client.post("/api/v1/admin/service-tokens",
                               headers={"X-CSRFToken": csrf},
                               json={"label": "x", "scopes": ["config:write"]})
    assert response.status_code == 400


# ── every token request is logged ───────────────────────────────────────────

def _token_lines(caplog):
    # CWNG's logger renames WARNING to WARN, so compare numeric levels.
    names = {logging.INFO: "INFO", logging.WARNING: "WARNING"}
    return [(names.get(r.levelno, r.levelname), r.getMessage()) for r in caplog.records
            if r.getMessage().startswith("service token")]


def test_a_successful_read_is_logged(api, caplog):
    caplog.set_level("INFO")
    api.client.get("/api/v1/admin/users", headers=_bearer(api.token))
    assert _token_lines(caplog) == [
        ("INFO", "service token 'Wizarr': GET /api/v1/admin/users -> 200")]


def test_a_write_is_logged_with_what_it_did(api, caplog):
    caplog.set_level("INFO")
    api.client.post(f"/api/v1/admin/users/{api.alice.id}", headers=_bearer(api.token),
                    json={"password": NEW_PW})
    assert _token_lines(caplog) == [
        ("INFO", f"service token 'Wizarr': POST /api/v1/admin/users/{api.alice.id} -> 200 "
                 "(updated user 'alice', password set)")]


@pytest.mark.parametrize("path,body,reason", [
    ("/api/v1/admin/users/{root}", {"password": NEW_PW}, "tried to reach a hidden account (id {root})"),
    ("/api/v1/admin/users/{root}/delete", None, "tried to reach a hidden account (id {root})"),
    ("/api/v1/admin/users/{alice}", {"roles": {"admin": True}},
     "tried to grant admin to 'alice'"),
    ("/api/v1/admin/users", {"name": "evil", "password": NEW_PW, "roles": {"admin": True}},
     "tried to grant admin to 'evil'"),
    ("/api/v1/admin/users/{alice}", {"password": "weak"}, "invalid_request"),
    ("/api/v1/admin/service-tokens", {"label": "x"}, "outside its scopes"),
])
def test_refusals_are_logged_as_warnings_with_the_reason(api, caplog, path, body, reason):
    caplog.set_level("INFO")
    ids = {"root": api.root.id, "alice": api.alice.id}
    api.client.post(path.format(**ids), headers=_bearer(api.token), json=body)
    lines = _token_lines(caplog)
    assert len(lines) == 1, lines
    level, message = lines[0]
    assert level == "WARNING"
    assert message.startswith("service token 'Wizarr': POST " + path.format(**ids) + " -> ")
    assert reason.format(**ids) in message


def test_a_line_break_in_the_path_cannot_forge_a_log_line(api, caplog):
    # Needs no real token, so anyone who can reach the server could try it.
    caplog.set_level("INFO")
    response = api.client.get("/api/v1/metadata/typeahead/x%0d%0aFORGED%E2%80%A8LINE%1b[31m",
                              headers=_bearer(service_tokens.PREFIX + "not-a-real-token"))
    assert response.status_code == 401
    [(level, message)] = _token_lines(caplog)
    assert level == "WARNING"
    assert message.isprintable()
    assert r"/typeahead/x\r\nFORGED\u2028LINE\x1b[31m -> 401" in message


def test_a_line_break_in_a_username_cannot_forge_a_log_line(api, caplog):
    caplog.set_level("INFO")
    api.client.post("/api/v1/admin/users", headers=_bearer(api.token),
                    json={"name": "x\nFORGED", "password": NEW_PW, "roles": {"admin": True}})
    [(_level, message)] = _token_lines(caplog)
    assert message.isprintable()
    assert r"to 'x\nFORGED'" in message


def test_unknown_tokens_are_logged(api, caplog):
    caplog.set_level("INFO")
    api.client.get("/api/v1/admin/users",
                   headers=_bearer(service_tokens.PREFIX + "not-a-real-token"))
    assert _token_lines(caplog) == [
        ("WARNING", "service token (unknown or revoked): GET /api/v1/admin/users -> 401 "
                    "(unknown or revoked token; unauthorized)")]


def test_session_requests_are_not_logged_as_token_requests(api, caplog):
    caplog.set_level("INFO")
    api.sign_in("root", ADMIN_PW)
    api.client.get("/api/v1/admin/users")
    assert _token_lines(caplog) == []
