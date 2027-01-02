#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""
KOReader Sync Server Implementation for Calibre-Web-Automated

This module provides a sync server compatible with KOReader's sync functionality,
allowing users to sync their reading progress across devices.

Protocol Specification:
    - Authentication: HTTP Basic Auth (RFC 7617)
    - Endpoints:
        * GET  /kosync/users/auth - Authenticate user
        * GET  /kosync/syncs/progress/<document> - Get reading progress
        * PUT  /kosync/syncs/progress - Update reading progress
        * GET  /kosync - Plugin download page
        * GET  /kosync/export - Bulk export of all progress (non-protocol)

Security:
    - All API endpoints use HTTP Basic Authentication
    - Document identifiers validated to prevent injection attacks
    - Session management via SQLAlchemy with proper isolation
    - Wrong passwords are paced per client and account (authenticate_user)

Integration:
    - Syncs with Calibre library via BookFormatChecksum table
    - Updates ReadBook status based on reading percentage thresholds
    - Maintains KoboReadingState for compatibility with Kobo sync
    - Atomic commits ensure sync data integrity

Based on the reference implementation from koreader-sync-server
Reference: https://github.com/koreader/koreader-sync-server
"""

import base64
import hashlib
import math
import os
import re
import time
from datetime import datetime, timezone
from threading import Lock
from typing import Dict, Optional, Any, Tuple
from urllib.parse import quote

from ...services import SyncToken as SyncToken, hardcover
from ...services import (device_capabilities, device_delivery,
                         device_reading_position as device_positions)
from ...services.place_arbiter import Report, effective_observation_time, report_wins
from ...services.share_place import gates_enforced
from ...kobo import push_reading_state_to_hardcover

from flask import Blueprint, g, has_request_context, request, jsonify
from flask_babel import gettext as _
from werkzeug.security import check_password_hash
from sqlalchemy import func, desc, cast, literal_column, select, String, text as sql_text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError, OperationalError, InvalidRequestError
from werkzeug.exceptions import BadRequest, HTTPException

from ... import logger, ub, csrf, config, constants, services, usermanagement, limiter, rate_limits
from ...render_template import render_title_template
from ..models import KOSyncProgress
from ..settings import is_koreader_sync_enabled

log = logger.create()

# Create the blueprint
kosync = Blueprint('kosync', __name__)

# Error codes matching KOReader sync server specification
ERROR_NO_STORAGE = 1000
ERROR_INTERNAL = 2000
ERROR_UNAUTHORIZED_USER = 2001
ERROR_USER_EXISTS = 2002
ERROR_INVALID_FIELDS = 2003
ERROR_DOCUMENT_FIELD_MISSING = 2004

# Field names (constants for API contract)
PROGRESS_FIELD = "progress"
PERCENTAGE_FIELD = "percentage"
DEVICE_FIELD = "device"
DEVICE_ID_FIELD = "device_id"
TIMESTAMP_FIELD = "timestamp"

# Validation constants
MAX_DOCUMENT_LENGTH = 255  # Maximum document identifier length
MAX_PROGRESS_LENGTH = 255  # Maximum progress string length
MAX_DEVICE_LENGTH = 100    # Maximum device name length
MAX_DEVICE_ID_LENGTH = 100 # Maximum device ID length
# The KOReader plugin reports a failed sync after two silent seconds, so a push
# waits this long at most for its exact Kobo place.
SPAN_WAIT_SECONDS = 1
MAX_INVENTORY_BYTES = 2 * 1024 * 1024
MAX_INVENTORY_ITEMS = 5000
INVENTORY_CHECKSUM_BATCH = 500  # Below SQLite's legacy 999 bind parameter limit.
MAX_INVENTORY_PATH_LENGTH = 1024
MAX_DELIVERY_BYTES = 64 * 1024
_CHECKSUM_RE = re.compile(r"^[0-9a-fA-F]{32}$")

# Sentinel stored in ``KOSyncProgress.progress`` by producers that know a
# reading percentage but cannot express a position KOReader can seek to — the
# web reader (#1366) and, later, a Kobo (#1425 gap 1).
#
# It has to be a sentinel rather than an empty/absent value because the column
# is NOT NULL and, more importantly, because of what the client does with it.
# ``CWNGSync:syncToProgress`` feeds this column straight to ``GotoXPointer`` for
# any non-numeric value, and ``applyProgressToBook`` writes it to
# ``last_xpointer``. The plugin's only guard is ``body.progress == nil``, and in
# Lua ``"" ~= nil`` — so an empty string would sail past it and store a
# meaningless xpointer on the device. The colon keeps it outside the space of
# things KOReader itself pushes and mirrors ``is_valid_key_field``'s reservation
# of ':' for internal use.
PERCENTAGE_ONLY_LOCATOR = "cwng:percentage"

# ``KOSyncProgress.device`` of a row the web reader wrote (#1366).
WEB_READER_DEVICE = "Web reader"

# Query parameter a client sends on GET to say which position encodings it can
# act on. Absent means "locator only", which is every plugin released before
# percentage-only rows existed, so those rows stay invisible to them.
POSITION_KINDS_PARAM = "position_kinds"
POSITION_KIND_PERCENTAGE = "percentage"
POSITION_KIND_LOCATOR = "locator"

# Response field naming the kinds a position exists in but is being withheld
# under, because the client did not advertise it could act on them (#1445).
#
# Withholding is correct, but "withheld" and "never synced" were spelled the
# same way — an empty body — so a client author had no reason to suspect a
# position was there, and nothing named the parameter that would reveal it.
# This appears ONLY on that miss, never alongside a served position, so its
# presence means "ask for these and you get something".
#
# It is safe to add to a body an already-installed plugin will parse:
# ``SyncLogic.resolveRemotePosition`` reads ``progress``, ``position_kind`` and
# ``percentage``, none of which this adds, and no client counts the body's
# keys — so such a client still resolves this to "no progress", exactly as it
# resolves the bare ``{}`` it gets today.
POSITION_KINDS_AVAILABLE_FIELD = "position_kinds_available"

# On an otherwise-empty GET: how many of the account's other devices hold a
# place for this book without sharing it (#2841). With Share my place gates on,
# a private place and no place at all were the same ``{}``. A count only, same
# account only; inert to a stock plugin for the reason given above.
PLACES_NOT_SHARED_FIELD = "places_not_shared"

# A client that keeps its place as words rather than as an engine locator
# (``services/text_anchor``) asks for this kind on GET to receive ``anchor``,
# the words at the winning position, and may send one on a percentage PUT.
POSITION_KIND_ANCHOR = "anchor"

# Optional behaviour beyond the KOSync protocol, named on the auth response so
# a client can tell this server from a stock one before relying on any of it.
# KOReader's own plugin reads only the auth status, so the field is inert to it.
#   position_kinds    GET honours ?position_kinds= (percentage-only rows, #1445)
#   percentage_push   PUT accepts position_kind "percentage" with no progress
#   anchor            text anchors on a percentage PUT and on GET
#   book_id_document  a decimal Calibre book id is accepted as ``document``
#   annotations_text_quote  /kosync/syncs/annotations places pushed
#                     ``text_quote`` highlights and names pulled ones by their
#                     words on ``?text_quote=1`` (koreader_annotations)
#   crosspoint_clippings  CrossPoint's /kosync/api/v1/clippings (crosspoint_clippings)
SERVER_CAPABILITIES = ("position_kinds", "percentage_push", "anchor", "book_id_document",
                       "annotations_text_quote", "sleep_screen_v1", "crosspoint_clippings")


def is_percentage_only(progress_record) -> bool:
    """True when ``progress_record`` carries a percentage but no seekable locator."""
    return getattr(progress_record, "progress", None) == PERCENTAGE_ONLY_LOCATOR


def _withheld_position_hint(user_id, document, book_id,
                            accepts_percentage: bool, endpoint: str) -> dict:
    """Body for a progress miss, saying so when a position was actually withheld.

    Called only when the ordinary lookup found nothing. For a client that
    advertised percentage support that genuinely means "no progress"; for one
    that stayed silent it may instead mean a percentage-only row was filtered
    out, and #1445 is that those two were indistinguishable on the wire.

    The re-query runs on the miss path of a silent client only, and cannot
    return a locator row: the first lookup differs solely by excluding the
    sentinel, so anything it missed and this finds is percentage-only. The
    ``is_percentage_only`` check states that rather than relying on it.

    Returns the extra keys to merge into the empty response — ``{}`` when
    nothing was withheld, so the no-progress body stays byte-identical.
    """
    if accepts_percentage:
        return {}

    withheld = get_progress_record(user_id, document, book_id,
                                   include_percentage_only=True)
    if withheld is None or not is_percentage_only(withheld):
        return {}

    # Same reasoning as the sync_disabled warning above (#312): the failure is
    # invisible from both ends, so name the fix in one greppable line rather
    # than leaving an admin to infer it from an empty body.
    log.warning(
        "%s: withholding a %s-only position from a client that did not advertise "
        "support. Send ?%s=%s,%s on the GET to receive it.",
        endpoint, POSITION_KIND_PERCENTAGE, POSITION_KINDS_PARAM,
        POSITION_KIND_LOCATOR, POSITION_KIND_PERCENTAGE,
    )
    return {POSITION_KINDS_AVAILABLE_FIELD: [POSITION_KIND_PERCENTAGE]}


def _places_not_shared_hint(user_id, book_id, asker) -> dict:
    """``{"places_not_shared": n}`` for a miss with private places, else ``{}``."""
    if not book_id or not gates_enforced(user_id):
        return {}
    from ...services import kosync_place
    try:
        count = kosync_place.places_not_shared(
            user_id, book_id, exclude_device_id=getattr(asker, "id", None))
    except Exception:
        # Advisory only: failing to count must not turn "no progress" into a
        # sync error, which stops the client's whole progress sync.
        log.warning("Could not count unshared places for book %s", book_id, exc_info=True)
        return {}
    return {PLACES_NOT_SHARED_FIELD: count} if count else {}


def _advertised_position_kinds() -> set:
    """The position kinds named by the request's ``position_kinds`` parameter."""
    try:
        raw = request.args.get(POSITION_KINDS_PARAM, "") or ""
    except RuntimeError:  # outside a request context
        return set()
    return {k.strip().lower() for k in raw.split(",")}


def client_accepts_percentage_only() -> bool:
    """True when the requesting client advertised percentage-only support.

    Read from the request's ``position_kinds`` parameter (comma-separated).
    Defaults to False so an older plugin's behaviour is byte-identical to what
    it saw before percentage-only rows existed: it never receives one, so it
    can neither mis-seek on it nor show a sync error for it.
    """
    return POSITION_KIND_PERCENTAGE in _advertised_position_kinds()


# ``GET /kosync/syncs/documents`` names a book by this prefix and its id in hex:
# 32 hex digits, as clients expect, but not the checksum of any file.
_LISTED_DOCUMENT_PREFIX = hashlib.md5(b"cwng listed document", usedforsecurity=False).hexdigest()[:20]


def listed_document(book_id: int) -> str:
    """The name ``/kosync/syncs/documents`` gives a book."""
    return "%s%012x" % (_LISTED_DOCUMENT_PREFIX, book_id)


def _listed_book_id(document: str):
    """The book id in a name from :func:`listed_document`, or None."""
    name = document.lower()
    if len(name) != 32 or not name.startswith(_LISTED_DOCUMENT_PREFIX):
        return None
    try:
        return int(name[len(_LISTED_DOCUMENT_PREFIX):], 16)
    except ValueError:
        return None


def _book_for_numeric_document(response_data, document, user):
    """Resolve a ``document`` that is a decimal Calibre book id, for ``user``.

    A client that downloaded a book over OPDS knows its book id even when it
    kept no copy of the file to digest. GET already found the book-id-keyed
    row for such a key; without resolving it, though, a PUT under it reached
    neither the Kobo bookmark nor the read status. Only a book this user may
    open resolves, so the response never names a book hidden from them.

    Returns ``(response_data, book_id)``; ``book_id`` is None when unresolved.
    """
    if not isinstance(document, str) or not _is_ascii_book_id(document):
        return response_data, None
    from ... import calibre_db
    try:
        book = calibre_db.get_filtered_book(
            int(document), allow_show_archived=True, allow_show_hidden=True, user=user,
        )
    except Exception:
        log.warning("KOReader sync: could not resolve book id %s", document, exc_info=True)
        return response_data, None
    if book is None:
        return response_data, None
    response_data["calibre_book_id"] = book.id
    response_data["calibre_book_title"] = book.title
    return response_data, book.id


def _require_kosync_enabled():
    if not is_koreader_sync_enabled():
        # Fork issue #312: the prior silent 503 here is what made
        # @uschi1's broken sync un-diagnosable from server logs. Log
        # WARNING with the endpoint and the requesting IP so the admin
        # can see "ah, sync is disabled — turn it on in CWA Settings"
        # in one log line.
        try:
            client_ip = request.headers.get("X-Forwarded-For", request.remote_addr) or "?"
            endpoint = request.path or "?"
        except Exception:
            client_ip = "?"
            endpoint = "?"
        log.warning(
            "KOReader sync_disabled: rejecting %s from %s. "
            "Enable in Admin → CWA Settings → KOReader Sync.",
            endpoint, client_ip,
        )
        return create_sync_response({
            "error": ERROR_NO_STORAGE,
            "message": "KOReader sync is disabled"
        }, 503)
    return None


class KOSyncError(Exception):
    """Custom exception for KOSync protocol errors"""
    def __init__(self, error_code: int, message: str):
        self.error_code = error_code
        self.message = message
        super().__init__(message)


def is_valid_field(field: Any) -> bool:
    """
    Check if a field is valid (not None, not empty string).

    Args:
        field: Value to validate

    Returns:
        True if field is a non-empty string
    """
    return isinstance(field, str) and len(field) > 0


def is_valid_key_field(field: Any, max_length: int = MAX_DOCUMENT_LENGTH) -> bool:
    """
    Check if a field is valid as a database key.

    Key fields must be non-empty strings without colons (reserved for internal use)
    and within specified length limits.

    Args:
        field: Value to validate
        max_length: Maximum allowed length

    Returns:
        True if field is valid for use as a key
    """
    return is_valid_field(field) and ":" not in field and len(field) <= max_length


def authenticate_user() -> Optional[ub.User]:
    """
    Authenticate user using HTTP Basic Authentication (RFC 7617), or the
    X-Auth-User / X-Auth-Key headers of the stock KOSync protocol.

    Expects Authorization header with format: 'Basic <base64(username:password)>'
    The stock headers work with app passwords only (see _authenticate_kosync_key).

    Security considerations:
        - Uses constant-time password comparison via check_password_hash
        - Case-insensitive username lookup for consistency with Calibre-Web
        - Validates credential format before database lookup

    Returns:
        User object if authentication succeeds, None otherwise
    """
    if user := usermanagement.load_device_user_from_reverse_proxy_header(request):
        return user

    auth_header = request.headers.get('Authorization')

    if not auth_header and request.headers.get("X-Auth-Key"):
        return _authenticate_kosync_key()

    if not auth_header or not auth_header.startswith('Basic '):
        log.debug("Missing or invalid Authorization header")
        return None

    try:
        # Extract and decode the base64 encoded credentials
        encoded_credentials = auth_header[6:]  # Remove 'Basic ' prefix
        decoded_credentials = base64.b64decode(encoded_credentials).decode('utf-8')

        # Split username and password (allow colons in password)
        if ':' not in decoded_credentials:
            log.debug("Invalid credential format (missing colon separator)")
            return None

        username, password = decoded_credentials.split(':', 1)

    except (ValueError, UnicodeDecodeError) as e:
        log.warning(f"Failed to decode credentials: {str(e)}")
        return None

    # Validate field formats before database lookup
    if not is_valid_field(password) or not is_valid_key_field(username, max_length=MAX_DEVICE_LENGTH):
        log.debug(f"Invalid username or password format")
        return None

    # Find user by username (case-insensitive for Calibre-Web compatibility)
    try:
        user = ub.session.query(ub.User).filter(
            func.lower(ub.User.name) == username.lower()
        ).first()
    except SQLAlchemyError as e:
        log.error(f"Database error during user lookup: {e}")
        return None

    # App passwords first (fork issues #586, #95), found by their digest: one
    # indexed lookup, no slow hash, and never an LDAP bind. KOReader sends
    # its credentials with every request; when this check came last, each
    # request from a device paid the LDAP bind (a failed login on the
    # directory) and the account hash before its own password was looked at.
    # An app password is a random token, so it is let in before the pacing
    # below: a device using one is never refused for another's guesses.
    # Successful sign-ins log at DEBUG: a library sync is a burst of requests,
    # each signed in. Refused ones stay at INFO (#312).
    if user and usermanagement._verify_app_password_digest(user, password):
        log.debug("KOReader auth: authenticated via app password: %s", username)
        return user

    # Every slower check is a password guess. This client's new wrong
    # passwords for this account are counted, and too many are refused with
    # 429 before their password is looked at (rate_limits.BasicAuthPacing).
    pacing = rate_limits.BasicAuthPacing(limiter, "kosync")
    pacing.refuse_if_paced(username)
    if pacing.already_refused(username, password):
        log.info("KOReader auth: Invalid password for user: %s (repeated)", username)
        return None

    if not user:
        # Fork issue #312: promoted from DEBUG so kosync auth failures
        # are visible in default-INFO logs. Includes the username so a
        # typo or stale device config is identifiable from one line.
        log.info("KOReader auth: User not found: %s", username)
        pacing.failed(username, password)
        return None

    signed_in, answered = _verify_slower_credentials(user, username, password)
    if signed_in:
        pacing.succeeded(username)
        return user
    if not answered:
        # The directory could not say, so the password is neither right nor
        # wrong: remembering it as wrong would refuse it once the directory
        # is back.
        log.info("KOReader auth: could not check the password for user: %s "
                 "(directory unavailable)", username)
        return None

    # Fork issue #312: promoted from DEBUG. Invalid-password attempts
    # for a real user are exactly the signal needed to diagnose stale
    # device-side credentials after a password change.
    log.info("KOReader auth: Invalid password for user: %s", username)
    pacing.failed(username, password)
    return None


def _authenticate_kosync_key() -> Optional[ub.User]:
    """Sign in with the stock KOSync headers, or None.

    Clients written for KOReader's own sync server send the account name in
    X-Auth-User and the MD5 of the password in X-Auth-Key. An account password
    is kept as a slow salted hash, which an MD5 can't be checked against, so
    only app passwords work here. Those are random, so a wrong key is no
    useful guess and needs no pacing.
    """
    username = request.headers.get("X-Auth-User") or ""
    key = request.headers["X-Auth-Key"]
    if not is_valid_key_field(username, max_length=MAX_DEVICE_LENGTH):
        log.debug("Invalid X-Auth-User format")
        return None
    try:
        user = ub.session.query(ub.User).filter(
            func.lower(ub.User.name) == username.lower()
        ).first()
    except SQLAlchemyError as e:
        log.error("Database error during user lookup: %s", e)
        return None
    if user and usermanagement._verify_app_password_kosync_key(user, key):
        log.debug("KOReader auth: authenticated via X-Auth-Key: %s", username)
        return user
    log.info("KOReader auth: X-Auth-Key not accepted for user: %s. Apps that sign in "
             "this way need an app password, made on the account page", username)
    return None


def _verify_slower_credentials(user, username, password) -> Tuple[bool, bool]:
    """The directory, the account password, then pre-digest app passwords.

    Returns (signed in, answered): answered is False when the directory
    could not be asked and nothing else accepted the password.
    """
    answered = True
    # Check if LDAP authentication is enabled
    if config.config_login_type == constants.LOGIN_LDAP and services.ldap:
        # Try LDAP authentication
        login_result, error = services.ldap.bind_user(user.name, password)
        if login_result:
            log.debug("KOReader auth: authenticated via LDAP: %s", user.name)
            return True, True
        answered = error is None

        # Log LDAP failure but continue to local check (fallback)
        # We use debug level here because failure is expected if the user is using a local password
        if error:
            log.debug(f"authenticate_user: LDAP authentication failed for {user.name} (attempting local fallback): {error}")

    # Verify password using constant-time comparison
    # Check if user has a local password set before attempting verification
    if user.password and check_password_hash(str(user.password), password):
        log.debug("KOReader auth: authenticated: %s", username)
        return True, True

    # App passwords saved before digests existed cost a slow hash each, so
    # they come last; the first sign-in with one gives it its digest. This
    # login path is shared by KOReader progress, annotation and library sync.
    if usermanagement._verify_app_password_older(user, password):
        log.debug("KOReader auth: authenticated via app password: %s", username)
        return True, True
    return False, answered


def create_sync_response(data: Dict[str, Any], status_code: int = 200) -> tuple:
    """
    Create a standardized JSON sync response.

    Args:
        data: Response payload dictionary
        status_code: HTTP status code (default: 200)

    Returns:
        Tuple of (response, status_code) for Flask
    """
    return jsonify(data), status_code


def handle_sync_error(error: KOSyncError) -> tuple:
    """
    Handle sync errors and return appropriate response.

    Args:
        error: KOSyncError with error code and message

    Returns:
        JSON error response, 401 for an authentication failure and 400 otherwise
    """
    log.error(f"KOSync Error {error.error_code}: {error.message}")
    # Every KOSyncError used to become a 400, including this one -- so an
    # unauthenticated request was answered "Bad Request" while its own body said
    # {"error": 2001, "message": "Unauthorized"}. A client cannot tell "log in
    # again" from "your request was malformed" by status, which is the one thing
    # the status line is for, and other kosync handlers already answer 401
    # directly for the same condition.
    status = 401 if error.error_code == ERROR_UNAUTHORIZED_USER else 400
    return create_sync_response({
        "error": error.error_code,
        "message": error.message
    }, status)


# Issue #1190: a device stuck on an unknown checksum polls repeatedly. Keep
# detailed diagnoses bounded per process and reserve fewer slots for full table
# scans (#2960). Inventory lookups do not use these diagnostics.
_MISS_DIAG_INTERVAL = 300.0
_MISS_DIAG_MAX_TRACKED = 256
_MISS_DIAG_MAX_SCANS = 4
_miss_diag_lock = Lock()
_miss_diag_last: set[tuple[str, str | None]] = set()
_miss_diag_window = {"start": None, "total": None, "scans": 0, "damage_warned": False}


def _checksum_lookup_query(checksum, version):
    from ...db import BookFormatChecksum, Books

    checksums = BookFormatChecksum.__table__
    books = Books.__table__
    query = select(
        checksums.c.book,
        checksums.c.format,
        checksums.c.version,
        books.c.title,
        books.c.path,
    ).join(
        books, checksums.c.book == books.c.id,
    ).where(
        checksums.c.checksum == checksum,
    )
    if version is not None:
        query = query.where(checksums.c.version == version)
    return query.order_by(checksums.c.created.desc(), checksums.c.version.desc()).limit(1)

def _probe_checksum_index(session, checksum, version):
    # Compare the same ordered lookup with an unindexed read in one SQLite
    # snapshot. A bare EXISTS can choose a different, healthy covering index.
    indexed_lookup = _checksum_lookup_query(checksum, version).subquery()
    indexed_book = select(indexed_lookup.c.book).scalar_subquery()
    scan = select(
        literal_column("candidate.book"),
        literal_column("candidate.format"),
        literal_column("live_book.id"),
        indexed_book.is_not(None),
    ).select_from(sql_text(
        "book_format_checksums AS candidate NOT INDEXED "
        "LEFT JOIN books AS live_book ON live_book.id = candidate.book"
    )).where(sql_text("candidate.checksum = :checksum"))
    if version is not None:
        scan = scan.where(sql_text("candidate.version = :version"))
    scan = scan.order_by(sql_text(
        "(live_book.id IS NOT NULL) DESC, candidate.created DESC, candidate.version DESC"
    )).limit(1)
    return session.execute(scan, {"checksum": checksum, "version": version}).first()


def _describe_checksum_miss(document_checksum: str, version: str = None) -> str:
    """Explain a lookup miss without changing its result or the database."""
    with _miss_diag_lock:
        now = time.monotonic()
        started = _miss_diag_window["start"]
        if started is None or now - started >= _MISS_DIAG_INTERVAL:
            _miss_diag_last.clear()
            started = now
            _miss_diag_window.update(start=started, total=None, scans=0, damage_warned=False)
        key = (document_checksum, version)
        if key in _miss_diag_last or len(_miss_diag_last) >= _MISS_DIAG_MAX_TRACKED:
            return ""
        _miss_diag_last.add(key)
        can_scan = _miss_diag_window["scans"] < _MISS_DIAG_MAX_SCANS
        if can_scan:
            _miss_diag_window["scans"] += 1

    try:
        from ... import calibre_db
        from ...db import BookFormatChecksum, Books

        session = calibre_db.session
        probe = _probe_checksum_index(session, document_checksum, version) if can_scan else None
        if probe and probe[2] is not None:
            book_id, book_format, _, indexed_match = probe
            if indexed_match:
                return "a matching checksum is visible now; retry the lookup"
            with _miss_diag_lock:
                warn = _miss_diag_window["start"] == started and not _miss_diag_window["damage_warned"]
                if warn:
                    _miss_diag_window["damage_warned"] = True
            if warn:
                log.warning(
                    "KOReader sync: checksum index may be damaged: a row for book id %s (%s) "
                    "and checksum %s is visible without the index. Stop writes and run "
                    "PRAGMA integrity_check on a consistent copy of the library's metadata.db",
                    book_id, book_format, document_checksum,
                )
            return (
                "the checksum row for book id %s (%s) is visible without the index; "
                "the checksum index may be damaged. Run PRAGMA integrity_check on "
                "a consistent copy of the library's metadata.db"
                % (book_id, book_format)
            )

        # If no scan ran or returned a hit, keep the existing cheap stale-id
        # diagnostic for rows that are still visible through the index.
        stale = probe
        if stale is None:
            query = session.query(
                BookFormatChecksum.book, BookFormatChecksum.format,
            ).outerjoin(
                Books, BookFormatChecksum.book == Books.id,
            ).filter(
                BookFormatChecksum.checksum == document_checksum,
                Books.id.is_(None),
            )
            if version is not None:
                query = query.filter(BookFormatChecksum.version == version)
            stale = query.order_by(
                BookFormatChecksum.created.desc(), BookFormatChecksum.version.desc(),
            ).first()
        if stale:
            return (
                "book id %s (%s) was registered for this checksum but no longer exists "
                "in the library; the id is stale, e.g. after a Calibre database "
                "rebuild" % (stale[0], stale[1])
            )
        with _miss_diag_lock:
            total = _miss_diag_window["total"] if _miss_diag_window["start"] == started else None
        if total is None:
            total = session.query(
                func.count(BookFormatChecksum.id)
            ).scalar() or 0
            if total:
                # An empty table may be a backfill still running; recount.
                with _miss_diag_lock:
                    if _miss_diag_window["start"] == started:
                        _miss_diag_window["total"] = total
        if total == 0:
            return (
                "no checksums are registered library-wide; the checksum "
                "backfill has not run or registration is failing"
            )
        return (
            "%d checksums are registered library-wide but not this one; the "
            "device holds a file this server never served, or one whose bytes "
            "changed after it was registered" % total
        )
    except Exception as e:  # noqa: BLE001 - diagnostics only
        return "diagnostics unavailable (%s)" % type(e).__name__


def get_book_by_checksum(document_checksum: str, version: str = None, *, diagnose_miss: bool = True):
    """
    Lookup a book in the Calibre library by its partial MD5 checksum.

    Searches all stored checksums for the given checksum value, regardless of
    whether it came from library files or OPDS exports.

    Args:
        document_checksum: The partial MD5 checksum from KOReader
        version: Optional algorithm version to filter by (None = any version)
        diagnose_miss: Enable detailed diagnostic queries for a single lookup

    Returns:
        Tuple of (book_id, book_format, book_title, book_path, version) or
        (None, None, None, None, None) if no match found

    Note:
        Uses parameterized queries to prevent SQL injection.
        Orders by created DESC (latest first), then version DESC.
    """
    from ... import calibre_db

    try:
        result = calibre_db.session.execute(_checksum_lookup_query(document_checksum, version)).first()

        if result:
            book_id, book_format, checksum_version, book_title, book_path = result
            log.debug(f"Found book match: {book_title} (ID {book_id}, format {book_format}, checksum v{checksum_version})")
            return book_id, book_format, book_title, book_path, checksum_version

        # Fork issue #312: promoted from DEBUG so admins can see when a
        # device's file checksum doesn't match anything in the library.
        # This is exactly the diagnostic for "I synced fine on stock
        # CWA, my device pushes a checksum, nothing happens" — the
        # checksum is in the message so the admin can grep the
        # book_format_checksums table for it.
        detail = _describe_checksum_miss(document_checksum, version) if diagnose_miss else ""
        log.info(
            "KOReader sync: No book found for checksum: %s%s",
            document_checksum, " (%s)" % detail if detail else "",
        )
        return None, None, None, None, None

    except SQLAlchemyError as e:
        log.error(f"Database error looking up book by checksum {document_checksum}: {e}")
        return None, None, None, None, None
    except Exception as e:
        log.error(f"Unexpected error looking up book by checksum {document_checksum}: {e}")
        return None, None, None, None, None


def enrich_response_with_book_info(response_data: Dict[str, Any], document_checksum: str) -> Dict[str, Any]:
    """
    Enrich a sync response with Calibre book information if the book is found.

    This adds Calibre-specific metadata to the response, allowing clients to
    display richer information about the synced document.

    Args:
        response_data: The response dictionary to enrich
        document_checksum: The document checksum to look up

    Returns:
        Tuple of (enriched_response_data, book_id, book_format, book_title, checksum_version)
    """
    book_id, book_format, book_title, book_path, checksum_version = get_book_by_checksum(document_checksum)

    if book_id:
        response_data["calibre_book_id"] = book_id
        response_data["calibre_book_title"] = book_title
        response_data["calibre_book_format"] = book_format
        response_data["calibre_checksum_version"] = checksum_version

    return response_data, book_id, book_format, book_title, checksum_version


def _ensure_visible_reading_state(book_read, user_id: int, book_id: int):
    """Return the bookmark used by both book-detail progress displays.

    ``KOSyncProgress`` is KOReader's device-to-device carrier, while the
    classic and SPA book pages deliberately read
    ``KoboReadingState.current_bookmark``. Existing ``ReadBook`` rows can
    predate Kobo/KOReader state (or have a partial legacy state), so creating
    this graph only alongside a brand-new ``ReadBook`` leaves otherwise valid
    syncs detached from the UI (#627).
    """
    reading_state = book_read.kobo_reading_state
    if reading_state is None:
        reading_state = ub.KoboReadingState(user_id=user_id, book_id=book_id)
        book_read.kobo_reading_state = reading_state
    if reading_state.current_bookmark is None:
        reading_state.current_bookmark = ub.KoboBookmark()
    if reading_state.statistics is None:
        reading_state.statistics = ub.KoboStatistics()
    return reading_state.current_bookmark


#: Percentage at or above which a stored position means "finished".
#: Single source of truth on purpose (#1343): the web-reader guard in
#: ``cps.services.reading_position`` has to ask "would this sample still leave
#: the book finished?" before refusing it, and a second copy of this number is
#: exactly how two carriers of the same fact drift apart.
FINISHED_PERCENT_THRESHOLD = 99.0


def read_status_for_percentage(percentage: float) -> int:
    """Map a reading percentage onto the ``ub.ReadBook`` tri-state status.

    Thresholds: 0% is UNREAD, anything above it is IN_PROGRESS until
    ``FINISHED_PERCENT_THRESHOLD``, at and above which the book is FINISHED.
    The tail of a book is front matter, notes and index, so a reader that
    reaches 99% has finished it in every sense the user cares about.
    """
    if percentage >= FINISHED_PERCENT_THRESHOLD:
        return ub.ReadBook.STATUS_FINISHED
    if percentage > 0:
        return ub.ReadBook.STATUS_IN_PROGRESS
    return ub.ReadBook.STATUS_UNREAD


def _hold_feed_clock(reading_state_id, *, moved):
    """Keep the shared feed clock where an accepted checked mirror left it.

    ``write_shared_bookmark`` moved it strictly past every Kobo's frontier.
    The status helper and the ORM flush hook that follow in this request
    stamp the parent with ``g.kobo_reading_state_lm`` (else the server's
    now, which can trail a frontier set by a fast or legacy future clock),
    so that clock is set for the rest of the request: never below the
    stored one, and one step past it when this report did not move it.
    """
    from ...services.kobo_place_gate import FEED_STEP
    stored = ub.session.execute(
        select(ub.KoboReadingState.last_modified)
        .where(ub.KoboReadingState.id == reading_state_id)
    ).scalar()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if stored is None:
        feed = now
    else:
        if stored.tzinfo is not None:
            stored = stored.astimezone(timezone.utc).replace(tzinfo=None)
        feed = max(now, stored if moved else stored + FEED_STEP)
    if has_request_context():
        g.kobo_reading_state_lm = feed.replace(tzinfo=timezone.utc)


def update_book_read_status(user, book_id: int, percentage: float, *,
                            shared_accepted=False, client_at=None,
                            source_document=None, source_progress=None,
                            web_report=False, source_cfi=None, source_format="epub",
                            report_received_at=None, web_status_accepted=True,
                            unidentified_place=False, converted_koreader_span=(None, None)):
    """
    Update the user's ReadBook status based on reading progress percentage.

    Status thresholds:
        - 0%: STATUS_UNREAD
        - 1-98%: STATUS_IN_PROGRESS
        - 99-100%: STATUS_FINISHED

    Behavior:
        - Creates ReadBook record if it doesn't exist
        - Increments times_started_reading when transitioning to IN_PROGRESS
        - Updates KoboBookmark progress_percent for Kobo sync compatibility
        - Handles status transitions gracefully

    Args:
        user_id: The ID of the user
        book_id: The ID of the book in the Calibre library
        percentage: Reading progress percentage (0.0 to 100.0)

    Raises:
        SQLAlchemyError: If database operation fails

    Share my place: ``shared_accepted=True`` means the KOSync gate already
    accepted this checked writer's report onto the shared place. It is then
    arbitrated latest-wins against the Kobo bookmark by ``client_at`` (the
    report's client clock) and the server receipt
    (``kobo_place_gate.write_shared_bookmark``), so a deliberate backward
    move reaches the Kobo bookmark as a percentage, a newer Kobo report is
    not overwritten, and the Kobo feed clock moves past every Kobo's
    frontier. KOReader locators and Browser EPUB CFIs can become exact spans
    with 3b provenance. A Browser conversion failure clears any older exact
    Location; every historical caller keeps the forward-only percentage.
    Browser-derived status is separately clock-checked and only follows an
    accepted own status and shared place. Reader-open status has no place and
    uses the Browser gate directly.

    Note:
        Caller is responsible for committing the session.
    """
    user_id = int(user.id)
    log.debug(
        "update_book_read_status: user %s, book %s, proposed %.2f%%",
        user_id, book_id, percentage,
    )

    # Query for existing ReadBook record
    book_read = ub.session.query(ub.ReadBook).filter(
        ub.ReadBook.user_id == user_id,
        ub.ReadBook.book_id == book_id
    ).first()

    is_new = book_read is None
    if is_new:
        book_read = ub.ReadBook(
            user_id=user_id,
            book_id=book_id,
            read_status=ub.ReadBook.STATUS_UNREAD,
            times_started_reading=0,
        )
        if web_report:
            # Creation is not a status observation. The first web report must
            # not lose to the default timestamp applied during this flush.
            from sqlalchemy import null
            book_read.last_modified = null()
        ub.session.add(book_read)
    reading_state = book_read.kobo_reading_state
    bookmark = (
        reading_state.current_bookmark
        if reading_state is not None else None
    )
    graph_was_incomplete = bookmark is None
    if graph_was_incomplete:
        bookmark = _ensure_visible_reading_state(book_read, user_id, book_id)

    # Materialize the graph so the shared primitive can target the bookmark by
    # primary key. First-write races remain contained by each caller's existing
    # savepoint/transaction boundary; position acceptance itself is SQL-only.
    ub.session.flush()
    if shared_accepted:
        from ...services.kobo_place_gate import write_shared_bookmark
        if web_report:
            from ...services.reading_position import web_span
            location, identity = web_span(book_id, source_cfi, source_format)
        else:
            location, identity = converted_koreader_span
        outcome = write_shared_bookmark(
            bookmark.id, client_at=client_at, progress_percent=percentage,
            location=location, location_supplied=web_report or location is not None,
            content_source_supplied=web_report,
            shared_from_koreader=True, span_kepub_identity=identity,
            received_at=report_received_at,
            session=ub.session,
        )
        ub.session.expire(bookmark)
        if reading_state is not None:
            ub.session.expire(reading_state)
        _hold_feed_clock(bookmark.kobo_reading_state_id, moved=outcome.accepted)
    else:
        # ``unidentified_place``: an accepted report from a KOSync app that
        # sends no CWNG device header (#2783). It stays forward-only, but its
        # XPointer goes onto the bookmark as the library KEPUB span in the
        # same conditional write, so a Kobo opens at the app's place rather
        # than its own old Location with the app's percentage.
        location, identity = None, None
        if unidentified_place:
            from ...services import kobo_first_offer
            from ...services.kobo_place_gate import koreader_span

            try:
                location, identity = koreader_span(
                    book_id, source_document, source_progress, wait=SPAN_WAIT_SECONDS)
            except TimeoutError:
                kobo_first_offer.finish_later(user_id, book_id)
            except Exception:
                log.warning("Could not convert KOReader place for book %s", book_id, exc_info=True)
        outcome = device_positions.advance_kobo_bookmark(
            bookmark,
            percentage,
            location_source=(location or {}).get("Source"),
            location_type=(location or {}).get("Type"),
            location_value=(location or {}).get("Value"),
            location_supplied=location is not None,
            converted_span_identity=identity if location is not None else None,
            received_at=report_received_at if unidentified_place else None,
            clock_accepts=False,
            session=ub.session,
        )
    if outcome.percentage is None:
        # The primitive could not find a row that survived arbitration. Do not
        # derive status, counters, or custom-column state from the proposal.
        log.warning(
            "KOSync mirror found no surviving Kobo bookmark: "
            "user=%s, book=%s, incoming=%.2f%%",
            user_id, book_id, percentage,
        )
        return device_positions.PositionWriteOutcome(False, None)
    accepted_percentage = outcome.percentage
    if web_report and not outcome.accepted:
        return outcome
    if outcome.accepted:
        # Completing a partial legacy graph is useful only for an accepted
        # write. A rejected equal/backward sample must not add Statistics or
        # churn the parent feed clock; existing derived state may still be
        # reconciled from the bookmark that survived arbitration below.
        _ensure_visible_reading_state(book_read, user_id, book_id)
    from ...services.reading_status import update_automatic_read_status
    new_status = read_status_for_percentage(accepted_percentage)
    status_accepted = False
    if not web_report or web_status_accepted:
        status_accepted = update_automatic_read_status(
            book_read, new_status, touch_unchanged=outcome.accepted,
            observed_clock=client_at if web_report else None,
            require_newer_clock=web_report,
        )

    if not outcome.accepted:
        log.info(
            "Preserved furthest Kobo bookmark during KOSync mirror: "
            "user=%s, book=%s, incoming=%.2f%%, accepted=%.2f%%",
            user_id, book_id, percentage, accepted_percentage,
        )

    # Mirror the web read-status path (helper.edit_book_read_status): when an admin has
    # designated a Calibre custom column as the read marker, the book detail page reads
    # read-status from THAT column, not ub.ReadBook. The ReadBook write above stays intact
    # (Kobo cross-sync and the default UI read from it), but for custom-column users a
    # KOReader completion never reached the column, so the checkmark stayed empty (#312,
    # custom-column subset). Sticky semantics: we only SET the marker on FINISHED and never
    # clear it from a sync, so re-opening a finished book in KOReader can't silently un-read
    # it — un-marking stays a manual web toggle, matching "mark as read" intent.
    if (config.config_read_column and status_accepted
            and new_status == ub.ReadBook.STATUS_FINISHED):
        _mark_custom_read_column(book_id)
    return outcome


def _mark_custom_read_column(book_id: int) -> None:
    """Set the configured Calibre custom read-column for ``book_id`` to truthy.

    Mirrors the custom-column branch of ``helper.edit_book_read_status`` for the
    kosync path, which has no Flask ``current_user``. Calibre custom read-columns
    are book-level (not per-user), so no user scoping is needed — same as the web
    path, which writes the column without a user filter.

    Best-effort: a missing column or a metadata.db error is logged, never raised,
    so a custom-column hiccup can't break progress sync (the ReadBook write has
    already happened and the caller still commits app.db).
    """
    from ... import calibre_db, db  # lazy: calibre_db instance + reflected cc_classes
    cfg = config.config_read_column
    try:
        # This is a book-level metadata marker write after an authenticated progress
        # update, not a content read. Keep the raw lookup so a later visibility change
        # cannot silently discard the already-reported finished state. Byte-serving
        # paths must instead re-authorize with get_filtered_book(..., user=user).
        book = calibre_db.get_book(book_id)
        if book is None:
            log.error("kosync read-status: book %s not found in calibre database", book_id)
            return
        read_status = getattr(book, 'custom_column_' + str(cfg))
        if len(read_status):
            read_status[0].value = True
        else:
            cc_class = db.cc_classes[cfg]
            calibre_db.session.add(cc_class(value=1, book=book_id))
        calibre_db.session.commit()
        log.info("kosync read-status: marked book %s read via custom column No.%s", book_id, cfg)
    except (KeyError, AttributeError, IndexError):
        log.error("kosync read-status: custom column No.%s does not exist in calibre database", cfg)
    except (OperationalError, InvalidRequestError) as ex:
        calibre_db.session.rollback()
        log.error("kosync read-status: custom column write failed: %s", ex)


def get_book_checksums(book_id):
    """Return every checksum registered for a Calibre book_id, across all
    formats and all algorithm versions (binary partial-MD5 and filename
    digest).

    Used to unify KOReader progress records that were stored under different
    file checksums of the *same* book — e.g. one device downloaded a
    metadata-embedded copy (checksum C1) while another holds a raw or
    pre-edit copy (checksum C2). Without this union, a progress record
    stored under C2 is invisible to a device presenting C1, so the two
    devices never converge (#633).

    Returns an empty list on any error or when book_id is falsy — the caller
    degrades to the plain (book_id, checksum) lookup.
    """
    if not book_id:
        return []
    try:
        from ... import calibre_db
        from ...db import BookFormatChecksum
        rows = calibre_db.session.query(BookFormatChecksum.checksum).filter(
            BookFormatChecksum.book == book_id
        ).all()
        return [r[0] for r in rows if r[0]]
    except Exception as e:  # pragma: no cover - defensive; DB shape varies
        log.error("get_book_checksums failed for book %s: %s", book_id, e)
        return []


def get_progress_record(user_id, document_checksum, book_id,
                        include_percentage_only: bool = True) -> KOSyncProgress:
    """
    Look up and return the KOSyncProgress record associated with a user and document identifier(s).

    Behavior:
        Returns only the most recently updated record for the given criteria.
        Should still work with a document_checksum when no book_id is provided, and vice versa.
        When a book_id resolves, the lookup also unifies across every other
        checksum registered for that book, so progress stored under a
        different device's file checksum is still found (#633).

    Args:
        user_id: The ID of the user
        book_id: The ID of the book in the Calibre library
        document_checksum: The checksum of the document sought
        include_percentage_only: When False, rows carrying only a percentage
            (``PERCENTAGE_ONLY_LOCATOR``) are excluded, so a caller serving a
            client that can only act on a seekable locator never sees one.
            Writers leave this True: a KOReader push must find and upgrade the
            shared row rather than fork a second one beside it.
    """
    # Keys that identify the same conceptual book: the incoming checksum, the
    # book_id itself, and — when the book resolved — every checksum registered
    # for it. book_id stays an int (String-column affinity matches the '42'
    # stored form, as the existing book_id-keyed lookup relies on).
    lookup_keys = {document_checksum, book_id}
    if book_id:
        lookup_keys.update(get_book_checksums(book_id))
    lookup_keys.discard(None)

    query = ub.session.query(KOSyncProgress).filter(
        KOSyncProgress.user_id == user_id,
        KOSyncProgress.document.in_(tuple(lookup_keys))
    )
    if not include_percentage_only:
        query = query.filter(KOSyncProgress.progress != PERCENTAGE_ONLY_LOCATOR)

    progress_record = query.order_by(
        desc(KOSyncProgress.percentage),
        desc(KOSyncProgress.timestamp)
    ).first()

    if not progress_record:
        log.debug(f"No progress record found for user: {user_id}, document_checksum: {document_checksum}, book_id: {book_id}")
    log.debug(f"Progress found: {progress_record}")
    return progress_record


def record_percentage_only_progress(user_id, book_id, percentage: float,
                                    device: str, device_id=None,
                                    _return_outcome=False, web_cfi=None, received_at=None):
    """Publish a percentage-only reading position onto the carrier KOReader reads.

    KOReader pulls from ``KOSyncProgress``; until now the only writer was
    KOReader's own PUT, so a book read anywhere else left nothing for it to
    fetch (#1366, and #1425 gap 1 for the Kobo). This writes that row for a
    producer that knows the percentage but not a KOReader-seekable locator.

    The row is keyed on ``str(book_id)`` — the same key ``update_progress``
    converges on (#633) — so the browser and the devices share one record
    instead of fragmenting per checksum.

    Furthest-wins, matching ``update_progress``: a lower percentage is dropped
    rather than dragging a device backwards. When it does win it replaces any
    stored locator with the sentinel, which is the honest outcome — that
    locator described an earlier position, so handing it back would send the
    device behind where the user actually is.

    ``received_at`` can bind the row to the server receipt of the accepted
    bookmark that produced it. It does not change furthest-wins arbitration;
    callers without a bookmark keep the receipt taken here.

    Returns True when the row was written. The caller commits.
    """
    if percentage is None or not book_id:
        return False

    now = received_at if received_at is not None else datetime.now(timezone.utc)

    outcome = _conditional_kosync_progress(
        user_id=user_id,
        document=str(book_id),
        progress=PERCENTAGE_ONLY_LOCATOR,
        percentage=percentage,
        device=device,
        device_id=device_id,
        timestamp=now,
        equal_accepts=False,
        web_cfi=web_cfi if device == WEB_READER_DEVICE else None,
    )
    if not outcome.accepted:
        log.debug(
            "Percentage-only progress not shared for user %s book %s: "
            "incoming %.2f%% <= accepted %.2f%%",
            user_id, book_id, percentage, outcome.percentage,
        )
        return outcome if _return_outcome else False

    log.debug("Shared percentage-only progress for user %s book %s at %.2f%% from %s",
              user_id, book_id, percentage, device)
    return outcome if _return_outcome else True


def _position_digest(document, content_digest):
    """Filename matching identifies the book separately from the XPointer's file."""
    if isinstance(content_digest, str) and re.fullmatch(r"[0-9a-fA-F]{32}", content_digest):
        return content_digest.lower()
    return document


def _exact_xpointer(user_id, book_id, progress_record, document):
    """XPointer of a web reader's or Kobo's position in the requesting device's file.

    Best-effort: any failure leaves the row served as a percentage.
    """
    try:
        from ...services.koreader_position import (kobo_position_for_device,
                                                   web_position_for_device)
        for place in (web_position_for_device, kobo_position_for_device):
            xpointer = place(user_id=user_id, book_id=book_id,
                             record=progress_record, document=document)
            if xpointer:
                return xpointer
    except Exception:
        log.warning("Could not place the %s position exactly for book %s",
                    getattr(progress_record, "device", None), book_id, exc_info=True)
    return None


def _readable_epub(book_id, user):
    """Path of the library EPUB whose text ``user`` may read, or None.

    An anchor is the book's own words, and pushing anchors and reading them
    back walks the text, so both directions are content reads: the user
    must be able to see the book and hold the viewer or download role,
    exactly what reading or downloading it in the web UI requires.
    """
    from ... import calibre_db
    from ...annotations import _book_format_path
    if not (getattr(user, "role_viewer", lambda: False)()
            or getattr(user, "role_download", lambda: False)()):
        return None
    book = calibre_db.get_filtered_book(int(book_id), allow_show_archived=True,
                                        allow_show_hidden=True, user=user)
    return _book_format_path(book, "EPUB") if book is not None else None


def _locate_anchor(user, book_id, anchor, percentage):
    """``(xpointer, library digest, percent)`` of a text anchor in the library EPUB, or None.

    ``percent`` is how far into the library EPUB's text the words are
    (``text_anchor.place``), the figure the push is then compared and shared
    with.

    Best-effort: a book with no EPUB, words that are not found or that repeat
    ambiguously, or any failure leaves the push percentage-only.
    """
    from ...services import text_anchor
    from ...services.koreader_position import file_digest
    from ...services.parallel import run_blocking
    try:
        epub_path = _readable_epub(book_id, user)
        if not epub_path:
            return None

        def place():
            digest = file_digest(epub_path)
            found = text_anchor.place(epub_path, anchor, percentage)
            return (found[0], digest, found[1]) if found and digest else None
        return run_blocking(place)
    except Exception:
        log.warning("Could not place a text anchor in book %s", book_id, exc_info=True)
        return None


def _anchor_for_record(user, book_id, record):
    """The words at ``record``'s position in the library EPUB, or None.

    The position must first be provably a place in the library EPUB itself:
    an XPointer some device reported while holding that very file (its
    journal names the file's digest), or a web reader's or Kobo's place that
    converts exactly into it (``_exact_xpointer`` with the library digest as
    the requesting file). Anything else stays a percentage.
    """
    from ...services import text_anchor
    from ...services.koreader_position import (KOREADER_LOCATION_TYPE, file_digest,
                                               is_xpointer, recorded_fingerprint, same_text)
    from ...services.parallel import run_blocking
    try:
        user_id = user.id
        epub_path = _readable_epub(book_id, user)
        if not epub_path or record is None:
            return None
        digest = run_blocking(lambda: file_digest(epub_path))
        if not digest:
            return None
        xpointer = None
        if is_xpointer(record.progress):
            reported = ub.session.query(ub.DeviceReadingPosition.location_source).join(
                ub.Device, ub.Device.id == ub.DeviceReadingPosition.device_id,
            ).filter(
                ub.Device.user_id == int(user_id),
                ub.Device.kind == "koreader",
                ub.DeviceReadingPosition.book_id == int(book_id),
                ub.DeviceReadingPosition.location_type == KOREADER_LOCATION_TYPE,
                ub.DeviceReadingPosition.location_value == record.progress,
            ).distinct().all()
            for (source,) in reported:
                proof = recorded_fingerprint(book_id, source)
                if run_blocking(lambda: same_text(epub_path, source, proof)):
                    xpointer = record.progress
                    break
        elif is_percentage_only(record):
            xpointer = _exact_xpointer(user_id, book_id, record, digest)
        if not xpointer:
            return None
        return run_blocking(lambda: text_anchor.anchor_at(epub_path, xpointer))
    except Exception:
        log.warning("Could not derive a text anchor for book %s", book_id, exc_info=True)
        return None


def _journal_koreader_report(user_id, internal_device_id, book_id, document,
                             progress, percentage, observed_at, named_as=None):
    """Keep this device's own report, and which file it addresses (#324).

    The shared row is keyed by book id, so it cannot say which file its
    XPointer belongs to; the per-device journal keeps the digest the device
    reported under. Best-effort, after the progress commit.
    """
    from ...services import kobo_resume, koreader_position
    try:
        koreader_position.journal_report(
            ub.session, device_id=internal_device_id, book_id=book_id,
            document=document, progress=progress, percentage=percentage,
            observed_at=observed_at, named_as=named_as,
        )
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        log.warning("Could not journal the KOReader position of user %s book %s",
                    user_id, book_id, exc_info=True)
        return
    if koreader_position.is_xpointer(progress):
        # Start the web reader's exact conversion now, off this request, so
        # the browser opened right after the device finds it ready.
        kobo_resume.exact_resume(book_id, document,
                                 koreader_position.KOREADER_LOCATION_TYPE,
                                 progress, wait=False)


def _conditional_kosync_progress(
    *, user_id, document, progress, percentage, device, device_id, timestamp,
    equal_accepts, same_device_rewind=False, web_cfi=None,
):
    """Run the shared SQL arbiter for the KOReader position carrier."""
    document = str(document)
    payload = {
        "user_id": user_id,
        "document": document,
        "progress": progress,
        "device": device,
        "device_id": device_id,
        "timestamp": timestamp,
        "client_modified_at": None,
        "web_cfi": web_cfi,
    }
    return device_positions.conditional_position_update(
        model=KOSyncProgress,
        identity={
            KOSyncProgress.user_id: user_id,
            KOSyncProgress.document: document,
        },
        incoming_percentage=percentage,
        values={
            "progress": progress,
            "device": device,
            "device_id": device_id,
            "timestamp": timestamp,
            "client_modified_at": None,
            "web_cfi": web_cfi,
        },
        insert_values=payload,
        conflict_columns=(
            KOSyncProgress.user_id,
            KOSyncProgress.document,
        ),
        percentage_column=KOSyncProgress.percentage,
        clock_column=KOSyncProgress.timestamp,
        incoming_clock=timestamp,
        equal_accepts=equal_accepts,
        same_source_column=(
            KOSyncProgress.device_id if same_device_rewind else None
        ),
        incoming_source=device_id,
        session=ub.session,
    )


################################################################################
# API Endpoints
################################################################################

@kosync.route("/kosync")
def kosync_plugin_page():
    """
    Display the KOReader plugin download and installation page.

    This page provides:
        - Plugin download link
        - Installation instructions
        - Configuration guidance
        - Troubleshooting tips

    Returns:
        Rendered HTML page
    """
    return render_title_template(
        "kosync_plugin.html",
        title=_("KOReader Sync Plugin"),
        page="cwa-kosync",
        kosync_enabled=is_koreader_sync_enabled()
    )


@csrf.exempt
@kosync.route("/kosync/users/auth", methods=["GET"])
def auth_user():
    """
    Authenticate user endpoint (KOSync protocol).

    This endpoint verifies user credentials and is typically called once
    during KOReader sync setup to validate the connection.

    Returns:
        200: {"authorized": "OK"} if authentication succeeds
        401: {"error": 2001, "message": "Unauthorized"} if authentication fails
        429: too many different wrong passwords from this client for this
             account in the last minute (see authenticate_user)
    """
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked

    user = authenticate_user()
    if user:
        body = {"authorized": "OK",
                "capabilities": list(SERVER_CAPABILITIES),
                "share_place_gates": gates_enforced(user.id)}
        # A client that names itself learns its own Share my place setting
        # without needing a book (#2841). Read-only: an unknown device is not
        # registered here, and gets no field rather than a guessed one.
        if request.headers.get("X-CWNG-Device-ID"):
            from ...services import kosync_place
            device, _identified, _raw = kosync_place.request_device(user.id)
            if device is not None:
                body["share_place"] = bool(device.share_place)
        return create_sync_response(body)
    else:
        return create_sync_response({
            "error": ERROR_UNAUTHORIZED_USER,
            "message": "Unauthorized"
        }, 401)

@csrf.exempt
@kosync.route("/kosync/syncs/progress/<document>", methods=["GET"])
def get_progress(document: str):
    """
    Get reading progress for a document (KOSync protocol).

    Returns the latest progress for the specified document identifier,
    enriched with Calibre library metadata if the book is matched.

    Args:
        document: Document identifier (KOReader partial MD5 hash)

    Returns:
        200: Progress data with optional Calibre metadata
        400: Error response if validation fails
        401: Unauthorized if authentication fails

    Response format:
        {
            "document": "abc123...",
            "progress": "location string",
            "percentage": 0.4567,  # Decimal fraction (0.4567 = 45.67%)
            "device": "KOReader",
            "device_id": "device123",
            "timestamp": 1699564800,
            "observed_timestamp": 1699564700,  # Optional: shared place for an identified device
            "calibre_book_id": 42,  # Optional: if matched
            "calibre_book_title": "Book Title",  # Optional
            "calibre_book_format": "EPUB",  # Optional
            "calibre_checksum_version": "koreader"  # Optional
        }

    Note:
        Percentage is returned as decimal (0.4567 = 45.67%) as expected by KOReader.
        Internally stored as percentage (0-100) in database.
    """
    endpoint = "GET /kosync/syncs/progress/<document>"
    log.debug(endpoint)
    try:
        blocked = _require_kosync_enabled()
        if blocked:
            return blocked

        user = authenticate_user()
        if not user:
            raise KOSyncError(ERROR_UNAUTHORIZED_USER, "Unauthorized")

        if not is_valid_key_field(document):
            raise KOSyncError(ERROR_DOCUMENT_FIELD_MISSING, "Invalid document field")

        # A name from the document list stands for the book, not for a file on
        # a reader, so whoever asks with it wants the percentage.
        asked_for = document
        listed_book_id = _listed_book_id(document)
        if listed_book_id is not None:
            document = str(listed_book_id)

        # Create initial response with Calibre book information if available
        response_data, book_id, book_format, book_title, _ = enrich_response_with_book_info(
            {}, document
        )
        if not book_id:
            response_data, book_id = _book_for_numeric_document(response_data, document, user)

        # A client that did not advertise percentage-only support gets exactly
        # what it got before those rows existed: they are excluded from the
        # candidate set entirely, rather than returned with a null progress it
        # would report as a sync error.
        accepts_percentage = listed_book_id is not None or client_accepts_percentage_only()
        from ...services import kosync_place
        target, identified, raw_id = kosync_place.request_device(user.id)
        identified = identified and gates_enforced(user.id)
        position_digest = _position_digest(document, request.args.get("content_digest"))
        own_served = False
        # An exact XPointer for a percentage-only row, found before deciding
        # whether to withhold it (#2783): converted into the requesting
        # device's own file, it is a real locator, safe for any client.
        exact_place = None
        private = identified and not target.share_place
        if identified and book_id:
            own = kosync_place.own_position(target.id, book_id)
            progress_record = None if private else get_progress_record(user.id, document, book_id)
            if own is not None and own.progress_percent is not None and (
                    private or progress_record is None or report_wins(
                        kosync_place.position_report(own),
                        kosync_place.shared_report(progress_record))):
                progress_record = kosync_place.own_record(
                    target, own, raw_id, position_digest, named_as=document)
                own_served = True
            if progress_record is not None and is_percentage_only(progress_record) and not accepts_percentage:
                if not own_served:
                    exact_place = _exact_xpointer(user.id, book_id, progress_record, position_digest)
                if not exact_place:
                    return create_sync_response({POSITION_KINDS_AVAILABLE_FIELD: [POSITION_KIND_PERCENTAGE]})
        else:
            progress_record = get_progress_record(
                user.id, document, book_id,
                include_percentage_only=accepts_percentage,
            )
            if not accepts_percentage and book_id:
                # A client that names no kinds (JustRead, stock KOReader) still
                # gets the furthest place when it converts exactly; otherwise
                # it keeps the locator-only answer above (#1366).
                furthest = get_progress_record(user.id, document, book_id)
                if furthest is not None and is_percentage_only(furthest):
                    exact_place = _exact_xpointer(user.id, book_id, furthest, position_digest)
                    if exact_place:
                        progress_record = furthest

        if not progress_record:
            if private and book_id:
                miss = {}
            else:
                # A miss and a withheld position looked identical on the wire, which
                # is what sent @sroebert to our source to find the parameter (#1445).
                miss = _withheld_position_hint(
                    user.id, document, book_id, accepts_percentage, endpoint
                )
            miss.update(_places_not_shared_hint(user.id, book_id, target))
            return create_sync_response(miss)

        # KOReader expects percentage as a decimal fraction (0.9411 = 94.11%)
        # We store it as percentage (0-100), so convert back to decimal (0-1)
        percentage_decimal = progress_record.percentage / 100.0

        percentage_only = is_percentage_only(progress_record)
        # The sentinel is an internal marker, never a position — send null
        # so no client can mistake it for an xpointer.
        progress_value = None if percentage_only else progress_record.progress
        if percentage_only and book_id and not own_served:
            # The web reader's or Kobo's own place, when it can be expressed
            # exactly in the very file this device holds (#324); otherwise the
            # percentage.
            exact = exact_place or _exact_xpointer(user.id, book_id, progress_record, position_digest)
            if exact:
                progress_value, percentage_only = exact, False

        response_updates = {
            "document": asked_for,
            "progress": progress_value,
            "position_kind": (POSITION_KIND_PERCENTAGE if percentage_only
                              else POSITION_KIND_LOCATOR),
            "percentage": percentage_decimal,
            "device": progress_record.device,
            # Stored as naive UTC: read as local time, a server with TZ set
            # would serve every position hours in the future.
            "timestamp": int(_aware_datetime(progress_record.timestamp).timestamp())
        }
        if progress_record.device_id is not None:  # some apps fail on a null here
            response_updates["device_id"] = progress_record.device_id
        if identified and book_id and not own_served:
            observation = effective_observation_time(kosync_place.shared_report(progress_record))
            response_updates["observed_timestamp"] = int(observation.timestamp())

        response_data = {**response_data, **response_updates}
        if (book_id and POSITION_KIND_ANCHOR in _advertised_position_kinds()
                and not (own_served and percentage_only)):
            anchor = _anchor_for_record(user, book_id, progress_record)
            if anchor:
                response_data["anchor"] = anchor

        log.debug("%s response sent", endpoint)

        return create_sync_response(response_data)

    except KOSyncError as e:
        return handle_sync_error(e)
    except HTTPException:
        raise
    except SQLAlchemyError as e:
        log.error(f"get_progress: Database error: {str(e)}")
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Database error"))
    except Exception as e:
        log.error(f"get_progress: Unexpected error: {str(e)}")
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Internal server error"))


def _inventory_error(message, status_code=400, error="invalid_inventory"):
    return create_sync_response({"error": error, "message": message}, status_code)


def _validate_inventory_entry(entry):
    if not isinstance(entry, dict):
        raise ValueError("Every inventory entry must be an object")
    allowed = {"lpath", "checksum", "book_id", "size", "mtime"}
    if set(entry) - allowed:
        raise ValueError("Inventory entry contains unexpected fields")

    lpath = entry.get("lpath")
    checksum = entry.get("checksum")
    size = entry.get("size")
    mtime = entry.get("mtime")
    if not isinstance(lpath, str) or not lpath or len(lpath) > MAX_INVENTORY_PATH_LENGTH:
        raise ValueError("Invalid lpath")
    if lpath.startswith(("/", "\\")) or "\x00" in lpath:
        raise ValueError("lpath must be relative")
    if any(part in ("", ".", "..") for part in lpath.replace("\\", "/").split("/")):
        raise ValueError("lpath must be a normalized relative path")
    if not isinstance(checksum, str) or not _CHECKSUM_RE.fullmatch(checksum):
        raise ValueError("Invalid checksum")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size > 2**63 - 1:
        raise ValueError("Invalid size")
    if isinstance(mtime, bool) or not isinstance(mtime, int) or mtime < 0 or mtime > 2**63 - 1:
        raise ValueError("Invalid mtime")
    book_id = entry.get("book_id")
    if book_id is not None and (
            isinstance(book_id, bool) or not isinstance(book_id, int) or book_id <= 0):
        raise ValueError("Invalid book_id")

    return {
        "lpath": lpath,
        "checksum": checksum.lower(),
        "size": size,
        "mtime": mtime,
    }


def _inventory_book_ids(entries):
    """Resolve distinct checksums using the same history order as progress sync."""
    from ... import calibre_db
    from ...db import BookFormatChecksum, Books

    checksums = list(dict.fromkeys(entry["checksum"] for entry in entries))
    matches = {}
    session = getattr(calibre_db, "session", None)
    if not checksums or session is None:
        return matches
    for start in range(0, len(checksums), INVENTORY_CHECKSUM_BATCH):
        batch = checksums[start:start + INVENTORY_CHECKSUM_BATCH]
        rows = session.query(
            BookFormatChecksum.checksum, BookFormatChecksum.book
        ).join(Books, Books.id == BookFormatChecksum.book).filter(
            BookFormatChecksum.checksum.in_(batch)
        ).order_by(BookFormatChecksum.created.desc(), BookFormatChecksum.version.desc())
        try:
            for checksum, book_id in rows:
                matches.setdefault(checksum, book_id)
        except SQLAlchemyError:
            # Inventory also tracks sideloads. As in the single-file lookup,
            # an unavailable metadata DB must not discard the device report.
            log.warning("KOReader inventory checksum lookup failed", exc_info=True)
    return matches


@csrf.exempt
@kosync.route("/kosync/syncs/inventory", methods=["PUT"])
def update_inventory():
    """Record a complete device-library observation without inferring deletion."""
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked

    user = authenticate_user()
    if not user:
        return create_sync_response({
            "error": ERROR_UNAUTHORIZED_USER,
            "message": "Unauthorized",
        }, 401)

    if request.content_length is not None and request.content_length > MAX_INVENTORY_BYTES:
        return _inventory_error("Inventory payload is too large", 413, "inventory_too_large")
    try:
        data = request.get_json()
    except BadRequest:
        return _inventory_error("Malformed JSON")
    if not isinstance(data, dict):
        return _inventory_error("Inventory payload must be an object")

    has_free = "free_space" in data
    has_total = "total_space" in data
    if has_free != has_total:
        return _inventory_error("free_space and total_space must be reported together")
    if has_free:
        try:
            device_capabilities.validate_storage(
                data.get("free_space"), data.get("total_space"),
            )
        except device_capabilities.CapabilityValidationError as error:
            return _inventory_error(str(error))

    device_name = data.get("device")
    raw_device_id = data.get("device_id")
    entries = data.get("inventory")
    if (not is_valid_field(device_name) or len(device_name) > MAX_DEVICE_LENGTH
            or not is_valid_field(raw_device_id)
            or len(raw_device_id) > MAX_DEVICE_ID_LENGTH):
        return _inventory_error("Invalid device identity")
    if not isinstance(entries, list):
        return _inventory_error("inventory must be an array")
    if len(entries) > MAX_INVENTORY_ITEMS:
        return _inventory_error("Inventory contains too many entries", 413, "inventory_too_large")

    try:
        normalized = [_validate_inventory_entry(entry) for entry in entries]
    except ValueError as error:
        return _inventory_error(str(error))
    observations = {(entry["lpath"], entry["checksum"]) for entry in normalized}
    if len(observations) != len(normalized):
        return _inventory_error("Inventory contains duplicate observations")

    from ...services.device_registry import register_koreader_device_best_effort
    internal_device_id = register_koreader_device_best_effort(
        user_id=user.id,
        device_id=raw_device_id,
        device_name=device_name,
    )
    if internal_device_id is None:
        return _inventory_error(
            "Device identity could not be registered for this account",
            409,
            "device_identity_unavailable",
        )

    try:
        device = ub.session.query(ub.Device).filter_by(
            id=internal_device_id, user_id=user.id,
        ).one_or_none()
        if device is None:
            return _inventory_error(
                "Device identity could not be registered for this account",
                409,
                "device_identity_unavailable",
            )

        if not device.active:
            # A removed (soft-deleted) device keeps its identity, so the reader
            # still resolves to it. Say so instead of failing later with a 500.
            log.warning(
                "Inventory report refused: device %s of user %s was removed "
                "from the account, so it no longer syncs",
                device.public_id, user.id,
            )
            ub.session.rollback()
            return _inventory_error(
                "This device was removed from the account, so it no longer syncs",
                409,
                "device_inactive",
            )

        if has_free:
            device_capabilities.record_storage(
                session=ub.session, user_id=user.id, device_id=device.id,
                free_bytes=data["free_space"], total_bytes=data["total_space"],
            )

        now = datetime.now(timezone.utc)
        book_ids = _inventory_book_ids(normalized)
        matched_count = sum(entry["checksum"] in book_ids for entry in normalized)

        report = ub.DeviceInventoryReport(
            device_id=device.id,
            observed_at=now,
            item_count=len(normalized),
            matched_count=matched_count,
        )
        ub.session.add(report)
        ub.session.flush()

        if normalized:
            insert = sqlite_insert(ub.DeviceInventoryItem.__table__)
            upsert = insert.on_conflict_do_update(
                index_elements=["device_id", "lpath", "checksum"],
                set_={key: insert.excluded[key] for key in
                      ("book_id", "size", "mtime", "last_seen_at", "last_report_id")},
            )
            ub.session.execute(upsert, [
                dict(entry, device_id=device.id, book_id=book_ids.get(entry["checksum"]),
                     first_seen_at=now, last_seen_at=now, last_report_id=report.id)
                for entry in normalized
            ])

        ub.session.commit()
        return create_sync_response({
            "accepted": len(normalized),
            "matched": matched_count,
            "unmatched": len(normalized) - matched_count,
            "report_id": report.id,
            "device": device.public_id,
        })
    except device_capabilities.CapabilityValidationError as error:
        ub.session.rollback()
        return _inventory_error(str(error), 409, "device_inactive")
    except SQLAlchemyError:
        ub.session.rollback()
        log.error("Device inventory could not be stored", exc_info=True)
        return _inventory_error("Inventory could not be stored", 503, "inventory_unavailable")


def _delivery_error(message, status_code=400, error="invalid_delivery"):
    return create_sync_response({"error": error, "message": message}, status_code)


def _delivery_identity(data, allowed_fields):
    if not isinstance(data, dict):
        raise device_delivery.DeliveryValidationError("Delivery payload must be an object")
    if set(data) - set(allowed_fields):
        raise device_delivery.DeliveryValidationError(
            "Delivery payload contains unexpected fields"
        )
    device_name = data.get("device")
    raw_device_id = data.get("device_id")
    if (not is_valid_field(device_name) or len(device_name) > MAX_DEVICE_LENGTH
            or not is_valid_field(raw_device_id)
            or len(raw_device_id) > MAX_DEVICE_ID_LENGTH):
        raise device_delivery.DeliveryValidationError("Invalid device identity")
    return device_name, raw_device_id


DEVICE_IDENTITY_UNAVAILABLE = "Device identity could not be registered for this account"


def _registered_delivery_device(user, device_name, raw_device_id):
    from ...services.device_registry import register_koreader_device_best_effort
    internal_id = register_koreader_device_best_effort(
        user_id=user.id,
        device_id=raw_device_id,
        device_name=device_name,
    )
    if internal_id is None:
        raise device_delivery.DeliveryValidationError(DEVICE_IDENTITY_UNAVAILABLE)
    return internal_id


def _delivery_payload(row):
    return {
        "id": row.id,
        "book_id": row.book_id,
        "format": row.format,
        "filename": row.filename,
        "size": row.expected_size,
        "checksum": row.expected_checksum,
        "claim_token": row.claim_token,
        "claim_expires_at": (
            _aware_datetime(row.claim_expires_at).isoformat()
            if row.claim_expires_at else None
        ),
        "attempt": row.attempt_count,
        "download_path": f"/syncs/deliveries/{row.id}/download",
    }


def _aware_datetime(value):
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


@csrf.exempt
@kosync.route("/kosync/syncs/deliveries/claim", methods=["POST"])
def claim_delivery():
    """Lease the oldest wanted book to the authenticated registered device."""
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return _delivery_error("Unauthorized", 401, "unauthorized")
    if not getattr(user, "role_download", lambda: False)():
        return _delivery_error("Download permission is required", 403, "forbidden")
    if request.content_length is not None and request.content_length > MAX_DELIVERY_BYTES:
        return _delivery_error(
            "Delivery payload is too large", 413, "delivery_too_large",
        )
    try:
        data = request.get_json()
        device_name, raw_device_id = _delivery_identity(
            data, {"device", "device_id", "free_space", "total_space", "skip"},
        )
        device_capabilities.validate_storage(
            data.get("free_space"), data.get("total_space"),
        )
        internal_id = _registered_delivery_device(user, device_name, raw_device_id)
        device_capabilities.record_storage(
            session=ub.session, user_id=user.id, device_id=internal_id,
            free_bytes=data["free_space"], total_bytes=data["total_space"],
        )
        row = device_delivery.claim_next_delivery(
            session=ub.session,
            user_id=user.id,
            device_id=internal_id,
            available_bytes=data["free_space"],
            skip=data.get("skip"),
        )
        refusal = None
        if row is None:
            oversized = (
                ub.session.query(ub.DeviceBookDelivery)
                .join(ub.Device, ub.Device.id == ub.DeviceBookDelivery.device_id)
                .filter(
                    ub.DeviceBookDelivery.device_id == internal_id,
                    ub.DeviceBookDelivery.state == device_delivery.QUEUED,
                    ub.DeviceBookDelivery.expected_size > data["free_space"],
                    ub.Device.user_id == user.id,
                )
                .order_by(ub.DeviceBookDelivery.id)
                .first()
            )
            if oversized is not None:
                refusal = {
                    "reason": "insufficient_storage",
                    "required_bytes": oversized.expected_size,
                    "available_bytes": data["free_space"],
                }
        ub.session.commit()
        response = {"delivery": _delivery_payload(row) if row is not None else None}
        if refusal is not None:
            response["refusal"] = refusal
        return create_sync_response(response)
    except BadRequest:
        ub.session.rollback()
        return _delivery_error("Malformed JSON")
    except device_delivery.DeliveryValidationError as error:
        ub.session.rollback()
        message = str(error)
        if message == DEVICE_IDENTITY_UNAVAILABLE:
            return _delivery_error(message, 409, "device_identity_unavailable")
        return _delivery_error(message)
    except device_capabilities.CapabilityValidationError as error:
        ub.session.rollback()
        return _delivery_error(str(error))
    except SQLAlchemyError:
        ub.session.rollback()
        log.error("Device delivery claim could not be stored", exc_info=True)
        return _delivery_error("Delivery queue is unavailable", 503, "delivery_unavailable")


@csrf.exempt
@kosync.route("/kosync/syncs/deliveries/refuse", methods=["PUT"])
def refuse_device_delivery():
    """Release a lease after the final device-side disk preflight loses."""
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return _delivery_error("Unauthorized", 401, "unauthorized")
    try:
        data = request.get_json()
        device_name, raw_device_id = _delivery_identity(data, {
            "device", "device_id", "delivery_id", "claim_token", "reason",
            "free_space", "total_space",
        })
        device_capabilities.validate_storage(data.get("free_space"), data.get("total_space"))
        internal_id = _registered_delivery_device(user, device_name, raw_device_id)
        device_capabilities.record_storage(
            session=ub.session, user_id=user.id, device_id=internal_id,
            free_bytes=data["free_space"], total_bytes=data["total_space"],
        )
        row = device_delivery.refuse_delivery(
            session=ub.session, user_id=user.id, device_id=internal_id,
            delivery_id=data.get("delivery_id"), claim_token=data.get("claim_token"),
            reason=data.get("reason"), available_bytes=data.get("free_space"),
        )
        ub.session.commit()
        return create_sync_response({"requeued": True, "delivery_id": row.id})
    except BadRequest:
        ub.session.rollback()
        return _delivery_error("Malformed JSON")
    except (device_delivery.DeliveryValidationError,
            device_capabilities.CapabilityValidationError) as error:
        ub.session.rollback()
        return _delivery_error(str(error), 409, "invalid_delivery_claim")
    except SQLAlchemyError:
        ub.session.rollback()
        return _delivery_error("Delivery queue is unavailable", 503, "delivery_unavailable")


def _capability_identity(data, extra=()):
    return _delivery_identity(data, {"device", "device_id", *extra})


def _deletion_payload(row):
    return {
        "id": row.id, "book_id": row.book_id, "lpath": row.lpath,
        "checksum": row.checksum, "claim_token": row.claim_token,
    }


@csrf.exempt
@kosync.route("/kosync/syncs/deletions/claim", methods=["POST"])
def claim_device_deletion():
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return _delivery_error("Unauthorized", 401, "unauthorized")
    try:
        data = request.get_json()
        device_name, raw_device_id = _capability_identity(data)
        internal_id = _registered_delivery_device(user, device_name, raw_device_id)
        row = device_capabilities.claim_next_deletion(
            session=ub.session, user_id=user.id, device_id=internal_id,
        )
        ub.session.commit()
        return create_sync_response({
            "deletion": _deletion_payload(row) if row is not None else None,
        })
    except (BadRequest, device_delivery.DeliveryValidationError) as error:
        ub.session.rollback()
        message = str(error)
        if message == DEVICE_IDENTITY_UNAVAILABLE:
            # Same contract as the delivery claim: the request was well formed.
            return _delivery_error(message, 409, "device_identity_unavailable")
        return _delivery_error(message)


@csrf.exempt
@kosync.route("/kosync/syncs/deletions/complete", methods=["PUT"])
def complete_device_deletion():
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return _delivery_error("Unauthorized", 401, "unauthorized")
    try:
        data = request.get_json()
        device_name, raw_device_id = _capability_identity(data, {
            "deletion_id", "claim_token", "deleted", "failure_reason",
        })
        internal_id = _registered_delivery_device(user, device_name, raw_device_id)
        row = device_capabilities.complete_deletion(
            session=ub.session, user_id=user.id, device_id=internal_id,
            deletion_id=data.get("deletion_id"), claim_token=data.get("claim_token"),
            deleted=data.get("deleted"), failure_reason=data.get("failure_reason"),
        )
        ub.session.commit()
        return create_sync_response({"completed": True, "deletion_id": row.id})
    except BadRequest:
        ub.session.rollback()
        return _delivery_error("Malformed JSON")
    except (device_delivery.DeliveryValidationError,
            device_capabilities.CapabilityValidationError) as error:
        ub.session.rollback()
        return _delivery_error(str(error), 409, "invalid_deletion_claim")


@csrf.exempt
@kosync.route("/kosync/syncs/collections", methods=["POST"])
def get_device_collections():
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return _delivery_error("Unauthorized", 401, "unauthorized")
    try:
        data = request.get_json()
        device_name, raw_device_id = _capability_identity(data)
        internal_id = _registered_delivery_device(user, device_name, raw_device_id)
        snapshot = device_capabilities.collection_snapshot(
            session=ub.session, user_id=user.id, device_id=internal_id,
        )
        ub.session.commit()
        return create_sync_response(snapshot)
    except (BadRequest, device_delivery.DeliveryValidationError,
            device_capabilities.CapabilityValidationError) as error:
        ub.session.rollback()
        return _delivery_error(str(error), 409, "collections_unavailable")


@csrf.exempt
@kosync.route("/kosync/syncs/collections/complete", methods=["PUT"])
def complete_device_collections():
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return _delivery_error("Unauthorized", 401, "unauthorized")
    try:
        data = request.get_json()
        device_name, raw_device_id = _capability_identity(data, {"revision"})
        internal_id = _registered_delivery_device(user, device_name, raw_device_id)
        row = device_capabilities.acknowledge_collections(
            session=ub.session, user_id=user.id, device_id=internal_id,
            revision=data.get("revision"),
        )
        ub.session.commit()
        return create_sync_response({"completed": True, "revision": row.revision})
    except (BadRequest, device_delivery.DeliveryValidationError,
            device_capabilities.CapabilityValidationError) as error:
        ub.session.rollback()
        return _delivery_error(str(error), 409, "invalid_collection_revision")


@csrf.exempt
@kosync.route("/kosync/syncs/deliveries/complete", methods=["PUT"])
def complete_device_delivery():
    """Acknowledge an installed file; repeating an acknowledgement is safe."""
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return _delivery_error("Unauthorized", 401, "unauthorized")
    if request.content_length is not None and request.content_length > MAX_DELIVERY_BYTES:
        return _delivery_error(
            "Delivery payload is too large", 413, "delivery_too_large",
        )
    try:
        data = request.get_json()
        device_name, raw_device_id = _delivery_identity(data, {
            "device", "device_id", "delivery_id", "claim_token",
            "lpath", "checksum", "size", "mtime",
        })
        delivery_id = data.get("delivery_id")
        if isinstance(delivery_id, bool) or not isinstance(delivery_id, int) or delivery_id <= 0:
            raise device_delivery.DeliveryValidationError("Invalid delivery id")
        token = data.get("claim_token")
        if not isinstance(token, str) or not token or len(token) > 96:
            raise device_delivery.DeliveryValidationError("Invalid delivery token")
        internal_id = _registered_delivery_device(user, device_name, raw_device_id)
        row = device_delivery.complete_delivery(
            session=ub.session,
            user_id=user.id,
            device_id=internal_id,
            delivery_id=delivery_id,
            claim_token=token,
            lpath=data.get("lpath"),
            checksum=data.get("checksum"),
            size=data.get("size"),
            mtime=data.get("mtime"),
        )
        ub.session.commit()
        return create_sync_response({"completed": True, "delivery_id": row.id})
    except BadRequest:
        ub.session.rollback()
        return _delivery_error("Malformed JSON")
    except device_delivery.DeliveryValidationError as error:
        ub.session.rollback()
        # A well-shaped completion with the wrong owner/token is a claim
        # conflict; malformed fields remain a 400 and never become a 500.
        message = str(error)
        if message in (
                "Delivery claim is not valid for this device",
                "Delivery is not currently claimed"):
            return _delivery_error(message, 409, "invalid_delivery_claim")
        return _delivery_error(message)
    except SQLAlchemyError:
        ub.session.rollback()
        log.error("Device delivery completion could not be stored", exc_info=True)
        return _delivery_error("Delivery queue is unavailable", 503, "delivery_unavailable")


def _delivery_file_unavailable(row, message):
    row.state = device_delivery.FAILED
    row.failure_reason = message
    row.claim_expires_at = None
    ub.session.commit()
    return _delivery_error(message, 410, "delivery_file_unavailable")


@csrf.exempt
@kosync.route("/kosync/syncs/deliveries/<int:delivery_id>/download", methods=["GET"])
def download_device_delivery(delivery_id):
    """Stream only the exact format leased to this authenticated device."""
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return _delivery_error("Unauthorized", 401, "unauthorized")
    if not getattr(user, "role_download", lambda: False)():
        return _delivery_error("Download permission is required", 403, "forbidden")

    raw_device_id = request.headers.get("X-CWNG-Device-ID")
    device_name = request.headers.get("X-CWNG-Device-Name") or "KOReader"
    claim_token = request.headers.get("X-CWNG-Claim-Token")
    try:
        _delivery_identity(
            {"device": device_name, "device_id": raw_device_id},
            {"device", "device_id"},
        )
        internal_id = _registered_delivery_device(user, device_name, raw_device_id)
        row = device_delivery.get_delivery_for_download(
            session=ub.session,
            user_id=user.id,
            device_id=internal_id,
            delivery_id=delivery_id,
            claim_token=claim_token,
        )
        if row is None:
            return _delivery_error(
                "Delivery claim is not valid for this device",
                409,
                "invalid_delivery_claim",
            )

        from ... import calibre_db
        # A claim can outlive library membership or content restrictions. Recheck
        # the header-authenticated user at the last point before bytes leave; an
        # unqualified lookup would filter against flask-login's anonymous user.
        book = calibre_db.get_filtered_book(
            row.book_id,
            allow_show_archived=True,
            allow_show_hidden=True,
            user=user,
        )
        if book is None:
            return _delivery_file_unavailable(
                row, "Delivery is no longer available",
            )
        data = (
            calibre_db.get_book_format(row.book_id, row.format)
            if row.format else None
        )
        if data is None:
            return _delivery_file_unavailable(
                row, f"{row.format or 'Requested'} format is no longer available",
            )

        library_filename = data.name + "." + row.format.lower()
        if bool(getattr(config, "config_use_google_drive", False)):
            from ... import gdriveutils as gd
            remote = gd.getFileFromEbooksFolder(book.path, library_filename)
            if remote is None:
                return _delivery_file_unavailable(
                    row, f"{row.format} file is no longer available",
                )
            headers = {
                "Content-Disposition": (
                    "attachment; filename*=UTF-8''" + quote(row.filename)
                ),
                "Content-Type": "application/octet-stream",
            }
            response = gd.do_gdrive_download(remote, headers)
            file_size = remote.metadata.get("fileSize")
            if file_size is not None:
                row.expected_size = int(file_size)
            ub.session.commit()
            return response

        library_root = os.path.realpath(config.get_book_path())
        directory = os.path.realpath(os.path.join(library_root, book.path))
        try:
            inside_library = os.path.commonpath((library_root, directory)) == library_root
        except ValueError:
            inside_library = False
        path = os.path.join(directory, library_filename)
        if not inside_library or not os.path.isfile(path):
            return _delivery_file_unavailable(
                row, f"{row.format} file is no longer available",
            )

        from ...services import koreader_copy
        copy = koreader_copy.prepare(
            calibre_db, book, row.format, path, user_id=user.id, device_id=internal_id,
            library_root=library_root,
            embed=bool(getattr(config, "config_embed_metadata", False)),
        )
        row.expected_size = copy.size
        if copy.checksum:
            row.expected_checksum = copy.checksum
        ub.session.commit()
        if copy.temporary:
            # Progress from this copy has to find its book, as from the library's file.
            from ..checksums import calculate_and_store_checksum
            calculate_and_store_checksum(book.id, row.format, copy.path,
                                         filename_for_matching=row.filename)

        return koreader_copy.send(copy, row.filename)
    except device_delivery.DeliveryValidationError as error:
        ub.session.rollback()
        return _delivery_error(str(error), 409, "invalid_delivery_claim")
    except SQLAlchemyError:
        ub.session.rollback()
        log.error("Device delivery download lookup failed", exc_info=True)
        return _delivery_error("Delivery queue is unavailable", 503, "delivery_unavailable")


def _is_ascii_book_id(document: str) -> bool:
    """True if ``document`` is a plain ASCII-decimal Calibre book id.

    ``str.isdecimal()`` also accepts non-ASCII digit scripts (e.g. Arabic-Indic)
    that ``int()`` folds onto the same value, which would let two distinct
    ``document`` strings alias the same book id. Requiring ASCII digits keeps the
    parse unambiguous. The length cap keeps an all-digit KOReader checksum from
    overflowing SQLite's 64-bit INTEGER in the ``in_()`` lookup.
    """
    return document.isascii() and document.isdecimal() and len(document) <= 18


_ASCII_LOWER = {codepoint: codepoint + 32 for codepoint in range(ord("A"), ord("Z") + 1)}


def _nocase_key(identifier_type: str) -> str:
    """
    Fold an identifier type to its export key, folding ASCII A-Z and nothing else.

    The invariant this has to hold is that two identifier types which can
    coexist on one book never collide on the same key, or the export silently
    drops a value. Calibre's ``identifiers`` table is ``UNIQUE(book, type)``
    under SQLite's NOCASE collation, which folds ASCII A-Z only, so folding the
    same range is enough: any two types sharing a key are NOCASE-equal, and
    NOCASE-equal types cannot both exist on a book.

    Python's ``str.lower()`` is not enough. It also folds non-ASCII: U+212A
    KELVIN SIGN lowercases to ASCII ``"k"``. A book can legally carry both that
    code point and ASCII ``"k"`` as separate types, and ``str.lower()`` would
    collapse them onto one key and drop a value, with no ``ORDER BY`` deciding
    which survives.

    This is finer than NOCASE at embedded NUL, where SQLite compares only up to
    the NUL. That is the safe direction: it distinguishes types the database
    already refuses to store side by side, so it can never merge two rows.
    """
    return identifier_type.translate(_ASCII_LOWER)


def visible_book_details(user, book_ids):
    """``{book_id: {"title", "authors", "identifiers"}}`` of those books ``user`` may see.

    Author names are as stored, with Calibre's "|" for a comma. Raises when the
    user's visibility filter can't be built.
    """
    from ... import calibre_db
    from ...db import Authors, books_authors_link, Books, Identifiers
    from ...duplicates import get_common_filters

    calibre_books = {}
    if book_ids:
        # SECURITY: constrain to books THIS user is allowed to see. The
        # `document` value is attacker-controlled (update_progress stores any
        # non-empty key verbatim), so without the per-user visibility filter
        # a restricted account could seed ids 1..N and enumerate the title +
        # authors of books hidden from it by denied tags, hidden-book, the
        # restricted custom column, a language filter, or personal-library
        # membership. get_common_filters delegates to CalibreDB's canonical
        # policy with this explicit user because current_user is not populated
        # on the Basic-auth path. strict=True makes it FAIL CLOSED — if the filter
        # can't be built we want the enclosing except to return an error,
        # never a silently-unrestricted dump.
        visibility_filter = get_common_filters(user_id=user.id, strict=True)

        # Chunk the id lookup so a user with a very large library (or one who
        # has seeded many numeric progress rows) can't blow past the SQLite
        # host's bound-parameter limit and 500 the export.
        # Books.identifiers contributes three bound values for its reserved
        # prefix predicate; leave room for them under this lane's 500-bind
        # ceiling while retaining the same bounded-query behaviour.
        _CHUNK = 497
        for start in range(0, len(book_ids), _CHUNK):
            chunk = book_ids[start:start + _CHUNK]
            calibre_query = (
                calibre_db.session.query(Books.id, Books.title, Authors.name)
                .select_from(Books)
                .outerjoin(books_authors_link, Books.id == books_authors_link.c.book)
                .outerjoin(Authors, Authors.id == books_authors_link.c.author)
                .filter(Books.id.in_(chunk))
                .filter(visibility_filter)
                .order_by(Books.id, Authors.sort)
                .all()
            )
            matched_ids = set()
            for book_id, title, author_name in calibre_query:
                matched_ids.add(book_id)
                entry = calibre_books.setdefault(
                    book_id, {"title": title, "authors": [], "identifiers": {}}
                )
                # Names are accumulated as stored and un-escaped on the way
                # out, so two rows the library keeps apart stay apart here.
                if author_name and author_name not in entry["authors"]:
                    entry["authors"].append(author_name)

            # SECURITY: visibility_filter is not needed since matched_ids
            # contains already visibility filtered entries only
            if matched_ids:
                identifier_rows = (
                    calibre_db.session.query(
                        Identifiers.book, Identifiers.type, Identifiers.val
                    )
                    .select_from(Books)
                    .join(Books.identifiers)
                    .filter(Books.id.in_(matched_ids))
                    .all()
                )
                for book_id, identifier_type, identifier_value in identifier_rows:
                    if identifier_type and identifier_value:
                        calibre_books[book_id]["identifiers"][
                            _nocase_key(identifier_type)
                        ] = identifier_value
    return calibre_books


@csrf.exempt
@kosync.route("/kosync/export", methods=["GET"])
def export_progress():
    """
    Export all the authenticated user's reading progress as JSON,
    plus book title, authors and identifiers.

    Not part of the KOReader protocol, it's meant to be a bulk read-only export
    to feed data into other services.
    Auth is handled as other KOSync endpoints: HTTP Basic, app passwords supported.

    Because this is not part of the protocol, percentage is exported as stored
    (0-100) instead of the 0-1 decimal that KOReader expects.

    Entry format:
        {
            "calibre_book_id": 42,  # Calibre book id
            "created_at": "...",    # From Kobo bookmark (reading started), may be null
            "last_modified": "...", # From the kosync progress timestamp
            "percentage": 45.67,
            "title": "...",
            "authors": [...],       # [] for books without authors
            "identifiers": {...},   # {type: value} map, {} when none found
        }

    Author names are handed out in display form, with Calibre's escaped "|"
    turned back into the comma it stands for. Identifier values are verbatim;
    their type keys are ASCII-lowercased, which keeps two types the library
    stores separately from collapsing onto one key.

    Timestamps are UTC, ISO 8601 with explicit offset. Rows that don't resolve
    to a Calibre library book (checksum-keyed records that never converged after
    #633, or books since deleted) carry no identifiable metadata and are
    omitted from the export.

    Returns:
        200: JSON array of progress entries
        400: Database or internal error (via handle_sync_error)
        401: Unauthorized if authentication fails
        503: KOReader sync disabled
    """
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked

    user = authenticate_user()
    if not user:
        return create_sync_response(
            {"error": ERROR_UNAUTHORIZED_USER, "message": "Unauthorized"}, 401
        )

    try:
        progress_rows = (
            ub.session.query(
                KOSyncProgress.document,
                KOSyncProgress.percentage,
                KOSyncProgress.timestamp,
                func.min(ub.KoboBookmark.created_at).label("created_at"),
            )
            .select_from(KOSyncProgress)
            .outerjoin(
                ub.KoboReadingState,
                (ub.KoboReadingState.user_id == KOSyncProgress.user_id)
                & (
                    cast(ub.KoboReadingState.book_id, String) == KOSyncProgress.document
                ),
            )
            .outerjoin(
                ub.KoboBookmark,
                ub.KoboBookmark.kobo_reading_state_id == ub.KoboReadingState.id,
            )
            .filter(KOSyncProgress.user_id == user.id)
            .group_by(KOSyncProgress.id)
            .order_by(KOSyncProgress.timestamp)
            .all()
        )
        if not progress_rows:
            return jsonify([])

        # Documents are book ids only after #633
        # older records still carry raw file checksums, which can't be looked up in Calibre.
        # The length cap keeps an all-digit checksum (rare but possible in hex)
        # from overflowing SQLite's 64-bit INTEGER in the in_() lookup.
        # Dedup up-front: a user can accumulate many progress rows for the same
        # id, and duplicate binds needlessly widen the IN() below.
        book_ids = sorted({
            int(row.document)
            for row in progress_rows
            if _is_ascii_book_id(row.document)
        })

        calibre_books = visible_book_details(user, book_ids)

        def utc_isoformat(value):
            return value.replace(tzinfo=timezone.utc).isoformat() if value else None

        result = []
        for row in progress_rows:
            book_id = int(row.document) if _is_ascii_book_id(row.document) else None
            book = calibre_books.get(book_id)
            if book is None:
                # Skips books not found in Calibre, either deleted or still with checksum.
                # In any case, they won't be identifiable to ingesting service so it's no use to export them.
                continue

            result.append(
                {
                    "calibre_book_id": book_id,
                    "created_at": utc_isoformat(row.created_at),
                    "last_modified": utc_isoformat(row.timestamp),
                    "percentage": row.percentage,
                    # Calibre escapes a comma inside a single author name as
                    # "|", so "William H. Keith, Jr." is stored as
                    # "William H. Keith| Jr.". Every other serializing path
                    # un-escapes it before handing the name out (#730/#732);
                    # this export predates that sweep, and a raw "|" defeats the
                    # author matching an ingesting service does.
                    "authors": [name.replace("|", ",") for name in book["authors"]],
                    "title": book["title"],
                    "identifiers": book["identifiers"],
                }
            )

        return jsonify(result)

    except HTTPException:
        raise
    except SQLAlchemyError as e:
        log.error("export_progress: database error: %s", e)
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Database error"))
    except Exception as e:
        log.error("export_progress: unexpected error: %s", e)
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Internal server error"))


def _removed_progress_device(user_id, device_public_id):
    log.warning(
        "Progress report refused: device %s of user %s was removed "
        "from the account, so it no longer syncs",
        device_public_id, user_id,
    )
    ub.session.rollback()
    return jsonify({
        "error": "device_inactive",
        "message": "This device was removed from the account, so it no longer syncs",
    }), 409


@csrf.exempt
@kosync.route("/kosync/syncs/progress", methods=["PUT"])
def update_progress():
    """
    Update reading progress for a document (KOSync protocol).

    This endpoint receives progress updates from KOReader devices and:
        1. Validates and stores the sync data in kosync_progress table
        2. Attempts to match the document to a Calibre library book
        3. Updates ReadBook status if a match is found

    The commit strategy ensures sync data is always persisted, even if
    ReadBook updates fail (preventing sync data loss).

    Request body:
        {
            "document": "abc123...",  # Required: Document identifier
            "progress": "location",   # Required: Current reading position
            "percentage": 0.4567,     # Required: Progress as decimal (0-1)
            "device": "KOReader",     # Required: Device name
            "device_id": "device123"  # Optional: Device identifier
        }

    Returns:
        200: Success with document and timestamp
        400: Validation error
        401: Unauthorized
        409: Device was removed from the account
        500: Internal error

    Response format:
        {
            "document": "abc123...",
            "timestamp": 1699564800,
            "calibre_book_id": 42,  # Optional: if matched
            "calibre_book_title": "Book Title",  # Optional
            "calibre_book_format": "EPUB",  # Optional
            "calibre_checksum_version": "koreader"  # Optional
        }

    Note:
        Percentage is converted from decimal (0.9411 = 94.11%) to percentage (94.11).
    """
    data = request.get_json()
    endpoint = "PUT /kosync/syncs/progress/<document>"
    log.debug(endpoint)
    try:
        blocked = _require_kosync_enabled()
        if blocked:
            return blocked

        user = authenticate_user()
        if not user:
            raise KOSyncError(ERROR_UNAUTHORIZED_USER, "Unauthorized")

        if not data:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid request data")

        # Extract and validate required fields
        document = data.get("document")
        if not is_valid_key_field(document):
            raise KOSyncError(ERROR_DOCUMENT_FIELD_MISSING, "Invalid document field")

        progress = data.get("progress")
        percentage = data.get("percentage")
        device = data.get("device")
        device_id = data.get("device_id")

        # A client with no engine locator (``services/text_anchor``) reports
        # ``position_kind: "percentage"`` and leaves ``progress`` out, which
        # KOSync otherwise requires; it may name its place by words instead.
        position_kind = data.get("position_kind")
        if position_kind not in (None, POSITION_KIND_LOCATOR, POSITION_KIND_PERCENTAGE):
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid position_kind field")
        percentage_push = position_kind == POSITION_KIND_PERCENTAGE
        anchor = None
        if percentage_push:
            if progress not in (None, ""):
                raise KOSyncError(ERROR_INVALID_FIELDS,
                                  "progress must be omitted for a percentage position")
            if data.get("anchor") is not None:
                from ...services import text_anchor
                anchor = text_anchor.parse_anchor(data.get("anchor"))
                if anchor is None:
                    raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid anchor field")
        elif data.get("anchor") is not None:
            raise KOSyncError(ERROR_INVALID_FIELDS,
                              "anchor requires position_kind percentage")

        # Validate required fields
        if (not percentage_push and not progress) or percentage is None or not device:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Missing required fields")

        # Validate field lengths
        if not percentage_push and (
                not is_valid_field(progress) or len(progress) > MAX_PROGRESS_LENGTH):
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid progress field")
        # `progress` is client-controlled, and PERCENTAGE_ONLY_LOCATOR is the
        # only value whose meaning is decided by the server rather than the
        # engine: is_percentage_only() classifies a row purely by equality with
        # it. A client that pushed it — by accident or otherwise — would have
        # its row served to capable clients as `progress: null`, withheld from
        # every older plugin, and skipped by bulk pull, all while looking like
        # an ordinary locator push. Reserving the value at the one boundary
        # that accepts locators keeps the classification unambiguous.
        if progress == PERCENTAGE_ONLY_LOCATOR:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid progress field")
        if not is_valid_field(device) or len(device) > MAX_DEVICE_LENGTH:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid device field")
        if device_id and len(device_id) > MAX_DEVICE_ID_LENGTH:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid device_id field")

        # KOReader sends percentage as a decimal fraction (0.9411 = 94.11%)
        # Convert to actual percentage (0-100 range)
        try:
            if isinstance(percentage, bool):
                raise ValueError("not a number")
            percentage_float = float(percentage)
            if not math.isfinite(percentage_float):
                raise ValueError("not a finite number")
            if percentage_float <= 1.0:
                percentage_float *= 100.0
            if percentage_float < 0 or percentage_float > 100:
                raise ValueError("Percentage out of range")
        except (ValueError, TypeError) as e:
            raise KOSyncError(ERROR_INVALID_FIELDS, f"Invalid percentage value: {e}")

        # Resolve the reader before book matching or any progress/journal writes.
        # A removed identity stays removed until the account owner restores it.
        from ...services import kosync_place
        target, identified, raw_id = kosync_place.request_device(user.id, data, observe=True)
        if target is not None and not target.active:
            return _removed_progress_device(user.id, target.public_id)

        timestamp = datetime.now(timezone.utc)
        received_at = timestamp
        reported_document = document

        response_data = {
            "document": document,
            "timestamp": int(timestamp.timestamp())
        }

        # Enrich response with Calibre book information if available
        response_data, book_id, book_format, book_title, _ = enrich_response_with_book_info(
            response_data, document
        )
        if not book_id:
            response_data, book_id = _book_for_numeric_document(response_data, document, user)

        # What is stored, and what the device journal records. A percentage
        # push stores the sentinel unless its anchor places it in the library
        # EPUB, in which case it stores that XPointer -- a locator into the
        # library file, journalled under that file's digest exactly as a
        # KOReader holding it would report, so every reader that already
        # consumes such a report lands on the same words.
        stored_progress, journal_progress = progress, progress
        journal_document = _position_digest(document, data.get("content_digest"))
        named_as = document if journal_document != document and not percentage_push else None
        if percentage_push:
            stored_progress, journal_progress = PERCENTAGE_ONLY_LOCATOR, None
            if anchor and book_id:
                located = _locate_anchor(user, book_id, anchor, percentage_float)
                if located:
                    stored_progress, journal_document, placed_percent = located
                    journal_progress = stored_progress
                    # Who is furthest is decided on one scale: where these
                    # words are in the library EPUB, not each client's own
                    # count. Finished stays the client's call both ways: the
                    # conversion neither finishes a book the client has not
                    # (back matter makes the last words < 100%) nor unfinishes
                    # one it has.
                    if percentage_float < FINISHED_PERCENT_THRESHOLD:
                        placed_percent = min(placed_percent,
                                             math.nextafter(FINISHED_PERCENT_THRESHOLD, 0.0))
                    else:
                        placed_percent = max(placed_percent, percentage_float)
                    percentage_float = placed_percent

        internal_device_id = target.id if target is not None else None
        # Unmatched documents cannot have a book journal. They and failed or
        # capped registrations retain the legacy shared path.
        gated = gates_enforced(user.id) and identified and bool(book_id)
        converted_span = (None, None)
        if gated and target.share_place:
            from ...services import kobo_first_offer
            from ...services.kobo_place_gate import koreader_span

            # Span conversion yields while reading the book files. Finish it
            # before writing through the session shared by request greenlets.
            # Clock arbitration below still decides which report is saved.
            device_public_id = target.public_id
            try:
                converted_span = koreader_span(
                    book_id, journal_document, journal_progress, wait=SPAN_WAIT_SECONDS)
            except TimeoutError:
                kobo_first_offer.finish_later(user.id, book_id)
            except Exception:
                log.warning("Could not convert KOReader place for book %s", book_id, exc_info=True)
            # A device can be removed or switch sharing off during the read.
            target = ub.session.get(ub.Device, internal_device_id, populate_existing=True)
            if target is None or not target.active:
                return _removed_progress_device(user.id, device_public_id)

        private = gated and not target.share_place
        canonical_document = str(book_id or document)
        proposed_percentage = percentage_float
        shared_accepted = False
        if gated:
            user_id = user.id
            device_id = raw_id
            device = request.headers.get("X-CWNG-Device-Name") or device
            report = Report(kosync_place.client_clock(data.get("timestamp"), received_at), received_at)
            journal_accepted = kosync_place.journal(
                target.id, book_id, journal_document,
                journal_progress, proposed_percentage, report, named_as=named_as)
            if not private:
                current = get_progress_record(user.id, document, book_id)
                # Converge a legacy checksum key before judging the report.
                if current is not None and current.document != canonical_document:
                    kosync_place.latest_write(
                        KOSyncProgress, dict(user_id=user.id, document=canonical_document),
                        dict(progress=current.progress, percentage=current.percentage,
                             device=current.device, device_id=current.device_id,
                             timestamp=current.timestamp,
                             client_modified_at=current.client_modified_at,
                             web_cfi=current.web_cfi),
                        client_column="client_modified_at", server_column="timestamp",
                        candidate=kosync_place.shared_report(current))
                shared_accepted = kosync_place.latest_write(
                    KOSyncProgress, dict(user_id=user.id, document=canonical_document),
                    dict(progress=stored_progress, percentage=proposed_percentage,
                         device=device, device_id=device_id, timestamp=received_at,
                         web_cfi=None,
                         client_modified_at=report.client_at),
                    client_column="client_modified_at", server_column="timestamp", candidate=report)
                if shared_accepted:
                    # Retaining an older furthest checksum row would resurrect
                    # it on the next legacy GET after a checked backward move.
                    keys = set(get_book_checksums(book_id)) | {reported_document}
                    keys.discard(canonical_document)
                    ub.session.query(KOSyncProgress).filter(
                        KOSyncProgress.user_id == user.id,
                        KOSyncProgress.document.in_(keys),
                    ).delete(synchronize_session=False)
                    # Keep the derived graph in the accepted shared write's
                    # transaction. A later report must not commit its carrier
                    # and then have this report overwrite its Kobo mirror.
                    try:
                        with ub.begin_contained_nested(ub.session):
                            update_book_read_status(user, book_id, proposed_percentage,
                                                    shared_accepted=True,
                                                    client_at=report.client_at,
                                                    report_received_at=report.server_at,
                                                    converted_koreader_span=converted_span)
                    except Exception:
                        log.warning("Could not mirror accepted shared place for book %s",
                                    book_id, exc_info=True)
            try:
                ub.session.commit()
            except SQLAlchemyError as e:
                ub.session.rollback()
                log.error(
                    "Failed to commit kosync_progress for user=%s document=%s: %s",
                    user_id, canonical_document, e,
                )
                raise KOSyncError(ERROR_INTERNAL, "Failed to save sync progress")
            survived = (kosync_place.own_position(target.id, book_id) if private else
                        ub.session.query(KOSyncProgress).filter_by(
                            user_id=user.id, document=canonical_document).first())
            timestamp = survived.server_modified_at if private else survived.timestamp
            percentage_float = survived.progress_percent if private else survived.percentage
            response_data["timestamp"] = int(kosync_place.utc(timestamp).timestamp())
            push_accepted = journal_accepted if private else shared_accepted
        else:
            # #633 legacy convergence remains a key-resolution read, not an
            # acceptance decision. Seed the canonical key through the same SQL
            # primitive so an already-existing canonical row can only move forward.
            # Legacy checksum rows are retained for compatibility; all current
            # writers target the unique canonical key from this point onward.
            progress_record = get_progress_record(user.id, document, book_id)
            if (progress_record is not None
                    and str(progress_record.document) != canonical_document):
                _conditional_kosync_progress(
                    user_id=user.id,
                    document=canonical_document,
                    progress=progress_record.progress,
                    percentage=progress_record.percentage,
                    device=progress_record.device,
                    device_id=progress_record.device_id,
                    timestamp=progress_record.timestamp,
                    web_cfi=progress_record.web_cfi,
                    equal_accepts=(
                        progress_record.progress != PERCENTAGE_ONLY_LOCATOR
                    ),
                )

            proposed_percentage = percentage_float
            outcome = _conditional_kosync_progress(
                user_id=user.id,
                document=canonical_document,
                progress=stored_progress,
                percentage=percentage_float,
                device=device,
                device_id=device_id,
                timestamp=timestamp,
                # An unplaced percentage at the same percentage as another
                # device's exact locator must not replace it with less.
                equal_accepts=stored_progress != PERCENTAGE_ONLY_LOCATOR,
                same_device_rewind=True,
            )
            if not outcome.accepted:
                log.info(
                    "Preserved furthest kosync progress: user=%s, document=%s, "
                    "incoming=%.2f%%, accepted=%.2f%%, incoming_device_id=%r",
                    user.id, canonical_document, proposed_percentage,
                    outcome.percentage, device_id,
                )
            percentage_float = outcome.percentage
            timestamp = _aware_datetime(outcome.clock) or timestamp
            document = canonical_document
            response_data["timestamp"] = int(timestamp.timestamp())
            push_accepted = outcome.accepted

            # CRITICAL: Always commit kosync_progress first before attempting ReadBook updates
            # This ensures sync location is persisted even if ReadBook update fails
            try:
                ub.session.commit()
                log.info(f"Saved kosync progress: user={user.id}, document={document}, "
                        f"progress={percentage_float:.2f}%")
            except SQLAlchemyError as e:
                # Fork issue #312: include user and document in the
                # message so a triage sweep can correlate this with the
                # client that's failing to sync.
                log.error(
                    "Failed to commit kosync_progress for user=%s document=%s: %s",
                    getattr(user, "id", "?"), document, e,
                )
                ub.session.rollback()
                raise KOSyncError(ERROR_INTERNAL, "Failed to save sync progress")
            if internal_device_id and book_id:
                _journal_koreader_report(
                    user.id, internal_device_id, book_id, journal_document,
                    journal_progress, proposed_percentage, received_at, named_as,
                )

        # #2843: say whether this push is the place now kept for it, and
        # whether that place is the shared one. Additive: stock KOReader
        # plugins read only document and timestamp.
        response_data["accepted"] = bool(push_accepted)
        response_data["shared"] = not private
        if not push_accepted:
            response_data["kept_percentage"] = percentage_float / 100.0

        # Update user's ReadBook status if we matched a book
        # This is done AFTER kosync_progress is committed, so sync location is always safe
        if book_id:
            try:
                resolved_percentage = percentage_float
                if not gated:
                    # With the gates on, an unidentified requester is a
                    # shared reader (share-my-place spec section 8), so its
                    # accepted place also reaches the Kobo exactly (#2783).
                    # The rollout switch off keeps the percentage-only bridge.
                    unidentified_place = (bool(push_accepted) and not identified
                                          and gates_enforced(user.id))
                    bookmark_outcome = update_book_read_status(
                        user, book_id, percentage_float,
                        source_document=journal_document if unidentified_place else None,
                        source_progress=journal_progress if unidentified_place else None,
                        report_received_at=received_at,
                        unidentified_place=unidentified_place)
                    if bookmark_outcome is not None and bookmark_outcome.percentage is not None:
                        resolved_percentage = bookmark_outcome.percentage
                ub.session.commit()
                if gated:
                    log.info("Recorded KOReader device reading: user=%s book=%s shared=%s progress=%.1f%%",
                             user.id, book_id, shared_accepted, resolved_percentage)
                else:
                    log.info(f"Updated ReadBook status: user={user.id}, book={book_id} "
                             f"({book_title}), status based on {resolved_percentage:.1f}%")

                # Push to Hardcover
                from ... import calibre_db
                # Hardcover receives the authenticated progress marker rather than
                # book bytes. Preserve that write even if visibility changes after
                # the progress event; delivery endpoints re-authorize separately.
                book = calibre_db.get_book(book_id)

                if user is not None:
                    log.debug(f"Going to sync book {book_id} to Hardcover.")
                    push_reading_state_to_hardcover(
                        user, book, int(resolved_percentage),
                    )
                else:
                    log.debug(f"Book {book_id} not syncing to Hardcover, no matched user.")

            except SQLAlchemyError as e:
                log.error(f"Failed to update ReadBook status for book {book_id}: {e}")
                # Rollback only affects the failed ReadBook update
                # kosync_progress was already committed and is safe
                ub.session.rollback()
            except Exception as e:
                log.error(f"Unexpected error updating ReadBook status for book {book_id}: {e}")
                ub.session.rollback()

        log.debug("%s response sent", endpoint)

        return create_sync_response(response_data)

    except KOSyncError as e:
        return handle_sync_error(e)
    except HTTPException:
        raise
    except SQLAlchemyError as e:
        log.error(f"update_progress: Database error: {str(e)}")
        ub.session.rollback()
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Database error"))
    except Exception as e:
        log.error(f"update_progress: Unexpected error: {str(e)}")
        ub.session.rollback()
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Internal server error"))


################################################################################
# Error Handlers
################################################################################

@kosync.errorhandler(400)
def handle_bad_request(error):
    """Handle HTTP 400 Bad Request errors"""
    return create_sync_response({
        "error": ERROR_INVALID_FIELDS,
        "message": "Bad request"
    }, 400)


@kosync.errorhandler(401)
def handle_unauthorized(error):
    """Handle HTTP 401 Unauthorized errors"""
    return create_sync_response({
        "error": ERROR_UNAUTHORIZED_USER,
        "message": "Unauthorized"
    }, 401)


@kosync.errorhandler(429)
def handle_too_many_attempts(error):
    """Too many wrong passwords from this client for this account."""
    body, status = create_sync_response({
        "error": ERROR_UNAUTHORIZED_USER,
        "message": "Too many sign-in attempts; try again in a minute"
    }, 429)
    retry_after = getattr(error, "retry_after", None)
    return body, status, ({"Retry-After": str(retry_after)} if isinstance(retry_after, int) else {})


@kosync.errorhandler(500)
def handle_internal_error(error):
    """Handle HTTP 500 Internal Server errors"""
    log.error(f"Internal server error: {error}")
    return create_sync_response({
        "error": ERROR_INTERNAL,
        "message": "Internal server error"
    }, 500)


# Register the KOReader annotation-bridge routes (Phase 2) on this blueprint.
# Imported at the bottom so kosync is fully defined first (the module imports
# helpers from here). See koreader_annotations.py.
from . import koreader_annotations  # noqa: E402,F401

# CrossPoint's Sync Clippings routes. Imported here for the same reason; they
# reuse helpers of koreader_annotations. See crosspoint_clippings.py.
from . import crosspoint_bookmarks, crosspoint_clippings, crosspoint_stats  # noqa: E402,F401

# The KOReader library (manifest, placeholders, book files, read status).
# Imported at the bottom for the same reason as the annotation routes above.
from . import kosync_library  # noqa: E402,F401
from . import kosync_documents  # noqa: E402,F401

# Connecting a device with a code (pairing). Same reason again.
from . import kosync_pairing  # noqa: E402,F401

from . import kosync_sleep_screen  # noqa: E402,F401
