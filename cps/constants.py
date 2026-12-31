# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from importlib import metadata
import json
import logging
import posixpath
import sys
import os
import threading
from collections import namedtuple
from pathlib import Path

from flask_babel import gettext as _

# APP_MODE - production, development, or test
APP_MODE            = os.environ.get('APP_MODE', 'production')

# if installed via pip this variable is set to true (empty file with name .HOMEDIR present)
HOME_CONFIG = os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.HOMEDIR'))

# In executables updater is not available, so variable is set to False there
UPDATER_AVAILABLE = False

# Base dir is parent of current file, necessary if called from different folder
BASE_DIR            = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
# if executable file the files should be placed in the parent dir (parallel to the exe file)

STATIC_DIR          = os.path.join(BASE_DIR, 'cps', 'static')
TEMPLATES_DIR       = os.path.join(BASE_DIR, 'cps', 'templates')
TRANSLATIONS_DIR    = os.path.join(BASE_DIR, 'cps', 'translations')

SCRIPTS_DIR         = os.path.join(BASE_DIR, 'scripts')

# Honour CWA_DIRS_JSON, the knob scripts/app_paths.py already reads. scripts/
# and cps have to agree on which dirs.json is authoritative: it names the
# library directory, and a packager pointing scripts/ at an out-of-tree copy
# (so an upgrade that replaces the checkout cannot clobber it) while cps kept
# reading BASE_DIR/dirs.json would put the ingest and the app on two different
# libraries. Unset in the image, so Docker resolves to BASE_DIR as before.
# A relative value is anchored to BASE_DIR, matching app_paths.dirs_json().
# The two run with different working directories -- scripts/ from scripts/,
# cps.py from the app root under systemd -- so an unanchored relative path
# names two different files and splits the ingest from the app.
_dirs_json_override = (os.environ.get('CWA_DIRS_JSON') or '').strip()
DIRS_JSON           = (os.path.join(BASE_DIR, _dirs_json_override) if _dirs_json_override
                       else os.path.join(BASE_DIR, 'dirs.json'))

DEFAULT_INGEST_FOLDER = '/cwa-book-ingest'
DEFAULT_LIBRARY_DIR = '/calibre-library'
DEFAULT_TMP_CONVERSION_DIR = '/config/.cwa_conversion_tmp'

_DIRS_JSON_LOGGED_KEYS = set()
_DIRS_JSON_LOG_LOCK = threading.Lock()
_dirs_logger = logging.getLogger(__name__)
# ``os`` is deleted at the end of this module, so functions use these names.
_dirs_environ = os.environ
_on_windows = os.name == 'nt'
_abspath = os.path.abspath


class RuntimePathError(ValueError):
    """A configured runtime directory is unsafe or cannot name one path."""


def _validated_runtime_dir(value, source):
    """Mirror scripts/app_paths.py's runtime-directory safety contract."""
    configured = value.strip()
    path = Path(configured)
    if _on_windows:
        # posixpath would turn C:\Books into /C:\Books. A path without a drive,
        # such as the container defaults, is on the current drive.
        absolute = bool(path.root)
        normalised = _abspath(configured) if absolute else configured
        is_root = Path(normalised).parent == Path(normalised)
    else:
        absolute = path.is_absolute()
        normalised = posixpath.normpath(
            '/' + configured.lstrip('/') if absolute else configured
        )
        is_root = normalised == '/'
    if (
        not configured
        or '\x00' in configured
        or '\n' in configured
        or '\r' in configured
        or not absolute
        or '..' in path.parts
        or is_root
    ):
        raise RuntimePathError(
            f"{source} must be a non-root absolute path without '..' components; "
            f"got {value!r}"
        )
    return normalised


def _configured_dir(key, env_name, default):
    """Resolve one runtime directory through environment, file, then default."""
    override = _dirs_environ.get(env_name)
    if override is not None and override.strip():
        return _validated_runtime_dir(override, env_name)

    try:
        with open(DIRS_JSON, 'r', encoding='utf-8') as config_file:
            configured_dirs = json.load(config_file)
    except (OSError, ValueError, TypeError):
        configured_dirs = {}

    configured = configured_dirs.get(key) if isinstance(configured_dirs, dict) else None
    if isinstance(configured, str) and configured.strip():
        configured = _validated_runtime_dir(
            configured, f"{key} in {DIRS_JSON}"
        )
        with _DIRS_JSON_LOG_LOCK:
            if key not in _DIRS_JSON_LOGGED_KEYS:
                _DIRS_JSON_LOGGED_KEYS.add(key)
                _dirs_logger.info(
                    "Using dirs.json fallback %s=%s from %s",
                    key,
                    configured,
                    DIRS_JSON,
                )
        return configured
    return _validated_runtime_dir(default, f"compiled-in default for {key}")


def ingest_folder():
    """Configured ingest directory, without adding a trailing separator."""
    return _configured_dir(
        'ingest_folder', 'CWA_INGEST_FOLDER', DEFAULT_INGEST_FOLDER
    )


def calibre_library_dir():
    """Configured Calibre library directory, without a trailing separator."""
    return _configured_dir(
        'calibre_library_dir', 'CWA_CALIBRE_LIBRARY_DIR', DEFAULT_LIBRARY_DIR
    )


def detected_calibre_library_dir(_isfile=os.path.isfile):
    """The configured library dir when it already holds ``metadata.db``.

    This is the auto-detect fallback for an install whose Calibre database
    location is not set yet. An unsafe configured value is logged and treated
    as nothing detected, so a bad override cannot stop startup or the admin
    database page; the user can still type a path there.
    """
    try:
        library_dir = calibre_library_dir()
    except RuntimePathError as exc:
        _dirs_logger.warning("Not auto-detecting the Calibre library: %s", exc)
        return None
    if _isfile(posixpath.join(library_dir, 'metadata.db')):
        return library_dir
    return None


AUTO_LIBRARY_UNIT_DIR = '/etc/s6-overlay/s6-rc.d/cwa-auto-library'


def library_location_is_automounted(_isdir=os.path.isdir, _environ=os.environ):
    """Whether the container's cwa-auto-library unit picks the library at boot.

    Only then is the admin page's Calibre Database location read-only: a path
    typed there would be replaced on the next start. A bare-metal or Windows
    install has no such unit, and DISABLE_LIBRARY_AUTOMOUNT (same truthy
    values as the unit's run script) switches it off inside the container, so
    in both cases that field is the only way to set the location (#2343).
    """
    if not _isdir(AUTO_LIBRARY_UNIT_DIR):
        return False
    flag = _environ.get('DISABLE_LIBRARY_AUTOMOUNT') or ''
    return not (flag.lower() in ('true', 'yes') or flag == '1')


def tmp_conversion_dir():
    """Configured conversion scratch directory, without a trailing separator."""
    return _configured_dir(
        'tmp_conversion_dir',
        'CWA_TMP_CONVERSION_DIR',
        DEFAULT_TMP_CONVERSION_DIR,
    )

OAUTH_SSL_STRICT = os.environ.get('OAUTH_SSL_STRICT', "1").lower() in ("true", "1")

if HOME_CONFIG:
    home_dir = os.path.join(os.path.expanduser("~"), ".calibre-web-automated")
    if not os.path.exists(home_dir):
        os.makedirs(home_dir)
    CONFIG_DIR = os.environ.get('CALIBRE_DBPATH', home_dir)
else:
    CONFIG_DIR = os.environ.get('CALIBRE_DBPATH', BASE_DIR)
    if getattr(sys, 'frozen', False):
        CONFIG_DIR = os.path.abspath(os.path.join(CONFIG_DIR, os.pardir))


# Derived cache belongs with writable per-install state, not image-owned code.
# Existing explicit CACHE_DIR deployments keep their chosen location. Thumbnail
# cache already uses CONFIG_DIR/thumbnails and is deliberately unchanged.
DEFAULT_CACHE_DIR = os.path.join(CONFIG_DIR, 'cache')
CACHE_DIR = os.environ.get('CACHE_DIR', DEFAULT_CACHE_DIR)


def config_path(*parts, _join=os.path.join):
    """Return a path beneath the resolved writable config root."""
    return _join(CONFIG_DIR, *parts)


def processed_books_dir():
    """Root for retained originals, failed conversions and backup archives.

    ``CWA_PROCESSED_BOOKS_DIR`` places it apart from the config dir (#1883).
    """
    override = _dirs_environ.get('CWA_PROCESSED_BOOKS_DIR')
    if override is not None and override.strip():
        return _validated_runtime_dir(override, 'CWA_PROCESSED_BOOKS_DIR')
    return config_path("processed_books")


def log_dir(_makedirs=os.makedirs, _usable=lambda path, _os=os: _os.access(path, _os.W_OK | _os.X_OK)):
    """Folder for the log files: the config dir unless ``CWA_LOG_DIR`` moves them (#3121).

    An unusable value falls back to the config dir instead of raising, because
    a bad log setting must not stop the app. Mirrors scripts/app_paths.py: the
    library scripts write the logs this app shows.
    """
    override = (_dirs_environ.get('CWA_LOG_DIR') or '').strip()
    if override:
        try:
            folder = _validated_runtime_dir(override, 'CWA_LOG_DIR')
            _makedirs(folder, exist_ok=True)
            if _usable(folder):
                return folder
        except (RuntimePathError, OSError):
            pass
    return CONFIG_DIR


def log_path(*parts, _join=os.path.join):
    """Return a path beneath the folder that holds the log files."""
    return _join(log_dir(), *parts)


if (_dirs_environ.get('CWA_LOG_DIR') or '').strip() and log_dir() == CONFIG_DIR != \
        posixpath.normpath(_dirs_environ['CWA_LOG_DIR'].strip()):
    _dirs_logger.warning(
        "CWA_LOG_DIR=%s is not a folder this app can write to; logs stay in %s",
        _dirs_environ['CWA_LOG_DIR'], CONFIG_DIR)

# Where the metadata/cover enforcer (scripts/cover_enforcer.py, driven by the
# metadata-change-detector s6 service) watches for change logs. Env-overridable
# for tests.
CWA_METADATA_CHANGE_LOGS_DIR = os.environ.get(
    "CWA_METADATA_CHANGE_LOGS_DIR",
    os.path.join(CONFIG_DIR, "metadata_change_logs"))

CWA_METADATA_TEMP_DIR = os.environ.get(
    "CWA_METADATA_TEMP_DIR",
    os.path.join(CONFIG_DIR, "metadata_temp"))

# Folder where the log files are stored
LOG_ARCHIVE = log_path("log_archive")

# Where the "update available" banner remembers the date it last fired, so it
# can hold itself to once per calendar day.
#
# This has to live under /config. That is the declared VOLUME; /app is part of
# the image and its writable layer is thrown away whenever the container is
# recreated, which is precisely what a user does when they pull a new image.
# Keeping the throttle there reset it at the one moment the banner had most
# likely already been shown (#1333, @chloeroform). Siblings on the same volume:
# cwa_ingest_status, cwa_ingest_retry_queue, and the logs.
CWA_UPDATE_NOTICE_PATH = os.path.join(CONFIG_DIR, "cwa_update_notice")

# Written by cps.cwa_functions.set_profile_picture (the profile_pictures
# blueprint): a {username: "data:image/…;base64,…"} map. The classic UI reads
# the whole map via /profile_pictures/user_profiles.json and looks the name up
# client-side; the SPA gets only the current user's picture on /me instead, so
# it never downloads every user's avatar. Path is kept in sync with that writer.
USER_PROFILES_JSON = os.path.join(CONFIG_DIR, "user_profiles.json")

DEFAULT_SETTINGS_FILE = "app.db"
DEFAULT_GDRIVE_FILE = "gdrive.db"

ROLE_USER               = 0 << 0
ROLE_ADMIN              = 1 << 0
ROLE_DOWNLOAD           = 1 << 1
ROLE_UPLOAD             = 1 << 2
ROLE_EDIT               = 1 << 3
ROLE_PASSWD             = 1 << 4
ROLE_ANONYMOUS          = 1 << 5
ROLE_EDIT_SHELFS        = 1 << 6
ROLE_DELETE_BOOKS       = 1 << 7
ROLE_VIEWER             = 1 << 8
# The single whole-archive capability. It gates both Global Library and a
# user's ability to switch their own account between the two library modes.
ROLE_BROWSE_GLOBAL      = 1 << 9
# Bit10 is reserved for the experimental Store's old auto-approval role.
# Never reuse bits9/10 for acquisition: existing deployments use both layouts.
ROLE_ACQUISITION_ACCESS = 1 << 11
ROLE_ACQUISITION_AUTO_APPROVE = 1 << 12

# #1939 user-facing library modes. ``has_own_library`` is the persisted
# selector, but false is not "feature disabled": it is the named monolibrary
# mode where the account continuously follows the global Calibre library.
LIBRARY_MODE_MONOLIBRARY = "monolibrary"
LIBRARY_MODE_PERSONAL = "personal_library"
LIBRARY_MODES = frozenset((LIBRARY_MODE_MONOLIBRARY, LIBRARY_MODE_PERSONAL))

ALL_ROLES = {
                "admin_role": ROLE_ADMIN,
                "download_role": ROLE_DOWNLOAD,
                "upload_role": ROLE_UPLOAD,
                "edit_role": ROLE_EDIT,
                "passwd_role": ROLE_PASSWD,
                "edit_shelf_role": ROLE_EDIT_SHELFS,
                "delete_role": ROLE_DELETE_BOOKS,
                "viewer_role": ROLE_VIEWER,
                "browse_global_role": ROLE_BROWSE_GLOBAL,
                "acquisition_access_role": ROLE_ACQUISITION_ACCESS,
                "acquisition_auto_approve_role": ROLE_ACQUISITION_AUTO_APPROVE,
            }

DETAIL_RANDOM           = 1 <<  0
SIDEBAR_LANGUAGE        = 1 <<  1
SIDEBAR_SERIES          = 1 <<  2
SIDEBAR_CATEGORY        = 1 <<  3
SIDEBAR_HOT             = 1 <<  4
SIDEBAR_RANDOM          = 1 <<  5
SIDEBAR_AUTHOR          = 1 <<  6
SIDEBAR_BEST_RATED      = 1 <<  7
SIDEBAR_READ_AND_UNREAD = 1 <<  8
SIDEBAR_RECENT          = 1 <<  9
SIDEBAR_SORTED          = 1 << 10
MATURE_CONTENT          = 1 << 11
SIDEBAR_PUBLISHER       = 1 << 12
SIDEBAR_RATING          = 1 << 13
SIDEBAR_FORMAT          = 1 << 14
SIDEBAR_ARCHIVED        = 1 << 15
SIDEBAR_DOWNLOAD        = 1 << 16
SIDEBAR_LIST            = 1 << 17
SIDEBAR_DUPLICATES      = 1 << 18
SIDEBAR_FAVORITES       = 1 << 19

sidebar_settings = {
                "detail_random": DETAIL_RANDOM,
                "sidebar_language": SIDEBAR_LANGUAGE,
                "sidebar_series": SIDEBAR_SERIES,
                "sidebar_category": SIDEBAR_CATEGORY,
                "sidebar_random": SIDEBAR_RANDOM,
                "sidebar_author": SIDEBAR_AUTHOR,
                "sidebar_best_rated": SIDEBAR_BEST_RATED,
                "sidebar_read_and_unread": SIDEBAR_READ_AND_UNREAD,
                "sidebar_recent": SIDEBAR_RECENT,
                "sidebar_sorted": SIDEBAR_SORTED,
                "sidebar_publisher": SIDEBAR_PUBLISHER,
                "sidebar_rating": SIDEBAR_RATING,
                "sidebar_format": SIDEBAR_FORMAT,
                "sidebar_archived": SIDEBAR_ARCHIVED,
                "sidebar_download": SIDEBAR_DOWNLOAD,
                "sidebar_list": SIDEBAR_LIST,
                "sidebar_duplicates": SIDEBAR_DUPLICATES,
                "sidebar_favorites": SIDEBAR_FAVORITES,
            }


# Acquisition is explicitly opt-in, including for newly created admins.
ADMIN_USER_ROLES        = (sum(r for r in ALL_ROLES.values())
                          & ~(ROLE_ANONYMOUS | ROLE_ACQUISITION_ACCESS
                              | ROLE_ACQUISITION_AUTO_APPROVE))
ADMIN_USER_SIDEBAR      = (SIDEBAR_FAVORITES << 1) - 1

UPDATE_STABLE       = 0 << 0
AUTO_UPDATE_STABLE  = 1 << 0
UPDATE_NIGHTLY      = 1 << 1
AUTO_UPDATE_NIGHTLY = 1 << 2

LOGIN_STANDARD      = 0
LOGIN_LDAP          = 1
LOGIN_OAUTH         = 2

LDAP_AUTH_ANONYMOUS      = 0
LDAP_AUTH_UNAUTHENTICATE = 1
LDAP_AUTH_SIMPLE         = 0

DEFAULT_MAIL_SERVER = "mail.example.org"

DEFAULT_PASSWORD    = "admin123"  # nosec
DEFAULT_PORT        = 8083
env_CWA_PORT_OVERRIDE = os.environ.get("CWA_PORT_OVERRIDE")
if env_CWA_PORT_OVERRIDE:
    try:
        DEFAULT_PORT = int(env_CWA_PORT_OVERRIDE)
    except (ValueError, TypeError):
        print(f"Environment variable CWA_PORT_OVERRIDE has invalid value ('{env_CWA_PORT_OVERRIDE}'), falling back to default (8083)")
        DEFAULT_PORT = 8083


EXTENSIONS_AUDIO = {'mp3', 'mp4', 'ogg', 'opus', 'wav', 'flac', 'm4a', 'm4b'}
EXTENSIONS_CONVERT_FROM = ['pdf', 'epub', 'mobi', 'azw3', 'docx', 'rtf', 'fb2', 'lit', 'lrf',
                           'txt', 'htmlz', 'rtf', 'odt', 'cbz', 'cbr', 'prc', 'acsm']
EXTENSIONS_CONVERT_TO = ['pdf', 'epub', 'mobi', 'azw3', 'docx', 'rtf', 'fb2',
                         'lit', 'lrf', 'txt', 'htmlz', 'rtf', 'odt']
EXTENSIONS_UPLOAD = {'txt', 'pdf', 'epub', 'kepub', 'mobi', 'azw', 'azw3', 'cbr', 'cbz', 'cbt', 'cb7', 'djvu', 'djv',
                     'prc', 'doc', 'docx', 'fb2', 'fbz', 'html', 'rtf', 'lit', 'odt', 'mp3', 'mp4', 'ogg',
                     'opus', 'wav', 'flac', 'm4a', 'm4b', 'acsm', 'lcpl', 'kfx', 'kfx-zip'}

_extension = ""
if sys.platform == "win32":
    _extension = ".exe"
SUPPORTED_CALIBRE_BINARIES = {binary: binary + _extension for binary in ["ebook-convert", "calibredb"]}


def has_flag(value, bit_flag):
    return bit_flag == (bit_flag & (value or 0))


# Roles that the classic user pages draw no checkbox for. A classic form posts
# only the boxes it renders, so rebuilding a whole mask from one would silently
# clear any grant made elsewhere -- an account's acquisition grants are
# administered on the Book sources page. The defaults for new accounts do have
# checkboxes for them.
ROLES_WITHOUT_CLASSIC_CHECKBOX = ("acquisition_access_role", "acquisition_auto_approve_role")


def selected_roles(dictionary):
    return sum(v for k, v in ALL_ROLES.items() if k in dictionary)


def new_account_roles(role):
    """A mask for new accounts: skipping approval means nothing without requests."""
    role = (role or 0) & ~ROLE_ANONYMOUS
    return role if role & ROLE_ACQUISITION_ACCESS else role & ~ROLE_ACQUISITION_AUTO_APPROVE


def preserved_roles(dictionary, current):
    """Bits a classic form cannot express, carried over from the mask it edits.

    A role with no checkbox keeps its current value unless the submitted form
    actually carries its key, so adding the checkbox later starts working --
    including unticking it -- without touching this function.
    """
    keep = 0
    for key in ROLES_WITHOUT_CLASSIC_CHECKBOX:
        if key not in dictionary:
            keep |= (current or 0) & ALL_ROLES[key]
    return keep


# :rtype: BookMeta
BookMeta = namedtuple('BookMeta', 'file_path, extension, title, author, cover, description, tags, series, '
                                  'series_id, languages, publisher, pubdate, identifiers')

def _get_version(default: str = "") -> str:
    # If the Python package version cannot be retrieved, it makes
    # INSTALLED_VERSION the empty string, which silently disables the update
    # indicator instead of reading as an unknown version.
    try:
        return 'v' + metadata.version("calibre-web-automated")
    except Exception:
        return default

# What INSTALLED_VERSION reads as when the build never stamped a version —
# a source checkout or a bare-metal install with the package not installed,
# so neither the env stamp nor package metadata resolves.
# It has to parse as a version so ordering comparisons keep working, which
# also means it parses as a *release tag*: consumers that turn a version into
# a release link must special-case it or they emit a link to a tag that was
# never published (fork #1231).
UNKNOWN_VERSION = "v0.0.0"

# The installed version comes from the Python package, unless overridden by the
# env; avoid any network or slow I/O during module import. The *latest
# published* version deliberately does NOT live here — a module-level binding
# read once at import can never go anything but stale (fork #1108). It is
# resolved on demand and cached by cps/services/latest_release.py.
_stamped_version = os.environ.get("CWA_INSTALLED_VERSION") or _get_version("")

# Whether the build actually stamped a version, as opposed to us falling back
# to the sentinel. The version string alone cannot answer this: UNKNOWN_VERSION
# is a well-formed version, so a downstream fork pointing CWA_RELEASE_REPO at
# its own repo could legitimately be running a published v0.0.0. Only this
# module knows which of the two happened, so it has to say so out of band.
VERSION_IS_STAMPED = bool(_stamped_version)

INSTALLED_VERSION = _stamped_version or UNKNOWN_VERSION

USER_AGENT = f"Calibre-Web-NextGen/{INSTALLED_VERSION}"

NIGHTLY_VERSION = dict()
NIGHTLY_VERSION[0] = '0af52f205358b0147ee3430f9e6c8fe007c0ea77'
NIGHTLY_VERSION[1] = '2024-11-16T07:21:28+01:00'

# CACHE
CACHE_TYPE_THUMBNAILS    = 'thumbnails'

# Thumbnail Types
THUMBNAIL_TYPE_COVER     = 1
THUMBNAIL_TYPE_SERIES    = 2
THUMBNAIL_TYPE_AUTHOR    = 3

# Thumbnails Sizes
COVER_THUMBNAIL_ORIGINAL = 0
COVER_THUMBNAIL_SMALL    = 1
COVER_THUMBNAIL_MEDIUM   = 2
COVER_THUMBNAIL_LARGE    = 4

# clean-up the module namespace
del sys, os, namedtuple

# Mapping of language codes to full language names
LANGUAGE_NAMES = {
    "cs": _("Czech"),
    "de": _("German"),
    "el": _("Greek"),
    "es": _("Spanish"),
    "fi": _("Finnish"),
    "fr": _("French"),
    "gl": _("Galician"),
    "hu": _("Hungarian"),
    "id": _("Indonesian"),
    "it": _("Italian"),
    "ja": _("Japanese"),
    "km": _("Khmer"),
    "ko": _("Korean"),
    "nl": _("Dutch"),
    "no": _("Norwegian"),
    "pl": _("Polish"),
    "pt": _("Portuguese"),
    "pt_BR": _("Portuguese (Brazil)"),
    "ru": _("Russian"),
    "sk": _("Slovak"),
    "sl": _("Slovenian"),
    "sv": _("Swedish"),
    "tr": _("Turkish"),
    "uk": _("Ukrainian"),
    "vi": _("Vietnamese"),
    "zh_Hans_CN": _("Chinese (Simplified, China)"),
    "zh_Hant_TW": _("Chinese (Traditional, Taiwan)"),
}
