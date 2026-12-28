# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import re
import shutil
import stat
import sys
import json
import threading

from sqlalchemy import Column, String, Integer, SmallInteger, Boolean, BLOB, JSON
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql.expression import text
from sqlalchemy import exists
from cryptography.fernet import Fernet
import cryptography.exceptions
from base64 import urlsafe_b64decode
try:
    # Compatibility with sqlalchemy 2.0
    from sqlalchemy.orm import declarative_base
except ImportError:
    from sqlalchemy.ext.declarative import declarative_base

from . import constants, logger
from .subproc_wrapper import process_wait
from .string_helper import strip_whitespaces

log = logger.create()
_Base = declarative_base()


class _Flask_Settings(_Base):
    __tablename__ = 'flask_settings'

    id = Column(Integer, primary_key=True)
    flask_session_key = Column(BLOB, default=b"")

    def __init__(self, key):
        super().__init__()
        self.flask_session_key = key


# Baseclass for representing settings in app.db with email server settings and Calibre database settings
# (application settings)
class _Settings(_Base):
    __tablename__ = 'settings'

    id = Column(Integer, primary_key=True)
    mail_server = Column(String, default=constants.DEFAULT_MAIL_SERVER)
    mail_port = Column(Integer, default=25)
    mail_use_ssl = Column(SmallInteger, default=0)
    mail_login = Column(String, default='mail@example.com')
    mail_password_e = Column(String)
    mail_password = Column(String)
    mail_from = Column(String, default='automailer <mail@example.com>')
    mail_size = Column(Integer, default=25*1024*1024)
    mail_server_type = Column(SmallInteger, default=0)
    mail_gmail_token = Column(JSON, default={})
    # Fork #428 (@iroQuai): admin-set message body for the mails the server
    # sends with a book (send-to-eReader, test mail). Blank falls back to the
    # shipped default. Named with the mail_ prefix so it auto-migrates and
    # flows through get_mail_settings() into the settings page.
    mail_body_text = Column(String, default="")
    # Empty keeps the stored Calibre basename for emailed book attachments.
    mail_filename_template = Column(String(1024), default="")

    config_calibre_dir = Column(String)
    config_calibre_uuid = Column(String)
    config_calibre_split = Column(Boolean, default=False)
    config_calibre_split_dir = Column(String)
    config_external_port = Column(Integer, default=constants.DEFAULT_PORT)
    config_certfile = Column(String)
    config_keyfile = Column(String)
    config_trustedhosts = Column(String, default='')
    config_calibre_web_title = Column(String, default='Calibre-Web NextGen')
    config_books_per_page = Column(Integer, default=60)
    config_random_books = Column(Integer, default=4)
    config_authors_max = Column(Integer, default=0)
    config_read_column = Column(Integer, default=0)
    config_page_count_column = Column(Integer, default=0)
    config_title_regex = Column(String,
                                default=r'^(A|The|An|Der|Die|Das|Den|Ein|Eine'
                                        r'|Einen|Dem|Des|Einem|Eines|Le|La|Les|L\'|Un|Une)\s+')
    # #3062: file authors under "Jane Austen" instead of "Austen, Jane".
    config_author_sort_as_written = Column(Boolean, default=False)
    # #3062: sort new books by the library's rules, not the file's sort names.
    config_ignore_file_sort = Column(Boolean, default=False)
    # For accounts that never chose for themselves (#3219).
    config_hide_own_ratings = Column(Boolean, default=False)
    config_theme = Column(Integer, default=1)

    config_log_level = Column(SmallInteger, default=logger.DEFAULT_LOG_LEVEL)
    config_logfile = Column(String, default=logger.LOG_TO_STDOUT)
    config_access_log = Column(SmallInteger, default=0)
    config_access_logfile = Column(String, default=logger.DEFAULT_ACCESS_LOG)

    # Enable uploads by default on brand-new instances
    config_uploading = Column(SmallInteger, default=1)
    config_anonbrowse = Column(SmallInteger, default=0)
    config_public_reg = Column(SmallInteger, default=0)
    # Per-user hide-books feature flag (fork #319). Enabled for new instances,
    # with the existing admin control retained as an instance-level kill switch.
    # Existing stored choices are preserved on upgrade. When False the hide
    # button is suppressed on the book detail page for everyone; the
    # unhide button + /me Hidden Books recovery link remain available
    # so users with already-hidden books (from a prior enabled
    # window) can still recover them.
    config_user_hide_enabled = Column(Boolean, default=True)
    config_remote_login = Column(Boolean, default=False)
    config_use_https = Column(Boolean, default=False)
    config_kobo_sync = Column(Boolean, default=False)
    config_kobo_sync_magic_shelves = Column(Boolean, default=False)
    # Stage 0 only stores this opt-in. Reading-services ownership remains with
    # the existing proxy/containment paths until a later rollout stage.
    config_kobo_two_way_annotation_sync = Column(
        Boolean, nullable=False, default=False, server_default=text("0"),
    )

    # Canonical server-wide Hardcover enable flag. Before fork #900,
    # auto-fetch had a second flag in cwa.db; the migration marker makes the
    # one-time OR reconciliation idempotent while the legacy column remains a
    # write-only rollback mirror.
    config_hardcover_sync = Column(Boolean, default=False)
    config_hardcover_sync_migrated = Column(Boolean, default=False)
    # Sync annotations to Hardcover
    config_hardcover_annotations_sync = Column(Boolean, default=False)

    # Experimental acquisition remains dormant until explicit admin enablement.
    #
    # server_default is load-bearing, not decoration. SQLAlchemy's `default=` is
    # client-side: it only fills the value when this mapper performs the INSERT.
    # A settings row created any other way -- an older database being migrated, a
    # fixture, any raw `INSERT INTO settings (...)` that does not name this column
    # -- got no value at all and died on "NOT NULL constraint failed:
    # settings.config_acquisition_enabled". services/acquisition/migration.py
    # already adds the column with `DEFAULT 0`, so omitting it here also made a
    # freshly created table and an upgraded one disagree about the schema.
    config_acquisition_enabled = Column(
        Boolean, nullable=False, default=False, server_default=text("0"),
    )
    config_kindle_usb_enabled = Column(Boolean, nullable=False, default=False, server_default=text("0"))
    # Tag each web upload "user/<name>" so a shared library shows who added it (#3028).
    config_upload_user_tag = Column(Boolean, nullable=False, default=False, server_default=text("0"))
    # Tags every new web upload gets, separated by commas, e.g. "To review" (#3104).
    config_upload_tags = Column(String(1024), default="")
    # Links in everyone's sidebar, one "Name | address" per line (#1785).
    config_sidebar_links = Column(String, default="")
    config_default_role = Column(SmallInteger, default=0)
    config_default_show = Column(SmallInteger, default=constants.ADMIN_USER_SIDEBAR)
    config_default_language = Column(String(3), default="all")
    config_default_locale = Column(String(2), default="en")
    # Seed only newly created accounts; an account's own Account-page choice
    # remains independent after creation.
    config_default_ui_font_body = Column(String, default="")
    config_default_ui_font_display = Column(String, default="")
    # Fork issue #160: locale fallback for anonymous OPDS clients (Readest,
    # KOReader, Aldiko) that don't send Accept-Language. Empty string keeps
    # the existing 'en' fallback; setting a value pins anon OPDS responses
    # to that locale unless the client overrides via ?lang= or Accept-Language.
    config_opds_default_locale = Column(String(8), default="")
    # Empty preserves legacy title/first-author naming. Only OPDS uses this.
    config_opds_filename_template = Column(String(1024), default="")
    # Catalog downloads by a CrossPoint reader get pictures its screen can show.
    config_crosspoint_pictures = Column(Boolean, default=True)
    config_columns_to_ignore = Column(String)
    # Comma-separated Calibre custom-column IDs selected by an administrator.
    # Request-time use is revalidated against the live Calibre schema.
    config_sortable_custom_columns = Column(String, default="")
    # One-time compatibility upgrade preserves previously visible hierarchical
    # custom columns without freezing hidden defaults for empty/flat columns.
    config_cc_visibility_seeded = Column(Boolean, default=False)
    # Freeze the pre-upgrade account boundary before the service can create
    # users. A delayed library read must not stamp newly created profiles.
    config_cc_visibility_legacy_user_id = Column(Integer, default=None)

    config_denied_tags = Column(String, default="")
    config_allowed_tags = Column(String, default="")
    config_restricted_column = Column(SmallInteger, default=0)
    config_denied_column_value = Column(String, default="")
    config_allowed_column_value = Column(String, default="")

    config_use_google_drive = Column(Boolean, default=False)
    config_google_drive_folder = Column(String)
    config_google_drive_watch_changes_response = Column(JSON, default={})

    config_use_goodreads = Column(Boolean, default=False)
    config_goodreads_api_key = Column(String)
    config_hardcover_token = Column(String)
    config_google_books_api_key = Column(String)
    config_comicvine_api_key = Column(String)
    config_openlibrary_contact_email = Column(String)
    # Opt-in: archive Open Library edition/MARC data with each book.
    config_openlibrary_save_data = Column(Boolean, default=False)

    
    config_register_email = Column(Boolean, default=False)
    config_login_type = Column(Integer, default=0)

    config_kobo_proxy = Column(Boolean, default=False)

    # "Design a cover" — the generated-cover renderer (cps/services/
    # cover_generator.py). The default preset is what the designer panel opens
    # on and what automatic generation uses; auto-generation is off by default
    # because it writes a cover file into a book folder without being asked.
    config_cover_generator_default_preset = Column(String, default="classic")
    config_cover_generator_auto_enabled = Column(Boolean, default=False)
    # Import a book that has no cover without one, instead of with the picture
    # Calibre makes up for it (#1664).
    config_import_no_made_up_covers = Column(Boolean, default=False)

    # Kobo cover aspect-ratio padding. Pads server-side so the device shows
    # full-screen artwork instead of letterboxing tall publisher covers.
    # Defaults: ON when kobo_sync is enabled (auto-applied on the kobo_sync
    # off→on flip in admin.py); Libra Color/2 ratio; edge-mirror fill.
    config_kobo_cover_padding_enabled = Column(Boolean, default=True)
    config_kobo_cover_padding_aspect = Column(String, default="kobo_libra_color")
    config_kobo_cover_padding_fill_mode = Column(String, default="edge_mirror")
    config_kobo_cover_padding_color = Column(String, default="")
    config_kobo_prefer_kepub = Column(Boolean, default=True)
    # Issue #1925 replay protection. Hardware proved byte-stable payloads alone
    # still de-download books after a sync hiccup or USB eject, so suppression
    # is the safe default for every token shape. Full Sync/resend deliberately
    # clear the target device ledger when re-delivery is required.
    config_kobo_suppress_replayed_entitlements = Column(
        Boolean, nullable=False, default=True, server_default=text("1"),
    )
    config_kobo_kepub_backfill_completed = Column(Boolean, default=False)
    # Legacy #1647 watermark retained only for schema/rollback compatibility.
    # It is deliberately not read: SQLite can reuse KoboSyncedBooks INTEGER
    # PRIMARY KEY values after deletes, so max(id) is not a monotonic work-set.
    config_kobo_kepub_backfill_watermark = Column(Integer, default=0)
    # Versioned repair gates can advance without accumulating one-off booleans.
    config_kobo_kepub_package_repair_version = Column(Integer, default=0)

    # Fork #225 (@froggybottomboys): admin-set server-wide announcement
    # banner. Empty string = no banner. Layout.html renders the banner
    # at the top of every authenticated page; users dismiss it client-
    # side via localStorage keyed by content hash.
    config_server_announcement = Column(String, default="")

    # Fork #323 (@olskar): admin-set custom CSS injected into every page's
    # <head> as the last stylesheet, so it overrides the shipped themes.
    # Trust-the-admin model (no per-rule sanitization); the only guard is
    # neutralizing </style> breakout at render time (see render_template.py).
    config_custom_css = Column(String, default="")

    # Issue #1402: let hosted instances hide project-specific support links and
    # point readers to their own support destination. Defaults preserve today's
    # links for every existing installation.
    config_show_project_support = Column(
        Boolean, nullable=False, default=True, server_default=text("1"),
    )
    config_support_url = Column(String, default="")
    config_support_label = Column(String, default="")

    config_ldap_provider_url = Column(String, default='example.org')
    config_ldap_port = Column(SmallInteger, default=389)
    config_ldap_authentication = Column(SmallInteger, default=constants.LDAP_AUTH_SIMPLE)
    config_ldap_serv_username = Column(String, default='cn=admin,dc=example,dc=org')
    config_ldap_serv_password_e = Column(String)
    config_ldap_serv_password = Column(String)
    config_ldap_encryption = Column(SmallInteger, default=0)
    config_ldap_cacert_path = Column(String, default="")
    config_ldap_cert_path = Column(String, default="")
    config_ldap_key_path = Column(String, default="")
    config_ldap_dn = Column(String, default='dc=example,dc=org')
    config_ldap_user_object = Column(String, default='uid=%s')
    config_ldap_member_user_object = Column(String, default='')
    config_ldap_openldap = Column(Boolean, default=True)
    config_ldap_group_object_filter = Column(String, default='(&(objectclass=posixGroup)(cn=%s))')
    config_ldap_group_members_field = Column(String, default='memberUid')
    config_ldap_group_name = Column(String, default='calibreweb')

    config_kepubifypath = Column(String, default=None)
    config_converterpath = Column(String, default=None)
    config_binariesdir = Column(String, default=None)
    config_calibre = Column(String)
    config_rarfile_location = Column(String, default=None)
    config_upload_formats = Column(String, default=','.join(constants.EXTENSIONS_UPLOAD))
    # One-time append of the fork #1608 LCPL default to existing rows. A
    # dedicated marker preserves any later user removal of lcpl.
    config_upload_formats_lcpl_migrated = Column(Boolean, default=False)
    # One-time append of FBZ to existing rows: FBZ is FB2 in a Zip container —
    # the form Calibre itself writes on export ("Title.fb2.zip") — so an FB2
    # entry demonstrates the administrator wants those books. A dedicated
    # marker preserves any later user removal of fbz.
    config_upload_formats_fbz_migrated = Column(Boolean, default=False)
    config_unicode_filename = Column(Boolean, default=False)
    config_embed_metadata = Column(Boolean, default=True)

    config_updatechannel = Column(Integer, default=constants.UPDATE_STABLE)

    config_reverse_proxy_login_header_name = Column(String)
    config_allow_reverse_proxy_header_login = Column(Boolean, default=False)
    config_reverse_proxy_auto_create_users = Column(Boolean, default=False)
    config_reverse_proxy_access_team_domain = Column(String)
    config_reverse_proxy_access_aud = Column(String)
    config_ldap_auto_create_users = Column(Boolean, default=True)
    config_oauth_redirect_host = Column(String, default='')
    config_disable_standard_login = Column(Boolean, default=False)
    config_enable_oauth_auto_forward = Column(Boolean, default=False)
    config_enable_oauth_group_admin_management = Column(Boolean, default=True)

    schedule_start_time = Column(Integer, default=4)
    schedule_duration = Column(Integer, default=10)
    # Controls scheduled thumbnail refresh only - thumbnails are always generated on-demand regardless
    schedule_generate_book_covers = Column(Boolean, default=True)
    schedule_generate_series_covers = Column(Boolean, default=False)
    schedule_reconnect = Column(Boolean, default=False)
    schedule_metadata_backup = Column(Boolean, default=False)

    config_password_policy = Column(Boolean, default=True)
    config_password_min_length = Column(Integer, default=8)
    config_password_number = Column(Boolean, default=True)
    config_password_lower = Column(Boolean, default=True)
    config_password_upper = Column(Boolean, default=True)
    config_password_character = Column(Boolean, default=True)
    config_password_special = Column(Boolean, default=True)
    config_session = Column(Integer, default=1)
    config_ratelimiter = Column(Boolean, default=True)
    config_limiter_uri = Column(String, default="")
    config_limiter_options = Column(String, default="")
    config_check_extensions = Column(Boolean, default=True)

    config_calibre_server_enabled = Column(Boolean, default=False)
    config_calibre_server_port = Column(Integer, default=8080)
    config_calibre_server_listen = Column(String, default="127.0.0.1")
    config_calibre_server_anonymous_writes = Column(Boolean, default=False)
    config_calibre_server_trusted_ips = Column(String, default="")
    config_calibre_server_username = Column(String, default="")
    config_calibre_server_password_e = Column(String)

    def __repr__(self):
        return self.__class__.__name__


# A secret file holds one token on one line. 4 KiB is far more than any
# provider token needs and small enough that reading it can never be the
# reason a request is slow.
_SECRET_FILE_MAX_BYTES = 4096


# Class holds all application specific settings in calibre-web automated
def _read_secret_file(path):
    """Read a docker-secrets-style token file (fork #743).

    Returns the stripped first line, or "" when the variable is unset, the
    file is missing, or it is unreadable — a broken secret mount must
    degrade to "no token", never crash config loading.

    Resolvers call this on request paths (``/metadata/keys`` is reachable by
    any logged-in user), and this app runs gevent **without** monkey-patching,
    so one blocking syscall here freezes the whole process rather than a single
    greenlet. A plain ``open()`` + unbounded ``readline()`` is not safe for
    that: opening a FIFO with no writer blocks forever, and reading
    ``/dev/zero`` never finds a newline, so it grows until the worker dies.
    ``except OSError`` catches neither — both succeed. So:

    * open with ``O_NONBLOCK``, which makes opening a FIFO fail instead of hang,
    * ``fstat`` the descriptor we actually hold and require a regular file,
      which rejects devices and FIFOs without a path-swap window between the
      check and the open,
    * bound the read.
    """
    if not path:
        return ""
    fd = None
    try:
        # O_NONBLOCK is POSIX-only; on Windows a regular-file open is already
        # the only thing this can reach, so the flag is simply absent.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            log.warning(
                "Ignoring secret file %s: not a regular file. A secret file "
                "must be a plain file containing the token on one line.", path
            )
            return ""
        data = os.read(fd, _SECRET_FILE_MAX_BYTES)
    except OSError:
        return ""
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    return data.decode("utf-8", "replace").split("\n", 1)[0].strip()


_CONTACT_EMAIL_RE = re.compile(r"[^@\s<>()]+@[^@\s<>()]+\.[^@\s<>()]+")


def normalize_contact_email(value):
    """A trimmed, header-safe contact address, or "" when invalid.

    The value is placed inside a User-Agent header, so reject anything with
    whitespace, angle brackets, parentheses or a second ``@``. Reused by the
    Keys endpoint so the API and the resolver apply the same rule.
    """
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or len(value) > 254:
        return ""
    return value if _CONTACT_EMAIL_RE.fullmatch(value) else ""


class ConfigSQL(object):
    # pylint: disable=no-member
    def __init__(self):
        self.__dict__["dirty"] = list()
        # The thread that serves web requests; see _require_serving_thread().
        self.__dict__["_serving_thread"] = None
        self.cli = None

    def init_config(self, session, secret_key, cli):
        # create_app() runs this on the thread that goes on to serve requests
        # (gevent's hub, without monkey-patching, so every request greenlet
        # shares it).  The native id is used because it stays the OS thread's
        # even if gevent ever patches threading.get_ident().
        self.__dict__["_serving_thread"] = threading.get_native_id()
        self._session = session
        self._settings = None
        self.db_configured = None
        self.config_calibre_dir = None
        self._fernet = Fernet(secret_key)
        self.cli = cli
        self.load()
        self.reconcile_lcpl_upload_format()
        self.reconcile_fbz_upload_format()

        change = False

        # Fallback auto-detect: if calibre library not configured but default metadata.db exists, set it
        if (not self.config_calibre_dir or not os.path.isfile(os.path.join(self.config_calibre_dir, 'metadata.db'))):
            detected_dir = constants.detected_calibre_library_dir()
            if detected_dir:
                if not self.config_calibre_dir:
                    log.info("[autoconfig] Detected calibre library at %s (fallback)", detected_dir)
                else:
                    log.info("[autoconfig] Existing configured path invalid, switching to detected library at %s", detected_dir)
                self.config_calibre_dir = detected_dir
                change = True

        # Autodetect Calibre if not configured or empty string
        if not self.config_binariesdir:
            change = True
            self.config_binariesdir = autodetect_calibre_binaries()
            self.config_converterpath = autodetect_converter_binary(self.config_binariesdir)

        # Autodetect Kepubify if not configured or empty string
        if not self.config_kepubifypath:
            change = True
            self.config_kepubifypath = autodetect_kepubify_binary()

        # Autodetect UnRar if not configured or empty string
        # (empty string can occur from failed previous autodetection or manual clearing)
        if not self.config_rarfile_location:
            change = True
            self.config_rarfile_location = autodetect_unrar_binary()
        if change:
            self.save()

    def _read_from_storage(self):
        if self._settings is None:
            log.debug("_ConfigSQL._read_from_storage")
            self._settings = self._session.query(_Settings).first()
        return self._settings

    def get_config_certfile(self):
        if self.cli:
            if self.cli.certfilepath:
                return self.cli.certfilepath
            if self.cli.certfilepath == "":
                return None
        return self.config_certfile

    def get_config_keyfile(self):
        if self.cli:
            if self.cli.keyfilepath:
                return self.cli.keyfilepath
            if self.cli.certfilepath == "":
                return None
        return self.config_keyfile

    def get_config_ipaddress(self):
        if self.cli:
            return self.cli.ip_address or ""
        return ""

    def _has_role(self, role_flag):
        return constants.has_flag(self.config_default_role, role_flag)

    def role_admin(self):
        return self._has_role(constants.ROLE_ADMIN)

    def role_download(self):
        return self._has_role(constants.ROLE_DOWNLOAD)

    def role_viewer(self):
        return self._has_role(constants.ROLE_VIEWER)

    def role_browse_global(self):
        return self._has_role(constants.ROLE_BROWSE_GLOBAL)

    def role_upload(self):
        return self._has_role(constants.ROLE_UPLOAD)

    def role_edit(self):
        return self._has_role(constants.ROLE_EDIT)

    def role_passwd(self):
        return self._has_role(constants.ROLE_PASSWD)

    def role_edit_shelfs(self):
        return self._has_role(constants.ROLE_EDIT_SHELFS)

    def role_delete_books(self):
        return self._has_role(constants.ROLE_DELETE_BOOKS)

    def show_element_new_user(self, value):
        return constants.has_flag(self.config_default_show, value)

    def show_detail_random(self):
        return self.show_element_new_user(constants.DETAIL_RANDOM)

    def list_denied_tags(self):
        mct = self.config_denied_tags or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_allowed_tags(self):
        mct = self.config_allowed_tags or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_denied_column_values(self):
        mct = self.config_denied_column_value or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_allowed_column_values(self):
        mct = self.config_allowed_column_value or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def get_log_level(self):
        return logger.get_level_name(self.config_log_level)

    def get_mail_settings(self):
        return {k: v for k, v in self.__dict__.items() if k.startswith('mail_')}

    def standard_login_disabled(self):
        """Whether the username/password login is actually withheld.

        "Disable Standard Login" only takes effect while OAuth is the login type
        and a provider is registered to sign in with instead. The flag survives
        a switch back to standard or LDAP login and every provider being turned
        off; honouring it then hides the only way in (discussion #2272).
        """
        if not self.config_disable_standard_login:
            return False
        if self.config_login_type != constants.LOGIN_OAUTH:
            return False
        try:
            from .oauth_bb import oauth_check
        except ImportError:
            return False
        return bool(oauth_check)

    def get_mail_server_configured(self):
        # A cleared server field is stored as "", which is no more set up than
        # the example address a new install starts with (#3345).
        server = (self.mail_server or "").strip()
        return bool((server not in ("", constants.DEFAULT_MAIL_SERVER) and self.mail_server_type == 0)
                    or (self.mail_gmail_token and self.mail_server_type == 1))

    def get_scheduled_task_settings(self):
        return {k: v for k, v in self.__dict__.items() if k.startswith('schedule_')}

    def set_from_dictionary(self, dictionary, field, convertor=None, default=None, encode=None):
        """Possibly updates a field of this object.
        The new value, if present, is grabbed from the given dictionary, and optionally passed through a convertor.

        :returns: `True` if the field has changed value
        """
        new_value = dictionary.get(field, default)
        if new_value is None:
            return False

        if field not in self.__dict__:
            log.warning("_ConfigSQL trying to set unknown field '%s' = %r", field, new_value)
            return False

        if convertor is not None:
            if encode:
                new_value = convertor(new_value.encode(encode))
            else:
                new_value = convertor(new_value)

        current_value = self.__dict__.get(field)
        if current_value == new_value:
            return False

        setattr(self, field, new_value)
        return True

    def to_dict(self):
        storage = {}
        for k, v in self.__dict__.items():
            if k[0] != '_' and not k.endswith("_e") and k != "cli" \
                    and 'api' not in k.lower() and 'token' not in k.lower() \
                    and 'secret' not in k.lower():
                storage[k] = v
        return storage

    @staticmethod
    def _normalize_hardcover_token(raw):
        if not isinstance(raw, str):
            return ""
        return raw.replace("Bearer ", "", 1).strip()

    def _resolved_hardcover_token_and_source(self):
        """Resolve value and diagnostic source through one precedence path."""
        candidates = (
            ("database", getattr(self, "config_hardcover_token", None)),
            ("HARDCOVER_TOKEN", os.environ.get("HARDCOVER_TOKEN")),
        )
        for source, raw in candidates:
            token = self._normalize_hardcover_token(raw)
            if token:
                return token, source

        token = self._normalize_hardcover_token(
            _read_secret_file(os.environ.get("HARDCOVER_TOKEN_FILE"))
        )
        if token:
            return token, "HARDCOVER_TOKEN_FILE"
        return "", None

    def resolved_hardcover_token(self):
        """Global Hardcover token: the admin-configured value, else the
        HARDCOVER_TOKEN environment variable, else the file named by
        HARDCOVER_TOKEN_FILE (docker-secrets style) — fork #743.

        Single source of truth for every global-token consumer (metadata
        provider, scheduler, auto-fetch task, admin trigger, zero-result
        classifier). The env value is resolved per call rather than copied
        into the config row so an admin form save never persists it to the
        DB and container-level rotation keeps working. A stray "Bearer "
        prefix (common copy-paste failure) is trimmed. Per-USER tokens are
        a separate, deliberate concept and are not consulted here.
        """
        # getattr with a default: the config_hardcover_token column lives on
        # the mapped _Settings class, so the ConfigSQL wrapper only gains the
        # instance attribute after load(). In the ingest-processor subprocess
        # (and other unloaded/CLI contexts) the wrapper is not loaded, so a
        # raw column access raises AttributeError and aborts the whole fetch —
        # fork #819. The env/file fallbacks must still resolve.
        return self._resolved_hardcover_token_and_source()[0]

    def hardcover_token_source(self):
        """Return the active global token source without exposing its value."""
        return self._resolved_hardcover_token_and_source()[1]

    def hardcover_token_from_env(self):
        """True when the active global token comes from the environment —
        lets the admin form explain why its field is empty yet Hardcover
        works (fork #743)."""
        # getattr default so an unloaded wrapper (ingest subprocess) cannot
        # raise here either — fork #819.
        return self.hardcover_token_source() in {
            "HARDCOVER_TOKEN", "HARDCOVER_TOKEN_FILE"
        }

    def _hardcover_sync_env_override(self):
        raw = os.environ.get("HARDCOVER_SYNC_ENABLED")
        if raw is None or not raw.strip():
            return None
        normalized = raw.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        if not self.__dict__.get("_hardcover_sync_env_warning_logged", False):
            log.warning(
                "Ignoring invalid HARDCOVER_SYNC_ENABLED value; expected "
                "true/false, 1/0, yes/no, or on/off"
            )
            self.__dict__["_hardcover_sync_env_warning_logged"] = True
        return None

    def hardcover_sync_enabled(self):
        """Resolve the single server-wide Hardcover enable switch.

        HARDCOVER_SYNC_ENABLED is a runtime override and is deliberately not
        persisted. The app.db value remains the canonical stored setting.
        """
        override = self._hardcover_sync_env_override()
        if override is not None:
            return override
        return bool(getattr(self, "config_hardcover_sync", False))

    def hardcover_sync_source(self):
        """Return the effective enable source without returning any secret."""
        if self._hardcover_sync_env_override() is not None:
            return "HARDCOVER_SYNC_ENABLED"
        return "database"

    def reconcile_hardcover_sync(self, legacy_auto_fetch_enabled=False):
        """One-time, preservation-first merge of the former two flags.

        Either old flag being true keeps Hardcover enabled. Once the marker
        is saved, the legacy CWA value is never imported again; callers may
        mirror the returned effective value back to cwa.db for rollback.
        """
        if not bool(getattr(self, "config_hardcover_sync_migrated", False)):
            self.config_hardcover_sync = bool(
                getattr(self, "config_hardcover_sync", False)
                or legacy_auto_fetch_enabled
            )
            self.config_hardcover_sync_migrated = True
            self.save()
        return self.hardcover_sync_enabled()

    def reconcile_lcpl_upload_format(self):
        """Inherit LCPL once when an existing allowlist accepts ACSM."""
        if not bool(getattr(
                self, "config_upload_formats_lcpl_migrated", False)):
            raw_formats = getattr(self, "config_upload_formats", "") or ""
            normalized = []
            for raw_format in str(raw_formats).split(','):
                upload_format = raw_format.strip().lower()
                if upload_format not in normalized:
                    normalized.append(upload_format)

            # LCPL is Readium's analogue of Adobe's ACSM, so an existing ACSM
            # entry demonstrates that licence/ticket uploads belong here. If
            # ACSM was removed or never allowed, preserve the administrator's
            # list byte-for-byte; LCPL can still be added in Basic Configuration.
            # The empty allow-all sentinel also remains unchanged.
            if "acsm" in normalized and "lcpl" not in normalized:
                normalized.append("lcpl")
                self.config_upload_formats = ','.join(normalized)

            self.config_upload_formats_lcpl_migrated = True
            self.save()
        return self.config_upload_formats

    def reconcile_fbz_upload_format(self):
        """Inherit FBZ once when an existing allowlist accepts FB2."""
        if not bool(getattr(
                self, "config_upload_formats_fbz_migrated", False)):
            raw_formats = getattr(self, "config_upload_formats", "") or ""
            normalized = []
            for raw_format in str(raw_formats).split(','):
                upload_format = raw_format.strip().lower()
                if upload_format not in normalized:
                    normalized.append(upload_format)

            # FBZ is FB2 in a Zip container — the form Calibre itself writes
            # on export ("Title.fb2.zip") — so an existing FB2 entry shows the
            # administrator wants FB2 books. If FB2 was removed or never
            # allowed, preserve the list byte-for-byte; FBZ can still be added
            # in Basic Configuration. The empty allow-all sentinel also stays
            # unchanged.
            if "fb2" in normalized and "fbz" not in normalized:
                normalized.append("fbz")
                self.config_upload_formats = ','.join(normalized)

            self.config_upload_formats_fbz_migrated = True
            self.save()
        return self.config_upload_formats

    def resolved_comicvine_api_key(self):
        """The install's OWN ComicVine API key, or "" when none is set.

        Precedence: the admin-configured value, else COMICVINE_API_KEY, else
        the file named by COMICVINE_API_KEY_FILE (docker-secrets style) — the
        same three sources Hardcover accepts, resolved per call so container
        level rotation keeps working and a form save never persists an env
        value into the DB.

        Deliberately returns "" rather than the shared key the provider ships
        with: this is the "has an own key" question, which is what the Keys
        panel badge reports. The provider falls back to its shared key on its
        own, so an empty answer here means "using the shared quota", never
        "ComicVine is broken" — fork #1242, credit @tomaioo.
        """
        # getattr with a default for the same reason the Hardcover resolver
        # uses one: in an unloaded/CLI context (ingest subprocess) the wrapper
        # has no mapped column attribute yet, and the env/file fallbacks must
        # still resolve instead of raising — fork #819.
        for raw in (getattr(self, "config_comicvine_api_key", None),
                    os.environ.get("COMICVINE_API_KEY")):
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
        return _read_secret_file(os.environ.get("COMICVINE_API_KEY_FILE"))

    def resolved_openlibrary_contact_email(self):
        """Optional contact address for Open Library / archive.org requests.

        Precedence: the admin-configured value, then
        ``OPENLIBRARY_CONTACT_EMAIL``, then the file named by
        ``OPENLIBRARY_CONTACT_EMAIL_FILE``. Invalid values are ignored rather
        than sent, so a typo silently falls back to an anonymous request.
        """
        for raw in (getattr(self, "config_openlibrary_contact_email", None),
                    os.environ.get("OPENLIBRARY_CONTACT_EMAIL")):
            email = normalize_contact_email(raw)
            if email:
                return email
        return normalize_contact_email(
            _read_secret_file(os.environ.get("OPENLIBRARY_CONTACT_EMAIL_FILE")))

    def _on_serving_thread(self):
        serving = self.__dict__.get("_serving_thread")
        return serving is None or serving == threading.get_native_id()

    def _require_serving_thread(self, operation):
        """Refuse to touch the session that web requests share from any other thread.

        ``self._session`` is ``ub.session``: one SQLAlchemy Session used by every
        request greenlet, and a Session is not thread-safe.  Committing it from
        WorkerThread or the scheduler fails a request that is using it at that
        moment with "This session is in 'prepared' state", and it writes
        whatever a request has assigned but not yet validated.  Failing here
        makes such a caller visible in tests instead of intermittent in
        production.
        """
        if not self._on_serving_thread():
            raise RuntimeError(
                "ConfigSQL.{}() must run on the thread that serves web requests; "
                "background code persists settings with save_fields()".format(operation))

    def _metadata_db_present(self):
        if not self.config_calibre_dir:
            return False
        return os.path.isfile(os.path.join(self.config_calibre_dir, 'metadata.db'))

    def load(self):
        """Load all configuration values from the underlying storage."""
        self._require_serving_thread("load")
        s = self._read_from_storage()  # type: _Settings
        # save_fields() commits from a task on a session of its own, which
        # leaves this session's copy of the row as it was; read it afresh.
        # A new query also recovers a row the session has let go of. If the
        # database cannot answer now (locked, or a transaction awaiting its
        # rollback), the copy already held is what a reload has always used.
        try:
            fresh = self._session.query(_Settings).populate_existing().first()
        except SQLAlchemyError as ex:
            log.warning("Settings reload kept the loaded values: %s", ex)
        else:
            if fresh is not None:
                s = self._settings = fresh
        for k, v in s.__dict__.items():
            if k[0] != '_':
                if v is None:
                    # if the storage column has no value, apply the (possible) default
                    column = s.__class__.__dict__.get(k)
                    if column.default is not None:
                        v = column.default.arg
                if k.endswith("_e") and v is not None:
                    try:
                        setattr(self, k, self._fernet.decrypt(v).decode())
                    except cryptography.fernet.InvalidToken:
                        setattr(self, k, "")
                else:
                    setattr(self, k, v)

        env_port = os.environ.get("CALIBRE_SERVER_PORT")
        env_username = os.environ.get("CALIBRE_SERVER_USERNAME")
        env_password = os.environ.get("CALIBRE_SERVER_PASSWORD")
        if env_port and env_port.isdigit() and 1 <= int(env_port) <= 65535:
            self.config_calibre_server_port = int(env_port)
        if env_username:
            self.config_calibre_server_username = env_username
        if env_password:
            self.config_calibre_server_password_e = env_password
        self.config_calibre_server_env = {"port": bool(env_port),
                                          "username": bool(env_username),
                                          "password": bool(env_password)}

        # Fork issue #312: the prior force-reset-to-/dev/stdout block
        # silently broke admin → View Logs for every install — the on-disk
        # file was never written. cps.logger.setup() now dual-writes to
        # both stdout (for `docker logs`) and a rotating file (for the
        # admin UI), so we no longer need to overwrite the user's chosen
        # path. We do migrate installs that were saved with the legacy
        # /dev/stdout value back to the default file path so their viewer
        # has content on first boot after upgrade.
        if _migrate_legacy_stdout_logfile(self):
            s.config_logfile = self.config_logfile
            try:
                self._session.merge(s)
                self._session.commit()
            except OperationalError as e:
                log.error('Database error: %s', e)
                self._session.rollback()

        self.db_configured = self._metadata_db_present()
        
        from . import cli_param
        if os.environ.get('FLASK_DEBUG'):
            logfile = logger.setup(logger.LOG_TO_STDOUT, logger.logging.DEBUG)
        else:
            # pylint: disable=access-member-before-definition
            logfile = logger.setup(cli_param.logpath or self.config_logfile, self.config_log_level)
        # Detect whether setup() landed on a different path than we
        # asked for (a fallback was triggered, e.g. /config not
        # writable). Normalize both sides so the empty-default ↔
        # absolute-default case doesn't spuriously trip the
        # "falling back" warning after the #312 migration.
        if _normalize_logfile(logfile) != _normalize_logfile(self.config_logfile):
            requested = cli_param.logpath or self.config_logfile
            if _normalize_logfile(logfile) != _normalize_logfile(cli_param.logpath):
                log.warning("Log path %s not valid, falling back to default", requested)
            self.config_logfile = logfile
            s.config_logfile = logfile
            self._session.merge(s)
            try:
                self._session.commit()
            except OperationalError as e:
                log.error('Database error: %s', e)
                self._session.rollback()
        runtime_login_type = self.__dict__.get("_runtime_login_type_override")
        if runtime_login_type is not None:
            # Environment-managed OIDC selects OAuth for this process without
            # changing the stored login type. Preserve that startup decision
            # across admin saves/reloads; the value is private runtime state,
            # so bypass ConfigSQL.__setattr__ and never add it to app.db.
            self.__dict__["config_login_type"] = runtime_login_type
        self.__dict__["dirty"] = list()

    def save(self):
        """Apply all configuration values to the underlying storage."""
        self._require_serving_thread("save")
        s = self._read_from_storage()  # type: _Settings
        if sa_inspect(s).detached:
            # The requests' session let go of the row (closed after a failed
            # rollback); an expired detached row cannot even be assigned to.
            s = self._settings = self._session.query(_Settings).first()

        for k in self.dirty:
            if k[0] == '_':
                continue
            if hasattr(s, k):
                if k.endswith("_e"):
                    setattr(s, k, self._fernet.encrypt(self.__dict__[k].encode()))
                else:
                    setattr(s, k, self.__dict__[k])

        log.debug("_ConfigSQL updating storage")
        self._session.merge(s)
        try:
            self._session.commit()
        except OperationalError as e:
            log.error('Database error: %s', e)
            self._session.rollback()
        self.load()

    def save_fields(self, **values):
        """Persist exactly ``values`` from a thread that does not serve requests.

        ``save()`` commits the session web requests share and writes every field
        anyone has assigned (see ``_require_serving_thread``).  This writes only
        the named settings, through a session of its own on the same database,
        and applies them to this process after the commit succeeds, so a failed
        write raises and leaves memory agreeing with app.db.

        Only plain stored settings are accepted: SQLAlchemy would keep a
        misspelt name on the row object without ever writing it, and an
        encrypted (``*_e``) setting needs the encryption ``save()`` applies.
        """
        stored = sa_inspect(_Settings).column_attrs.keys()
        for name in values:
            if name.startswith("_") or name.endswith("_e") or name not in stored:
                raise AttributeError("{!r} is not a plain stored setting".format(name))
        session = Session(bind=self._session.get_bind())
        try:
            settings = session.query(_Settings).first()
            if settings is None:
                raise RuntimeError("app.db has no settings row")
            for name, value in values.items():
                setattr(settings, name, value)
            session.commit()
        finally:
            session.close()
        # Not through __setattr__: that would queue these fields in ``dirty``
        # as if a request had edited them, for its next save() to write again.
        self.__dict__.update(values)

    def invalidate(self, error=None):
        if error:
            log.error(error)
        log.warning("invalidating configuration")
        if not self._on_serving_thread():
            # setup_db() failed during a Calibre DB reconnect on WorkerThread or
            # the scheduler.  db_configured is not a stored setting, so there is
            # nothing to save (save() would commit the requests' session and a
            # request's pending edits).  Leave it as save() -> load() does on
            # the serving thread: configured exactly when metadata.db exists.
            self.__dict__["db_configured"] = self._metadata_db_present()
            return
        self.db_configured = False
        self.save()

    def get_book_path(self):
        return self.config_calibre_split_dir if self.config_calibre_split else self.config_calibre_dir

    def store_calibre_uuid(self, calibre_db, Library_table):
        from . import app
        try:
            with app.app_context():
                calibre_uuid = calibre_db.session.query(Library_table).one_or_none()
                if self.config_calibre_uuid != calibre_uuid.uuid:
                    self.config_calibre_uuid = calibre_uuid.uuid
                    self.save()
        except AttributeError:
            pass

    def __setattr__(self, attr_name, attr_value):
        super().__setattr__(attr_name, attr_value)
        self.__dict__["dirty"].append(attr_name)


def _normalize_logfile(path):
    """Canonical form for `config_logfile` comparison.

    `""` → `""` (the empty-default sentinel)
    `/dev/stdout` / `/dev/stderr` → unchanged (stream tokens)
    anything else → absolute path
    """
    if not path:
        return ""
    if path in (logger.LOG_TO_STDOUT, logger.LOG_TO_STDERR):
        return path
    return os.path.abspath(path)


def _migrate_legacy_stdout_logfile(row):
    """Translate the legacy auto-set `config_logfile = /dev/stdout` value
    back to the file-path default ('' → DEFAULT_LOG_FILE).

    Until v4.0.137, `_after_load_settings_from_storage` force-overwrote
    every install's `config_logfile` to `/dev/stdout` on every load.
    With the dual-handler logger from #312 we always write to stdout AND
    a file, so the stdout-only override is no longer needed — and
    leaving the saved value at `/dev/stdout` would suppress the file
    handler we want to enable.

    Returns True if the row was modified.
    """
    current = getattr(row, "config_logfile", None)
    if current in (logger.LOG_TO_STDOUT, logger.LOG_TO_STDERR):
        row.config_logfile = ""
        return True
    return False


def _encrypt_fields(session, secret_key):
    try:
        session.query(exists().where(_Settings.mail_password_e)).scalar()
    except OperationalError:
        # With explicit SQLite BEGIN handling, the failed inspection owns a
        # real transaction. Release it before migrating on another connection,
        # then use begin() so the DDL is committed rather than rolled back when
        # the context exits.
        session.rollback()
        with session.bind.begin() as conn:
            conn.execute(text("ALTER TABLE settings ADD column 'mail_password_e' String"))
            conn.execute(text("ALTER TABLE settings ADD column 'config_ldap_serv_password_e' String"))
        crypter = Fernet(secret_key)
        settings = session.query(_Settings.mail_password, _Settings.config_ldap_serv_password).first()
        if settings.mail_password:
            session.query(_Settings).update(
                {_Settings.mail_password_e: crypter.encrypt(settings.mail_password.encode())})
        if settings.config_ldap_serv_password:
            session.query(_Settings).update(
                {_Settings.config_ldap_serv_password_e: crypter.encrypt(settings.config_ldap_serv_password.encode())})
        session.commit()


def _migrate_table(session, orm_class, secret_key=None):
    if secret_key:
        _encrypt_fields(session, secret_key)
    changed = False

    for column_name, column in orm_class.__dict__.items():
        if column_name[0] != '_':
            try:
                session.query(column).first()
            except OperationalError as err:
                log.debug("%s: %s", column_name, err.args[0])
                session.rollback()
                # Handle default values for new columns
                if column.default is None:
                    # Use NULL for columns with None default (important for autodetection logic)
                    column_default = "DEFAULT NULL"
                else:
                    if isinstance(column.default.arg, bool):
                        column_default = "DEFAULT {}".format(int(column.default.arg))
                    else:
                        column_default = "DEFAULT `{}`".format(column.default.arg)
                if isinstance(column.type, JSON):
                    column_type = "JSON"
                else:
                    column_type = column.type
                alter_table = text("ALTER TABLE %s ADD COLUMN `%s` %s %s" % (orm_class.__tablename__,
                                                                             column_name,
                                                                             column_type,
                                                                             column_default))
                log.debug(alter_table)
                # Commit each missing column independently. A later failed
                # inspection must not roll back an earlier ALTER in the same
                # migration pass now that SQLite DDL is transactional.
                with session.bind.begin() as conn:
                    conn.execute(alter_table)
                changed = True
            except json.decoder.JSONDecodeError as e:
                log.error("Database corrupt column: {}".format(column_name))
                log.debug(e)

    if changed:
        try:
            session.commit()
        except OperationalError:
            session.rollback()


def autodetect_calibre_binaries():
    if sys.platform == "win32":
        calibre_path = ["C:\\program files\\calibre\\",
                        "C:\\program files(x86)\\calibre\\",
                        "C:\\program files(x86)\\calibre2\\",
                        "C:\\program files\\calibre2\\"]
    elif sys.platform.startswith("freebsd"):
        calibre_path = ["/usr/local/bin/"]
    else:
        calibre_path = ["/opt/calibre/"]
    for element in calibre_path:
        supported_binary_paths = [os.path.join(element, binary)
                                  for binary in constants.SUPPORTED_CALIBRE_BINARIES.values()]
        if all(os.path.isfile(binary_path) and os.access(binary_path, os.X_OK)
               for binary_path in supported_binary_paths):
            values = [process_wait([binary_path, "--version"],
                                   pattern=r'\(calibre (.*)\)') for binary_path in supported_binary_paths]
            if all(values):
                version = values[0].group(1)
                log.debug("calibre version %s", version)
                return element 
    return ""


def autodetect_converter_binary(calibre_path):
    if sys.platform == "win32":
        converter_path = os.path.join(calibre_path, "ebook-convert.exe")
    else:
        converter_path = os.path.join(calibre_path, "ebook-convert")
    if calibre_path and os.path.isfile(converter_path) and os.access(converter_path, os.X_OK):
        return converter_path
    return ""


def autodetect_unrar_binary():
    if sys.platform == "win32":
        calibre_path = ["C:\\program files\\WinRar\\unRAR.exe",
                        "C:\\program files(x86)\\WinRar\\unRAR.exe"]
    elif sys.platform.startswith("freebsd"):
        calibre_path = ["/usr/local/bin/unrar"]
    else:
        calibre_path = ["/usr/bin/unrar"]
    for element in calibre_path:
        if os.path.isfile(element) and os.access(element, os.X_OK):
            return element
    return ""


def autodetect_kepubify_binary():
    if sys.platform == "win32":
        calibre_path = ["C:\\program files\\kepubify\\kepubify-windows-64Bit.exe",
                        "C:\\program files(x86)\\kepubify\\kepubify-windows-64Bit.exe"]
    elif sys.platform.startswith("freebsd"):
        calibre_path = ["/usr/local/bin/kepubify"]
    else:
        calibre_path = ["/opt/kepubify/kepubify-linux-64bit", "/opt/kepubify/kepubify-linux-32bit",
                        "/usr/bin/kepubify", "/usr/local/bin/kepubify"]
    for element in calibre_path:
        if os.path.isfile(element) and os.access(element, os.X_OK):
            return element
    return shutil.which("kepubify") or ""


def _migrate_database(session, secret_key):
    # make sure the table is created, if it does not exist
    _Base.metadata.create_all(session.bind)
    _migrate_table(session, _Settings, secret_key)
    _migrate_table(session, _Flask_Settings)


def load_configuration(session, secret_key):
    _migrate_database(session, secret_key)
    if not session.query(_Settings).count():
        session.add(_Settings(config_cc_visibility_seeded=True, config_cc_visibility_legacy_user_id=0))
        session.commit()
    settings = session.query(_Settings).first()
    if not settings.config_cc_visibility_seeded and settings.config_cc_visibility_legacy_user_id is None:
        tables = sa_inspect(session.get_bind()).get_table_names()
        settings.config_cc_visibility_legacy_user_id = (session.execute(text(
            "SELECT coalesce(max(id), 0) FROM user")).scalar() if "user" in tables else 0)
        # Raise on failure: startup must not serve account creation before the
        # compatibility boundary is durably captured.
        session.commit()


def get_flask_session_key(_session):
    flask_settings = _session.query(_Flask_Settings).one_or_none()
    if flask_settings is None:
        flask_settings = _Flask_Settings(os.urandom(32))
        _session.add(flask_settings)
        _session.commit()
    return flask_settings.flask_session_key


def get_encryption_key(key_path):
    key_file = os.path.join(key_path, ".key")
    generate = True
    error = ""
    key = None
    if os.path.exists(key_file) and os.path.getsize(key_file) > 32:
        with open(key_file, "rb") as f:
            key = f.read()
        try:
            urlsafe_b64decode(key)
            generate = False
        except ValueError:
            pass
    if generate:
        key = Fernet.generate_key()
        try:
            with open(key_file, "wb") as f:
                f.write(key)
            os.chmod(key_file, 0o600)
        except PermissionError as e:
            error = e
    return key, error


def uploads_enabled(config_obj):
    """Is the admin's "Enable Uploads" switch on? (#1288)

    One predicate for every server-side upload gate — ``editbooks.upload_required``
    (the classic route), both ``/api/v1`` upload endpoints, and the
    ``features.uploading`` hint the SPA gates its controls on — so enforcement
    and the advertised capability can never drift apart. Before #1288 the switch
    was read only by ``layout.html``, which hid the classic navbar button while
    every route behind it kept serving.

    **Fails closed.** ``ConfigSQL`` always defines ``config_uploading`` (it is a
    mapped Column above), so a config object without it is a broken or half-built
    one, not an admin decision — and an authorization boundary must not read a
    defect as consent. The ``default=1`` on that Column governs what value a new
    *row* is created with; it says nothing about what an absent *attribute*
    should mean. Client-side compatibility is a separate question and stays
    permissive: an absent ``features.uploading`` key means the peer server
    predates the flag (see frontend/src/lib/permissions.ts).
    """
    return bool(getattr(config_obj, "config_uploading", False))
