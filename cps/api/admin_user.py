# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The settings of one account, for administrators (#584).

What the classic "Edit user" page holds besides the permissions and the choice
between the global library and My Library: those are on the account's card.
"""
from flask import jsonify
from flask_babel import gettext as _
from sqlalchemy.exc import IntegrityError

from . import api_v1
from .. import config, constants, ub
from ..cw_babel import sanitize_locale_for_write
from ..helper import check_email, check_username, generate_password_hash, valid_email, valid_password
from ..kobo_sync_status import needs_shelf_reconciliation, reconcile_shelves_safely
from ..services import sign_ins
from ..usermanagement import login_required_if_no_ano
from .admin import _conflict_message, _err, _is_guest, _managed_user, _require_admin
from .admin_display import comma_list, restriction_fields, sidebar_entries
from .options import book_language_options, locale_options
from .settings_fields import Fields, changed_values

RESTRICTIONS = ("allowed_tags", "denied_tags", "allowed_column_value", "denied_column_value")
# Stored as given: the page's own checks are enough.
AS_GIVEN = ("default_language", "allow_additional_ereader_emails", "auto_send_enabled",
            "kobo_only_shelves_sync", "kobo_two_way_annotation_sync", "opds_only_shelves_sync",
            "opds_shelves_newest_first")


def _sections(user):
    guest = _is_guest(user)
    fields = Fields(lambda key: getattr(user, key, None))
    book_language = fields.choice("default_language", _("Language of Books"),
                                  [(option["id"], option["name"]) for option in book_language_options()])
    entries = sidebar_entries()
    sections = [
        {"key": "books", "title": _("Books this account can see"), "fields": [
            *restriction_fields(fields, lambda key: getattr(user, key)), book_language]},
        {"key": "sidebar", "title": _("Sidebar Display Settings"), "fields": [
            fields.several("sidebar_view", _("Shown in the sidebar"), entries,
                           value=[str(flag) for flag, _label in entries if constants.has_flag(user.sidebar_view, flag)])]},
    ]
    if guest:  # nobody signs in as the Guest or sends it a book
        return sections

    syncing = [
        fields.switch("opds_only_shelves_sync", _("Expose only books in selected shelves to OPDS")),
        fields.switch("opds_shelves_newest_first", _("List the newest books first in OPDS shelves"),
                      _("This helps KOReader’s OPDS sync find new books.")),
    ]
    if config.config_kobo_sync:
        syncing.insert(0, fields.switch(
            "kobo_only_shelves_sync", _("Sync only books in selected shelves with Kobo"),
            _("New accounts sync only selected shelves. If no books arrive, add books to a shelf and enable its Kobo sync mark. Uncheck this to sync your whole library.")))
        if config.config_kobo_two_way_annotation_sync:
            syncing.insert(1, fields.switch(
                "kobo_two_way_annotation_sync", _("Give each Kobo its own highlights back"),
                _("Off by default. A Kobo that loses a book’s highlights, for example after the book is downloaded again, gets them back. Each Kobo only gets the highlights made on it. An administrator also has to allow this for the server.")))
    return [
        {"key": "account", "title": _("Account Information"), "fields": [
            fields.text("name", _("Username"), required=True, maxlength=64),
            fields.text("email", _("Email"), maxlength=120),
            fields.secret("password", _("New password"), value=None, removable=False),
            fields.choice("locale", _("Interface Language"),
                          [(option["id"], option["name"]) for option in locale_options()]),
        ]},
        sections[0],
        {"key": "ereader", "title": _("eReader Configuration"), "fields": [
            fields.text("kindle_mail", _("Send to eReader Email Address"),
                        _("Email address(es) for your eReader devices. Separate multiple addresses with commas.")),
            fields.text("kindle_mail_subject", _("Send to eReader Subject"), maxlength=256),
            fields.switch("allow_additional_ereader_emails", _("Enable Send-to-eReader Pop-up Modal"),
                          _("When disabled, emails will be sent to all configured eReader addresses without prompting.")),
            fields.switch("auto_send_enabled", _("Automatically send new books to my eReader(s)"),
                          _("When enabled, newly ingested books will be automatically sent to all configured eReader email addresses above.")),
        ]},
        {"key": "sync", "title": _("Sync"), "fields": syncing},
        sections[1],
    ]


def _store(user, changes):
    """Apply checked values; the validators raise with a message for the admin."""
    if "name" in changes:
        user.name = check_username(changes["name"], user.id)
    if "email" in changes:
        user.email = check_email(changes["email"], user.id)
    if "password" in changes:
        user.password = generate_password_hash(valid_password(changes["password"]))
        sign_ins.end_others(user.id)
    if "locale" in changes:
        user.locale = sanitize_locale_for_write(changes["locale"]) or user.locale
    if "kindle_mail" in changes:
        user.kindle_mail = valid_email(changes["kindle_mail"])
    if "kindle_mail_subject" in changes:
        user.kindle_mail_subject = changes["kindle_mail_subject"].strip()
    if "sidebar_view" in changes:
        offered = sum(flag for flag, _label in sidebar_entries())
        user.sidebar_view = (user.sidebar_view & ~offered) | sum(int(flag) for flag in changes["sidebar_view"])
    for key in RESTRICTIONS:
        if key in changes:
            setattr(user, key, comma_list(changes[key]))
    for key in AS_GIVEN:
        if key in changes:
            value = changes[key]
            setattr(user, key, int(value) if key.endswith("_sync") else value)


@api_v1.route("/admin/users/<int:user_id>/settings")
@login_required_if_no_ano
def admin_user_settings(user_id):
    guard = _require_admin()
    if guard:
        return guard
    user = _managed_user(user_id)
    if not user:
        return _err("not_found", _("User not found"), 404)
    return jsonify({"sections": _sections(user)})


@api_v1.route("/admin/users/<int:user_id>/settings", methods=["POST"])
@login_required_if_no_ano
def admin_save_user_settings(user_id):
    """Save the settings in ``values``; the ones left out stay as they are."""
    guard = _require_admin()
    if guard:
        return guard
    user = _managed_user(user_id)
    if not user:
        return _err("not_found", _("User not found"), 404)
    changes, error = changed_values(_sections(user))
    if error:
        return error
    kobo_shelves_was_on = user.kobo_only_shelves_sync
    try:
        _store(user, changes)
        ub.session.commit()
    except IntegrityError as reason:
        ub.session.rollback()
        return _err("conflict", _conflict_message(reason), 409)
    except Exception as reason:  # the validators raise plain exceptions with a message
        ub.session.rollback()
        return _err("invalid_request", str(reason), 400)
    if needs_shelf_reconciliation(kobo_shelves_was_on, user.kobo_only_shelves_sync):
        reconcile_shelves_safely(user.id)
    return jsonify({"sections": _sections(user)})
