# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply mounted notification addresses once, keeping only unresolved names."""
import json
import logging
import os
from urllib.parse import urlsplit

from sqlalchemy import func

from .. import ub
from . import event_hooks as hooks
from .file_config import field_name, read_file, read_secret

log = logging.getLogger(__name__)
waiting = None
FIELDS = {"id", "account", "url", "kind", "events", "token", "token_file", "link_base", "enabled"}


class InvalidField(Exception):
    """Only a field name or position, safe for the log."""


def _parse(entry, ids):
    if not isinstance(entry, dict):
        raise InvalidField("entry")
    for key in entry:
        if key not in FIELDS:
            raise InvalidField(field_name(key))
    for key in ("id", "account", "url"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            raise InvalidField(key)
    if entry["id"] in ids:
        raise InvalidField("id")
    ids.add(entry["id"])
    data = dict(entry)
    data["account"] = entry["account"].strip().lower()
    for key in ("url", "link_base"):
        if key in entry:
            address = hooks.web_address(entry[key]) if isinstance(entry[key], str) else None
            if not address or urlsplit(address).username is not None:
                raise InvalidField(key)
            data[key] = address.rstrip("/") if key == "link_base" else address
    parts = urlsplit(data["url"])
    kind = data.setdefault("kind", "ntfy" if parts.hostname.startswith("ntfy.") else "json")
    if kind not in hooks.KINDS:
        raise InvalidField("kind")
    topic = parts.path.strip("/")
    if kind == "ntfy" and (not topic or "/" in topic):
        raise InvalidField("url")
    if not isinstance(data.setdefault("enabled", True), bool):
        raise InvalidField("enabled")
    events = data.get("events")
    if not isinstance(events, list) or not events or any(e not in hooks.PERSONAL + hooks.SERVER for e in events):
        raise InvalidField("events")
    if "token_file" in entry:
        if "token" in entry:
            raise InvalidField("token_file")
        try:
            data["token"] = read_secret(entry["token_file"])
        except Exception:
            raise InvalidField("token_file") from None
        if not data["token"]:
            raise InvalidField("token_file")
    token = data.get("token", "")
    if not isinstance(token, str) or not token.strip().isascii() or not token.strip().isprintable():
        raise InvalidField("token_file" if "token_file" in entry else "token")
    data["token"] = token.strip() or None
    return data


def _apply(session, entries, startup):
    existing = {}
    if startup:
        rows = session.query(ub.EventHook).filter(ub.EventHook.config_id.isnot(None))
        existing = {row.config_id: row for row in rows}
    pending = []
    counts = {}
    point = None
    for index, data in entries:
        user = session.query(ub.User).filter(func.lower(ub.User.name) == data["account"]).first()
        if user is None:
            pending.append((index, data))
            continue
        events = [e for e in hooks.PERSONAL + hooks.SERVER if e in data["events"]]
        if not user.role_admin() and any(e in hooks.SERVER for e in events):
            log.warning("NOTIFICATIONS_FILE: notifications[%d].events: skipped admin events", index)
            events = [e for e in events if e in hooks.PERSONAL]
            if not events:
                continue
        if user.id not in counts:
            query = session.query(ub.EventHook).filter_by(user_id=user.id)
            counts[user.id] = (query.filter_by(config_id=None) if startup else query).count()
        counts[user.id] += 1
        if counts[user.id] > hooks.MAX_PER_USER:
            session.rollback()
            raise InvalidField(f"notifications[{index}].account (address limit)")
        row = existing.pop(data["id"], None)
        if row is None or row.user_id != user.id:
            if row is not None:
                session.delete(row)
            row = ub.EventHook(config_id=data["id"], user_id=user.id)
            session.add(row)
        previous = set((row.events or "").split()) if row.enabled else set()
        if row.id is None or (data["enabled"] and set(events) - previous):
            if point is None:
                try:
                    point = hooks.starting_point()
                except Exception:
                    # First setup can precede the library itself.
                    session.rollback()
                    return None
            seen = json.loads(row.seen or "{}")
            row.seen = json.dumps({name: seen.get(name, value) if name in previous else value
                                   for name, value in point.items()})
        row.events = " ".join(events)
        row.kind, row.url, row.token = data["kind"], data["url"], data["token"]
        row.enabled, row.link_base = data["enabled"], data.get("link_base")
    for row in existing.values():
        session.delete(row)
    session.commit()
    return pending


def _read(path):
    document = read_file(path)
    if not isinstance(document, dict) or set(document) != {"notifications"} \
            or not isinstance(document["notifications"], list):
        raise InvalidField("notifications")
    entries, ids, counts = [], set(), {}
    for index, entry in enumerate(document["notifications"], 1):
        try:
            data = _parse(entry, ids)
            account = data["account"]
            counts[account] = counts.get(account, 0) + 1
            if counts[account] > hooks.MAX_PER_USER:
                raise InvalidField("account (address limit)")
            entries.append((index, data))
        except InvalidField as error:
            raise InvalidField(f"notifications[{index}].{error}") from None
    return entries


def load():
    global waiting
    waiting = None
    path = os.environ.get("NOTIFICATIONS_FILE")
    try:
        if path is None:
            with ub.owned_session() as session:
                for row in session.query(ub.EventHook).filter(ub.EventHook.config_id.isnot(None)):
                    row.config_id = None
                session.commit()
            return
        waiting = (_read(path), True)
        retry()
    except InvalidField as error:
        log.warning("NOTIFICATIONS_FILE: %s", error)
    except Exception:
        log.warning("NOTIFICATIONS_FILE: file")


def retry():
    """Retry the whole transaction until the library is ready, then only absent accounts."""
    global waiting
    entries, startup = waiting
    try:
        with ub.owned_session() as session:
            pending = _apply(session, entries, startup)
    except InvalidField as error:
        waiting = None
        log.warning("NOTIFICATIONS_FILE: %s", error)
        return False
    except Exception:
        # Database exceptions may include bound tokens.
        log.warning("NOTIFICATIONS_FILE: notifications")
        return False
    if pending is None:
        return False
    waiting = (pending, False) if pending else None
    return len(entries) != len(pending)
