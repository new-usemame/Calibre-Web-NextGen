# SPDX-License-Identifier: GPL-3.0-or-later
"""The real web and API blueprints behind a proxy that signs people in as
``alice`` (no admin), beside a local ``boss`` (admin). Shared by the tests of the
password sign-in under header login (#3289).
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask, g, request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from werkzeug.security import generate_password_hash

HEADER = "Remote-User"
PASSWORD = "boss-password"


@pytest.fixture
def proxied(tmp_path, monkeypatch):
    from cps import config, constants, logout, rate_limits, ub, usermanagement, web
    from cps.api import api_v1, auth
    from cps.cw_login import LoginManager

    engine = create_engine(f"sqlite:///{tmp_path / 'app.sqlite'}")
    ub.Base.metadata.create_all(engine)
    database = sessionmaker(bind=engine)()
    monkeypatch.setattr(ub, "session", database)
    monkeypatch.setattr(ub, "session_commit", lambda *_args: database.commit() or True)
    monkeypatch.setattr(ub, "app_DB_path", str(tmp_path / "app.sqlite"), raising=False)
    monkeypatch.setattr(rate_limits, "clear_current_limits", lambda _limiter: None)
    monkeypatch.setattr(auth, "limiter", MagicMock())
    monkeypatch.setattr(auth, "_me_payload", lambda user: {
        "name": user.name, "can_choose_local_sign_in": usermanagement.can_choose_local_sign_in()})
    monkeypatch.setattr(auth.user_library, "add_new_books", lambda: None)
    monkeypatch.setattr(web.spa, "preferred_spa_html_request", lambda: True)
    for name, value in {
        "config_login_type": constants.LOGIN_STANDARD,
        "config_disable_standard_login": False,
        "config_allow_reverse_proxy_header_login": True,
        "config_reverse_proxy_login_header_name": HEADER,
        "config_reverse_proxy_auto_create_users": False,
        "config_anonbrowse": 0,
    }.items():
        monkeypatch.setattr(config, name, value, raising=False)

    for name, role in (("alice", constants.ROLE_USER), ("boss", constants.ROLE_ADMIN)):
        database.add(ub.User(name=name, email=f"{name}@example.invalid", role=role,
                             password=generate_password_hash(PASSWORD)))
    database.commit()

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="synthetic", WTF_CSRF_ENABLED=False)
    manager = LoginManager(app)
    manager.session_protection = None
    manager.login_view = "web.login"
    manager.user_loader(usermanagement.load_user)

    @app.before_request
    def header_login():  # as cps.create_app installs it
        g.flask_httpauth_user = (usermanagement.load_user_from_reverse_proxy_header(request)
                                 if config.config_allow_reverse_proxy_header_login else None)

    app.register_blueprint(web.web)
    app.register_blueprint(api_v1)

    client = app.test_client()
    behind = {"headers": {HEADER: "alice"}}

    def who():
        answer = client.get("/api/v1/auth/me", **behind)
        return answer.get_json().get("name") if answer.status_code == 200 else None

    def sign_in(name, password):
        return client.post("/api/v1/auth/login", json={
            "username": name, "password": password, "remember": True}, **behind)

    yield SimpleNamespace(app=app, client=client, config=config, behind=behind, who=who,
                          sign_in=sign_in, database=database, ub=ub, monkeypatch=monkeypatch)
    database.close()
    engine.dispose()
