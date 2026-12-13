# SPDX-License-Identifier: GPL-3.0-or-later
"""The admin pages of the three library-wide jobs, with CSRF on and an admin signed in.

Convert Library, EPUB Fixer and Cover & Metadata Enforcement, on the project's own
CSRFProtect instance (``cps.csrf``), so a request without the token is refused the
way production refuses it.
"""
from types import SimpleNamespace

from flask import Flask, g, jsonify
from flask_wtf.csrf import generate_csrf

from cps import cwa_functions


def build_job_pages_app():
    """Return a test client for the job pages and a CSRF token it can send."""
    app = Flask(__name__)
    app.config.update(SECRET_KEY="library-jobs-world", TESTING=True, WTF_CSRF_ENABLED=True)

    @app.before_request
    def identify():
        g._login_user = SimpleNamespace(is_authenticated=True, role_admin=lambda: True,
                                        name="admin")

    cwa_functions.csrf.init_app(app)
    app.add_url_rule("/csrf", view_func=lambda: jsonify(token=generate_csrf()))
    for blueprint in (cwa_functions.convert_library, cwa_functions.epub_fixer,
                      cwa_functions.cover_enforcer_ui):
        app.register_blueprint(blueprint)
    client = app.test_client()
    return client, client.get("/csrf").json["token"]
