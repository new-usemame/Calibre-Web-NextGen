# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Best-effort device observation without retaining raw hardware identifiers."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import IntegrityError

from .browser_source import ACCOUNT_BROWSER, canonical_browser

log = logging.getLogger(__name__)
SCHEME = "kobo-header-hmac-sha256-v1"
KOBO_SESSION_DEVICE_KEY = "_kobo_device_public_id"
KOREADER_SCHEME = "koreader-client-hmac-sha256-v1"
WEBREADER_SCHEME = "webreader-cookie-hmac-sha256-v2"
WEBREADER_INSTALLATION_ID_HEADER = "X-CWNG-Webreader-Installation-Id"
LAST_SEEN_WRITE_INTERVAL = timedelta(minutes=5)
# Kobo hardware identifiers are client-controlled too. Count every retained
# identity, including retired devices, so identity rotation cannot grow the
# device, delivery-ledger, and pending-response tables without bound.
MAX_KOBO_DEVICES_PER_USER = 20
KOBO_DEVICE_LIMIT_MESSAGE = (
    "Kobo device limit reached; use an already registered device"
)
_kobo_cap_logged_users = set()
# KOReader's device_id is client-controlled in the same way as Kobo headers. Retained identities, including retired
# devices, are the durable unit that must stay bounded.
MAX_KOREADER_DEVICES_PER_USER = 20
KOREADER_DEVICE_LIMIT_MESSAGE = (
    "KOReader device limit reached; ignoring new device identity"
)
_koreader_cap_logged_users = set()
# Identity key versions. Version 1 derived one server-wide fingerprint per
# physical reader, so a reader could belong to a single account for good: the
# next account that paired it was refused a device row. Version 2 mixes the
# account into the derivation, so every account gets its own row for the same
# hardware and cannot find, claim or change another account's row.
KEY_VERSION_SERVER_WIDE = 1
KEY_VERSION_PER_ACCOUNT = 2


class KoboDeviceLimitReached(RuntimeError):
    """A new hardware identity would exceed the user's durable Kobo bound."""


def _bounded_header(value, limit):
    if value is None:
        return None
    value = str(value).strip()
    if not value or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return None
    return value


def _account_namespace(namespace, user_id):
    return namespace + b"\0" + str(int(user_id)).encode()


def _fingerprint(raw_id, secret_key, *, user_id=None):
    """Kobo hardware fingerprint; passing ``user_id`` selects key version 2."""
    raw_id = _bounded_header(raw_id, 128)
    if not raw_id or not re.fullmatch(r"[0-9A-Fa-f]{64}", raw_id):
        return None
    key = secret_key.encode() if isinstance(secret_key, str) else secret_key
    if not key:
        return None
    namespace = (b"cwng-device:kobo:v1" if user_id is None
                 else _account_namespace(b"cwng-device:kobo:v2", user_id))
    return hmac.new(key, namespace + b"\0" + raw_id.lower().encode(), hashlib.sha256).hexdigest()


def _opaque_fingerprint(raw_id, secret_key, *, namespace):
    raw_id = _bounded_header(raw_id, 100)
    key = secret_key.encode() if isinstance(secret_key, str) else secret_key
    if not raw_id or not key:
        return None
    return hmac.new(key, namespace + b"\0" + raw_id.encode(), hashlib.sha256).hexdigest()


def _koreader_fingerprint(raw_id, secret_key, *, user_id=None):
    """KOReader device_id fingerprint; passing ``user_id`` selects version 2."""
    namespace = (b"cwng-device:koreader:v1" if user_id is None
                 else _account_namespace(b"cwng-device:koreader:v2", user_id))
    return _opaque_fingerprint(raw_id, secret_key, namespace=namespace)


def _account_identity(session, ub, *, scheme, user_id, account_fingerprint,
                      legacy_fingerprint, now):
    """Return ``(identity, written)`` for this account's row of one reader.

    A version-2 identity is scoped to the account by construction. A
    version-1 (server-wide) identity is honoured only for the account that
    owns it: it gains a version-2 sibling, so later lookups are one indexed
    hit, and the legacy row stays so a rolled-back server still finds the
    device. A version-1 identity owned by another account is never returned,
    reused or modified, and does not stop this account getting its own row.
    """
    identity = session.query(ub.DeviceIdentity).filter_by(
        scheme=scheme, key_version=KEY_VERSION_PER_ACCOUNT,
        fingerprint=account_fingerprint,
    ).first()
    if identity is not None:
        # The derivation already binds the account; keep ownership explicit.
        if identity.device.user_id != user_id:
            log.warning("Ignoring device identity owned by another account")
            return None, False
        return identity, False
    legacy = session.query(ub.DeviceIdentity).filter_by(
        scheme=scheme, key_version=KEY_VERSION_SERVER_WIDE,
        fingerprint=legacy_fingerprint,
    ).first()
    if legacy is None or legacy.device.user_id != user_id:
        return None, False
    identity = ub.DeviceIdentity(
        device=legacy.device, scheme=scheme, key_version=KEY_VERSION_PER_ACCOUNT,
        fingerprint=account_fingerprint,
        first_seen_at=legacy.first_seen_at or now,
        last_seen_at=legacy.last_seen_at or now,
    )
    session.add(identity)
    return identity, True


def _kobo_identity_count(session, ub, *, user_id):
    """Count all Kobo identities, active or retired, to bound stored rows."""
    return (
        session.query(ub.Device.id)
        .join(ub.DeviceIdentity, ub.DeviceIdentity.device_id == ub.Device.id)
        .filter(
            ub.Device.user_id == user_id,
            ub.Device.kind == "kobo",
            ub.DeviceIdentity.scheme == SCHEME,
        )
        .distinct()
        .count()
    )


def _koreader_identity_count(session, ub, *, user_id):
    """Count all KOReader identities, active or retired, to bound rows."""
    return (
        session.query(ub.Device.id)
        .join(ub.DeviceIdentity, ub.DeviceIdentity.device_id == ub.Device.id)
        .filter(
            ub.Device.user_id == user_id,
            ub.Device.kind == "koreader",
            ub.DeviceIdentity.scheme == KOREADER_SCHEME,
        )
        .distinct()
        .count()
    )


def _log_kobo_cap_once(user_id):
    """Emit one privacy-safe process-lifetime diagnostic for each capped user."""
    if user_id in _kobo_cap_logged_users:
        return
    _kobo_cap_logged_users.add(user_id)
    log.warning(KOBO_DEVICE_LIMIT_MESSAGE)


def _log_koreader_cap_once(user_id):
    """Emit one privacy-safe process-lifetime diagnostic for each capped user."""
    if user_id in _koreader_cap_logged_users:
        return
    _koreader_cap_logged_users.add(user_id)
    log.warning(KOREADER_DEVICE_LIMIT_MESSAGE)


def _ensure_legacy_webreader_device(session, ub, *, user_id, seen_at=None):
    """Compatibility entry point: headerless clients use the account source."""
    return upsert_webreader_device(
        session, user_id=user_id, installation_id=None, secret_key=None,
        seen_at=seen_at,
    )


def _deduplicated_label(session, ub, *, user_id, base):
    used = {row[0] for row in session.query(ub.Device.display_name).filter_by(user_id=user_id)}
    label = base
    suffix = 2
    while label in used:
        label = f"{base} {suffix}"
        suffix += 1
    return label


def upsert_kobo_device(session, *, user_id, headers, secret_key, seen_at=None):
    from cps import ub
    raw_id = headers.get("x-kobo-deviceid")
    fingerprint = _fingerprint(raw_id, secret_key, user_id=user_id)
    if not fingerprint:
        return None
    now = seen_at or datetime.now(timezone.utc)
    # A Kobo signed in to another account on this server keeps that account's
    # row; this account gets its own.
    identity, _ = _account_identity(
        session, ub, scheme=SCHEME, user_id=user_id,
        account_fingerprint=fingerprint,
        legacy_fingerprint=_fingerprint(raw_id, secret_key), now=now,
    )
    model = _bounded_header(headers.get("x-kobo-devicemodel"), 160)
    firmware = _bounded_header(headers.get("x-kobo-appversion"), 64)
    if identity is None:
        if _kobo_identity_count(session, ub, user_id=user_id) >= MAX_KOBO_DEVICES_PER_USER:
            _log_kobo_cap_once(user_id)
            raise KoboDeviceLimitReached(KOBO_DEVICE_LIMIT_MESSAGE)
        # User-editable labels are capped at 60 by the API. Keep generated
        # labels inside the same contract without silently truncating a
        # suspiciously long client-controlled model header.
        label_base = model if model and len(model) <= 55 else "Kobo"
        label = _deduplicated_label(session, ub, user_id=user_id, base=label_base)
        device = ub.Device(user_id=user_id, kind="kobo", display_name=label, model=model,
                           platform="nickel", firmware_version=firmware,
                           first_seen_at=now, last_seen_at=now, last_metadata_at=now,
                           active=True, created_by="auto")
        identity = ub.DeviceIdentity(device=device, scheme=SCHEME,
                                     key_version=KEY_VERSION_PER_ACCOUNT,
                                     fingerprint=fingerprint, first_seen_at=now, last_seen_at=now)
        session.add(device)
    else:
        device = identity.device
        observed_is_newer = device.last_seen_at is None or now >= device.last_seen_at.replace(tzinfo=now.tzinfo)
        metadata_changed = bool(
            (model and model != device.model)
            or (firmware and firmware != device.firmware_version)
        )
        last_seen_due = (
            device.last_seen_at is None
            or now - device.last_seen_at.replace(tzinfo=now.tzinfo) >= LAST_SEEN_WRITE_INTERVAL
        )
        # The registry is on every authenticated Kobo request. A SELECT is
        # cheap and non-blocking; an UPDATE competes for SQLite's writer lock.
        # Persist a coarse heartbeat, unless changed metadata makes this
        # observation materially different and worth writing immediately.
        if observed_is_newer and (last_seen_due or metadata_changed):
            device.last_seen_at = now
            identity.last_seen_at = now
            if model:
                if device.model and device.model != model:
                    log.warning(
                        "Kobo device model changed for known identity: %r -> %r",
                        device.model, model,
                    )
                device.model = model
            if firmware:
                device.firmware_version = firmware
            device.last_metadata_at = now
    session.flush()
    return device


def register_kobo_device_best_effort(*, user_id, headers, secret_key=None, return_internal=False,
                                   allow_session_fallback=False):
    """Resolve the request's Kobo, retaining identity across its login session.

    Reading Services uses the login cookie and need not repeat the store API's
    hardware header. Retain only the public registry id in that signed cookie;
    a headerless upload must still resolve an active Kobo owned by this user.
    An explicit hardware header always takes precedence, even if invalid.
    Fallback is opt-in for attribution; download authority keeps its existing
    header-only device resolution.
    """
    owned = None
    try:
        from flask import current_app, has_request_context, session as login_session
        from cps import ub
        in_request = has_request_context()
        if headers.get("x-kobo-deviceid") is None and not allow_session_fallback:
            return None
        previous_id = login_session.pop(KOBO_SESSION_DEVICE_KEY, None) if in_request else None
        key = secret_key if secret_key is not None else current_app.secret_key
        owned = sessionmaker(bind=ub.session.get_bind())()
        if headers.get("x-kobo-deviceid") is None and previous_id is not None:
            device = owned.query(ub.Device).filter_by(
                public_id=previous_id, user_id=user_id, kind="kobo", active=True,
            ).first()
        else:
            device = upsert_kobo_device(owned, user_id=user_id, headers=headers, secret_key=key)
        owned.commit()
        if in_request and device is not None and device.active:
            login_session[KOBO_SESSION_DEVICE_KEY] = device.public_id
        return (device.id if return_internal else device.public_id) if device else None
    except KoboDeviceLimitReached:
        if owned is not None:
            try:
                owned.rollback()
            except Exception:
                pass
        raise
    except Exception:
        if owned is not None:
            try:
                owned.rollback()
            except Exception:
                pass
        log.warning("Best-effort Kobo device registration failed", exc_info=True)
        return None
    finally:
        if owned is not None:
            try:
                owned.close()
            except Exception:
                pass


def upsert_webreader_device(session, *, user_id, installation_id=None, secret_key=None, seen_at=None):
    """Return the account's Browser source, including for cached old clients.

    Installation IDs and server secrets deliberately do not affect attribution.
    The partial unique index arbitrates simultaneous first writes; a losing
    insert rolls back only its savepoint, not the caller's reading-data work.
    """
    from cps import ub

    def lookup():
        return session.query(ub.Device).filter_by(
            user_id=user_id, kind="webreader", created_by=ACCOUNT_BROWSER,
        ).one_or_none()

    device = lookup()
    now = seen_at or datetime.now(timezone.utc)
    if device is None:
        try:
            with ub.begin_contained_nested(session):
                device = ub.Device(
                    user_id=user_id, kind="webreader", display_name="Browser",
                    model="CWNG web reader", platform="web",
                    first_seen_at=now, last_seen_at=now, last_metadata_at=now,
                    active=True, created_by=ACCOUNT_BROWSER,
                )
                session.add(device)
                session.flush()
        except IntegrityError:
            device = lookup()
            if device is None:
                raise
    elif not device.active:
        # Removing a logical source hides it until the next browser activity.
        # Reuse its ID; do not restore cleared assignments implicitly.
        device.active = True
        device.last_seen_at = (max(now, device.last_seen_at.replace(tzinfo=now.tzinfo))
                               if device.last_seen_at else now)
    elif (device.last_seen_at is None
          or now - device.last_seen_at.replace(tzinfo=now.tzinfo) >= LAST_SEEN_WRITE_INTERVAL):
        device.last_seen_at = now
    session.flush()
    return device


def ensure_webreader_device_best_effort(*, user_id, installation_id=None,
                                        secret_key=None):
    """Observe browser activity using one source per authenticated account."""
    owned = None
    try:
        from cps import ub
        owned = sessionmaker(bind=ub.session.get_bind())()
        device = upsert_webreader_device(owned, user_id=user_id)
        device_id = device.id
        owned.commit()
        return device_id
    except Exception:
        if owned is not None:
            owned.rollback()
        log.warning("Best-effort browser source registration failed", exc_info=True)
        return None
    finally:
        if owned is not None:
            owned.close()


def resolve_owned_device_best_effort(*, user_id, public_id):
    """Resolve a user-visible device id in an isolated, fail-open session."""
    if not _bounded_header(public_id, 36):
        return None
    owned = None
    try:
        from cps import ub
        owned = sessionmaker(bind=ub.session.get_bind())()
        row = owned.query(ub.Device).filter_by(user_id=user_id, public_id=public_id).first()
        row = canonical_browser(row, owned, ub)
        return row.id if row else None
    except Exception:
        log.warning("Best-effort annotation device resolution failed", exc_info=True)
        return None
    finally:
        if owned is not None:
            try:
                owned.close()
            except Exception:
                pass


def place_control(device):
    """Whether protocol requests from this device can honor Share my place."""
    return ("per_device" if device.kind in ("kobo", "webreader")
            or device.cwng_header_seen_at is not None else "always_shared")


def _resolve_secret_key(secret_key):
    if secret_key is not None:
        return secret_key
    from flask import current_app, has_app_context
    return current_app.secret_key if has_app_context() else None


def find_koreader_device(*, user_id, device_id, secret_key=None, session=None):
    """Read-only, account-scoped resolution, including owned legacy identities.

    Unlike registration this never migrates an identity or creates a device;
    progress GETs must be harmless even when the header names a new reader.
    """
    from cps import ub
    s = session if session is not None else ub.session
    key = _resolve_secret_key(secret_key)
    if not key:
        return None
    for version, owner in ((KEY_VERSION_PER_ACCOUNT, user_id),
                           (KEY_VERSION_SERVER_WIDE, None)):
        fingerprint = _koreader_fingerprint(device_id, key, user_id=owner)
        if not fingerprint:
            return None
        identity = s.query(ub.DeviceIdentity).join(ub.Device).filter(
            ub.DeviceIdentity.scheme == KOREADER_SCHEME,
            ub.DeviceIdentity.key_version == version,
            ub.DeviceIdentity.fingerprint == fingerprint,
            ub.Device.user_id == user_id,
        ).first()
        if identity is not None:
            return identity.device
    return None


def reactivate_koreader_device(*, user_id, device_id, session):
    """Turn a removed KOReader device back on: its owner has paired it again (#2351).

    It keeps the name its owner gave it. The caller commits.
    """
    device = (find_koreader_device(user_id=user_id, device_id=device_id, session=session)
              if device_id else None)
    if device is not None and not device.active:
        device.active = True


def register_koreader_device_best_effort(*, user_id, device_id, device_name=None,
                                          secret_key=None, header_seen=False):
    """Observe an optional kosync device id without retaining its raw value."""
    owned = None
    try:
        from flask import current_app
        from cps import ub
        key = secret_key if secret_key is not None else current_app.secret_key
        fingerprint = _koreader_fingerprint(device_id, key, user_id=user_id)
        if not fingerprint:
            return None
        owned = sessionmaker(bind=ub.session.get_bind())()
        now = datetime.now(timezone.utc)
        # One reader moves between accounts (the plugin sets the previous
        # account's books aside); each account resolves only its own row.
        identity, write_needed = _account_identity(
            owned, ub, scheme=KOREADER_SCHEME, user_id=user_id,
            account_fingerprint=fingerprint,
            legacy_fingerprint=_koreader_fingerprint(device_id, key), now=now,
        )
        label_base = _bounded_header(device_name, 55)
        model = _bounded_header(device_name, 160)
        if identity is None:
            if (_koreader_identity_count(owned, ub, user_id=user_id)
                    >= MAX_KOREADER_DEVICES_PER_USER):
                _log_koreader_cap_once(user_id)
                return None
            device = ub.Device(
                user_id=user_id, kind="koreader",
                display_name=_deduplicated_label(
                    owned, ub, user_id=user_id, base=label_base or "KOReader",
                ),
                model=model, platform="koreader",
                first_seen_at=now, last_seen_at=now, last_metadata_at=now,
                active=True, created_by="auto",
            )
            identity = ub.DeviceIdentity(
                device=device, scheme=KOREADER_SCHEME,
                key_version=KEY_VERSION_PER_ACCOUNT,
                fingerprint=fingerprint, first_seen_at=now, last_seen_at=now,
            )
            owned.add(device)
            write_needed = True
        else:
            device = identity.device
            observed_is_newer = (
                device.last_seen_at is None
                or now >= device.last_seen_at.replace(tzinfo=now.tzinfo)
            )
            metadata_changed = bool(model and model != device.model)
            last_seen_due = (
                device.last_seen_at is None
                or now - device.last_seen_at.replace(tzinfo=now.tzinfo)
                >= LAST_SEEN_WRITE_INTERVAL
            )
            # Progress pushes are the hottest authenticated KOReader path.
            # Keep ordinary observations read-only until the shared coarse
            # heartbeat is due, while persisting changed client model metadata
            # now. display_name is mutable user data and creation-only here.
            if observed_is_newer and (last_seen_due or metadata_changed):
                device.last_seen_at = now
                identity.last_seen_at = now
                if model:
                    device.model = model
                device.last_metadata_at = now
                write_needed = True
        if header_seen and device.cwng_header_seen_at is None:
            device.cwng_header_seen_at = now
            write_needed = True
        if write_needed:
            try:
                owned.commit()
            except IntegrityError:
                # A freshly paired reader sends several requests at once; the
                # one that lost the insert race resolves the winner's row
                # instead of failing that request's delivery or report.
                owned.rollback()
                winner = owned.query(ub.DeviceIdentity).filter_by(
                    scheme=KOREADER_SCHEME, key_version=KEY_VERSION_PER_ACCOUNT,
                    fingerprint=fingerprint,
                ).first()
                if winner is None or winner.device.user_id != user_id:
                    raise
                if header_seen and winner.device.cwng_header_seen_at is None:
                    winner.device.cwng_header_seen_at = now
                    owned.commit()
                return winner.device_id
        return device.id
    except Exception:
        if owned is not None:
            try:
                owned.rollback()
            except Exception:
                pass
        log.warning("Best-effort KOReader device registration failed", exc_info=True)
        return None
    finally:
        if owned is not None:
            try:
                owned.close()
            except Exception:
                pass
