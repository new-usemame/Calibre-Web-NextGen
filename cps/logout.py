# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared local-session cleanup for every logout surface."""

from flask import g, session as flask_session

from . import config, oauth_auto_redirect, spa, ub
from .cw_login import current_user, logout_user
from .usermanagement import LOCAL_SIGN_IN_KEY


def cleanup_local_logout():
    """Clear OAuth-local state, the persisted session, and Flask-Login state."""
    # The proxy's account hides the session this browser holds; that session is
    # the one to end, on the server too.
    g.flask_httpauth_user = None
    if current_user is not None and current_user.is_authenticated:
        if config.config_login_type in (2, 3):
            try:
                from .oauth_bb import logout_oauth_user
            except ImportError:
                pass
            else:
                logout_oauth_user()
        ub.delete_user_session(current_user.id, flask_session.get('_random', ""))
        logout_user()

    # Signing out of a local account hands the browser back to the proxy (#3289).
    flask_session.pop(LOCAL_SIGN_IN_KEY, None)
    flask_session.pop(oauth_auto_redirect.LOGIN_REDIRECT_COUNT_KEY, None)
    oauth_auto_redirect.clear_auto_redirect_state(flask_session)
    oauth_auto_redirect.clear_provider_oauth_states(flask_session)
    spa.clear_prefer_classic_session()
