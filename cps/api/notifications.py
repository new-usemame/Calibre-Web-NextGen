# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The addresses an account wants called when something happens (#2857)."""

import json
from functools import partial, wraps
from urllib.parse import urlsplit

from flask import jsonify, request
from flask_babel import gettext as _

from . import api_v1
from .. import ub, logger
from ..cw_login import current_user
from ..services import event_hooks, parallel
from ..usermanagement import login_required_if_no_ano

log = logger.create()


def _err(code, message, status):
    return jsonify({"error": {"code": code, "message": message}}), status


def _for_owner(view):
    @wraps(view)
    @login_required_if_no_ano
    def guarded(**values):
        if not current_user.is_authenticated or current_user.is_anonymous:
            return _err("unauthorized", "You must be signed in", 401)
        if not event_hooks.allowed(current_user):
            return _err("forbidden", _("An admin has to allow notifications for readers first."), 403)
        if "hook_id" in values:
            row = ub.session.query(ub.EventHook).filter(
                ub.EventHook.id == values.pop("hook_id"),
                ub.EventHook.user_id == int(current_user.id)).first()
            if row is None:
                return _err("not_found", "Not found", 404)
            values["row"] = row
        return view(**values)
    return guarded


def _stamp(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _serialize(row):
    return {"id": row.id, "kind": row.kind, "url": row.url, "token_saved": bool(row.token),
            "events": row.events.split(), "enabled": bool(row.enabled),
            "last_at": _stamp(row.last_at), "last_error": row.last_error}


def _web_address(text):
    """The address as typed, with a scheme put in front if it has none, or None."""
    text = str(text or "").strip()
    if text and "://" not in text:
        # At home, such as 192.168.1.5:8080/x or ntfy.lan/x, it is rarely https.
        host = text.split("/")[0]
        at_home = ":" in host or host.replace(".", "").isdigit() or "." not in host \
            or host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa"))
        text = ("http://" if at_home else "https://") + text
    try:
        parts = urlsplit(text)
        good = parts.scheme in ("http", "https") and parts.hostname and (parts.port or True)
    except ValueError:
        good = False
    return text if good and len(text) <= 2000 and not any(c.isspace() for c in text) else None


def _fill(row, data):
    """Put what was sent into the row. What is wrong with it, or None."""
    if "kind" in data:
        if data["kind"] not in event_hooks.KINDS:
            return "Unknown kind"
        row.kind = data["kind"]
    if "url" in data:
        row.url = _web_address(data["url"])
    if not row.url:
        return _("Enter a web address, such as https://ntfy.sh/my-books.")
    topic = urlsplit(row.url).path.strip("/")
    if row.kind == "ntfy" and (not topic or "/" in topic):
        return _("An ntfy address ends in its topic, such as https://ntfy.sh/my-books.")
    if "token" in data:
        token = str(data["token"] or "").strip()
        if not token.isascii() or not token.isprintable():
            return _("The access token has a character that can't be sent.")
        row.token = token or None
    if "events" in data:
        known = event_hooks.PERSONAL + (event_hooks.SERVER if current_user.role_admin() else ())
        wanted = data["events"] if isinstance(data["events"], list) else []
        row.events = " ".join(name for name in known if name in wanted)
    if not row.events:
        return _("Choose at least one thing to be told about.")
    if "enabled" in data:
        row.enabled = bool(data["enabled"])
    if "link_base" in data:
        row.link_base = (_web_address(data["link_base"]) or "").rstrip("/") or None
    return None


def _save(row, data):
    data = data if isinstance(data, dict) else {}
    with ub.session.no_autoflush:
        problem = _fill(row, data)
    if problem:
        ub.session.rollback()
        return _err("invalid_request", problem, 400)
    # What happened before this, or while it was off, is not told afterwards.
    if {"events", "enabled"} & set(data):
        row.seen = json.dumps(event_hooks.starting_point())
    if row.id is None:
        ub.session.add(row)
    row.last_error = None
    ub.session.commit()
    event_hooks.refresh()
    return jsonify(_serialize(row))


@api_v1.route("/notifications")
@_for_owner
def notifications():
    rows = ub.session.query(ub.EventHook).filter(
        ub.EventHook.user_id == int(current_user.id)).order_by(ub.EventHook.id).all()
    return jsonify({"items": [_serialize(row) for row in rows],
                    "events": list(event_hooks.PERSONAL),
                    "server_events": list(event_hooks.SERVER) if current_user.role_admin() else []})


@api_v1.route("/notifications", methods=["POST"])
@_for_owner
def add_notification():
    mine = ub.session.query(ub.EventHook).filter(ub.EventHook.user_id == int(current_user.id)).count()
    if mine >= event_hooks.MAX_PER_USER:
        return _err("too_many", _("You have %(num)d addresses already. Remove one first.", num=mine), 400)
    return _save(ub.EventHook(user_id=int(current_user.id), kind="json", events="", enabled=True),
                 request.get_json(silent=True))


@api_v1.route("/notifications/<int:hook_id>", methods=["POST"])
@_for_owner
def change_notification(row):
    return _save(row, request.get_json(silent=True))


@api_v1.route("/notifications/<int:hook_id>", methods=["DELETE"])
@_for_owner
def remove_notification(row):
    ub.session.delete(row)
    ub.session.commit()
    event_hooks.refresh()
    return "", 204


@api_v1.route("/notifications/<int:hook_id>/test", methods=["POST"])
@_for_owner
def test_notification(row):
    """Call the address now and say how it went."""
    hook = event_hooks.as_hook(row, current_user)
    ub.session.commit()  # nothing stays open while the address answers
    error, _again = parallel.run_blocking(partial(event_hooks.send, hook, event_hooks.test_message(hook)))
    event_hooks.note_result(ub.session, row, error)
    return jsonify(_serialize(row))
