# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The rule that fills an account's My Library (#3271).

An account sets its own; an administrator sets anyone's. The conditions are
those of a smart shelf. ``preview`` says what saving would add and take out.
"""
from flask import jsonify, request
from flask_babel import gettext as _

from . import api_v1
from .. import constants, ub, user_library
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano
from .account import _err, _require_real_user
from .admin import _require_admin

MAX_CONDITIONS = 100
MAX_DEPTH = 10


def _conditions(rules, depth=0):
    """Every single condition in ``rules``, or ValueError when it isn't a rule set."""
    if depth > MAX_DEPTH or not isinstance(rules, dict) or not isinstance(rules.get("rules"), list):
        raise ValueError
    for rule in rules["rules"]:
        if isinstance(rule, dict) and "condition" in rule:
            yield from _conditions(rule, depth + 1)
        elif isinstance(rule, dict):
            yield rule
        else:
            raise ValueError


def _filled_in(rule):
    """A condition without its value, such as "Title contains nothing", matches every book."""
    if "empty" in str(rule.get("operator")):
        return True
    value = rule.get("value")
    values = value if isinstance(value, list) else [value]
    return bool(values) and all(str("" if item is None else item).strip() for item in values)


def _answer(user, **more):
    rule = user.library_rule or {}
    preview = user_library.preview_rule(user, rule, titles=0) if rule else None
    return jsonify({
        "name": user.name, "rules": rule.get("rules"), "removes": bool(rule.get("removes")),
        "writes": bool(rule.get("writes")),
        "matches": preview["matches"]["count"] if preview else None, **more})


def _library_rule(user, by_admin):
    if user_library.mode_for_user(user) != constants.LIBRARY_MODE_PERSONAL:
        return _err("not_personal", _("This account sees the global library, so there is nothing to fill."), 409)
    if request.method == "GET":
        return _answer(user)
    data = request.get_json(silent=True)
    rules = data.get("rules") if isinstance(data, dict) else None
    if not isinstance(data, dict) or "rules" not in data:
        return _err("invalid_request", "rules is required", 400)
    if rules is None:
        user_library.set_rule(user, None)
        return _answer(user)
    try:
        conditions = list(_conditions(rules))
    except ValueError:
        conditions = []
    if not 0 < len(conditions) <= MAX_CONDITIONS:
        return _err("invalid_rule", _("Add at least one condition."), 400)
    if not all(_filled_in(rule) for rule in conditions):
        return _err("incomplete", _("Fill in every condition first."), 400)
    # Everyone on the server sees the column, so an account that may not edit books
    # can't have it written by its own choice.
    writes = bool(data.get("writes") and (by_admin or user.role_edit()) and user_library.rule_value(rules))
    rule = {"rules": rules, "removes": bool(data.get("removes")), "writes": writes, "by_admin": by_admin}
    unusable = _err("invalid_rule", _("One of the conditions can't be used. Its column may have been deleted."), 400)
    if data.get("preview"):
        preview = user_library.preview_rule(user, rule)
        return jsonify(preview) if preview else unusable
    try:
        user_library.set_rule(user, rule)
    except user_library.UserLibraryError:
        return unusable
    return _answer(user)


@api_v1.route("/account/library-rule", methods=["GET", "POST"])
def account_library_rule():
    guard = _require_real_user()
    if guard:
        return guard
    if not current_user.role_browse_global():
        return _err("library_mode_managed", _("Your library contents are managed by an administrator."), 403)
    user_library.mark_response_user_specific()
    return _library_rule(ub.session.get(ub.User, int(current_user.id)), by_admin=False)


@api_v1.route("/admin/users/<int:user_id>/library-rule", methods=["GET", "POST"])
@login_required_if_no_ano
def admin_library_rule(user_id):
    guard = _require_admin()
    if guard:
        return guard
    user = ub.session.get(ub.User, user_id)
    if user is None or user.is_anonymous:
        return _err("not_found", _("User not found"), 404)
    return _library_rule(user, by_admin=True)
