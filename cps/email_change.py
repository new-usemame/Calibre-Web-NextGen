# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Changing your own email address: the new address has to be confirmed (#3048).

The address receives password resets, so a typo locks people out of their
account and a stranger's address hands it over. A change made on the account
page therefore only takes effect once the code sent to the new address is typed
there. Until then the old address stays in use.

Two cases apply at once. A server without outgoing mail has no way to send the
code. Admins can set any address on the user page anyway, which is also how
they help someone whose code never arrives.

The waiting change is kept in memory, as the app is a single process. After a
restart the person saves the address again and gets another code.
"""

import hmac
import re
import secrets
import time
from collections import deque, namedtuple

from flask_babel import gettext as _
from flask_babel import lazy_gettext as N_
from markupsafe import escape

from . import config
from .helper import check_email
from .services.worker import WorkerThread
from .tasks.mail import TaskEmail

CODE_DIGITS = 8
CODE_MAX_AGE = 60 * 60
MAX_TRIES = 5
MAX_CODES_PER_HOUR = 5

Waiting = namedtuple("Waiting", "old_email new_email code sent_at wrong")

# Both per user id: the change that waits for its code, and when the recent
# codes were sent.
_waiting = {}
_recent_codes = {}


def _count_code(user_id):
    now = time.monotonic()
    sent = _recent_codes.setdefault(user_id, deque())
    while sent and now - sent[0] > 3600:
        sent.popleft()
    if len(sent) >= MAX_CODES_PER_HOUR:
        raise ValueError(_("Too many confirmation emails. Try again in an hour."))
    sent.append(now)


def _waiting_for(user):
    change = _waiting.get(user.id)
    if change and (time.monotonic() - change.sent_at > CODE_MAX_AGE
                   or change.old_email != (user.email or "")):
        del _waiting[user.id]
        return None
    return change


def address_to_confirm(user):
    """The new address that waits for its code, or an empty string."""
    change = _waiting_for(user)
    return change.new_email if change else ""


def change_own_email(user, new_email):
    """Apply a validated new address, or return it when it must be confirmed.

    The caller commits its other changes first and then passes the returned
    address to ``send_code``. Raises with a message for the user."""
    if new_email == user.email:
        return None
    new_email = check_email(new_email, user.id)
    if user.role_admin() or not config.get_mail_server_configured():
        user.email = new_email
        return None
    if "," in new_email:
        raise ValueError(_("Enter a single email address."))
    _count_code(user.id)
    return new_email


def send_code(user, new_email):
    code = "%0*d" % (CODE_DIGITS, secrets.randbelow(10 ** CODE_DIGITS))
    _waiting[user.id] = Waiting(user.email or "", new_email, code, time.monotonic(), 0)
    text = "\r\n\r\n".join((
        _("Hi %(name)s!", name=user.name),
        _("To use this email address for your Calibre-Web NextGen account, enter this code on your account page:"),
        code,
        _("The code works for one hour."),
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


def apply_code(user, typed):
    """Give the user the waiting address if the code is right; the caller
    commits. Raises with a message for the user."""
    change = _waiting_for(user)
    if not change:
        raise ValueError(_("This code no longer works. Save the new address again to get another."))
    typed = re.sub(r"[^0-9]", "", typed)
    if not hmac.compare_digest(typed, change.code):
        wrong = change.wrong + 1
        if wrong >= MAX_TRIES:
            del _waiting[user.id]
            raise ValueError(_("Too many wrong codes. Save the new address again to get another."))
        _waiting[user.id] = change._replace(wrong=wrong)
        raise ValueError(_("That code isn't right. Check the email and try again."))
    del _waiting[user.id]
    user.email = check_email(change.new_email, user.id)
