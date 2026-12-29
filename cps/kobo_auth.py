#!/usr/bin/env python
# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""This module is used to control authentication/authorization of Kobo sync requests.
This module also includes research notes into the auth protocol used by Kobo devices.

Log-in:
When first booting a Kobo device the user must sign into a Kobo (or affiliate) account.
Upon successful sign-in, the user is redirected to
    https://auth.kobobooks.com/CrossDomainSignIn?id=<some id>
which serves the following response:
    <script type='text/javascript'>
        location.href='kobo://UserAuthenticated?userId=<redacted>&userKey<redacted>&email=<redacted>&returnUrl=https%3a%2f%2fwww.kobo.com';
    </script>
And triggers the insertion of a userKey into the device's User table.

Together, the device's DeviceId and UserKey act as an *irrevocable* authentication
token to most (if not all) Kobo APIs. In fact, in most cases only the UserKey is
required to authorize the API call.

Changing Kobo password *does not* invalidate user keys! This is apparently a known
issue for a few years now https://www.mobileread.com/forums/showpost.php?p=3476851&postcount=13
(although this poster hypothesised that Kobo could blacklist a DeviceId, many endpoints
will still grant access given the userkey.)

Official Kobo Store Api authorization:
* For most of the endpoints we care about (sync, metadata, tags, etc), the userKey is
passed in the x-kobo-userkey header, and is sufficient to authorize the API call.
* Some endpoints (e.g: AnnotationService) instead make use of Bearer tokens pass through
an authorization header. To get a BearerToken, the device makes a POST request to the
v1/auth/device endpoint with the secret UserKey and the device's DeviceId.
* The book download endpoint passes an auth token as a URL param instead of a header.

Our implementation:
We pretty much ignore all of the above. To authenticate the user, we generate a random
and unique token that they append to the CalibreWeb Url when setting up the api_store
setting on the device.
Thus, every request from the device to the api_store will hit CalibreWeb with the
auth_token in the url (e.g: https://mylibrary.com/<auth_token>/v1/library/sync).
In addition, once authenticated we also set the login cookie on the response that will
be sent back for the duration of the session to authorize subsequent API calls (in
particular calls to non-Kobo specific endpoints such as the CalibreWeb book download).
"""

from binascii import hexlify
from datetime import datetime
from os import urandom
from functools import wraps

from flask import g, Blueprint, abort, request
from .cw_login import login_user, current_user
from flask_babel import gettext as _

from . import logger, ub, lm, limiter, rate_limits
from .services import sign_ins
from .render_template import render_title_template
from .usermanagement import user_login_required


log = logger.create()

kobo_auth = Blueprint("kobo_auth", __name__, url_prefix="/kobo_auth")


def find_auth_token(user_id):
    """Return this user's Kobo sync token row, if one exists."""
    return ub.session.query(ub.RemoteAuthToken).filter(
        ub.RemoteAuthToken.user_id == user_id
    ).filter(ub.RemoteAuthToken.token_type == 1).first()


def create_or_view_auth_token(user_id):
    """Reuse the classic Kobo token lifecycle for every presentation layer.

    The token shape, lifetime and token_type are protocol compatibility, not an
    API implementation detail.  Keep them here so the classic page and SPA API
    cannot drift into two credential schemes.
    """
    auth_token = find_auth_token(user_id)
    if auth_token:
        return auth_token, False, True

    auth_token = ub.RemoteAuthToken()
    auth_token.user_id = user_id
    auth_token.expiration = datetime.max
    auth_token.auth_token = (hexlify(urandom(16))).decode("utf-8")
    auth_token.token_type = 1
    ub.session.add(auth_token)
    return auth_token, True, ub.session_commit()


def revoke_auth_token(user_id):
    """Stage deletion of every Kobo sync token for a user.

    The HTTP caller owns the commit because it also owns the success status.
    Keeping that check in each route makes a rolled-back credential revocation
    impossible to report as successful.
    """
    ub.session.query(ub.RemoteAuthToken).filter(
        ub.RemoteAuthToken.user_id == user_id
    ).filter(ub.RemoteAuthToken.token_type == 1).delete()
    # The cookie it left with the Kobo ends with it.
    ub.session.query(ub.User_Sessions).filter(
        ub.User_Sessions.user_id == user_id, ub.User_Sessions.way == sign_ins.KOBO).delete()


@kobo_auth.route("/generate_auth_token/<int:user_id>")
@user_login_required
def generate_auth_token(user_id):
    # IDOR guard: only the user themselves OR an admin may mint a Kobo
    # auth token for a given user_id. Without this, any authenticated
    # user can request /kobo_auth/generate_auth_token/<other_user_id>
    # and walk away with a token that authorizes Kobo sync as that user.
    # Reported upstream as crocodilestick/Calibre-Web-Automated#1303.
    if current_user.id != user_id and not current_user.role_admin():
        abort(403)
    warning = False
    host_list = request.host.rsplit(':')
    if len(host_list) == 1:
        host = ':'.join(host_list)
    else:
        host = ':'.join(host_list[0:-1])
    if host.startswith('127.') or host.lower() == 'localhost' or host.startswith('[::ffff:7f') or host == "[::1]":
        warning = _('Please access Calibre-Web NextGen from non localhost to get valid api_endpoint for kobo device')

    # Generate auth token if none is existing for this user. The JSON API uses
    # this exact helper too; there is one protocol credential lifecycle.
    auth_token, _created, _committed = create_or_view_auth_token(user_id)

    return render_title_template(
        "generate_kobo_auth_url.html",
        title=_("Kobo Setup"),
        auth_token=auth_token.auth_token,
        warning=warning
    )


@kobo_auth.route("/deleteauthtoken/<int:user_id>", methods=["POST"])
@user_login_required
def delete_auth_token(user_id):
    # IDOR guard: same model as generate_auth_token. Without this any
    # authenticated user could revoke another user's Kobo auth token,
    # locking them out of Kobo sync (a softer DoS variant of #1303).
    if current_user.id != user_id and not current_user.role_admin():
        abort(403)
    # Invalidate any previously generated Kobo Auth token for this user
    # #1318: returning the helper's value used to answer 200 whether or not the
    # revocation landed. Telling someone their Kobo token is gone when it is
    # still valid is the wrong way round to be wrong about a credential.
    revoke_auth_token(user_id)
    if not ub.session_commit():
        return "", 500
    return ""


def disable_failed_auth_redirect_for_blueprint(bp):
    lm.blueprint_login_views[bp.name] = None


def get_auth_token():
    if "auth_token" in g:
        return g.get("auth_token")
    else:
        return None


def register_url_value_preprocessor(kobo):
    @kobo.url_value_preprocessor
    # pylint: disable=unused-variable
    def pop_auth_token(__, values):
        g.auth_token = values.pop("auth_token")


def requires_kobo_auth(f):
    @wraps(f)
    def inner(*args, **kwargs):
        auth_token = get_auth_token()
        if auth_token is not None:
            rate_limits.pace(limiter)
            user = (
                ub.session.query(ub.User)
                .join(ub.RemoteAuthToken)
                .filter(ub.RemoteAuthToken.auth_token == auth_token).filter(ub.RemoteAuthToken.token_type==1)
                .first()
            )
            if user is not None:
                sign_ins.by(sign_ins.KOBO)
                login_user(user, nonce=sign_ins.kobo_nonce(auth_token))
                try:
                    from .services.device_registry import (
                        KoboDeviceLimitReached,
                        register_kobo_device_best_effort,
                    )
                    g.annotation_origin_device_id = register_kobo_device_best_effort(
                        user_id=user.id, headers=request.headers, return_internal=True,
                    )
                except KoboDeviceLimitReached as error:
                    return abort(409, description=str(error))
                except Exception:
                    log.warning("Best-effort Kobo device observation failed", exc_info=True)
                rate_limits.clear_current_limits(limiter)
                return f(*args, **kwargs)
        log.debug("Received Kobo request without a recognizable auth token.")
        return abort(401)
    return inner
