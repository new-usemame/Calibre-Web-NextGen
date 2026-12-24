# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Let a new browser in from one that is already signed in (the magic link).

The new browser gets two things from :func:`start`: a short ``user_code`` it
shows, also as a link and a QR code, and a ``device_code`` it keeps to itself
and polls with. Opening the link only shows who is asking; a signed-in person
answers with :func:`decide`, and the first :func:`poll` after a yes signs the
new browser in, once.

The link therefore holds nothing that lets anyone in: without the
``device_code``, which is stored only as a digest, it is just a question.

The same shape as pairing an e-reader (``koreader_pairing``), whose code
format and address helpers this uses. States: pending -> approved -> claimed,
or pending -> denied. Every change is a conditional UPDATE, so of two answers
or two polls only one wins.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta

from .. import logger, ub
from .koreader_pairing import (USER_CODE_ALPHABET, USER_CODE_LENGTH, client_address,
                               network_of, normalize_user_code, utcnow)

log = logger.create()

LIFETIME = timedelta(minutes=10)
MAX_PENDING_PER_NETWORK = 20

PENDING = "pending"
APPROVED = "approved"
DENIED = "denied"
CLAIMED = "claimed"

# First match wins: Edge and Opera also call themselves Chrome, and Chrome Safari.
_BROWSERS = (
    ("Edge", r"Edg(?:e|A|iOS)?/"), ("Opera", r"OPR/|Opera"), ("Samsung Internet", r"SamsungBrowser/"),
    ("Silk", r"Silk/"), ("Firefox", r"Firefox/|FxiOS/"), ("Chrome", r"Chrome/|CriOS/|Chromium/"),
    ("Safari", r"Safari/"),
)
_SYSTEMS = (
    ("Kobo", r"Kobo"), ("Kindle", r"Kindle"), ("iPhone", r"iPhone"), ("iPad", r"iPad"),
    ("Android", r"Android"), ("Windows", r"Windows"), ("ChromeOS", r"CrOS"),
    ("Mac", r"Macintosh|Mac OS X"), ("Linux", r"Linux|X11"),
)


class TooManyWaiting(Exception):
    """This network already has as many requests waiting as it may."""


@dataclass(frozen=True)
class Started:
    user_code: str      # as stored: 8 characters, no separator
    device_code: str    # cleartext; given to the new browser once, never stored


def describe(user_agent):
    """``(browser, system)`` as far as the request tells; either may be None."""
    text = user_agent or ""
    return tuple(next((name for name, pattern in known if re.search(pattern, text)), None)
                 for known in (_BROWSERS, _SYSTEMS))


def _digest(device_code):
    return hashlib.sha256(device_code.encode("utf-8")).hexdigest()


def start(user_agent, address):
    """Open a request for a new browser; return :class:`Started`."""
    session, now = ub.session, utcnow()
    address = client_address(address)
    network = network_of(address) or "unknown"
    browser, system = describe(user_agent)
    session.query(ub.BrowserSignIn).filter(
        ub.BrowserSignIn.expires_at <= now).delete(synchronize_session=False)
    waiting = session.query(ub.BrowserSignIn).filter(
        ub.BrowserSignIn.status == PENDING,
        ub.BrowserSignIn.requester_net == network).count()
    if waiting >= MAX_PENDING_PER_NETWORK:
        session.commit()
        raise TooManyWaiting()
    while True:
        user_code = "".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(USER_CODE_LENGTH))
        if session.query(ub.BrowserSignIn.id).filter(
                ub.BrowserSignIn.user_code == user_code).first() is None:
            break
    device_code = secrets.token_urlsafe(32)
    session.add(ub.BrowserSignIn(
        user_code=user_code, device_code_hash=_digest(device_code),
        browser=browser, system=system, requester_ip=address, requester_net=network,
        status=PENDING, created_at=now, expires_at=now + LIFETIME))
    session.commit()
    return Started(user_code, device_code)


def find_waiting(typed_code):
    """The live, unanswered request with this code, or None."""
    code = normalize_user_code(typed_code)
    if code is None:
        return None
    return ub.session.query(ub.BrowserSignIn).filter(
        ub.BrowserSignIn.user_code == code,
        ub.BrowserSignIn.status == PENDING,
        ub.BrowserSignIn.expires_at > utcnow()).first()


def decide(typed_code, user_id, *, approve):
    """Record the answer; False when there was no request left to answer."""
    won = ub.session.query(ub.BrowserSignIn).filter(
        ub.BrowserSignIn.user_code == normalize_user_code(typed_code),
        ub.BrowserSignIn.status == PENDING,
        ub.BrowserSignIn.expires_at > utcnow(),
    ).update({"status": APPROVED if approve else DENIED, "user_id": user_id},
             synchronize_session=False)
    ub.session.commit()
    return won == 1


def poll(device_code):
    """``(state, user)`` for the new browser. ``user`` is set once, for the poll
    that finds the request approved; that poll also uses the request up.

    States: not_verified, denied, expired, not_found, success.
    """
    if not isinstance(device_code, str) or not device_code:
        return "not_found", None
    row = ub.session.query(ub.BrowserSignIn).filter(
        ub.BrowserSignIn.device_code_hash == _digest(device_code)).first()
    if row is None or row.status == CLAIMED:
        return "not_found", None
    if row.expires_at <= utcnow():
        return "expired", None
    if row.status != APPROVED:
        return ("denied" if row.status == DENIED else "not_verified"), None
    row_id, user_id = row.id, row.user_id
    won = ub.session.query(ub.BrowserSignIn).filter(
        ub.BrowserSignIn.id == row_id, ub.BrowserSignIn.status == APPROVED,
    ).update({"status": CLAIMED}, synchronize_session=False)
    ub.session.commit()
    user = ub.session.query(ub.User).filter(ub.User.id == user_id).first() if won == 1 else None
    if user is None or user.role_anonymous():
        return "not_found", None
    return "success", user


def drop_all():
    """Forget every request, when an admin switches the magic link off. No commit."""
    ub.session.query(ub.BrowserSignIn).delete(synchronize_session=False)
