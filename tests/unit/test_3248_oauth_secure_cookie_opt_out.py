# SPDX-License-Identifier: GPL-3.0-or-later
"""#3248: OAuth over plain HTTP needs a way to turn secure-only cookies off,
without existing OAuth installs losing them by default."""
from types import SimpleNamespace

import flask
import pytest

import cps
from cps import constants


def _secure_cookie(monkeypatch, login_type, use_https, env):
    if env is None:
        monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    else:
        monkeypatch.setenv("SESSION_COOKIE_SECURE", env)
    app = flask.Flask(__name__)
    runtime = SimpleNamespace(config_login_type=login_type, config_use_https=use_https)
    cps.apply_https_runtime_config(app, runtime)
    return app.config["SESSION_COOKIE_SECURE"]


@pytest.mark.unit
@pytest.mark.parametrize("login_type, use_https, env, secure", [
    (constants.LOGIN_OAUTH, False, None, True),       # existing OAuth installs keep secure cookies
    (constants.LOGIN_OAUTH, False, "", True),
    (constants.LOGIN_OAUTH, False, "false", False),   # the opt-out the contributor needs
    (constants.LOGIN_OAUTH, False, "False", False),
    (constants.LOGIN_OAUTH, True, "false", True),     # "Use via HTTPS" still wins
    (constants.LOGIN_STANDARD, False, None, False),
    (constants.LOGIN_STANDARD, False, "true", True),
    (constants.LOGIN_STANDARD, True, None, True),
])
def test_secure_cookie_choice(monkeypatch, login_type, use_https, env, secure):
    assert _secure_cookie(monkeypatch, login_type, use_https, env) is secure
