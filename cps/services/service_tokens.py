# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Service tokens: scoped API credentials for services, not people (#548).

A service token lets something like an invitation manager (Wizarr) create and
manage ordinary accounts without holding an admin's password or an app
password. An app password signs in as its owner with every right the owner
has; a service token signs in as nobody and can do only what its scopes name.

What a token can reach is decided here, in one table: :data:`ENDPOINT_SCOPES`
maps each /api/v1 endpoint a token may call to the scope it needs. Every other
endpoint refuses a token outright, and the endpoints it can reach add their
own limits (see ``cps/api/admin.py``): a token never sees, changes or deletes
the Guest account or an account that can administer the server, and never
grants that right. The same goes for accounts that can upload, edit or delete
books, unless an admin allowed that role for the token (:func:`managed_roles`).

The cleartext exists only in the response that creates it. app.db
(``ub.ServiceToken``) keeps its SHA-256 in ``token_digest``. A fast digest is
safe for the same reason it is for app passwords: every token is 256 random
bits from :func:`secrets.token_urlsafe`, so there is nothing to guess.

Tokens carry the :data:`PREFIX` so the API can tell one from any other bearer
credential. A reverse proxy in front of this app (oauth2-proxy, for one) may
forward its own ``Authorization: Bearer`` header on every request; those are
not ours, and the API ignores them rather than refusing the browser behind
the proxy.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from .. import logger, ub

log = logger.create()

PREFIX = "cwng_st_"
LABEL_MAX = 64
LAST_USED_RESOLUTION = timedelta(minutes=1)

SCOPE_USERS_PROVISION = "users:provision"

# Scope name -> what an admin is told it allows when making a token.
SCOPES = {
    SCOPE_USERS_PROVISION: "List, create, update, delete and reset passwords "
                           "of reader accounts",
}

# /api/v1 endpoint -> the scope a token needs to call it. Nothing else under
# /api/v1 accepts a token.
ENDPOINT_SCOPES = {
    "api_v1.admin_list_users": SCOPE_USERS_PROVISION,
    "api_v1.admin_create_user": SCOPE_USERS_PROVISION,
    "api_v1.admin_update_user": SCOPE_USERS_PROVISION,
    "api_v1.admin_delete_user": SCOPE_USERS_PROVISION,
    "api_v1.admin_reset_user_password": SCOPE_USERS_PROVISION,
}

# Roles an admin may let a token manage (#3350); none unless ticked. Only these
# can ever be allowed: admin, Guest and automatic approval of book requests are
# left out on purpose.
MANAGEABLE_ROLES = ("upload", "edit", "delete_books")


def note(g, text):
    """Add ``text`` to what the request log line says about this token request.

    ``g`` is Flask's request globals; the API's after-request hook writes one
    line per token request with every note attached (cps/api/__init__.py).
    """
    g.service_token_notes = (g.get("service_token_notes") or []) + [text]


def one_line(text):
    """``text`` with line breaks and other control characters escaped.

    A request's path and the names in it come from the caller, and the path is
    logged even for a made-up token. Written as they are, a line break in one
    would let the caller add log lines of their own.
    """
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode("ascii")
                   for c in str(text))


def utcnow():
    return datetime.now(timezone.utc)


def token_digest(cleartext):
    """The SHA-256 (hex) of a token, as stored in ``token_digest``."""
    return hashlib.sha256(cleartext.encode("utf-8")).hexdigest()


def is_service_token(value):
    """True when ``value`` looks like one of ours (has the prefix)."""
    return isinstance(value, str) and value.startswith(PREFIX)


def scopes_of(row):
    return frozenset((row.scopes or "").split())


def allows(row, endpoint):
    """True when ``row`` is live and holds the scope ``endpoint`` needs."""
    needed = ENDPOINT_SCOPES.get(endpoint)
    return (row is not None and not row.revoked
            and needed is not None and needed in scopes_of(row))


def clean_scopes(requested):
    """The validated, sorted scope list for a new token.

    ``requested`` is a list of scope names; None means the default, which is
    every known scope (today only ``users:provision``). Raises ``ValueError``
    for an unknown name or an empty list.
    """
    if requested is None:
        return sorted(SCOPES)
    if not isinstance(requested, list) or not all(isinstance(s, str) for s in requested):
        raise ValueError("scopes must be a list of scope names")
    unknown = sorted(set(requested) - set(SCOPES))
    if unknown:
        raise ValueError("Unknown scope: %s" % ", ".join(unknown))
    if not requested:
        raise ValueError("A token needs at least one scope")
    return sorted(set(requested))


def managed_roles(row):
    """The :data:`MANAGEABLE_ROLES` an admin allowed for ``row``, in that order."""
    stored = (row.managed_roles or "").split()
    return [role for role in MANAGEABLE_ROLES if role in stored]


def set_managed_roles(row, roles):
    """Replace the roles ``row`` may manage. Does not commit.

    Raises ``ValueError``, leaving ``row`` as it was, unless ``roles`` is a list
    of names from :data:`MANAGEABLE_ROLES`. An empty list allows none.
    """
    if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
        raise ValueError("managed_roles must be a list of role names")
    refused = sorted(set(roles) - set(MANAGEABLE_ROLES))
    if refused:
        raise ValueError("A token can't be allowed these roles: %s" % ", ".join(refused))
    row.managed_roles = " ".join(r for r in MANAGEABLE_ROLES if r in roles)


def mint(label, scopes=None, roles=None, *, session=None):
    """Add a new service token; return ``(row, cleartext)``.

    ``roles`` is as for :func:`set_managed_roles`; None allows none. Does not
    commit: the caller owns the transaction. Raises ``ValueError`` for an empty
    or over-long label or a bad scope or role list.
    """
    label = " ".join(str(label or "").split())
    if not label or len(label) > LABEL_MAX:
        raise ValueError("Token label must be 1-%d characters" % LABEL_MAX)
    scope_list = clean_scopes(scopes)
    cleartext = PREFIX + secrets.token_urlsafe(32)
    row = ub.ServiceToken(label=label, token_digest=token_digest(cleartext),
                          scopes=" ".join(scope_list))
    set_managed_roles(row, [] if roles is None else roles)
    (session or ub.session).add(row)
    return row, cleartext


def find(cleartext, *, session=None):
    """The live token whose digest matches ``cleartext``, or None.

    Read from app.db even when this session already holds the row: another
    process may have just taken a role away, and that counts at once.
    """
    if not is_service_token(cleartext):
        return None
    return (session or ub.session).query(ub.ServiceToken).filter(
        ub.ServiceToken.token_digest == token_digest(cleartext),
        ub.ServiceToken.revoked == False,  # noqa: E712 - SQLAlchemy idiom
    ).populate_existing().first()


def live(*, session=None):
    """Every token not revoked, newest first."""
    return (session or ub.session).query(ub.ServiceToken).filter(
        ub.ServiceToken.revoked == False,  # noqa: E712 - SQLAlchemy idiom
    ).order_by(ub.ServiceToken.created_at.desc(), ub.ServiceToken.id.desc()).all()


def note_use(row, *, session=None):
    """Record that ``row`` was just used, to the minute, and commit it.

    Nothing is written when ``last_used_at`` is already within the minute.
    """
    session = session or ub.session
    now = utcnow()
    last = row.last_used_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if last is None or abs(now - last) >= LAST_USED_RESOLUTION:
        row.last_used_at = now
    if not session.is_modified(row):
        return
    try:
        session.commit()
    except Exception as ex:  # a missed stamp must never fail a request
        log.debug("Could not record service token use: %s", ex)
        session.rollback()


def serialize(row):
    """The JSON shape the admin page lists. Never includes the secret."""
    def stamp(value):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return {
        "id": row.id,
        "label": row.label,
        "scopes": sorted(scopes_of(row)),
        "managed_roles": managed_roles(row),
        "created_at": stamp(row.created_at),
        "last_used_at": stamp(row.last_used_at),
    }
