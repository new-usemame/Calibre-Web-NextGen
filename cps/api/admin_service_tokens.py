# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Admin endpoints to make, list and revoke service tokens (#548).

Only a signed-in admin's session reaches these. A service token cannot: none of
these endpoints is in ``service_tokens.ENDPOINT_SCOPES``, so the API gate
refuses one before the route runs, and the route checks again. See
``cps/services/service_tokens.py`` for what a token can do.
"""
from flask import g, jsonify, request

from . import api_v1
from .. import ub, logger
from ..cw_login import current_user
from ..services import service_tokens
from ..usermanagement import login_required_if_no_ano

log = logger.create()


def _err(code, message, status):
    return jsonify({"error": {"code": code, "message": message}}), status


def _require_session_admin():
    if g.get("api_service_token") is not None:
        return _err("forbidden", "A service token can't manage service tokens", 403)
    if not current_user.is_authenticated or current_user.is_anonymous:
        return _err("unauthorized", "You must be signed in", 401)
    if not current_user.role_admin():
        return _err("forbidden", "Admin access required", 403)
    return None


@api_v1.route("/admin/service-tokens")
@login_required_if_no_ano
def admin_list_service_tokens():
    guard = _require_session_admin()
    if guard:
        return guard
    return jsonify({
        "items": [service_tokens.serialize(row) for row in service_tokens.live()],
        "scopes": [{"name": name, "description": text}
                   for name, text in sorted(service_tokens.SCOPES.items())],
    })


@api_v1.route("/admin/service-tokens", methods=["POST"])
@login_required_if_no_ano
def admin_create_service_token():
    """Make a token. Its cleartext is in this response and nowhere else."""
    guard = _require_session_admin()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    try:
        row, cleartext = service_tokens.mint(data.get("label"), data.get("scopes"))
        ub.session.commit()
    except ValueError as ex:
        ub.session.rollback()
        return _err("invalid_request", str(ex), 400)
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not create the token: %s" % ex, 500)
    log.info("Admin '%s' created service token '%s' (%s)",
             current_user.name, row.label, row.scopes)
    response = jsonify({**service_tokens.serialize(row), "token": cleartext})
    response.headers["Cache-Control"] = "no-store"
    return response, 201


@api_v1.route("/admin/service-tokens/<int:token_id>", methods=["DELETE"])
@login_required_if_no_ano
def admin_revoke_service_token(token_id):
    guard = _require_session_admin()
    if guard:
        return guard
    row = ub.session.query(ub.ServiceToken).filter(
        ub.ServiceToken.id == token_id,
        ub.ServiceToken.revoked == False,  # noqa: E712 - SQLAlchemy idiom
    ).first()
    if row is None:
        return _err("not_found", "Token not found", 404)
    row.revoked = True
    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not revoke the token: %s" % ex, 500)
    log.info("Admin '%s' revoked service token '%s'", current_user.name, row.label)
    return "", 204
