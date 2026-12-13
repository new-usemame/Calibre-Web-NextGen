# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from flask import render_template, g, abort, request, flash, current_app, url_for
from flask_babel import gettext as _
from flask_babel import get_locale
import polib
from werkzeug.local import LocalProxy
from .cw_login import current_user
from sqlalchemy.sql.expression import or_

from . import config, constants, logger, ub
from .custom_column_visibility import browsable_columns, is_cc_visible
from .ub import User
from .duplicate_notice import duplicate_setup_notice_dismissed
from .translation_notice import last_notified, record_notified

# CWA specific imports
from datetime import datetime
import os.path

from cps.cwa_db_loader import load_cwa_db
CWA_DB = load_cwa_db().CWA_DB


log = logger.create()


def _duplicate_setup_notice_dismissed():
    return duplicate_setup_notice_dismissed(getattr(current_user, 'id', 'unknown'))


def _build_duplicate_notification(duplicate_groups, user_id, notifications_enabled,
                                  scan_pending=False):
    """Build the "Duplicates found" popup payload from the duplicate cache.

    ``cwa_duplicate_cache`` is serialized at scan time, so it does not reflect
    books the user has since archived or hidden, or that were deleted from the
    library entirely (e.g. in Calibre desktop). ``/duplicates/status`` already
    re-validates it against the user's live view; this render path is the
    cache's *second* consumer — injected into every classic page render — and
    did not, so the popup kept naming books a fresh scan and the /duplicates
    page both agreed were gone (fork #1167).

    Route through the same two helpers the status endpoint uses so the two
    consumers cannot drift again: ``filter_dismissed_groups`` (matches on the
    stable ``duplicate_key``, not the volatile ``group_hash``) and then
    ``filter_visible_duplicate_groups`` (drops groups with fewer than two books
    still visible, and trims the count of those that merely shrank).

    The import is deliberately lazy: ``cps.duplicates`` imports
    ``render_title_template`` from this module, so a module-level import would
    be circular.
    """
    payload = {
        "enabled": bool(notifications_enabled),
        "count": 0,
        "preview": [],
        "cached": True,
        "stale": bool(scan_pending),
    }
    groups = duplicate_groups or []
    # The two filters degrade independently and deliberately: a dismissal is an
    # explicit user preference, so a failure in the (later, DB-heavier)
    # visibility check must not discard it and resurrect groups the user
    # already dismissed. Only a failure of the dismissal filter itself leaves
    # the raw cache as the sole option.
    try:
        from .duplicates import filter_dismissed_groups
        groups = filter_dismissed_groups(groups, user_id)
    except Exception as e:
        log.debug("[cwa-duplicates] Failed to filter dismissed duplicate groups: %s", str(e))
        groups = duplicate_groups or []

    try:
        from .duplicates import filter_visible_duplicate_groups
        groups = filter_visible_duplicate_groups(groups, user_id)
    except Exception as e:
        # This runs on every page render — keep the dismissal-filtered groups
        # rather than 500-ing the whole site.
        log.debug("[cwa-duplicates] Failed to re-validate duplicate cache: %s", str(e))

    payload["count"] = len(groups)
    payload["preview"] = [
        {
            'title': group.get('title', ''),
            'author': group.get('author', ''),
            'count': group.get('count', 0),
            'hash': group.get('group_hash', ''),
        }
        for group in groups[:3]
    ]
    return payload


def duplicate_index_setup_notification(settings, cwa_db=None):
    if duplicate_setup_notice_dismissed(getattr(current_user, 'id', 'unknown')):
        return False

    try:
        from cps.duplicate_index import duplicate_index_needs_manual_full_scan, library_has_books

        if not library_has_books():
            return False
        if not duplicate_index_needs_manual_full_scan(settings):
            return False
    except Exception as e:
        log.debug("[cwa-duplicates] Failed to check duplicate setup notification state: %s", str(e))
        return False

    try:
        message = _(
            "Duplicate scanning needs a one-time full scan before fast duplicate checks can run after imports "
            "and metadata changes. "
        )
        flash(message, category="duplicate_scan_setup")
        return True
    except Exception as e:
        log.debug("[cwa-duplicates] Failed to show duplicate index setup notification: %s", str(e))
        return False


def get_sidebar_config(kwargs=None):
    kwargs = kwargs or []
    simple = bool([e for e in ['kindle', 'tolino', "kobo", "bookeen"]
                   if (e in request.headers.get('User-Agent', "").lower())])
    if 'content' in kwargs:
        content = kwargs['content']
        content = isinstance(content, (User, LocalProxy)) and not content.role_anonymous()
    else:
        content = 'conf' in kwargs
    sidebar = list()
    library_label = (
        _('My Library')
        if bool(getattr(current_user, 'has_own_library', False))
        else _('Library')
    )
    sidebar.append({"glyph": "glyphicon-book", "text": library_label, "link": 'web.books_list', "id": "new",
                    "visibility": constants.SIDEBAR_RECENT, 'public': True, "page": "root",
                    "show_text": _('Show recent books'), "config_show":False})
    sidebar.append({"glyph": "glyphicon-fire", "text": _('Hot Books'), "link": 'web.books_list', "id": "hot",
                    "visibility": constants.SIDEBAR_HOT, 'public': True, "page": "hot",
                    "show_text": _('Show Hot Books'), "config_show": True})
    if current_user.role_admin():
        sidebar.append({"glyph": "glyphicon-download", "text": _('Downloaded Books'), "link": 'web.download_list',
                        "id": "download", "visibility": constants.SIDEBAR_DOWNLOAD, 'public': (not current_user.is_anonymous),
                        "page": "download", "show_text": _('Show Downloaded Books'),
                        "config_show": content})
    else:
        sidebar.append({"glyph": "glyphicon-download", "text": _('Downloaded Books'), "link": 'web.books_list',
                        "id": "download", "visibility": constants.SIDEBAR_DOWNLOAD, 'public': (not current_user.is_anonymous),
                        "page": "download", "show_text": _('Show Downloaded Books'),
                        "config_show": content})
    sidebar.append(
        {"glyph": "glyphicon-star", "text": _('Top Rated Books'), "link": 'web.books_list', "id": "rated",
         "visibility": constants.SIDEBAR_BEST_RATED, 'public': True, "page": "rated",
         "show_text": _('Show Top Rated Books'), "config_show": True})
    sidebar.append({"glyph": "glyphicon-eye-open", "text": _('Read Books'), "link": 'web.books_list', "id": "read",
                    "visibility": constants.SIDEBAR_READ_AND_UNREAD, 'public': (not current_user.is_anonymous),
                    "page": "read", "show_text": _('Show Read and Unread'), "config_show": content})
    sidebar.append(
        {"glyph": "glyphicon-eye-close", "text": _('Unread Books'), "link": 'web.books_list', "id": "unread",
         "visibility": constants.SIDEBAR_READ_AND_UNREAD, 'public': (not current_user.is_anonymous), "page": "unread",
         "show_text": _('Show unread'), "config_show": False})
    sidebar.extend([
        {"glyph": "glyphicon-book", "text": _('Currently Reading'),
         "link": 'web.books_list', "id": "in_progress",
         "visibility": constants.SIDEBAR_READ_AND_UNREAD,
         'public': (not current_user.is_anonymous), "page": "in_progress",
         "show_text": _('Show Currently Reading Books'), "config_show": False},
        {"glyph": "glyphicon-fast-forward", "text": _('Did not finish'),
         "link": 'web.books_list', "id": "did_not_finish",
         "visibility": constants.SIDEBAR_READ_AND_UNREAD,
         'public': (not current_user.is_anonymous), "page": "did_not_finish",
         "show_text": _('Show Books You Did Not Finish'), "config_show": False},
        {"glyph": "glyphicon-pause", "text": _('On hold'),
         "link": 'web.books_list', "id": "on_hold",
         "visibility": constants.SIDEBAR_READ_AND_UNREAD,
         'public': (not current_user.is_anonymous), "page": "on_hold",
         "show_text": _('Show Books On Hold'), "config_show": False},
    ])
    sidebar.append({"glyph": "glyphicon-random", "text": _('Discover'), "link": 'web.books_list', "id": "rand",
                    "visibility": constants.SIDEBAR_RANDOM, 'public': True, "page": "discover",
                    "show_text": _('Show Random Books'), "config_show": True})
    sidebar.append({"glyph": "glyphicon-inbox", "text": _('Tags'), "link": 'web.category_list', "id": "cat",
                    "visibility": constants.SIDEBAR_CATEGORY, 'public': True, "page": "category",
                    "show_text": _('Show Tags Section'), "config_show": True})
    sidebar.append({"glyph": "glyphicon-bookmark", "text": _('Series'), "link": 'web.series_list', "id": "serie",
                    "visibility": constants.SIDEBAR_SERIES, 'public': True, "page": "series",
                    "show_text": _('Show Series Section'), "config_show": True})
    sidebar.append({"glyph": "glyphicon-user", "text": _('Authors'), "link": 'web.author_list', "id": "author",
                    "visibility": constants.SIDEBAR_AUTHOR, 'public': True, "page": "author",
                    "show_text": _('Show Author Section'), "config_show": True})
    sidebar.append(
        {"glyph": "glyphicon-text-size", "text": _('Publishers'), "link": 'web.publisher_list', "id": "publisher",
         "visibility": constants.SIDEBAR_PUBLISHER, 'public': True, "page": "publisher",
         "show_text": _('Show Publisher Section'), "config_show":True})
    sidebar.append({"glyph": "glyphicon-flag", "text": _('Languages'), "link": 'web.language_overview', "id": "lang",
                    "visibility": constants.SIDEBAR_LANGUAGE, 'public': (current_user.filter_language() == 'all'),
                    "page": "language",
                    "show_text": _('Show Language Section'), "config_show": True})
    sidebar.append({"glyph": "glyphicon-star-empty", "text": _('Ratings'), "link": 'web.ratings_list', "id": "rate",
                    "visibility": constants.SIDEBAR_RATING, 'public': True,
                    "page": "rating", "show_text": _('Show Ratings Section'), "config_show": True})
    sidebar.append({"glyph": "glyphicon-file", "text": _('File formats'), "link": 'web.formats_list', "id": "format",
                    "visibility": constants.SIDEBAR_FORMAT, 'public': True,
                    "page": "format", "show_text": _('Show File Formats Section'), "config_show": True})
    sidebar.append(
        {"glyph": "glyphicon-trash", "text": _('Archived Books'), "link": 'web.books_list', "id": "archived",
         "visibility": constants.SIDEBAR_ARCHIVED, 'public': (not current_user.is_anonymous), "page": "archived",
         "show_text": _('Show Archived Books'), "config_show": content})
    sidebar.append(
        {"glyph": "glyphicon-star", "text": _('Favorites'), "link": 'web.books_list', "id": "favorites",
         "visibility": constants.SIDEBAR_FAVORITES, 'public': (not current_user.is_anonymous), "page": "favorites",
         "show_text": _('Show Favorites'), "config_show": content})
    if not simple:
        sidebar.append(
            {"glyph": "glyphicon-th-list", "text": _('Books List'), "link": 'web.books_table', "id": "list",
             "visibility": constants.SIDEBAR_LIST, 'public': (not current_user.is_anonymous), "page": "list",
             "show_text": _('Show Books List'), "config_show": content})
    if current_user.role_admin() or current_user.role_edit():
        sidebar.append(
            {"glyph": "glyphicon-copy", "text": _('Duplicates'), "link": 'duplicates.show_duplicates', "id": "duplicates",
             "visibility": constants.SIDEBAR_DUPLICATES, 'public': (not current_user.is_anonymous), "page": "duplicates",
             "show_text": _('Show Duplicate Books'), "config_show": content})
    sidebar.extend(get_custom_column_sidebar_entries())
    g.shelves_access = ub.session.query(ub.Shelf).filter(
        or_(ub.Shelf.is_public == 1, ub.Shelf.user_id == current_user.id)).order_by(ub.Shelf.name).all()
    # Fork #237 (@new-usemame): apply per-user drag-to-reorder. Falls
    # back to the alphabetical fetch above when no view_settings.shelves.order
    # is stored. Function-scope import to avoid circular cps.shelf ↔
    # cps.render_template at module load.
    from .shelf import sort_shelves_for_user, _shelf_book_count
    sort_shelves_for_user(g.shelves_access, current_user)
    # Fork #499 (@jasonxbergman): the sidebar badge must exclude the current
    # user's archived books so it matches the shelf view (which runs through
    # common_filters). Attach the archive-aware count for the template to read.
    for _shelf in g.shelves_access:
        _shelf.book_count = _shelf_book_count(_shelf, current_user)

    # Per-book shelf membership for cover badges. One query for all
    # accessible shelves' rows; lookups in templates are O(1).
    if g.shelves_access:
        shelf_by_id = {s.id: s for s in g.shelves_access}
        rows = ub.session.query(ub.BookShelf).filter(
            ub.BookShelf.shelf.in_(list(shelf_by_id.keys()))).all()
        book_shelves = {}
        for bs in rows:
            shelf_obj = shelf_by_id.get(bs.shelf)
            if shelf_obj is not None:
                book_shelves.setdefault(bs.book_id, []).append(shelf_obj)
        g.book_shelves_map = book_shelves
    else:
        g.book_shelves_map = {}

    # Per-user favorited book ids for the cover star badge — fork #27. One query
    # per render; the cover_badges macro does an O(1) membership check.
    if not current_user.is_anonymous:
        g.favorite_book_ids = {
            row.book_id for row in ub.session.query(ub.FavoriteBook.book_id)
            .filter(ub.FavoriteBook.user_id == int(current_user.id)).all()
        }
    else:
        g.favorite_book_ids = set()

    # The custom read column is shared and boolean. Personal paused choices
    # take precedence on Classic cards just as on the detail page and API.
    g.paused_read_statuses = {}
    if not current_user.is_anonymous:
        g.paused_read_statuses = dict(ub.session.query(
            ub.ReadBook.book_id, ub.ReadBook.read_status).filter(
                ub.ReadBook.user_id == int(current_user.id),
                ub.ReadBook.read_status.in_((ub.ReadBook.STATUS_DID_NOT_FINISH,
                                            ub.ReadBook.STATUS_ON_HOLD))).all())

    return sidebar, simple


def get_custom_column_sidebar_entries():
    """Sidebar entries for all browsable tag-like custom columns
    (datatype text/enumeration). Hierarchical columns render as a tree,
    flat ones as a plain list - both through web.cc_category_list.

    Per-user visibility is stored independently of the built-in section
    flags in User.view_settings ('cc_sidebar' page, key 'show_cc_<id>'),
    managed via named checkboxes on the profile page (/me). Entries are
    omitted entirely when the user disabled them.
    Failures (e.g. DB not ready) silently skip the extra entries."""
    entries = []
    try:
        from . import calibre_db, db
        if not db.cc_classes:
            return entries
        # Every tag-like column gets an entry. Whether it renders as a tree or
        # a flat list is the browse route's decision (web.render_cc_category),
        # NOT a filter here: gating enumeration on the hierarchy detector is
        # what made Dewey/LCC columns disappear from the sidebar, from /me and
        # from OPDS with no way for a user to switch them back on.
        for col in browsable_columns(calibre_db.get_cc_columns(config)):
            if not is_cc_visible(current_user, col.id):
                continue
            entries.append({
                "glyph": "glyphicon-tags",
                "text": col.name,
                "link": 'web.cc_category_list',
                "href": url_for('web.cc_category_list', column_id=col.id),
                "id": "cc_%d" % col.id,
                "visibility": constants.SIDEBAR_CATEGORY,
                'public': True,
                "page": "cclist",
                # Visibility is managed by the dedicated named-checkbox group
                # on the profile page (see get_custom_column_visibility_options),
                # not by the generic config_show loop.
                "config_show": False,
            })
    except Exception:
        log.debug("Could not build custom column sidebar entries", exc_info=True)
    return entries


def get_custom_column_visibility_options(user=None):
    """All browsable custom columns with their per-user sidebar visibility
    state, for the named checkbox group on the profile page (/me).
    Disabled columns are included so they can be re-enabled."""
    user = current_user if user is None else user
    options = []
    try:
        from . import calibre_db, db
        if not db.cc_classes:
            return options
        # Mirrors get_custom_column_sidebar_entries: every tag-like column
        # gets a checkbox. The option list and the sidebar are gated by the
        # SAME predicate on purpose -- if only one were filtered, a user could
        # tick a column with no sidebar entry and vice versa.
        for col in browsable_columns(calibre_db.get_cc_columns(config)):
            options.append({
                'id': col.id,
                'name': col.name,
                'visible': is_cc_visible(user, col.id),
            })
    except Exception:
        log.debug("Could not build custom column visibility options", exc_info=True)
    return options


# Checks if an update for CWA is available, returning True if yes
def cwa_update_available() -> tuple[bool, str, str]:
    try:
        # Imported here rather than at module scope: cps.services.__init__
        # pulls in the optional integrations (goodreads, ldap, kobo, …) and
        # render_template is imported very early in app setup.
        from .services.latest_release import get_latest_release_tag

        current_version = constants.INSTALLED_VERSION
        # Resolved on demand and cached, NOT read from a boot-time snapshot —
        # see cps/services/latest_release.py for why (fork #1108).
        tag_name = get_latest_release_tag()

        def _normalize_version(value: str) -> str:
            return (value or "").lstrip("vV")

        def _version_tuple(value: str) -> tuple:
            # Best-effort numeric parse; non-numeric segments sort lower.
            parts = []
            for seg in value.split("."):
                num = ""
                for ch in seg:
                    if ch.isdigit():
                        num += ch
                    else:
                        break
                parts.append(int(num) if num else 0)
            return tuple(parts)

        def _is_release_version(value: str) -> bool:
            # A real release is dotted-numeric ("4.0.170"). Dev / nightly
            # builds ("DEV_BUILD-dev-247", a git SHA, etc.) are not — their
            # first segment isn't numeric, so _version_tuple collapses them to
            # (0, …) and they would falsely read as "older" than the latest
            # stable tag (a dev box nagged about an update it is ahead of).
            return value.split(".")[0].isdigit()

        current_normalized = _normalize_version(current_version)
        tag_normalized = _normalize_version(tag_name)

        if current_normalized in ("", "0.0.0") or tag_normalized in ("", "0.0.0"):
            return False, "0.0.0", "0.0.0"

        # A :dev / unversioned build is intentionally ahead of any tagged
        # release; comparing it to the latest stable tag is meaningless. Only
        # compare two real release versions.
        if not (_is_release_version(current_normalized) and _is_release_version(tag_normalized)):
            return False, current_version, tag_name

        # Only flag an update when the published tag is strictly newer than
        # what's installed; a downgrade or equal version is not an update.
        is_newer = _version_tuple(tag_normalized) > _version_tuple(current_normalized)
        return is_newer, current_version, tag_name
    except Exception as e:
        print(f"[cwa-update-notification-service] Error checking for CWA updates: {e}", flush=True)
        return False, "0.0.0", "0.0.0"

# Gets the date the last cwa update notification was displayed
def get_cwa_last_notification() -> str:
    current_date = datetime.now().strftime("%Y-%m-%d")
    if not os.path.isfile(constants.CWA_UPDATE_NOTICE_PATH):
        with open(constants.CWA_UPDATE_NOTICE_PATH, 'w') as f:
            f.write(current_date)
        return "0001-01-01"
    else:
        with open(constants.CWA_UPDATE_NOTICE_PATH, 'r') as f:
            last_notification = f.read()
    return last_notification

def _format_update_banner_message(current_version: str, latest_version: str) -> str:
    # Build from a STATIC msgid with named placeholders so pybabel can extract
    # it and translators can localize it. Interpolating the versions *before*
    # gettext (the old ``_(f"...")``) made the translation key the runtime
    # string, so every non-English locale silently fell back to English.
    return _("Calibre-Web NextGen %(latest)s is available — you're on %(current)s.") % {
        "latest": latest_version,
        "current": current_version,
    }


def _count_missing_translations(po) -> int:
    """Count the live entries a user of this language still sees in English.

    Uses polib's ``translated()``, the definition
    ``scripts/generate_translation_status.py`` publishes in the README table:
    plural entries are judged by ``msgstr_plural`` (polib leaves ``msgstr``
    empty for them), every plural form must be filled, and a fuzzy entry
    counts as missing because msgfmt leaves it out of the compiled .mo.
    Obsolete (``#~``) entries are not shown anywhere, so they never count.
    """
    return sum(1 for entry in po if not entry.obsolete and not entry.translated())


def _format_translation_missing_message(language: str, count: int) -> str:
    # Static msgid with named placeholders (see _format_update_banner_message):
    # the old ``_(f"...{language}...{count}...")`` interpolated before gettext,
    # so pybabel could never extract it and every locale fell back to English.
    return _("Help improve Calibre-Web NextGen's %(language)s translations — %(count)s strings in your language still need translating.") % {
        "language": language,
        "count": count,
    }


# Displays a notification to the user that an update for CWA is available, no matter which page they're on
# Currently set to only display once per calender day
def cwa_update_notification() -> None:
    db = CWA_DB()
    if db.cwa_settings['cwa_update_notifications']:
        current_date = datetime.now().strftime("%Y-%m-%d")
        cwa_last_notification = get_cwa_last_notification()
        
        if cwa_last_notification == current_date:
            return

        update_available, current_version, tag_name = cwa_update_available()
        if update_available:
            message = _format_update_banner_message(current_version, tag_name)
            flash(message, category="cwa_update")
            print(f"[cwa-update-notification-service] {message}", flush=True)

        with open(constants.CWA_UPDATE_NOTICE_PATH, 'w') as f:
            f.write(current_date)
        return
    else:
        return

# Theme migration notification (fork #222 follow-up, @droM4X).
#
# v4.0.91 removed the Switch Theme icon from the top bar but the
# once-per-day flash banner ("Theme switching is temporarily disabled
# until v5.0.0") kept firing on the first page load. With the icon
# gone there's no longer anything for users to be reminded *about* —
# the banner became orphaned context that only confused returning
# users. droM4X confirmed the icon removal worked and asked for the
# residual banner to go.
#
# Function is preserved as a no-op (rather than removed) so the
# call site in render_title_template doesn't change shape and so
# we can re-enable a different banner here later without recreating
# the function. The underlying theme-migration DB shim in
# cps.ub::ensure_theme_migration still runs — that's the actual
# state change; this was only the user-facing notice.
def theme_migration_notification() -> None:
    return


# Checks if translations are missing for the current language
def translations_missing_notification() -> None:
    db = CWA_DB()
    if not db.cwa_settings['contribute_translations_notifications']:
        return
    lang = str(get_locale())
    # Skip English as it is the default language
    if lang == 'en':
        return
    # Resolved from the package rather than the working directory: this only
    # ever found the file because the s6 service cds into the app dir first.
    #
    # lang arrives straight from user.locale, which the self-service profile
    # route stores without validating against the locales we ship, so it is not
    # safe as a path segment. Require the resolved directory to be a direct
    # child of TRANSLATIONS_DIR; anything else has no .po for us to count.
    translations_dir = os.path.normpath(constants.TRANSLATIONS_DIR)
    locale_dir = os.path.normpath(os.path.join(translations_dir, lang))
    if os.path.dirname(locale_dir) != translations_dir:
        return
    po_path = os.path.join(locale_dir, 'LC_MESSAGES', 'messages.po')
    current_date = datetime.now().strftime("%Y-%m-%d")
    missing_count = 0
    if os.path.isfile(po_path):
        try:
            po = polib.pofile(po_path)
            missing_count = _count_missing_translations(po)
        except Exception as e:
            print(f"[translation-notification-service] Error reading {po_path}: {e}", flush=True)
    if missing_count <= 0:
        return
    # Once a day per locale. An unwritable state dir costs one repeat notice
    # rather than a traceback on every render, which is what /app used to give.
    if last_notified(lang) == current_date:
        return
    message = _format_translation_missing_message(
        constants.LANGUAGE_NAMES.get(lang, lang), missing_count)
    flash(message, category="translation_missing")
    print(f"[translation-notification-service] {message}", flush=True)
    record_notified(lang, current_date)

# Returns the template for rendering and includes the instance name
def _style_safe_css(value):
    """Make admin-supplied CSS safe to embed raw inside a <style> element.

    Fork #323 (@olskar): the value is rendered with |safe in layout.html so
    that valid CSS (e.g. the ``>`` child combinator) is not HTML-escaped into
    entities. The only structural risk in a RAWTEXT <style> element is the
    sequence ``</style>`` closing it early (an accidental or injected breakout).
    Neutralizing every ``</`` to ``<\\/`` prevents any end-tag from forming
    while leaving real CSS untouched -- ``</`` never appears in valid CSS.

    Trust-the-admin model: no per-rule sanitization. Returns ``""`` for falsy
    input so the layout's ``{% if custom_css %}`` guard hides the empty block.
    """
    return (value or '').replace('</', '<\\/')


def render_title_template(*args, **kwargs):
    sidebar, simple = get_sidebar_config(kwargs)
    try:
        magic_shelf_routes = {
            "render": 'web.render_magic_shelf' in current_app.view_functions,
            "create": 'web.create_magic_shelf' in current_app.view_functions,
        }
    except Exception:
        magic_shelf_routes = {"render": False, "create": False}
    if current_user.role_admin():
        try:
            cwa_update_notification()
        except Exception as e:
            print(f"[cwa-update-notification-service] The following error occurred when checking for available updates:\n{e}", flush=True)
    # Notify users about theme migration (once per day)
    try:
        theme_migration_notification()
    except Exception as e:
        print(f"[theme-migration-notification] Error showing theme migration notification: {e}", flush=True)
    # Notify any user if translations are missing for their language
    try:
        translations_missing_notification()
    except Exception as e:
        print(f"[translation-notification-service] The following error occurred when checking for missing translations:\n{e}", flush=True)
    duplicate_notification = {
        "enabled": False,
        "count": 0,
        "preview": [],
        "cached": False,
        "stale": False,
    }
    try:
        if current_user.is_authenticated and (current_user.role_admin() or current_user.role_edit()):
            cwa_db = CWA_DB()
            detection_enabled = cwa_db.cwa_settings.get('duplicate_detection_enabled', 1)
            notifications_enabled = bool(cwa_db.cwa_settings.get('duplicate_notifications_enabled', 1))
            if detection_enabled:
                cache_data = cwa_db.get_duplicate_cache()
                duplicate_setup_notice_dismissed = _duplicate_setup_notice_dismissed()
                duplicate_setup_notice_shown = False
                if not duplicate_setup_notice_dismissed:
                    duplicate_setup_notice_shown = duplicate_index_setup_notification(cwa_db.cwa_settings, cwa_db=cwa_db)

                if duplicate_setup_notice_shown:
                    duplicate_notification = {
                        "enabled": notifications_enabled,
                        "count": 0,
                        "preview": [],
                        "cached": False,
                        "stale": True,
                    }
                elif cache_data and cache_data.get('duplicate_groups') is not None:
                    duplicate_notification = _build_duplicate_notification(
                        cache_data.get('duplicate_groups') or [],
                        getattr(current_user, 'id', None),
                        notifications_enabled,
                        scan_pending=bool(cache_data.get('scan_pending')),
                    )
                else:
                    duplicate_notification = {
                        "enabled": notifications_enabled,
                        "count": 0,
                        "preview": [],
                        "cached": False,
                        "stale": True,
                    }
    except Exception as e:
        log.debug("[cwa-duplicates] Failed to build duplicate notification context: %s", str(e))
    try:
        from .services.support_policy import support_policy
        from .services.sidebar_links import links_for
        return render_template(instance=config.config_calibre_web_title, sidebar=sidebar, simple=simple,
                       accept=config.config_upload_formats.split(','),
                       magic_shelf_routes=magic_shelf_routes,
                       duplicate_notification=duplicate_notification,
                       # Fork #225 (@froggybottomboys): server-wide announcement banner string;
                       # consumed in layout.html. Empty string = no banner.
                       server_announcement=(getattr(config, 'config_server_announcement', '') or ''),
                       # Fork #323 (@olskar): admin-set custom CSS, injected as the last
                       # stylesheet in layout.html's <head> via |safe. See _style_safe_css.
                       custom_css=_style_safe_css(getattr(config, 'config_custom_css', '')),
                       sidebar_links=links_for(current_user, config),
                       support_destinations=support_policy(
                           config,
                           is_admin=current_user.role_admin(),
                           contact_support_label=_("Contact support"),
                       ),
                       *args, **kwargs)
    except PermissionError:
        log.error("No permission to access {} file.".format(args[0]))
        abort(403)
