# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Admin user-management endpoints for /api/v1 (admin-only).

Reuses cps/admin.py's _delete_user (last-admin + Guest guards + the D4 per-user
data purge) for deletion, and the canonical helper validators
(check_username / valid_password / check_email) for creation, so the SPA and the
legacy admin page enforce identical rules. Role changes guard against demoting
the last admin so an admin can't lock everyone out.
"""
from flask import g, jsonify, request
from sqlalchemy.exc import IntegrityError

from . import api_v1
from .. import calibre_db, ub, constants, config, user_library
from ..cw_login import current_user
from ..cw_babel import sanitize_locale_for_write
from .options import locale_options, book_language_options
from ..usermanagement import login_required_if_no_ano
from ..services import service_tokens
from ..helper import (send_test_mail, valid_email, check_email, check_username, valid_password,
                      generate_password_hash, reset_password)
from ..ui_themes import ALLOWED_THEME_SLUGS, config_theme_code, config_theme_slug, theme_code
from ..ui_font_preferences import (seed_new_user_ui_font_defaults,
                                   validate_default_font_updates)
from ..admin import _delete_user
from ..string_helper import strip_whitespaces
from ..services import page_counts
from ..services.opds_filename import validate_template as validate_opds_filename_template
from ..services.mail_filename import validate_mail_filename_template
from ..services.sidebar_links import parse_links, validate_links

# UI-configuration fields the SPA admin form can read/write natively. Scoped to
# the safe, high-traffic display settings — the deep security config (LDAP,
# OAuth, SMTP, SSL, external binaries) stays on the legacy pages.
#
# config_theme is deliberately NOT here: it travels as a slug, not a raw int
# (see _ui_config_payload / admin_update_config). Sending it as an int is what
# let the admin form invent its own Light=0/Dark=1 numbering and drift out of
# sync with ui_themes.THEME_CODES — the #736 bug.
_UI_CONFIG_INT = ("config_books_per_page", "config_random_books",
                  "config_authors_max", "config_page_count_column")
_UI_CONFIG_STR = ("config_calibre_web_title", "config_default_language",
                  "config_default_locale", "config_server_announcement",
                  "config_opds_filename_template", "config_upload_tags")

_UI_CONFIG_BOOL = ("config_author_sort_as_written", "config_ignore_file_sort",
                   "config_crosspoint_pictures", "config_upload_user_tag",
                   "config_hide_own_ratings")

# SPA role key -> the User.role bitmask bit. ROLE_ANONYMOUS is intentionally
# excluded — it's not an admin-assignable permission.
ROLE_BITS = {
    "admin": constants.ROLE_ADMIN,
    "download": constants.ROLE_DOWNLOAD,
    "upload": constants.ROLE_UPLOAD,
    "edit": constants.ROLE_EDIT,
    "passwd": constants.ROLE_PASSWD,
    "edit_shelfs": constants.ROLE_EDIT_SHELFS,
    "delete_books": constants.ROLE_DELETE_BOOKS,
    "viewer": constants.ROLE_VIEWER,
    "browse_global": constants.ROLE_BROWSE_GLOBAL,
}

# Roles a service token (#548) can neither grant nor reach, except those of
# service_tokens.MANAGEABLE_ROLES that an admin allowed for it (#3350). A token
# picks the password of every account it makes or updates, so whoever holds it
# can sign in as any of them: these rights stay out of its hands by default.
TOKEN_BLOCKED_ROLES = ("admin", "upload", "edit", "delete_books")
TOKEN_BLOCKED_MASK = (constants.ROLE_ADMIN | constants.ROLE_UPLOAD
                      | constants.ROLE_EDIT | constants.ROLE_DELETE_BOOKS
                      | constants.ROLE_ACQUISITION_AUTO_APPROVE)


def _err(code, message, status):
    return jsonify({"error": {"code": code, "message": message}}), status


def _conflict_message(exc):
    """Name the field that actually collided (SQLite reports it as ``user.<column>``)."""
    detail = str(getattr(exc, "orig", exc)).lower()
    if "user.email" in detail:
        return "An account already exists for this email address"
    if "user.name" in detail:
        return "That username is already taken"
    return "An account already exists for this email or username"


def _service_token():
    """The service token (#548) this request runs under, or None for a session."""
    return g.get("api_service_token")


def _require_admin():
    token = _service_token()
    if token is not None:
        # The API gate has already matched the token to this endpoint; check
        # again here so a route reached some other way never trusts it blind.
        if service_tokens.allows(token, request.endpoint):
            return None
        return _err("forbidden", "This token can't be used for this request", 403)
    if not current_user.is_authenticated or current_user.is_anonymous:
        return _err("unauthorized", "You must be signed in", 401)
    if not current_user.role_admin():
        return _err("forbidden", "Admin access required", 403)
    return None


def _serialize_user(u):
    payload = {
        "id": u.id,
        "name": u.name,
        "email": u.email or "",
        "kindle_mail": u.kindle_mail or "",
        "locale": u.locale,
        "default_language": u.default_language,
        "is_guest": u.name == "Guest",
        "roles": {
            **{key: bool(u.role & bit) for key, bit in ROLE_BITS.items()},
            "share_shelfs": bool(getattr(u, "share_shelfs", True)),
        },
    }
    payload.update(user_library.mode_payload(u))
    return payload


def _is_guest(u):
    return u.name == "Guest" or bool(u.role & constants.ROLE_ANONYMOUS)


def _managed_user(user_id):
    """The account as app.db has it now. Another connection may have just given
    it a role a token must not reach, and a cached row would hide that."""
    user = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
    if user is not None and _service_token() is not None:
        ub.session.refresh(user)
    return user


def _token_blocked_mask():
    """TOKEN_BLOCKED_MASK less the roles an admin allowed for this token."""
    mask = TOKEN_BLOCKED_MASK
    for key in service_tokens.managed_roles(_service_token()):
        mask &= ~ROLE_BITS[key]
    return mask


def _hidden_from_token(u):
    """True when a service token must act as if ``u`` does not exist (#548).

    The Guest account and any account holding a role in _token_blocked_mask()
    are out of its reach entirely: it cannot list, change, reset or delete
    them."""
    return _service_token() is not None and (
        bool(u.role & _token_blocked_mask()) or _is_guest(u))


def _trusted_roles_note(u):
    """Names the MANAGEABLE_ROLES ``u`` holds, for the request's log line."""
    held = [key for key in service_tokens.MANAGEABLE_ROLES if u.role & ROLE_BITS[key]]
    return ", roles: %s" % ", ".join(held) if held else ""


def _refuse_blocked_roles(roles, name):
    """A 403 when a service token asks for a role it can't grant, else None."""
    if _service_token() is None or not isinstance(roles, dict):
        return None
    blocked = _token_blocked_mask()
    asked = [key for key in TOKEN_BLOCKED_ROLES
             if roles.get(key) and ROLE_BITS[key] & blocked]
    if not asked:
        return None
    _note("tried to grant %s to '%s'" % (", ".join(asked), name))
    return _err("forbidden", "A service token can't grant these roles: %s"
                % ", ".join(asked), 403)


def _note(text):
    """Attach ``text`` to this token request's log line (no-op for a session)."""
    if _service_token() is not None:
        service_tokens.note(g, text)


def _hidden(user_id):
    _note("tried to reach a hidden account (id %d)" % user_id)
    return _err("not_found", "User not found", 404)


def _other_admin_count(exclude_id):
    return (ub.session.query(ub.User)
            .filter(ub.User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN,
                    ub.User.id != exclude_id)
            .count())


@api_v1.route("/admin/users")
@login_required_if_no_ano
def admin_list_users():
    guard = _require_admin()
    if guard:
        return guard
    users = ub.session.query(ub.User).order_by(ub.User.id.asc()).all()
    # Hide the anonymous/guest row unless anon browsing is on (matches the legacy
    # admin table behaviour).
    items = [_serialize_user(u) for u in users
             if (u.role & constants.ROLE_ANONYMOUS) != constants.ROLE_ANONYMOUS
             and not _hidden_from_token(u)]
    return jsonify({"items": items})


@api_v1.route("/admin/my-library/migrate", methods=["POST"])
@login_required_if_no_ano
def admin_migrate_my_library():
    """Seed once for one account or every non-anonymous account."""
    guard = _require_admin()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    query = ub.session.query(ub.User)
    if user_id is not None:
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            return _err("invalid_request", "user_id must be an integer", 400)
        query = query.filter(ub.User.id == user_id)
    users = query.order_by(ub.User.id.asc()).all()
    if user_id is not None and not users:
        return _err("not_found", "User not found", 404)
    skipped = []
    if user_id is None:
        anonymous_users = [
            user for user in users
            if ((user.role & constants.ROLE_ANONYMOUS)
                == constants.ROLE_ANONYMOUS)
        ]
        users = [
            user for user in users
            if ((user.role & constants.ROLE_ANONYMOUS)
                != constants.ROLE_ANONYMOUS)
        ]
        skipped = [{
            "user_id": int(user.id),
            "name": user.name,
            "status": "skipped_anonymous",
            "seeded_books": 0,
            "membership_count": user_library.membership_count(user.id),
            "library_mode": user_library.mode_for_user(user),
        } for user in anonymous_users]
    results = user_library.migrate_users_to_personal_library(users)
    return jsonify({
        "results": results,
        "accounts": len(results),
        "seeded_books": sum(row["seeded_books"] for row in results),
        "errors": sum(row["status"] == "error" for row in results),
        "skipped": skipped,
        "skipped_accounts": len(skipped),
    })


@api_v1.route("/admin/my-library/intro")
@login_required_if_no_ano
def admin_my_library_intro_state():
    """Server-wide state of the admin "Try My Library" intro card."""
    guard = _require_admin()
    if guard:
        return guard
    return jsonify(user_library.intro_state_payload())


@api_v1.route("/admin/my-library/intro/enable", methods=["POST"])
@login_required_if_no_ano
def admin_my_library_intro_enable():
    """Snapshot, then grant browse-global + personal mode to non-guest users."""
    guard = _require_admin()
    if guard:
        return guard
    try:
        payload, report = user_library.enable_my_library_for_all()
    except user_library.UserLibraryBusy as ex:
        return _err('intro_busy', str(ex), 409)
    except user_library.UserLibraryError as ex:
        return _err('intro_enable_rejected', str(ex), 409)
    return jsonify({
        **payload,
        "results": report,
        "accounts": len(report),
        "seeded_books": sum(row["seeded_books"] for row in report),
        "errors": sum(row["status"] == "error" for row in report),
    })


@api_v1.route("/admin/my-library/intro/undo", methods=["POST"])
@login_required_if_no_ano
def admin_my_library_intro_undo():
    """Restore the snapshot taken at enable time; selections stay dormant."""
    guard = _require_admin()
    if guard:
        return guard
    try:
        payload, restored = user_library.undo_my_library_for_all()
    except user_library.UserLibraryBusy as ex:
        return _err("intro_busy", str(ex), 409)
    except user_library.UserLibraryError as ex:
        return _err("intro_undo_rejected", str(ex), 409)
    return jsonify({**payload, "restored_accounts": restored})


@api_v1.route("/admin/my-library/intro/dismiss", methods=["POST"])
@login_required_if_no_ano
def admin_my_library_intro_dismiss():
    """Permanently dismiss the card (offered only in the enabled state)."""
    guard = _require_admin()
    if guard:
        return guard
    try:
        payload = user_library.dismiss_my_library_admin_intro()
    except user_library.UserLibraryBusy as ex:
        return _err("intro_busy", str(ex), 409)
    except user_library.UserLibraryError as ex:
        return _err("intro_dismiss_rejected", str(ex), 409)
    return jsonify(payload)


@api_v1.route(
    "/admin/users/<int:user_id>/my-library/<int:book_id>",
    methods=["PUT"],
)
@login_required_if_no_ano
def admin_add_book_to_user_library(user_id, book_id):
    """Add one visible global book to a named managed account."""
    guard = _require_admin()
    if guard:
        return guard
    target = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
    if target is None:
        return _err("not_found", "User not found", 404)
    try:
        book = user_library.admin_add_book(target, book_id)
    except user_library.UserLibraryError as ex:
        return _err("library_membership_rejected", str(ex), 409)
    return jsonify({
        "in_my_library": True,
        "user_id": int(target.id),
        "book_id": int(book_id),
        "book_title": book.title,
        "membership_count": user_library.membership_count(target.id),
    })


@api_v1.route("/admin/users/<int:user_id>/reset-password", methods=["POST"])
@login_required_if_no_ano
def admin_reset_user_password(user_id):
    """Generate and email a replacement password without exposing it to SPA."""
    guard = _require_admin()
    if guard:
        return guard
    if _service_token() is None and current_user.id == user_id:
        return _err("conflict", "Use Account settings to change your own password", 409)
    target = _managed_user(user_id)
    if target is not None and _hidden_from_token(target):
        return _hidden(user_id)
    if target is None:
        return _err("not_found", "User not found", 404)
    if target.name == "Guest" or target.role & constants.ROLE_ANONYMOUS:
        return _err("invalid_target", "The Guest password cannot be reset", 409)
    try:
        target_email = valid_email(target.email or "")
    except Exception:
        target_email = ""
    if not target_email:
        return _err("email_required", "This user needs a valid email address", 409)
    if not config.get_mail_server_configured():
        return _err("mail_not_configured", "Configure mail before resetting passwords", 409)
    result, _ = reset_password(user_id)
    if result != 1:
        return _err("reset_failed", "The password was not changed; the reset email could not be queued", 500)
    _note("reset the password of user '%s'" % target.name)
    return jsonify({"ok": True, "message": "A password reset email has been queued."}), 202


def _ui_config_payload():
    return {
        "config_calibre_web_title": config.config_calibre_web_title,
        "config_books_per_page": config.config_books_per_page,
        "config_random_books": config.config_random_books,
        "config_authors_max": config.config_authors_max,
        # A slug from ui_themes (the SSOT the SPA mirrors), never the raw int.
        "config_theme": config_theme_slug(config.config_theme),
        "config_default_language": config.config_default_language,
        "config_default_locale": config.config_default_locale,
        "config_default_ui_font_body": getattr(config, "config_default_ui_font_body", ""),
        "config_default_ui_font_display": getattr(config, "config_default_ui_font_display", ""),
        "config_author_sort_as_written": bool(getattr(config, "config_author_sort_as_written", False)),
        "config_ignore_file_sort": bool(getattr(config, "config_ignore_file_sort", False)),
        "config_hide_own_ratings": bool(getattr(config, "config_hide_own_ratings", False)),
        "config_server_announcement": config.config_server_announcement or "",
        "sidebar_links": parse_links(getattr(config, "config_sidebar_links", "")),
        "config_kindle_usb_enabled": bool(getattr(config, "config_kindle_usb_enabled", False)),
        "config_crosspoint_pictures": bool(getattr(config, "config_crosspoint_pictures", True)),
        "config_upload_user_tag": bool(getattr(config, "config_upload_user_tag", False)),
        "config_upload_tags": getattr(config, "config_upload_tags", "") or "",
        "config_opds_filename_template": getattr(config, "config_opds_filename_template", "") or "",
        "config_page_count_column": getattr(config, "config_page_count_column", 0) or 0,
        "page_count_columns": [{"id": column.id, "name": column.name}
                               for column in page_counts.whole_number_columns(calibre_db)],
        # Shared with the account form so the two settings pages can never
        # disagree about these options again (#886).
        "locales": locale_options(),
        "languages": book_language_options(),
    }


def _mail_configured():
    try:
        return bool(config.get_mail_server_configured())
    except Exception:
        return False


def _mail_payload():
    """Mail settings for the SPA form. The password is WRITE-ONLY — never
    returned; only whether one is set."""
    return {
        "mail_server": config.mail_server or "",
        "mail_port": config.mail_port,
        "mail_use_ssl": config.mail_use_ssl,
        "mail_login": config.mail_login or "",
        "mail_from": config.mail_from or "",
        "mail_size_mb": int((config.mail_size or 0) / 1024 / 1024),
        "mail_filename_template": getattr(config, "mail_filename_template", "") or "",
        "mail_server_type": config.mail_server_type,
        "has_password": bool(getattr(config, "mail_password_e", None)),
        # What the rest of the app gates on (Send to e-reader, password reset),
        # so the form can say whether the saved settings actually count (#2771).
        "mail_configured": _mail_configured(),
        # Gmail OAuth is authorised only on the classic page; the form can only
        # offer to leave it for SMTP, so it needs to know whether it is live.
        "gmail_authorised": bool(getattr(config, "mail_gmail_token", None)),
    }


@api_v1.route("/admin/mailsettings")
@login_required_if_no_ano
def admin_get_mail():
    """Read SMTP settings (admin only). SECURITY: never returns the password."""
    guard = _require_admin()
    if guard:
        return guard
    return jsonify(_mail_payload())


@api_v1.route("/admin/mailsettings", methods=["POST"])
@login_required_if_no_ano
def admin_update_mail():
    """Update SMTP settings (admin only). The password is write-only — set only
    when a non-empty value is supplied. SECURITY-REVIEW: writes a secret; run
    /security-review before merging this branch (CLAUDE.md hard-rule 3c)."""
    guard = _require_admin()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    if "mail_filename_template" in data:
        template = data["mail_filename_template"] if data["mail_filename_template"] is not None else ""
        try:
            validate_mail_filename_template(template)
        except ValueError as error:
            return _err("invalid_request", str(error), 400)
    if "mail_server_type" in data and type(data["mail_server_type"]) not in (int, str):
        return _err("invalid_request", "mail_server_type must be 0 (SMTP) or 1 (Gmail OAuth)", 400)
    numeric = {}
    for key in ("mail_port", "mail_use_ssl", "mail_server_type"):
        if key in data:
            try:
                numeric[key] = int(data[key])
            except (TypeError, ValueError):
                return _err("invalid_request", "%s must be a number" % key, 400)
    if "mail_server_type" in numeric and numeric["mail_server_type"] not in (0, 1):
        return _err("invalid_request", "mail_server_type must be 0 (SMTP) or 1 (Gmail OAuth)", 400)
    if "mail_size_mb" in data:
        try:
            numeric["mail_size"] = int(data["mail_size_mb"]) * 1024 * 1024
        except (TypeError, ValueError):
            return _err("invalid_request", "mail_size_mb must be a number", 400)
    # Complete validation before changing the process's shared settings row.
    for key in ("mail_server", "mail_from", "mail_login", "mail_filename_template"):
        if key in data:
            setattr(config, key, str(data[key] or "").strip())
    for key, value in numeric.items():
        setattr(config, key, value)
    # Write-only password: only overwrite when the admin actually typed a new one.
    if data.get("mail_password"):
        config.mail_password_e = str(data["mail_password"])
    try:
        config.save()
    except Exception as ex:
        return _err("db_error", "Could not save mail settings: %s" % ex, 500)
    return jsonify(_mail_payload())


@api_v1.route("/admin/mailsettings/test", methods=["POST"])
@login_required_if_no_ano
def admin_send_test_mail():
    """Queue a test email to the signed-in admin's own address (#2771), as the
    classic page's "Save and Send Test Email" does. Never takes a recipient, so
    it cannot be used to send mail to anyone else."""
    guard = _require_admin()
    if guard:
        return guard
    if not _mail_configured():
        return _err("mail_not_configured", "Mail is not configured yet", 409)
    if not current_user.email:
        return _err("email_required", "Set your own email address on the Account page first", 409)
    result = send_test_mail(current_user.email, current_user.name)
    if result is not None:
        return _err("send_failed", "There was an error sending the test email: %s" % result, 500)
    return jsonify({"ok": True, "email": current_user.email,
                    "message": "Test email queued for %s, check Tasks for the result" % current_user.email}), 202


@api_v1.route("/admin/config")
@login_required_if_no_ano
def admin_get_config():
    """Read the SPA-editable UI configuration (admin only)."""
    guard = _require_admin()
    if guard:
        return guard
    return jsonify(_ui_config_payload())


@api_v1.route("/admin/config", methods=["POST"])
@login_required_if_no_ano
def admin_update_config():
    """Update the SPA-editable UI configuration. Only the whitelisted display
    fields are writable here; deep/security config stays on the legacy pages."""
    guard = _require_admin()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    try:
        font_updates = validate_default_font_updates(data)
    except ValueError as ex:
        return _err("invalid_request", str(ex), 400)
    if "config_opds_filename_template" in data:
        try:
            validate_opds_filename_template(data["config_opds_filename_template"] if data["config_opds_filename_template"] is not None else "")
        except ValueError as error:
            return _err("invalid_opds_filename_template", str(error), 400)
    sidebar_links = None
    if "sidebar_links" in data:
        try:
            sidebar_links = validate_links(data["sidebar_links"])
        except ValueError as error:
            return _err("invalid_sidebar_links", str(error), 400)
    integer_updates = {}
    for key in _UI_CONFIG_INT:
        if key in data:
            try:
                value = int(data[key])
                if not -(2 ** 63) <= value < 2 ** 63:
                    raise ValueError('Number exceeds the settings database range')
                integer_updates[key] = value
            except (TypeError, ValueError, OverflowError):
                return _err("invalid_request", "%s must be a number" % key, 400)
    if not page_counts.is_choice(calibre_db, integer_updates.get("config_page_count_column", 0)):
        return _err("invalid_request", "Page counts need a custom column for whole numbers", 400)
    if "config_theme" in data:
        # Validated against the SSOT slug set, exactly like the per-account
        # endpoint (cps/api/account.py), so an unknown theme is rejected loudly
        # instead of being stored and silently falling back to dark on read.
        if data["config_theme"] not in ALLOWED_THEME_SLUGS:
            return _err("invalid_request", "Invalid theme option", 400)
        integer_updates['config_theme'] = theme_code(data["config_theme"])
    if "config_kindle_usb_enabled" in data:
        enabled = data["config_kindle_usb_enabled"]
        if not isinstance(enabled, bool):
            return _err("invalid_request", "Kindle USB setting must be a boolean", 400)
        config.config_kindle_usb_enabled = enabled
    for key in _UI_CONFIG_BOOL:
        if key in data:
            if not isinstance(data[key], bool):
                return _err("invalid_request", "%s must be a boolean" % key, 400)
            setattr(config, key, data[key])
    for key, value in integer_updates.items():
        setattr(config, key, value)
    for key in _UI_CONFIG_STR:
        if key in data:
            value = str(data[key] or "")
            setattr(config, key, strip_whitespaces(value) if key in ("config_opds_filename_template", "config_upload_tags") else value)
    for key, value in font_updates.items():
        setattr(config, key, value)
    if sidebar_links is not None:
        config.config_sidebar_links = sidebar_links
    try:
        config.save()
    except Exception as ex:
        return _err("db_error", "Could not save configuration: %s" % ex, 500)
    return jsonify(_ui_config_payload())


@api_v1.route("/admin/users", methods=["POST"])
@login_required_if_no_ano
def admin_create_user():
    """Create a household/library user. Mirrors cps/admin.py _handle_new_user:
    same validators, same config-derived defaults (role, locale, language,
    content restrictions, theme), so a user created here is indistinguishable
    from one created via the legacy admin page."""
    guard = _require_admin()
    if guard:
        return guard

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    password = data.get("password") or ""
    if not name or not password:
        return _err("invalid_request", "Username and password are required", 400)

    new_user = ub.User()
    try:
        new_user.name = check_username(name)                       # raises if taken/invalid
        new_user.password = generate_password_hash(valid_password(password))  # enforces policy
        email = (data.get("email") or "").strip()
        if email:
            new_user.email = check_email(valid_email(email))       # raises if taken/invalid
        if data.get("kindle_mail"):
            new_user.kindle_mail = valid_email(data["kindle_mail"])
    except Exception as ex:  # validators raise generic Exception carrying a message
        return _err("invalid_request", str(ex), 400)

    # Roles: explicit set from the request, else the configured default role.
    roles = data.get("roles")
    denied = _refuse_blocked_roles(roles, name)
    if denied:
        return denied
    if isinstance(roles, dict):
        role = 0
        for key, bit in ROLE_BITS.items():
            if roles.get(key):
                role |= bit
        new_user.role = role
        new_user.share_shelfs = bool(roles.get("share_shelfs", True))
    else:
        new_user.role = config.config_default_role
    if _service_token() is not None:
        # The default role may include rights a token can't grant: drop them.
        new_user.role &= ~_token_blocked_mask()

    # Hygiene: refuse a request locale we do not ship, and do not let an
    # unvalidated config_default_locale seed a new account either. Read-time
    # coercion in get_locale() is the actual boundary (F-011141).
    new_user.locale = (
        sanitize_locale_for_write(data.get("locale"))
        or sanitize_locale_for_write(config.config_default_locale)
        or "en")
    new_user.default_language = data.get("default_language") or config.config_default_language or "all"
    # Inherit the instance's content-visibility defaults + sidebar, like legacy.
    new_user.allowed_tags = config.config_allowed_tags
    new_user.denied_tags = config.config_denied_tags
    new_user.allowed_column_value = config.config_allowed_column_value
    new_user.denied_column_value = config.config_denied_column_value
    new_user.sidebar_view = config.config_default_show
    # Inherit the instance default theme, matching _handle_new_user. The account
    # keeps its own copy from here on — Account -> Theme edits User.theme only.
    new_user.theme = config_theme_code(config.config_theme)
    seed_new_user_ui_font_defaults(new_user, config)

    try:
        ub.session.add(new_user)
        ub.session.commit()
    except IntegrityError as ex:
        ub.session.rollback()
        return _err("conflict", _conflict_message(ex), 409)
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not create user: %s" % ex, 500)

    _note("created user '%s'%s" % (new_user.name, _trusted_roles_note(new_user)))
    return jsonify(_serialize_user(new_user)), 201


@api_v1.route("/admin/users/<int:user_id>", methods=["POST"])
@login_required_if_no_ano
def admin_update_user(user_id):
    guard = _require_admin()
    if guard:
        return guard
    user = _managed_user(user_id)
    if user and _hidden_from_token(user):
        return _hidden(user_id)
    if not user:
        return _err("not_found", "User not found", 404)

    data = request.get_json(silent=True) or {}
    denied = _refuse_blocked_roles(data.get("roles"), user.name)
    if denied:
        return denied

    new_password_hash = None
    if "password" in data:
        password = data.get("password")
        if not isinstance(password, str) or not password:
            return _err("invalid_request", "password must be a non-empty string", 400)
        if _is_guest(user):
            return _err("invalid_target", "The Guest password cannot be set", 409)
        try:
            new_password_hash = generate_password_hash(valid_password(password))
        except Exception as ex:  # the policy check raises with its message
            return _err("invalid_request", str(ex), 400)

    desired_library_mode = data.get(
        "library_mode", user_library.mode_for_user(user)
    )
    if desired_library_mode not in constants.LIBRARY_MODES:
        return _err(
            "invalid_library_mode",
            "library_mode must be 'monolibrary' or 'personal_library'",
            400,
        )
    start_empty = data.get("start_empty", False)
    if not isinstance(start_empty, bool):
        return _err("invalid_request", "start_empty must be true or false", 400)
    if start_empty and "library_mode" not in data:
        return _err(
            "invalid_request", "start_empty requires library_mode", 400
        )
    auto_add = data.get("auto_add_new_books")
    if auto_add is not None and not isinstance(auto_add, bool):
        return _err("invalid_request", "auto_add_new_books must be true or false", 400)
    library_seed_prepared = False
    if (desired_library_mode == constants.LIBRARY_MODE_PERSONAL
            and not bool(user.user_library_seeded)
            and not start_empty):
        try:
            # Seed before applying the rest of this multi-field update so its
            # chunk commits cannot persist half-validated profile changes.
            user_library.prepare_user_library_seed(user)
            library_seed_prepared = True
        except Exception as ex:
            ub.session.rollback()
            return _err("library_seed_failed", str(ex), 400)

    if "roles" in data and isinstance(data["roles"], dict):
        new_role = user.role
        for key, bit in ROLE_BITS.items():
            if key in data["roles"]:
                if data["roles"][key]:
                    new_role |= bit
                else:
                    new_role &= ~bit
        # Lockout guard: never let the last admin lose the admin role.
        losing_admin = (user.role & constants.ROLE_ADMIN) and not (new_role & constants.ROLE_ADMIN)
        if losing_admin and _other_admin_count(user.id) == 0:
            return _err("conflict", "Can't remove admin from the last administrator", 400)
        user.role = new_role
        if "share_shelfs" in data["roles"]:
            user.share_shelfs = bool(data["roles"]["share_shelfs"])

    try:
        if "email" in data:
            new_email = valid_email(data.get("email") or "")
            if new_email and new_email != user.email:
                user.email = check_email(new_email, user.id)  # raises if taken
        if "kindle_mail" in data:
            user.kindle_mail = valid_email(data.get("kindle_mail") or "")
        if "locale" in data and data["locale"]:
            validated_locale = sanitize_locale_for_write(data["locale"])
            if not validated_locale:
                return _err("invalid_request", "Unsupported locale", 400)
            user.locale = validated_locale
        if "default_language" in data and data["default_language"]:
            user.default_language = data["default_language"]
        if "library_mode" in data:
            user_library.set_library_mode(
                user,
                desired_library_mode,
                seed_rows_prepared=library_seed_prepared,
                commit=False,
                start_empty=start_empty,
            )
            user_library.mark_response_user_specific()
        if auto_add is not None:
            user_library.set_auto_add(user, auto_add)
        if new_password_hash is not None:
            user.password = new_password_hash
    except Exception as ex:  # validators raise generic Exception with a message
        ub.session.rollback()
        code = ("library_mode_rejected"
                if isinstance(ex, user_library.UserLibraryError)
                else "invalid_request")
        return _err(code, str(ex), 400)

    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        return _err("db_error", "Could not save user: %s" % ex, 500)

    _note("updated user '%s'%s%s" % (
        user.name, ", password set" if new_password_hash is not None else "",
        _trusted_roles_note(user)))
    return jsonify(_serialize_user(user))


@api_v1.route("/admin/users/<int:user_id>/delete", methods=["POST"])
@login_required_if_no_ano
def admin_delete_user(user_id):
    guard = _require_admin()
    if guard:
        return guard
    if _service_token() is None and user_id == int(current_user.id):
        return _err("conflict", "You can't delete your own account here", 400)
    user = _managed_user(user_id)
    if user and _hidden_from_token(user):
        return _hidden(user_id)
    if not user:
        return _err("not_found", "User not found", 404)
    name = user.name
    try:
        # _delete_user enforces the last-admin + Guest guards and purges
        # everything app.db holds for the account (cps/user_account_data.py).
        _delete_user(user)
    except Exception as ex:
        ub.session.rollback()
        return _err("conflict", str(ex), 400)
    _note("deleted user '%s'" % name)
    return "", 204
