# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Changing your own email address: the new address has to be confirmed (#3048).

The address receives password resets, so a typo locks people out of their
account and a stranger's address hands it over. A change made on the account
page therefore only takes effect once a link sent to the new address is opened
by the same signed-in user. Until then the old address stays in use.

Two cases apply at once. A server without outgoing mail has no way to send the
link. Admins can set any address on the user page anyway, which is also how
they help someone whose link never arrives.

Nothing is stored while a change is pending. The link names the account, its
address at the time and the new one, so it stops working as soon as the
address changes by any route.
"""

import time
from collections import deque

from flask import Blueprint, current_app, flash, redirect, url_for
from flask_babel import gettext as _
from flask_babel import lazy_gettext as N_
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from markupsafe import escape

from . import config, logger, spa, ub
from .cw_login import current_user
from .helper import check_email
from .services.worker import WorkerThread
from .tasks.mail import TaskEmail
from .usermanagement import user_login_required

log = logger.create()
email_change = Blueprint("email_change", __name__)

TOKEN_SALT = "confirm-profile-email"
TOKEN_MAX_AGE = 24 * 60 * 60
MAX_LINKS_PER_HOUR = 5

# Per user, when the recent links were sent. The app is a single process.
_recent_links = {}


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=TOKEN_SALT)


def _count_link(user_id):
    now = time.monotonic()
    sent = _recent_links.setdefault(user_id, deque())
    while sent and now - sent[0] > 3600:
        sent.popleft()
    if len(sent) >= MAX_LINKS_PER_HOUR:
        raise ValueError(_("Too many confirmation emails. Try again in an hour."))
    sent.append(now)


def change_own_email(user, new_email):
    """Apply a validated new address, or return it when it must be confirmed.

    The caller commits its other changes first and then passes the returned
    address to ``send_confirmation``. Raises with a message for the user."""
    if new_email == user.email:
        return None
    new_email = check_email(new_email, user.id)
    if user.role_admin() or not config.get_mail_server_configured():
        user.email = new_email
        return None
    if "," in new_email:
        raise ValueError(_("Enter a single email address."))
    _count_link(user.id)
    return new_email


def send_confirmation(user, new_email):
    token = _serializer().dumps([user.id, user.email or "", new_email])
    link = url_for("email_change.confirm", token=token, _external=True)
    text = "\r\n\r\n".join((
        _("Hi %(name)s!", name=user.name),
        _("Open this link to use this email address for your Calibre-Web NextGen account:"),
        link,
        _("The link works for 24 hours, in a browser where you are signed in."),
        _("If you didn't ask for this, you can ignore this email."),
    ))
    WorkerThread.add(user.name, TaskEmail(
        subject=_("Confirm your new email address"),
        filepath=None,
        attachment=None,
        settings=config.get_mail_settings(),
        recipient=new_email,
        task_message=N_("Email address confirmation for user: %(name)s", name=escape(user.name)),
        text=text,
    ))


def _apply(token):
    """"confirmed", "expired", "other-account" or "taken"."""
    try:
        user_id, old_email, new_email = _serializer().loads(token, max_age=TOKEN_MAX_AGE)
    except (SignatureExpired, BadSignature, ValueError):
        return "expired"
    if user_id != current_user.id:
        return "other-account"
    if current_user.email == new_email:
        return "confirmed"  # the link was opened twice
    if (current_user.email or "") != old_email:
        return "expired"
    try:
        current_user.email = check_email(new_email, current_user.id)
    except Exception:
        return "taken"
    try:
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise
    return "confirmed"


@email_change.route("/me/confirm-email/<token>")
@user_login_required
def confirm(token):
    """Opened from the email. Signed-in only, so a mail scanner that fetches the
    link changes nothing."""
    result = _apply(token)
    if spa.preferred_spa_html_request():
        return redirect(spa.mount_prefix() + "/app/account?email=" + result)
    message = {
        "confirmed": _("Your new email address is confirmed."),
        "expired": _("This confirmation link no longer works. Save the new address again to get another."),
        "other-account": _("This confirmation link belongs to another account. Sign in to that account and open it again."),
        "taken": _("Found an existing account for this Email address"),
    }[result]
    flash(message, category="success" if result == "confirmed" else "error")
    return redirect(url_for("web.profile"))
