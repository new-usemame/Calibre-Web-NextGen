# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""An email from the administrator to the accounts of this library (#225, #584)."""
import re

from flask import jsonify, request
from flask_babel import gettext as _
from markupsafe import escape

from . import api_v1
from .. import config
from ..admin import _broadcast_recipient_users
from ..cw_login import current_user
from ..helper import send_broadcast_email
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin


def _as_html(text):
    """What was typed: as it is when it holds HTML, else with its paragraphs and lines."""
    if re.search(r"<[a-zA-Z!/]", text):
        return text
    return "".join("<p>%s</p>" % "<br>".join(str(escape(line)) for line in part.split("\n"))
                   for part in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()))


@api_v1.route("/admin/broadcast")
@login_required_if_no_ano
def broadcast_recipients():
    refused = _require_admin()
    if refused:
        return refused
    return jsonify({
        "recipients": _broadcast_recipient_users(),
        "mail": bool(config.get_mail_server_configured()),
        "own_address": bool(current_user.email),
        "announcement": config.config_server_announcement or "",
    })


@api_v1.route("/admin/broadcast", methods=["POST"])
@login_required_if_no_ano
def broadcast_send():
    """``to`` is "me" for a test, "all", or a list of account ids. Addresses are
    looked up here and never taken from the request."""
    refused = _require_admin()
    if refused:
        return refused
    asked = request.get_json(silent=True) or {}
    subject, body, to = (str(asked.get("subject") or "").strip(), str(asked.get("body") or ""), asked.get("to"))
    if not config.get_mail_server_configured():
        return _err("no_mail_server", _("Please configure the email server under Edit Email Server Settings first."), 409)
    if not subject or "\n" in subject:
        return _err("no_subject", _("Please enter a subject for the announcement email."), 400)
    if not body.strip():
        return _err("no_body", _("Please enter a message body for the announcement email."), 400)
    if to == "me":
        addresses = [current_user.email] if current_user.email else []
    else:
        addresses = [user["email"] for user in _broadcast_recipient_users()
                     if to == "all" or (isinstance(to, list) and user["id"] in to)]
    if not addresses:
        return _err("nobody", _("Please select at least one recipient."), 400)
    queued, _skipped = send_broadcast_email(subject, _as_html(body), addresses, current_user.name)
    return jsonify({"queued": queued})
