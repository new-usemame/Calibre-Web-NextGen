# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Self-service account endpoints for /api/v1 (the logged-in user's own profile).

Reuses the same validators the legacy /me form uses (valid_password applies the
configured password policy; valid_email/change_own_email validate + dedupe), so the
rules can't drift. Unlike the legacy form, the password change requires the
current password (defence against a hijacked session silently changing it) —
flag for /security-review before this branch merges.
"""
import re

from flask import jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from . import api_v1
from .. import config, constants, logger, ub, user_library
from ..cw_login import current_user
from ..cw_babel import sanitize_locale_for_write, effective_locale
from .options import locale_options, book_language_options
from ..helper import valid_password, valid_email
from ..email_change import address_to_confirm, apply_code, change_own_email, send_code
from ..kobo_sync_status import needs_shelf_reconciliation, reconcile_shelves_safely
from ..services import app_passwords, hardcover, parallel, sign_ins
from ..ui_themes import ALLOWED_THEME_SLUGS, theme_slug, theme_code
from ..ui_font_preferences import ALLOWED_UI_FONT_BODY, ALLOWED_UI_FONT_DISPLAY
from ..user_preferences import (NAMED_BOOLEAN_PREFERENCE_PATHS,
                                serialize_named_preferences,
                                set_named_preferences)
from ..custom_column_sort import load_configured_columns, visible_columns
from .serializers import (SIDEBAR_VISIBILITY_BITS, ORDERABLE_SIDEBAR_KEYS, NEW_UI_SIDEBAR_KEYS,
                          serialize_sidebar_visibility, serialize_sidebar_order)

log = logger.create()


def _iso(dt):
    return dt.isoformat() if dt else None


def _app_passwords():
    """Active (non-revoked) app passwords for the current user — token never
    returned here (only once, at creation)."""
    rows = (ub.session.query(ub.UserAppPassword)
            .filter(ub.UserAppPassword.user_id == current_user.id,
                    ub.UserAppPassword.revoked == False)  # noqa: E712
            .order_by(ub.UserAppPassword.created_at.desc())
            .all())
    return [{"id": r.id, "label": r.label,
             "created_at": _iso(r.created_at), "last_used_at": _iso(r.last_used_at)}
            for r in rows]


def _password_policy():
    """Snapshot of the settings valid_password() enforces (see helper.py)."""
    def _get(name, default):
        return getattr(config, "config_password_" + name, default)

    return {
        "enabled": bool(_get("policy", False)),
        "min_length": int(_get("min_length", 0) or 0),
        "number": bool(_get("number", False)),
        "lower": bool(_get("lower", False)),
        "upper": bool(_get("upper", False)),
        "letter": bool(_get("character", False)),
        "special": bool(_get("special", False)),
    }


def _err(code, message, status):
    return jsonify({"error": {"code": code, "message": message}}), status


def _require_real_user():
    """Account endpoints are for a concretely logged-in user — never the
    anonymous-browse guest. Returns an error response, or None when ok."""
    if not current_user.is_authenticated or current_user.is_anonymous:
        return _err("unauthorized", "You must be signed in", 401)
    return None


# #3462: "" is Automatic. Keep in step with DATE_REGIONS in frontend/src/lib/dateFormat.ts.
ALLOWED_DATE_REGIONS = ("", "AU", "CA", "IE", "NZ", "GB", "US")


def _serialize_account():
    # Shared with the admin form (#886) — same two selects, one builder.
    locales = locale_options()
    lang_options = book_language_options()
    payload = {
        "name": current_user.name,
        "email": current_user.email or "",
        "email_to_confirm": address_to_confirm(current_user),
        "kindle_mail": current_user.kindle_mail or "",
        "kindle_mail_subject": current_user.kindle_mail_subject or "",
        # Classic parity: the message body is a global mail setting, so expose
        # it only to admins even though this form otherwise edits user fields.
        "mail_body_text": (config.mail_body_text or "") if current_user.role_admin() else None,
        "kobo_only_shelves_sync": bool(current_user.kobo_only_shelves_sync),
        "opds_only_shelves_sync": bool(current_user.opds_only_shelves_sync),
        "opds_shelves_newest_first": bool(getattr(current_user, "opds_shelves_newest_first", False)),
        # Report the locale the user will actually GET, not the raw row.
        # The React form seeds its <select> from this and posts it back on
        # every save, so returning an unshippable legacy value made the
        # control display "English" while holding the bad string -- and the
        # next save 400d the whole payload for exactly the users this fix
        # exists to rescue (F-011141).
        "locale": effective_locale(current_user.locale),
        "default_language": current_user.default_language,
        "theme": theme_slug(current_user.theme),
        "ui_font_body": current_user.ui_font_body or "",
        "ui_font_display": current_user.ui_font_display or "",
        "date_region": getattr(current_user, "date_region", "") or "",
        "role": {
            "admin": current_user.role_admin(),
            "upload": current_user.role_upload(),
            "edit": current_user.role_edit(),
            "download": current_user.role_download(),
            "delete_books": current_user.role_delete_books(),
            "edit_shelfs": current_user.role_edit_shelfs(),
            "viewer": current_user.role_viewer(),
            "passwd": current_user.role_passwd(),
        },
        "can_change_password": bool(current_user.role_passwd() or current_user.role_admin()),
        # Same settings valid_password() enforces, so the SPA can show the rules
        # up front instead of only after a rejected save (#2632).
        "password_policy": _password_policy(),
        # Accounts auto-created by reverse-proxy header login have no password
        # yet (#2572); the form then asks only for the new one.
        "has_password": bool(current_user.password),
        # Picker options for the settings form.
        "locales": locales,
        "languages": lang_options,
        "app_passwords": _app_passwords(),
        # The key itself never leaves the server; the form only needs to know
        # that one is saved. None when this install has no Hardcover support.
        "hardcover": {
            "key_saved": bool(getattr(current_user, "hardcover_token", None)),
            "sends_progress": bool(config.hardcover_sync_enabled()),
        } if hardcover else None,
    }
    payload.update(user_library.mode_payload(current_user))
    return payload


@api_v1.route("/account")
def get_account():
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    return jsonify(_serialize_account())


@api_v1.route("/account/library-mode", methods=["POST"])
def update_library_mode():
    """Switch this account's library mode, or whether new books join My Library."""
    guard = _require_real_user()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    auto_add = data.get("auto_add_new_books")
    if auto_add is not None and not isinstance(auto_add, bool):
        return _err("invalid_request", "auto_add_new_books must be true or false", 400)
    mode = data.get("mode", None if auto_add is None else user_library.mode_for_user(current_user))
    if mode not in constants.LIBRARY_MODES:
        return _err(
            "invalid_library_mode",
            "mode must be 'monolibrary' or 'personal_library'",
            400,
        )
    if not current_user.role_browse_global():
        return _err(
            "library_mode_managed",
            "Your library contents are managed by an administrator.",
            403,
        )
    try:
        user_library.set_library_mode(current_user, mode, commit=False)
        if auto_add is not None:
            user_library.set_auto_add(current_user, auto_add)
            user_library.end_rule(current_user)
        ub.session.commit()
    except user_library.UserLibraryError as ex:
        ub.session.rollback()
        return _err("library_mode_rejected", str(ex), 409)
    user_library.mark_response_user_specific()
    return jsonify(user_library.mode_payload(current_user))


@api_v1.route("/account/my-library-intro/dismiss", methods=["POST"])
def dismiss_my_library_intro():
    """Persist this account's introductory-card dismissal."""
    guard = _require_real_user()
    if guard:
        return guard
    user_library.dismiss_intro(current_user)
    return jsonify(user_library.mode_payload(current_user))


@api_v1.route("/account/profile", methods=["POST"])
def update_profile():
    guard = _require_real_user()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    # #866: remembered across the commit so the archive sweep below only fires
    # on a real 0 -> 1 transition (classic /me form parity, cps/web.py).
    kobo_shelves_was_on = bool(getattr(current_user, "kobo_only_shelves_sync", 0))

    email_to_confirm = None
    try:
        if "email" in data:
            new_email = valid_email(data.get("email") or "")
            if not new_email:
                return _err("invalid_request", "Email can't be empty", 400)
            # Raises if the address is already taken. Returns it when the new
            # address has to be confirmed first (#3048).
            email_to_confirm = change_own_email(current_user, new_email)
        if "kindle_mail" in data:
            current_user.kindle_mail = valid_email(data.get("kindle_mail") or "")
        if "kindle_mail_subject" in data:
            current_user.kindle_mail_subject = (data.get("kindle_mail_subject") or "")[:256]
        if "mail_body_text" in data:
            if not current_user.role_admin():
                return _err("forbidden", "Only administrators can change the email body", 403)
            value = data.get("mail_body_text")
            if value is None:
                value = ""
            if not isinstance(value, str):
                return _err("invalid_request", "Email body must be text", 400)
            config.mail_body_text = value[:1000]
            config.save()
        if "kobo_only_shelves_sync" in data:
            current_user.kobo_only_shelves_sync = 1 if data.get("kobo_only_shelves_sync") else 0
        if "opds_only_shelves_sync" in data:
            current_user.opds_only_shelves_sync = 1 if data.get("opds_only_shelves_sync") else 0
        if "opds_shelves_newest_first" in data:
            current_user.opds_shelves_newest_first = 1 if data.get("opds_shelves_newest_first") else 0
        if "locale" in data and data["locale"]:
            # Hygiene only — get_locale() coerces on read, so a bad value here
            # cannot break resolution. Refusing it keeps the row clean (F-011141).
            validated_locale = sanitize_locale_for_write(data["locale"])
            if not validated_locale:
                return _err("invalid_request", "Unsupported locale", 400)
            current_user.locale = validated_locale
        if "default_language" in data and data["default_language"]:
            current_user.default_language = data["default_language"]
        if "theme" in data:
            if data["theme"] not in ALLOWED_THEME_SLUGS:
                return _err("invalid_request", "Invalid theme option", 400)
            current_user.theme = theme_code(data["theme"])
        if "ui_font_body" in data:
            val = "" if data["ui_font_body"] is None else data["ui_font_body"]
            if not isinstance(val, str) or val not in ALLOWED_UI_FONT_BODY:
                return _err("invalid_request", "Invalid body font option", 400)
            current_user.ui_font_body = val
        if "ui_font_display" in data:
            val = "" if data["ui_font_display"] is None else data["ui_font_display"]
            if not isinstance(val, str) or val not in ALLOWED_UI_FONT_DISPLAY:
                return _err("invalid_request", "Invalid display font option", 400)
            current_user.ui_font_display = val
        if "date_region" in data:
            val = "" if data["date_region"] is None else data["date_region"]
            if not isinstance(val, str) or val not in ALLOWED_DATE_REGIONS:
                return _err("invalid_request", "Invalid date and time region", 400)
            current_user.date_region = val
    except Exception as ex:  # validators raise generic Exception with a message
        ub.session.rollback()
        return _err("invalid_request", str(ex), 400)

    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not save profile: %s" % ex, 500)

    # #866 (@auspex): switching "Sync only selected shelves to Kobo" off -> on
    # has to record the user's other shelves as archived, so their device drops
    # those collections. The classic /me form has always done this
    # (cps/web.py); the SPA endpoint only flipped the flag. Book-level removal
    # is the sync handler's job, not ours — see update_on_sync_shelfs.
    #
    # Runs after the commit above, which reports its own failure — the setting is
    # what the user asked for and must stick even if the reconciliation trips.
    if needs_shelf_reconciliation(kobo_shelves_was_on, current_user.kobo_only_shelves_sync):
        reconcile_shelves_safely(current_user.id)

    if email_to_confirm:
        send_code(current_user, email_to_confirm)
    return jsonify(_serialize_account())


@api_v1.route("/account/email-code", methods=["POST"])
def confirm_new_email():
    """Switch to the new address once its emailed code is typed (#3048)."""
    guard = _require_real_user()
    if guard:
        return guard
    code = (request.get_json(silent=True) or {}).get("code")
    if not isinstance(code, str):
        return _err("invalid_request", "The code must be text", 400)
    try:
        apply_code(current_user, code)
    except Exception as ex:  # validators raise generic Exception with a message
        ub.session.rollback()
        return _err("invalid_request", str(ex), 400)
    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not save profile: %s" % ex, 500)
    return jsonify(_serialize_account())


@api_v1.route("/account/hardcover-key", methods=["POST"])
def update_hardcover_key():
    """Save this user's own Hardcover API key, or remove it when empty.

    Hardcover is asked first, so a mistyped or expired key is refused here
    rather than failing silently at the next sync. If Hardcover can't be
    reached the key is kept and ``checked`` is false.
    """
    guard = _require_real_user()
    if guard:
        return guard
    if not hardcover:
        return _err("unavailable", "Hardcover is not available on this server", 409)
    key = (request.get_json(silent=True) or {}).get("key")
    if not isinstance(key, str) or len(key) > 4096:
        return _err("invalid_request", "The key must be text", 400)
    # Hardcover's page copies it as "Bearer ey...".
    key = re.sub(r"^bearer\s+", "", key.strip(), flags=re.IGNORECASE)
    checked = None
    if key:
        checked = parallel.run_blocking(lambda: hardcover.token_status(key))["valid"]
        if checked is False:
            return _err("key_rejected", "Hardcover did not accept this key", 400)
    current_user.hardcover_token = key or None
    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not save the key: %s" % ex, 500)
    return jsonify({"key_saved": bool(key), "checked": bool(checked)})


@api_v1.route("/account/password", methods=["POST"])
def change_password():
    guard = _require_real_user()
    if guard:
        return guard
    if not (current_user.role_passwd() or current_user.role_admin()):
        return _err("forbidden", "You are not allowed to change your password", 403)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _err("invalid_request", "Expected a JSON object", 400)
    current_password = data.get("current_password") or ""
    new_password = data.get("new_password")
    # Even with the optional complexity policy off, a first password must
    # be a real credential. Never hash a missing field as an empty password.
    if not isinstance(new_password, str) or not new_password.strip():
        return _err("invalid_request", "A new password is required", 400)
    if not isinstance(current_password, str):
        return _err("invalid_request", "Invalid current password", 400)

    # Verify the current password — never let a session change the password blind.
    # An account with no password at all (reverse-proxy auto-create, #2572) has
    # nothing to verify, so its signed-in session may set the first one, as the
    # classic profile page already allows.
    if current_user.password and not check_password_hash(current_user.password, current_password):
        return _err("invalid_credentials", "Current password is incorrect", 400)

    try:
        validated = valid_password(new_password)  # enforces the configured policy
    except Exception as ex:
        return _err("invalid_request", str(ex), 400)

    current_user.password = generate_password_hash(validated)
    sign_ins.end_others(current_user.id)
    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not change password: %s" % ex, 500)

    return "", 204


@api_v1.route("/account/app-passwords", methods=["POST"])
def create_app_password():
    """Create an app password (for OPDS / KOSync HTTP Basic auth). The cleartext
    token is returned ONCE here and never again (only its hash is stored)."""
    guard = _require_real_user()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    label = (data.get("label") or "").strip()
    if not label or len(label) > 64:
        return _err("invalid_request", "Label must be 1-64 characters", 400)
    row, cleartext = app_passwords.mint(current_user.id, label)
    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not create app password: %s" % ex, 500)
    # token shown once; the SPA must surface it immediately.
    return jsonify({"id": row.id, "label": row.label, "token": cleartext,
                    "created_at": _iso(row.created_at)}), 201


@api_v1.route("/account/app-passwords/<int:app_password_id>/delete", methods=["POST"])
def revoke_app_password(app_password_id):
    guard = _require_real_user()
    if guard:
        return guard
    row = (ub.session.query(ub.UserAppPassword)
           .filter(ub.UserAppPassword.id == app_password_id,
                   ub.UserAppPassword.user_id == current_user.id)  # scope to caller
           .first())
    if row is None:
        return _err("not_found", "App password not found", 404)
    row.revoked = True
    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not revoke app password: %s" % ex, 500)
    return "", 204


@api_v1.route("/account/sign-ins")
def list_sign_ins():
    guard = _require_real_user()
    if guard:
        return guard
    response = jsonify({"sign_ins": sign_ins.listing(current_user.id)})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@api_v1.route("/account/sign-ins/<int:sign_in_id>/end", methods=["POST"])
def end_sign_in(sign_in_id):
    return _end_sign_ins(lambda: sign_ins.end(current_user.id, sign_in_id))


@api_v1.route("/account/sign-ins/end-others", methods=["POST"])
def end_other_sign_ins():
    return _end_sign_ins(lambda: sign_ins.end_others(current_user.id))


def _end_sign_ins(end):
    guard = _require_real_user()
    if guard:
        return guard
    try:
        end()  # One that is gone already is signed out, which is what was asked.
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not sign out: %s" % ex, 500)
    return "", 204


@api_v1.route("/account/sidebar", methods=["POST"])
def update_sidebar():
    """Fork #585 v2 — the logged-in user customizes their own sidebar from the
    new UI: section visibility and entry order.

    Body (both keys optional): ``{"visibility": {key: bool}, "order": [key,...]}``.
      * ``visibility`` flips the user's ``sidebar_view`` bitmask — the SAME
        per-user store the classic UI + OPDS honour, so a toggle here also
        reflects in the classic UI (one config, by design). The
        ``NEW_UI_SIDEBAR_KEYS`` exist only here and are kept in ``view_settings['sidebar']``. Unknown
        keys → 400.
      * ``order`` persists into ``view_settings['sidebar']['order']`` (per-user,
        no schema change — same mechanism as shelf reorder #237). Must be a list
        of known, unique orderable keys (``ORDERABLE_SIDEBAR_KEYS``); anything
        else → 400.
    Session + CSRF guarded like the other /account mutations (self-service only,
    scoped to ``current_user``).
    """
    guard = _require_real_user()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}

    visibility = data.get("visibility")
    order = data.get("order")
    if visibility is None and order is None:
        return _err("invalid_request", "Nothing to update", 400)

    # ── validate before mutating (all-or-nothing) ──────────────────────────
    if visibility is not None:
        if not isinstance(visibility, dict):
            return _err("invalid_request", "visibility must be an object", 400)
        for key in visibility:
            if key not in SIDEBAR_VISIBILITY_BITS and key not in NEW_UI_SIDEBAR_KEYS:
                return _err("invalid_request", "Unknown sidebar key: %s" % key, 400)

    if order is not None:
        if not isinstance(order, list):
            return _err("invalid_request", "order must be a list", 400)
        seen = set()
        for key in order:
            if key not in ORDERABLE_SIDEBAR_KEYS:
                return _err("invalid_request", "Unknown sidebar key: %s" % key, 400)
            if key in seen:
                return _err("invalid_request", "Duplicate sidebar key: %s" % key, 400)
            seen.add(key)

    # ── apply ──────────────────────────────────────────────────────────────
    try:
        if visibility is not None:
            view = int(current_user.sidebar_view or 0)
            for key, on in visibility.items():
                if key in NEW_UI_SIDEBAR_KEYS:
                    current_user.set_view_property("sidebar", "hide_" + key, not on)
                    continue
                bit = SIDEBAR_VISIBILITY_BITS[key]
                if on:
                    view |= bit
                else:
                    view &= ~bit
            current_user.sidebar_view = view
        if order is not None:
            current_user.set_view_property("sidebar", "order", order)
    except Exception as ex:
        ub.session.rollback()
        return _err("invalid_request", str(ex), 400)

    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not save sidebar: %s" % ex, 500)

    return jsonify({
        "sidebar": serialize_sidebar_visibility(current_user),
        "sidebar_order": serialize_sidebar_order(current_user),
    })


@api_v1.route("/account/preferences", methods=["POST"])
def update_named_preferences():
    """Persist allowlisted boolean UI preferences for the logged-in user.

    Body: ``{"preferences": {name: bool, ...}}``. All keys and values are
    validated before any mutation; the endpoint owns one transaction across the
    whole map and rolls it back on failure.
    """
    guard = _require_real_user()
    if guard:
        return guard

    data = request.get_json(silent=True) or {}
    if "expected_user_id" in data:
        if type(data["expected_user_id"]) is not int:
            return _err("invalid_request", "expected_user_id must be an integer", 400)
        if data["expected_user_id"] != current_user.id:
            return _err("account_changed", "The signed-in account changed. Reload your preferences.", 409)
    updates = data.get("preferences")
    if not isinstance(updates, dict) or not updates:
        return _err(
            "invalid_request", "preferences must be a non-empty object", 400)

    for name, value in updates.items():
        if name not in NAMED_BOOLEAN_PREFERENCE_PATHS:
            return _err(
                "invalid_request", "Unknown preference: %s" % name, 400)
        if type(value) is not bool:
            return _err(
                "invalid_request", "Preference %s must be a boolean" % name, 400)

    try:
        set_named_preferences(current_user, updates)
    except Exception as ex:
        ub.session.rollback()
        return _err("invalid_request", str(ex), 400)

    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not save preferences: %s" % ex, 500)

    return jsonify({"preferences": serialize_named_preferences(current_user)})


@api_v1.route("/account/catalog-custom-fields", methods=["POST"])
def update_catalog_custom_fields():
    """Persist the signed-in reader's selected grid/table custom fields."""
    guard = _require_real_user()
    if guard:
        return guard
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _err("invalid_request", "Custom fields must be an object", 400)
    if "expected_user_id" in data:
        if type(data["expected_user_id"]) is not int:
            return _err("invalid_request", "expected_user_id must be an integer", 400)
        if data["expected_user_id"] != current_user.id:
            return _err("account_changed", "The signed-in account changed. Reload your preferences.", 409)
    selected = data.get("custom_column_ids")
    labels = data.get("custom_column_labels", {})
    if (not isinstance(selected, list)
            or any(type(column_id) is not int for column_id in selected)):
        return _err("invalid_request", "custom_column_ids must be an array of integers", 400)
    if not isinstance(labels, dict):
        return _err("invalid_request", "custom_column_labels must be an object", 400)
    known = data.get("known_custom_column_ids")
    if "known_custom_column_ids" in data and (not isinstance(known, list)
            or any(type(column_id) is not int for column_id in known)):
        return _err("invalid_request", "known_custom_column_ids must be an array of integers", 400)
    columns = load_configured_columns(config, include_hidden=True)
    if columns is None:
        return _err("unavailable", "Custom columns are currently unavailable", 503)
    live_ids = {column.id for column in columns}
    allowed = {column.id for column in visible_columns(columns, config)}
    if known is not None:
        if len(known) > len(live_ids) or any(column_id not in live_ids for column_id in known):
            return _err("invalid_request", "Unknown custom column snapshot", 400)
        allowed.intersection_update(known)
    if len(selected) > len(live_ids) or len(labels) > len(allowed):
        return _err("invalid_request", "Too many custom fields", 400)
    if any(column_id not in allowed for column_id in selected):
        return _err("invalid_request", "Unknown custom column", 400)
    selected = list(dict.fromkeys(selected))
    cleaned_labels = {}
    for raw_id, raw_label in labels.items():
        try:
            column_id = int(raw_id)
        except (TypeError, ValueError):
            return _err("invalid_request", "Invalid custom column label", 400)
        if (str(column_id) != str(raw_id) or column_id not in allowed
                or not isinstance(raw_label, str)):
            return _err("invalid_request", "Invalid custom column label", 400)
        label = raw_label.strip()
        if len(label) > 80:
            return _err("invalid_request", "Custom column labels may not exceed 80 characters", 400)
        if label:
            cleaned_labels[str(column_id)] = label
    # Only visible fields the client knew about can be changed. Preserve this
    # reader's existing choices outside that scope, including fields unhidden
    # since the page loaded. Hidden fields still cannot be submitted.
    retained_scope = live_ids - allowed
    previous_ids = current_user.get_view_property("catalog", "custom_field_ids")
    previous_labels = current_user.get_view_property("catalog", "custom_field_labels")
    # /me reports malformed selections as null, meaning default-all.
    if not isinstance(previous_ids, list) or any(type(column_id) is not int for column_id in previous_ids):
        previous_ids = None
    if previous_ids is None:
        retained_ids = retained_scope
    else:
        retained_ids = retained_scope.intersection(previous_ids)
    selected.extend(sorted(retained_ids))
    if isinstance(previous_labels, dict):
        for column_id in retained_scope:
            label = previous_labels.get(str(column_id))
            if isinstance(label, str) and label.strip() and len(label.strip()) <= 80:
                cleaned_labels[str(column_id)] = label.strip()
    try:
        current_user.set_view_property("catalog", "custom_field_ids", selected, commit=False)
        current_user.set_view_property("catalog", "custom_field_labels", cleaned_labels, commit=False)
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not save custom fields: %s" % ex, 500)
    return jsonify({"custom_field_ids": selected, "custom_field_labels": cleaned_labels})
