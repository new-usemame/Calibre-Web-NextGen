# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""How the library looks and what new accounts start with: the classic "UI
Configuration" page for the new UI (#584, admin only).

``_sections()`` describes the settings (see ``settings_fields``). What changed goes
through ``cps.admin.save_view_configuration``, the function behind the classic
form, so both pages check and store a setting the same way.
"""
from flask import jsonify
from flask_babel import gettext as _
from werkzeug.datastructures import MultiDict

from . import api_v1
from .. import config, constants
from ..admin import SettingRefused, custom_column_choices, restricted_column_datatype, save_view_configuration
from ..render_template import get_sidebar_config
from ..services.restriction_columns import BOOL_CHOICES, normalize_bool_token
from ..services.sidebar_links import parse_links, validate_links
from ..ui_themes import config_theme_slug, theme_code
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin
from .options import book_language_options, locale_options
from .settings_fields import Fields, changed_values

# The classic form sends these together, so an unticked box can be told from a missing one.
TOGETHER = {
    "sort_settings_present": ("config_author_sort_as_written", "config_ignore_file_sort"),
    "own_ratings_present": ("config_hide_own_ratings",),
    "support_settings_present": ("config_show_project_support", "config_support_url", "config_support_label"),
    "": ("config_opds_filename_template", "config_crosspoint_pictures"),
}
# Only the new UI has these.
NEW_UI_ONLY = ("config_upload_tags", "config_upload_user_tag", "config_kindle_usb_enabled")
RESTRICTIONS = ("config_allowed_tags", "config_denied_tags",
                "config_allowed_column_value", "config_denied_column_value")

_fields = Fields(lambda key: getattr(config, key, None))
_bool, _text, _number, _choice = _fields.switch, _fields.text, _fields.number, _fields.choice


def _roles():
    return [
        ("admin_role", _("Admin User")), ("download_role", _("Allow Downloads")),
        ("viewer_role", _("Allow eBook Viewer")), ("browse_global_role", _("Browse global library")),
        ("upload_role", _("Allow Uploads")), ("edit_role", _("Allow Edit")),
        ("delete_role", _("Allow Delete Books")), ("passwd_role", _("Allow Changing Password")),
        ("edit_shelf_role", _("Allow Editing Public Shelves")),
        ("acquisition_access_role", _("Book sources: can browse and request")),
        ("acquisition_auto_approve_role", _("Book sources: no approval needed")),
    ]


def sidebar_entries():
    """The entries of the sidebar a new account can start with or without."""
    sidebar, _simple = get_sidebar_config({"conf": config})
    entries = [(entry["visibility"], entry["show_text"]) for entry in sidebar if entry["config_show"]]
    return entries + [(constants.DETAIL_RANDOM, _("Show Random Books in Detail View"))]


def _column_choice(key, label, columns, help_text):
    return _choice(key, label, [(0, _("None"))] + [(column.id, column.name) for column in columns], help_text,
                   value=getattr(config, key, 0) or 0)


def _custom_columns():
    columns = custom_column_choices()
    fields = [
        _column_choice("config_read_column", _("Link Read/Unread Status to Calibre Column"), columns["read"],
                       _("Sync read/unread status with a Calibre boolean custom column.")),
        _column_choice("config_page_count_column", _("Save fetched page counts in"), columns["page_count"],
                       _("Fetching metadata then fills this column. Only custom columns for whole numbers are listed.")),
    ]
    if columns["sortable"]:
        fields.append(_fields.several(
            "config_sortable_custom_columns", _("Lists can be sorted by"),
            [(column.id, column.name) for column in columns["sortable"]],
            value=[part for part in (config.config_sortable_custom_columns or "").split(",") if part]))
    fields += [
        _text("config_columns_to_ignore", _("Regular Expression for Ignoring Columns"),
              _("Regex pattern to hide custom columns from being displayed in the UI.")),
        _column_choice("config_restricted_column", _("View Restrictions based on Calibre column"), columns["restrict"],
                       _("Restrict book visibility based on values in a Calibre text, enumeration, or Boolean custom column. Boolean columns distinguish Yes, No, and Undefined.")),
    ]
    automatic = _("Automatic follows the hierarchy preference in Calibre. Older libraries without that preference infer the hierarchy from their values. Choose an explicit mode to override it for this website.")
    for column in columns["hierarchy"]:
        fields.append(_choice(
            "cc_hierarchy_mode_%s" % column["id"], _("Hierarchy of “%(name)s”", name=column["name"]),
            [("auto", _("Automatic")), ("hierarchical", _("Always a hierarchy")), ("flat", _("Never a hierarchy"))],
            automatic, value=column["mode"]))
        automatic = ""  # once is enough
    return {"key": "custom-columns", "title": _("Custom columns"), "fields": fields}


def restriction_fields(fields, read, prefix="", **column_more):
    """Which books an account may see: four settings stored as comma-separated texts."""
    def stored(key):
        return [part for part in (read(prefix + key) or "").split(",") if part]

    made = [
        fields.text(prefix + "allowed_tags", _("Only books with these tags"),
                    _("Separate several with commas. Leave empty to show books with any tag."),
                    suggest="tags", value=", ".join(stored("allowed_tags"))),
        fields.text(prefix + "denied_tags", _("Never books with these tags"), _("Separate several with commas."),
                    suggest="tags", value=", ".join(stored("denied_tags"))),
    ]
    if not config.config_restricted_column:
        return made
    states = [(token, _(name)) for token, name in BOOL_CHOICES]
    yes_no = restricted_column_datatype(config.config_restricted_column) == "bool"
    for key, label in (("allowed_column_value", _("Only books with these values in the restriction column")),
                       ("denied_column_value", _("Never books with these values in the restriction column"))):
        if yes_no:
            made.append(fields.several(prefix + key, label, states, **column_more,
                                       value=[normalize_bool_token(part) or part for part in stored(key)]))
        else:
            made.append(fields.text(prefix + key, label, _("Separate several with commas."), **column_more,
                                    value=", ".join(stored(key))))
    return made


def _new_accounts():
    fonts = [("", _("Default (System Sans-Serif)")), ("system-sans", _("System Sans-Serif")),
             ("serif", _("Bookish Serif")), ("mono", _("Monospace"))]
    shown = sidebar_entries()
    fields = [
        _fields.several("default_roles", _("Permissions"), _roles(),
                        value=[key for key, _label in _roles() if config.config_default_role & constants.ALL_ROLES[key]]),
        _choice("config_theme", _("Default theme for new accounts"), [
            ("system", _("System")), ("light", _("Light")), ("dark", _("Dark")), ("sepia", _("Sepia")),
            ("high-contrast", _("High contrast")), ("midnight", _("Midnight (AMOLED)")),
        ], _("Applies to accounts created from now on. Everyone picks their own under Account → Theme."),
                value=config_theme_slug(config.config_theme)),
        _choice("config_default_locale", _("Default interface language"),
                [(option["id"], option["name"]) for option in locale_options()]),
        _choice("config_default_language", _("Default book language"),
                [(option["id"], option["name"]) for option in book_language_options()],
                _("Default book language filter for new users.")),
        _choice("config_default_ui_font_body", _("Default UI body font for new users"), fonts,
                value=getattr(config, "config_default_ui_font_body", "") or ""),
        _choice("config_default_ui_font_display", _("Default UI display font for new users"), fonts,
                _("Applies to accounts created from now on. Each user can change these fonts under Account settings."),
                value=getattr(config, "config_default_ui_font_display", "") or ""),
        _fields.several("default_sidebar", _("Shown in the sidebar"), shown,
                        value=[str(flag) for flag, _label in shown if constants.has_flag(config.config_default_show, flag)]),
    ]
    # The values belong to the column that is saved, not to one just picked.
    fields += restriction_fields(_fields, lambda key: getattr(config, key), "config_",
                                 when=[["config_restricted_column", str(config.config_restricted_column)]])
    return {"key": "new-accounts", "title": _("Default Settings for New Users"), "fields": fields}


def _sections():
    own_support = [["config_show_project_support", False]]
    return [
        {"key": "site", "title": _("Site Customization"), "fields": [
            _text("config_calibre_web_title", _("Site title"), _("The title displayed in the browser tab and navbar."),
                  required=True),
            _text("config_server_announcement", _("Server announcement (shown to all users)"),
                  _("Up to 500 characters. HTML is escaped. Each user dismisses the banner independently; editing the text re-shows it for everyone."),
                  rows=2, maxlength=500),
            _fields.links("config_sidebar_links", _("Sidebar links"), value=parse_links(config.config_sidebar_links)),
            _bool("config_show_project_support", _("Show Calibre-Web NextGen support links to readers"),
                  _("When enabled, readers see the project support links. Administrators always see them.")),
            _text("config_support_url", _("Your support URL"),
                  _("When project support links are hidden, readers can use this destination instead. Leave blank to hide those links without a replacement. Use an absolute HTTP or HTTPS URL without username or password."),
                  when=own_support, maxlength=2048),
            _text("config_support_label", _("Your support link label"),
                  _("Up to 80 characters. If left blank while a URL is set, the link says “Contact support”."),
                  when=own_support, maxlength=80),
            _text("config_custom_css", _("Custom CSS"),
                  _("Injected into every page as the last stylesheet, so it overrides the built-in themes. Applies to all users. Leave blank to disable."),
                  rows=6, maxlength=200000),
        ]},
        {"key": "lists", "title": _("Lists and book pages"), "fields": [
            _number("config_books_per_page", _("Books per page"), 1, 200,
                    _("Number of books to display per page in list views (1-200).")),
            _number("config_random_books", _("Random books shown"), 0, 30),
            _number("config_authors_max", _("Max authors shown"), 0, 999,
                    _("Maximum number of authors to show in book details before truncating. Set to 0 to disable.")),
            _bool("config_hide_own_ratings", _("Hide personal ratings and reviews on book pages"),
                  _("Applies to accounts that have not chosen for themselves. Each reader can turn them back on in their account.")),
        ]},
        {"key": "sorting", "title": _("Sorting"), "fields": [
            _bool("config_author_sort_as_written", _("Sort authors by name as written"),
                  _("Files Jane Austen under J instead of A. Applies when a book is added or edited, and moves that author's other books too.")),
            _bool("config_ignore_file_sort", _("Ignore sort names in imported files"),
                  _("New books always use this library's sorting, even if the file has its own sort title or author.")),
            _text("config_title_regex", _("Regular Expression for Title Sorting"),
                  _("Regex to strip prefixes from titles for proper sorting (e.g., \"The\", \"A\", \"An\").")
                  + " " + _("Leave empty to sort titles as written.")),
        ]},
        _custom_columns(),
        {"key": "uploads", "title": _("Uploads"), "fields": [
            _text("config_upload_tags", _("Tags for uploaded books"),
                  _("Added to new books uploaded in the browser. Separate several with commas."),
                  suggest="tags", maxlength=1024),
            _bool("config_upload_user_tag", _("Tag uploaded books with the uploader's name"),
                  _("Books uploaded in the browser get the tag user/NAME. Books from the ingest folder do not.")),
        ]},
        {"key": "reading-apps", "title": _("Reading apps and devices"), "fields": [
            _text("config_opds_filename_template", _("OPDS download filename template"),
                  _("Leave blank to keep the current title and first-author filename. Do not include the file extension.")
                  + " " + _("Missing metadata becomes empty text. Title and series use their sort names. Slashes become underscores, not folders."),
                  maxlength=1024, placeholder="{author_sort} - {title} ({id})", details={
                      "title": _("Filename template fields and examples"),
                      "lines": [
                          ["", "{author_sort}, {authors}, {id}, {isbn}, {languages}, {last_modified}, {pubdate}, {publisher}, {rating}, {series}, {series_index}, {tags}, {timestamp}, {title}, {#custom_field}"],
                          [_("First character:"), "{author_sort[0]}"],
                          [_("Padded series number:"), "{series_index:0>3s}"],
                          [_("Example:"), "{series:|| - }{series_index:0>3s|| - }{title}"],
                          [_("In KOReader, enable Use server filenames for the OPDS catalog."), ""],
                      ]}),
            _choice("config_opds_default_locale", _("OPDS Default Locale for Anonymous Clients"),
                    [("", _("(none — fall back to English)"))] + [(option["id"], option["name"]) for option in locale_options()],
                    _("Used for anonymous OPDS feed responses when the client does not send an Accept-Language header and the request does not include a ?lang= override. Authenticated users keep their own selected locale."),
                    value=config.config_opds_default_locale or ""),
            _bool("config_crosspoint_pictures", _("Shrink pictures for CrossPoint readers"),
                  _("EPUBs that an Xteink or similar reader running CrossPoint, or a fork of it such as CrossInk, downloads from the OPDS catalog get grayscale pictures sized for its screen. The text and the files in your library stay as they are.")),
            _bool("config_kindle_usb_enabled", _("Enable Kindle USB (experimental)"),
                  _("Use Chrome or Edge over HTTPS or on localhost. This lets signed-in readers with download permission manage files on a connected Kindle.")),
        ]},
        _new_accounts(),
    ]


def comma_list(value):
    """How restrictions are stored, from a text or a list."""
    parts = value if isinstance(value, list) else str(value).split(",")
    return ",".join(dict.fromkeys(part.strip() for part in parts if part.strip()))


def _as_form(changes, now):
    """The classic form with what changed, and what that form can't leave out.

    ``now`` holds every setting of the page, changes included.
    """
    form = MultiDict()

    def tick(names):
        for name in names:
            form.add(name, "on")

    # Without these the classic form clears them.
    tick(now["default_roles"])
    offered = {flag for flag, _label in sidebar_entries()}
    tick("show_%d" % (1 << bit) for bit in range(config.config_default_show.bit_length())
         if config.config_default_show & (1 << bit) and (1 << bit) not in offered)
    for flag in now["default_sidebar"]:
        tick(["Show_detail_random" if int(flag) == constants.DETAIL_RANDOM else "show_%s" % flag])
    for column in now.get("config_sortable_custom_columns", []):
        form.add("config_sortable_custom_columns", column)

    sent = set(changes)
    for present, keys in TOGETHER.items():
        if sent & set(keys):
            sent |= set(keys)
            if present:
                form[present] = "1"
    for key in sent - {"default_roles", "default_sidebar", "config_sortable_custom_columns"}:
        value = now[key]
        if key == "config_theme":
            value = theme_code(value)
        elif key == "config_sidebar_links":
            try:
                value = validate_links([link for link in value if link["name"].strip() or link["url"].strip()])
            except ValueError:
                raise SettingRefused(_("Each link needs an address that starts with http://, https:// or /.")) from None
        if value is not False:
            form[key] = "on" if value is True else str(value)
    return form


@api_v1.route("/admin/display")
@login_required_if_no_ano
def admin_display_settings():
    guard = _require_admin()
    if guard:
        return guard
    return jsonify({"sections": _sections()})


@api_v1.route("/admin/display", methods=["POST"])
@login_required_if_no_ano
def admin_save_display_settings():
    """Save the settings in ``values``; the ones left out stay as they are."""
    guard = _require_admin()
    if guard:
        return guard
    sections = _sections()
    changes, error = changed_values(sections)
    if error:
        return error
    now = {field["key"]: field["value"] for section in sections for field in section["fields"]} | changes
    if "acquisition_auto_approve_role" in now["default_roles"] and "acquisition_access_role" not in now["default_roles"]:
        return _err("not_saved", _("“No approval needed” only works together with “can browse and request”."), 400)
    own = {key: changes.pop(key) for key in (*NEW_UI_ONLY, *RESTRICTIONS) if key in changes}
    try:
        notes = save_view_configuration(_as_form(changes, now)) if changes else []
    except SettingRefused as refused:
        return _err("not_saved", str(refused), 400)
    if own:
        for key, value in own.items():
            setattr(config, key, value if isinstance(value, bool)
                    else value.strip() if key == "config_upload_tags" else comma_list(value))
        config.save()
    return jsonify({"sections": _sections(), "notes": notes})
