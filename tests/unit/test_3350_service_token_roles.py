# SPDX-License-Identifier: GPL-3.0-or-later
"""#3350: an admin can let a service token manage accounts that upload, edit or
delete books. Nothing is allowed unless an admin says so, and admin accounts,
Guest and automatic approval of book requests stay out of reach regardless."""
import logging

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cps import config, constants, ub
from cps.services import service_tokens
from tests.unit.test_548_service_tokens import (  # noqa: F401 - api is a fixture
    ADMIN_PW, NEW_PW, TRUSTED_ROLES, _bearer, api)

pytestmark = pytest.mark.unit

TOKENS = "/api/v1/admin/service-tokens"
USERS = "/api/v1/admin/users"


def _allow(api, *roles):
    service_tokens.set_managed_roles(api.session.query(ub.ServiceToken).one(), list(roles))
    api.session.commit()


def _listed(api):
    return [u["name"] for u in
            api.client.get(USERS, headers=_bearer(api.token)).json["items"]]


def _give_alice(api, bits):
    api.alice.role |= bits
    api.session.commit()


def test_a_token_from_before_the_update_keeps_its_limits(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE service_token (id INTEGER PRIMARY KEY, label VARCHAR NOT NULL,"
            " token_digest VARCHAR(64) NOT NULL UNIQUE, scopes VARCHAR NOT NULL,"
            " created_at DATETIME NOT NULL, last_used_at DATETIME, revoked BOOLEAN NOT NULL)"))
        conn.execute(text(
            "INSERT INTO service_token (label, token_digest, scopes, created_at, revoked)"
            " VALUES ('Wizarr', 'abc', 'users:provision', '2026-12-20 00:00:00', 0)"))
    ub.migrate_service_token_table(engine, None)
    ub.migrate_service_token_table(engine, None)  # every boot runs it again
    session = sessionmaker(bind=engine)()
    row = session.query(ub.ServiceToken).one()
    assert row.label == "Wizarr"
    assert service_tokens.managed_roles(row) == []
    session.close()
    engine.dispose()


@pytest.mark.parametrize("role,bit", TRUSTED_ROLES)
def test_an_allowed_role_can_be_managed(api, role, bit):
    _allow(api, role)
    _give_alice(api, bit)
    url = f"{USERS}/{api.alice.id}"
    assert _listed(api) == ["alice"]
    for body in ({"password": NEW_PW}, {"roles": {role: False}}, {"roles": {role: True}}):
        assert api.client.post(url, headers=_bearer(api.token), json=body).status_code == 200
        assert bool(api.user("alice").role & bit) == body.get("roles", {role: True})[role]
    created = api.client.post(USERS, headers=_bearer(api.token),
                              json={"name": "bob", "password": NEW_PW, "roles": {role: True}})
    assert created.status_code == 201, created.data
    assert api.user("bob").role == bit
    assert api.client.post(url + "/delete", headers=_bearer(api.token)).status_code == 204
    assert api.user("alice") is None


def test_an_account_with_another_trusted_role_stays_hidden(api):
    _allow(api, "upload")
    _give_alice(api, constants.ROLE_UPLOAD | constants.ROLE_DELETE_BOOKS)
    assert _listed(api) == []
    for path in ("", "/delete", "/reset-password"):
        response = api.client.post(f"{USERS}/{api.alice.id}{path}",
                                   headers=_bearer(api.token), json={"password": NEW_PW})
        assert response.status_code == 404
    refused = api.client.post(USERS, headers=_bearer(api.token),
                              json={"name": "bob", "password": NEW_PW,
                                    "roles": {"upload": True, "edit": True}})
    assert refused.status_code == 403
    assert "edit" in refused.json["error"]["message"]
    assert "upload" not in refused.json["error"]["message"]


@pytest.mark.parametrize("bit", [constants.ROLE_ADMIN, constants.ROLE_ANONYMOUS,
                                 constants.ROLE_ACQUISITION_AUTO_APPROVE])
def test_some_accounts_stay_out_of_reach_with_everything_ticked(api, bit):
    _allow(api, *service_tokens.MANAGEABLE_ROLES)
    _give_alice(api, bit)
    assert _listed(api) == []
    response = api.client.post(f"{USERS}/{api.alice.id}", headers=_bearer(api.token),
                               json={"password": NEW_PW})
    assert response.status_code == 404


def test_only_allowed_roles_are_inherited_from_the_default_role(api, monkeypatch):
    _allow(api, "upload")
    monkeypatch.setattr(config, "config_default_role",
                        constants.ROLE_ADMIN | constants.ROLE_ACQUISITION_AUTO_APPROVE
                        | constants.ROLE_UPLOAD | constants.ROLE_EDIT | constants.ROLE_VIEWER)
    created = api.client.post(USERS, headers=_bearer(api.token),
                              json={"name": "bob", "password": NEW_PW})
    assert created.status_code == 201, created.data
    assert api.user("bob").role == constants.ROLE_UPLOAD | constants.ROLE_VIEWER


def test_an_admin_picks_roles_and_changes_them_on_the_same_token(api):
    csrf = {"X-CSRFToken": api.sign_in("root", ADMIN_PW)}
    listing = api.client.get(TOKENS).json
    assert listing["manageable_roles"] == ["upload", "edit", "delete_books"]
    assert listing["items"][0]["managed_roles"] == []
    plain = api.client.post(TOKENS, headers=csrf, json={"label": "Plain"})
    assert plain.status_code == 201 and plain.json["managed_roles"] == []
    made = api.client.post(TOKENS, headers=csrf,
                           json={"label": "Trusted", "managed_roles": ["edit", "upload"]}).json
    assert made["managed_roles"] == ["upload", "edit"]

    _give_alice(api, constants.ROLE_UPLOAD)
    url = f"{TOKENS}/{made['id']}"
    fresh = api.app.test_client()  # the service: no admin cookie

    def seen():
        return [u["name"] for u in
                fresh.get(USERS, headers=_bearer(made["token"])).json["items"]]

    assert seen() == ["alice"]
    changed = api.client.post(url, headers=csrf, json={"managed_roles": []})
    assert changed.status_code == 200 and changed.json["managed_roles"] == []
    assert seen() == []


@pytest.mark.parametrize("body", [{}, {"managed_roles": None}, {"managed_roles": "upload"},
                                  {"managed_roles": ["admin"]}, {"managed_roles": [1]}, []])
def test_a_bad_change_leaves_the_token_as_it_was(api, body):
    _allow(api, "upload")
    csrf = {"X-CSRFToken": api.sign_in("root", ADMIN_PW)}
    row = api.session.query(ub.ServiceToken).one()
    assert api.client.post(f"{TOKENS}/{row.id}", headers=csrf, json=body).status_code == 400
    api.session.expire_all()
    assert service_tokens.managed_roles(row) == ["upload"]


@pytest.mark.parametrize("who", ["token", "reader"])
def test_only_an_admin_can_change_a_token(api, who):
    row = api.session.query(ub.ServiceToken).one()
    headers = _bearer(api.token)
    if who == "reader":
        headers = {"X-CSRFToken": api.sign_in("alice", "Alice-account-pw1!")}
    response = api.client.post(f"{TOKENS}/{row.id}", headers=headers,
                               json={"managed_roles": ["upload"]})
    assert response.status_code in (400, 403)
    api.session.expire_all()
    assert service_tokens.managed_roles(row) == []


def test_a_revoked_token_cannot_be_changed(api):
    row = api.session.query(ub.ServiceToken).one()
    row.revoked = True
    api.session.commit()
    csrf = {"X-CSRFToken": api.sign_in("root", ADMIN_PW)}
    response = api.client.post(f"{TOKENS}/{row.id}", headers=csrf,
                               json={"managed_roles": ["upload"]})
    assert response.status_code == 404


def test_a_role_taken_away_by_another_process_counts_at_once(api):
    _allow(api, "upload")
    _give_alice(api, constants.ROLE_UPLOAD)
    api.session.expire_on_commit = False
    held = api.session.query(ub.ServiceToken).one()  # this session keeps its copy
    assert _listed(api) == ["alice"]
    with api.session.get_bind().begin() as other:
        other.execute(ub.ServiceToken.__table__.update().values(managed_roles=""))
    assert held.managed_roles == "upload"
    assert _listed(api) == []


def test_the_log_line_names_the_trusted_roles(api, caplog):
    _allow(api, "upload", "edit")
    with caplog.at_level(logging.INFO):
        api.client.post(USERS, headers=_bearer(api.token),
                        json={"name": "bob", "password": NEW_PW,
                              "roles": {"upload": True, "edit": True, "viewer": True}})
        api.client.post(f"{USERS}/{api.alice.id}", headers=_bearer(api.token),
                        json={"roles": {"upload": True}})
    assert "created user 'bob', roles: upload, edit)" in caplog.text
    assert "updated user 'alice', roles: upload)" in caplog.text
