# SPDX-License-Identifier: GPL-3.0-or-later
"""Which account a Generic OAuth sign-in opens."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cps import config, constants, oauth_bb, ub
from tests.unit.api_basic_auth_world import build_api_app

pytestmark = pytest.mark.unit

BOSS = {"sub": "idp-1", "preferred_username": "boss", "email": "boss@corp.example"}


@pytest.fixture
def world(monkeypatch):
    engine = create_engine("sqlite://")
    ub.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr(ub, "session", session)
    monkeypatch.setattr(ub, "session_commit", lambda *_a, **_k: session.commit())
    monkeypatch.setattr(config, "config_enable_oauth_group_admin_management", True, raising=False)
    monkeypatch.setattr(config, "config_default_role", constants.ROLE_DOWNLOAD, raising=False)
    info = {}
    client = Mock()
    client.get.return_value = SimpleNamespace(raise_for_status=lambda: None, json=lambda: dict(info))
    generic = {"id": 3, "provider_name": "generic", "blueprint": SimpleNamespace(session=client),
               "oauth_client_id": "c", "oauth_userinfo_url": "u", "oauth_admin_group": "admin"}
    monkeypatch.setattr(oauth_bb, "oauthblueprints", [{}, {}, generic], raising=False)
    monkeypatch.setattr(oauth_bb, "get_oauth_blueprints", lambda: [{}, {}, generic])
    monkeypatch.setattr(oauth_bb, "bind_oauth_or_register", lambda *_a, **_k: "signed in")
    monkeypatch.setattr(oauth_bb, "_oauth_failure_redirect", lambda *_a: "refused")
    monkeypatch.setattr(oauth_bb, "_", lambda text, **_k: text)
    monkeypatch.setattr(oauth_bb, "flash", lambda *_a, **_k: None)
    visitor = SimpleNamespace(is_authenticated=False)
    monkeypatch.setattr(oauth_bb, "current_user", visitor)
    app = build_api_app(session, secret_key="oauth-linked-account")

    def add(name, email, role=0):
        user = ub.User(name=name, email=email, role=role, password="x")
        session.add(user)
        session.commit()
        return user

    def sign_in(groups, linking_as=None):
        info.clear()
        info.update(BOSS, groups=groups)
        with app.test_request_context("/"):
            if linking_as is not None:
                monkeypatch.setattr(oauth_bb, "current_user", linking_as)
                oauth_bb.session["oauth_linking_provider"] = "3"
            return oauth_bb.register_user_from_generic_oauth()

    yield SimpleNamespace(session=session, add=add, sign_in=sign_in)
    session.close()
    engine.dispose()


def linked_to(world):
    return [link.user_id for link in world.session.query(ub.OAuth)]


def test_a_linked_identity_keeps_its_account_when_another_takes_its_name(world):
    owner = world.add("root", "boss@corp.example", constants.ROLE_ADMIN)
    assert world.sign_in(["admin"]) == "signed in"
    newcomer = world.add("boss", "someone@else.example")

    assert world.sign_in(["admin"]) == "signed in"

    assert linked_to(world) == [owner.id]
    assert not newcomer.role_admin()


@pytest.mark.parametrize("name, email", [
    ("reader", "boss@corp.example"), ("boss", "reader@example.com"),
])
def test_a_name_or_email_match_never_becomes_an_administrator(world, name, email):
    reader = world.add(name, email)

    for _attempt in range(2):  # a link left by the first try would pass the second
        assert world.sign_in(["admin"]) == "refused"

    assert not reader.role_admin()
    assert linked_to(world) == []


def test_an_ordinary_first_sign_in_still_finds_the_existing_account(world):
    reader = world.add("boss", "")

    assert world.sign_in(["readers"]) == "signed in"

    assert linked_to(world) == [reader.id]


def test_a_linked_account_still_gets_and_loses_the_admin_role(world):
    reader = world.add("boss", "")
    world.sign_in(["readers"])

    world.sign_in(["admin"])
    assert reader.role_admin()
    world.sign_in(["readers"])
    assert not reader.role_admin()


def test_the_owner_can_link_the_account_and_become_an_administrator(world):
    owner = world.add("local-name", "boss@corp.example")
    owner_session = world.session.get(ub.User, owner.id)

    assert world.sign_in(["admin"], linking_as=owner_session) == "signed in"

    assert linked_to(world) == [owner.id]
    assert owner.role_admin()


@pytest.mark.parametrize("groups, outcome", [(["readers"], "refused"), (["admin"], "signed in")])
def test_a_name_match_opens_an_administrators_account_only_with_the_admin_group(world, groups, outcome):
    owner = world.add("boss", "")
    owner.role = constants.ROLE_ADMIN

    assert world.sign_in(groups) == outcome

    assert linked_to(world) == ([owner.id] if outcome == "signed in" else [])
