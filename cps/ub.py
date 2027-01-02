# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import re
import sys
import sqlite3
import threading
import time
from datetime import datetime, timezone, timedelta
import itertools
import uuid
from flask import session as flask_session, has_request_context, g
from binascii import hexlify

from .cw_login import AnonymousUserMixin, current_user
from .cw_login import user_logged_in

try:
    from flask_dance.consumer.backend.sqla import OAuthConsumerMixin  # pyright: ignore[reportMissingImports]
    oauth_support = True
except ImportError:
    # fails on flask-dance >1.3, due to renaming
    try:
        from flask_dance.consumer.storage.sqla import OAuthConsumerMixin
        oauth_support = True
    except ImportError:
        OAuthConsumerMixin = BaseException
        oauth_support = False
from sqlalchemy import create_engine, DDL, exc, exists, event, inspect, text
from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, UniqueConstraint
from sqlalchemy import String, Integer, SmallInteger, BigInteger, Boolean, DateTime, Float, JSON, Text, BLOB, LargeBinary
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.expression import func
try:
    # Compatibility with sqlalchemy 2.0
    from sqlalchemy.orm import declarative_base
except ImportError:
    from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import backref, relationship, sessionmaker, Session, scoped_session, validates, deferred
from werkzeug.security import generate_password_hash

from . import constants, logger
from .catalog_files import (CatalogFile, CatalogOpenChanged, guard_catalog_open,
                            local_catalog_paths, search_worker_enabled)
from .sqlite_utils import network_share_mode_enabled
from .string_helper import strip_whitespaces

log = logger.create()

session: Session | None = None
app_DB_path = None
Base = declarative_base()
searched_ids = {}

logged_in = dict()


def _safe_session_rollback(_session, label=""):
    try:
        _session.rollback()
    except Exception as e:
        if label:
            log.debug("Failed to rollback session after %s migration check: %s", label, e)


def _run_ddl_with_retry(engine, statements, retries=5, base_delay=0.25):
    if isinstance(statements, str):
        statements = [statements]

    last_error = None
    for attempt in range(retries):
        try:
            with engine.begin() as conn:
                conn.execute(text("PRAGMA busy_timeout=5000"))
                for stmt in statements:
                    conn.execute(text(stmt))
            return True
        except exc.OperationalError as e:
            last_error = e
            if "database is locked" in str(e).lower() and attempt < retries - 1:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
    if last_error:
        raise last_error
    return False


def signal_store_user_session(object, user):
    store_user_session()


def store_user_session():
    _user = flask_session.get('_user_id', "")
    _id = flask_session.get('_id', "")
    _random = flask_session.get('_random', "")
    if flask_session.get('_user_id', ""):
        try:
            if not check_user_session(_user, _id, _random):
                from .services import sign_ins
                expiry = int((datetime.now()  + timedelta(days=31)).timestamp())
                user_session = User_Sessions(_user, _id, _random, expiry)
                sign_ins.describe_new(user_session)
                session.add(user_session)
                session.commit()
                sign_ins.announce(user_session)
                log.debug("Login and store session : " + _id)
            else:
                log.debug("Found stored session: " + _id)
        except (exc.OperationalError, exc.InvalidRequestError) as e:
            session.rollback()
            log.exception(e)
    else:
        log.error("No user id in session")


def delete_user_session(user_id, random):
    """End one sign-in. ``random`` names it; the session key is the same for
    every browser of this version at this address."""
    try:
        session.query(User_Sessions).filter(User_Sessions.user_id == user_id,
                                            User_Sessions.random == random).delete()
        session.commit()
    except (exc.OperationalError, exc.InvalidRequestError) as ex:
        session.rollback()
        log.exception(ex)


def check_user_session(user_id, session_key, random):
    try:
        found = session.query(User_Sessions).filter(User_Sessions.user_id==user_id,
                                                    User_Sessions.session_key==session_key,
                                                    User_Sessions.random == random,
                                                    ).first()
        if found is not None:
            new_expiry = int((datetime.now()  + timedelta(days=31)).timestamp())
            if new_expiry - found.expiry > 86400:
                found.expiry = new_expiry
                session.merge(found)
                session.commit()
        return bool(found)
    except (exc.OperationalError, exc.InvalidRequestError) as e:
        session.rollback()
        log.exception(e)
        return False


user_logged_in.connect(signal_store_user_session)

def store_ids(result):
    ids = list()
    for element in result:
        ids.append(element.id)
    searched_ids[current_user.id] = ids

def store_combo_ids(result):
    ids = list()
    for element in result:
        ids.append(element[0].id)
    searched_ids[current_user.id] = ids


class UserBase:

    @property
    def is_authenticated(self):
        return self.is_active

    def _has_role(self, role_flag):
        return constants.has_flag(self.role, role_flag)

    def role_admin(self):
        return self._has_role(constants.ROLE_ADMIN)

    def role_download(self):
        return self._has_role(constants.ROLE_DOWNLOAD)

    def role_upload(self):
        return self._has_role(constants.ROLE_UPLOAD)

    def role_edit(self):
        return self._has_role(constants.ROLE_EDIT)

    def role_passwd(self):
        return self._has_role(constants.ROLE_PASSWD)

    def role_anonymous(self):
        return self._has_role(constants.ROLE_ANONYMOUS)

    def role_edit_shelfs(self):
        return self._has_role(constants.ROLE_EDIT_SHELFS)

    def role_share_shelfs(self):
        """Whether this signed-in account may publish its own shelves."""
        return bool(
            self.is_authenticated
            and not self.is_anonymous
            and getattr(self, "share_shelfs", True)
        )

    def role_delete_books(self):
        return self._has_role(constants.ROLE_DELETE_BOOKS)

    def role_viewer(self):
        return self._has_role(constants.ROLE_VIEWER)

    def role_acquisition_access(self):
        return self._has_role(constants.ROLE_ACQUISITION_ACCESS)

    def role_acquisition_auto_approve(self):
        return self._has_role(constants.ROLE_ACQUISITION_AUTO_APPROVE)

    def role_browse_global(self):
        return self._has_role(constants.ROLE_BROWSE_GLOBAL)

    def library_mode(self):
        """Return the named #1939 mode; false is deliberate monolibrary."""
        if bool(getattr(self, "has_own_library", False)):
            return constants.LIBRARY_MODE_PERSONAL
        return constants.LIBRARY_MODE_MONOLIBRARY

    @property
    def is_active(self):
        return True

    @property
    def is_anonymous(self):
        return self.role_anonymous()

    def get_id(self):
        return str(self.id)

    def filter_language(self):
        return self.default_language

    def check_visibility(self, value):
        if value == constants.SIDEBAR_RECENT:
            return True
        return constants.has_flag(self.sidebar_view, value)

    def show_detail_random(self):
        return self.check_visibility(constants.DETAIL_RANDOM)

    def list_denied_tags(self):
        mct = self.denied_tags or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_allowed_tags(self):
        mct = self.allowed_tags or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_denied_column_values(self):
        mct = self.denied_column_value or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_allowed_column_values(self):
        mct = self.allowed_column_value or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def get_view_property(self, page, prop):
        # Older accounts can have nothing stored here at all.
        settings = self.view_settings if isinstance(self.view_settings, dict) else {}
        return (settings.get(page) or {}).get(prop)

    def set_view_property(self, page, prop, value, commit=True):
        if not isinstance(self.view_settings, dict):
            self.view_settings = {}
        if not self.view_settings.get(page):
            self.view_settings[page] = dict()
        self.view_settings[page][prop] = value
        try:
            flag_modified(self, "view_settings")
        except AttributeError:
            pass
        if commit:
            try:
                session.commit()
            except (exc.OperationalError, exc.InvalidRequestError) as e:
                session.rollback()
                log.error_or_exception(e)

    def __repr__(self):
        return '<User %r>' % self.name


# Baseclass for Users in Calibre-Web, settings which are depending on certain users are stored here. It is derived from
# User Base (all access methods are declared there)
class User(UserBase, Base):
    __tablename__ = 'user'
    __table_args__ = {'sqlite_autoincrement': True}

    id = Column(Integer, primary_key=True)
    name = Column(String(64), unique=True)
    # A blank address is stored as NULL, never '': SQLite's UNIQUE allows any
    # number of NULLs but only one '' (#2153). See _blank_email_is_null().
    email = Column(String(120), unique=True, nullable=True)
    role = Column(SmallInteger, default=constants.ROLE_USER)
    # Publishing one's own shelves is independent from editing other users'
    # public shelves (ROLE_EDIT_SHELFS). Existing installs are backfilled on.
    share_shelfs = Column(Boolean, nullable=False, default=True, server_default=text("1"))
    password = Column(String)
    kindle_mail = Column(String(120), default="")
    kindle_mail_subject = Column(String(256), default="", doc="Subject line for eReader email sending, empty=default")
    shelf = relationship('Shelf', backref='user', lazy='dynamic', order_by='Shelf.name')
    magic_shelf = relationship('MagicShelf', backref='user', lazy='dynamic', order_by='MagicShelf.name')
    downloads = relationship('Downloads', backref='user', lazy='dynamic')
    locale = Column(String(2), default="en")
    sidebar_view = Column(Integer, default=1)
    default_language = Column(String(3), default="all")
    denied_tags = Column(String, default="")
    allowed_tags = Column(String, default="")
    denied_column_value = Column(String, default="")
    allowed_column_value = Column(String, default="")
    remote_auth_token = relationship('RemoteAuthToken', backref='user', lazy='dynamic')
    kobo_annotation_book_states = relationship(
        "KoboAnnotationBookState", back_populates="user",
        cascade="all, delete-orphan",
    )
    kobo_opaque_present_guards = relationship(
        "KoboOpaqueContentPresentGuard", back_populates="user",
        cascade="all, delete-orphan",
    )
    view_settings = Column(JSON, default={})
    kobo_only_shelves_sync = Column(Integer, default=1)
    opds_only_shelves_sync = Column(Integer, default=0)
    opds_shelves_newest_first = Column(Integer, default=0)
    # Named library-mode selector. False is monolibrary mode: this account's
    # library continuously mirrors the global archive. True is personal mode:
    # CalibreDB.common_filters limits it to UserLibraryBook rows.
    has_own_library = Column(
        Boolean, nullable=False, default=False, server_default=text("0"),
    )
    # Durable seed-once marker, intentionally separate from membership count.
    # A user may curate a personal library to zero rows; a later mode toggle
    # must restore that empty set, not mistake it for never-initialized state.
    user_library_seeded = Column(
        Boolean, nullable=False, default=False, server_default=text("0"),
    )
    # New books join this account's My Library by themselves (#2791): the highest
    # metadata.db book id already handled, or NULL while the option is off. Calibre
    # never reuses an id, so a book the user removed is not added again.
    library_auto_add_after = Column(Integer, nullable=True)
    # What fills My Library instead (#3271): {"rules": smart shelf rules, "removes":
    # books that stop matching leave again, "writes": a book added by hand gets the
    # rule's value (#3330), "by_admin": who chose it}. NULL: no rule.
    library_rule = Column(JSON(none_as_null=True), nullable=True)
    # The My Library introductory card is account state, not browser storage.
    my_library_intro_dismissed = Column(
        Boolean, nullable=False, default=False, server_default=text("0"),
    )
    # Stage 0 Kobo two-way annotation opt-in.  No route consumes this flag
    # until a later rollout stage; existing and new users are safely off.
    kobo_two_way_annotation_sync = Column(
        Boolean, nullable=False, default=False, server_default=text("0"),
    )
    # Stage 0 scope for the same feature: 'all' (every book syncs as it
    # becomes ready) or 'selected' (the user picks books individually; a book
    # is opted out via KoboAnnotationBookState.authority_status='disabled').
    # Validated at the API layer; like the gate columns above there is no
    # DB-level CHECK so the ALTER path stays version-safe.
    kobo_two_way_annotation_scope = Column(
        String(16), nullable=False, default='all', server_default=text("'all'"),
    )
    hardcover_token = Column(String, default=None)
    # New per-user theme (0=default/light, 1=caliBlur) replacing global-only behavior
    theme = Column(Integer, default=1)
    # Auto-send settings for new books
    auto_send_enabled = Column(Boolean, default=False)
    # Allow entering additional email addresses on send-to-eReader
    allow_additional_ereader_emails = Column(Boolean, default=True)
    # Cover-preview rendering (eReader-shape previews on book detail / shelf).
    # Defaults match cps.services.cover_preview.DEFAULT_PRESET +
    # DEFAULT_FILL_MODE. New users opt-in; the Phase-2 migration in Task 2
    # sets show_ereader_previews=False for existing users so behavior is
    # unchanged on upgrade.
    show_ereader_previews = Column(Boolean, default=True)
    preview_preset = Column(String, default="kobo_libra_color")
    preview_default_fill = Column(String, default="edge_mirror")
    preview_default_color = Column(String, nullable=True)
    # #701 — user-selectable UI font presets (new interface). Stores a short
    # preset key ("", "serif", "mono", "system-sans"); the CSS font stacks live
    # only in the SPA (frontend/src/lib/fonts.ts). "" = use the theme default.
    ui_font_body = Column(String, default="")
    ui_font_display = Column(String, default="")
    # #3462: region the new UI formats dates for ("AU"); empty follows the browser.
    date_region = Column(String, default="")

    @validates("role")
    def _end_auto_add_with_browse_role(self, _key, role):
        """Without the browse role an administrator decides what this account
        gets, so a choice made earlier must not keep bringing in every new book
        (#2791). Here because the role is set in many places."""
        if (self.role or 0) & ~(role or 0) & constants.ROLE_BROWSE_GLOBAL:
            self.library_auto_add_after = None
            if self.library_rule and not self.library_rule.get("by_admin"):
                self.library_rule = None
        return role

    @validates("email")
    def _blank_email_is_null(self, _key, value):
        """Keep "no email" as NULL so any number of accounts can omit it (#2153)."""
        if isinstance(value, str):
            return value.strip() or None
        return value


class AcquisitionWish(Base):
    __tablename__ = 'acquisition_wish'

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    title = Column(String(512), nullable=False)
    author = Column(String(512), nullable=False, default='')
    key = Column(Text, nullable=False)
    state = Column(String(16), nullable=False, default='open', index=True)
    job_id = Column(String(36))
    connection_id = Column(String(36))
    # The book that came in by another way, and the newest one in the library at the last look.
    book_id = Column(Integer)
    newest_book = Column(Integer)
    found = Column(Integer, nullable=False, default=0, server_default='0')
    created_at = Column(Float, nullable=False, default=time.time)
    updated_at = Column(Float, nullable=False, default=time.time)
    searched_at = Column(Float)
    found_at = Column(Float)


if oauth_support:
    class OAuth(OAuthConsumerMixin, Base):
        provider_user_id = Column(String(256))
        user_id = Column(Integer, ForeignKey(User.id))
        user = relationship(User)


class OAuthProvider(Base):
    __tablename__ = 'oauthProvider'

    id = Column(Integer, primary_key=True)
    provider_name = Column(String)
    oauth_client_id = Column(String)
    oauth_client_secret = Column(String)
    oauth_base_url = Column(String, default=None)
    oauth_authorize_url = Column(String, default=None)
    oauth_token_url = Column(String, default=None)
    oauth_userinfo_url = Column(String, default=None)
    oauth_admin_group = Column(String, default=None)
    oauth_group_claim = Column(String, default='groups')
    oauth_allowed_groups = Column(String, default=None)
    oauth_require_group = Column(Boolean, default=False)
    # Per-provider default role for newly created OAuth users. NULL means
    # "not configured" → fall back to the global config_default_role, so an
    # upgrade never silently strips permissions from new OAuth sign-ups.
    oauth_default_role = Column(SmallInteger, default=None)
    metadata_url = Column(String, default=None)  # For OIDC auto-discovery
    scope = Column(String, default="openid profile email")  # Customizable OAuth scopes
    username_mapper = Column(String, default="preferred_username")  # JWT field for username
    email_mapper = Column(String, default="email")  # JWT field for email
    login_button = Column(String, default="OpenID Connect")  # Custom button text
    active = Column(Boolean)


# Class for anonymous user is derived from User base and completely overrides methods and properties for the
# anonymous user
class Anonymous(AnonymousUserMixin, UserBase):
    def __init__(self):
        self.hardcover_token = None
        self.kobo_only_shelves_sync = None
        self.opds_only_shelves_sync = None
        self.opds_shelves_newest_first = None
        self.has_own_library = False
        self.user_library_seeded = False
        self.my_library_intro_dismissed = False
        self.kobo_two_way_annotation_sync = False
        self.kobo_two_way_annotation_scope = 'all'
        self.view_settings = {}
        self.allowed_column_value = None
        self.allowed_tags = None
        self.denied_tags = None
        self.kindle_mail = None
        self.kindle_mail_subject = None
        self.locale = None
        self.default_language = None
        self.sidebar_view = None
        self.id = None
        self.role = None
        self.name = None
        self.auto_send_enabled = False
        if not self.loadSettings():
            raise LookupError("Guest account is unavailable")

    def loadSettings(self):
        data = (session.query(User).populate_existing()
                .filter(User.role.op('&')(constants.ROLE_ANONYMOUS) == constants.ROLE_ANONYMOUS)
                .first())
        if data is None:
            return False
        self.name = data.name
        self.role = data.role
        self.id=data.id
        self.sidebar_view = data.sidebar_view
        self.default_language = data.default_language
        self.locale = data.locale
        self.kindle_mail = data.kindle_mail
        self.kindle_mail_subject = data.kindle_mail_subject
        self.denied_tags = data.denied_tags
        self.allowed_tags = data.allowed_tags
        self.denied_column_value = data.denied_column_value
        self.allowed_column_value = data.allowed_column_value
        self.view_settings = data.view_settings
        self.kobo_only_shelves_sync = data.kobo_only_shelves_sync
        self.opds_only_shelves_sync = data.opds_only_shelves_sync
        self.opds_shelves_newest_first = data.opds_shelves_newest_first
        self.has_own_library = data.has_own_library
        self.user_library_seeded = data.user_library_seeded
        self.my_library_intro_dismissed = data.my_library_intro_dismissed
        self.kobo_two_way_annotation_sync = data.kobo_two_way_annotation_sync
        self.kobo_two_way_annotation_scope = data.kobo_two_way_annotation_scope
        self.hardcover_token = data.hardcover_token
        self.auto_send_enabled = data.auto_send_enabled
        # Presentation columns live on User, not on the shared UserBase mixin,
        # so this hand-written copy is the only thing that puts them on a guest.
        # Omitting them made every guest-reachable path that renders the current
        # user raise AttributeError -- cps/api/serializers.py::serialize_user and
        # cps/api/account.py both read all three (#1023). Kept in sync by
        # tests/unit/test_1023_anon_browse_spa_login_wall.py, which AST-derives
        # the serializer's reads rather than trusting a hand-maintained list.
        self.theme = data.theme
        self.ui_font_body = data.ui_font_body
        self.ui_font_display = data.ui_font_display
        self.date_region = data.date_region
        return True

    def role_admin(self):
        return False

    @property
    def is_active(self):
        return False

    @property
    def is_anonymous(self):
        return True

    @property
    def is_authenticated(self):
        return False

    def get_view_property(self, page, prop):
        if 'view' in flask_session:
            if not flask_session['view'].get(page):
                return None
            return flask_session['view'][page].get(prop)
        return None

    def set_view_property(self, page, prop, value, commit=True):
        if 'view' not in flask_session:
            flask_session['view'] = dict()
        if not flask_session['view'].get(page):
            flask_session['view'][page] = dict()
        flask_session['view'][page][prop] = value

class User_Sessions(Base):
    __tablename__ = 'user_session'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    session_key = Column(String, default="")
    random = Column(String, default="")
    expiry = Column(Integer)
    # What the list of signed-in browsers shows (services/sign_ins.py). All
    # NULL on a row from before these columns, until it is used again.
    way = Column(String)
    browser = Column(String)
    system = Column(String)
    created_at = Column(DateTime)
    last_used_at = Column(DateTime)

    def __init__(self, user_id, session_key, random, expiry):
        super().__init__()
        self.user_id = user_id
        self.session_key = session_key
        self.random = random
        self.expiry = expiry


class UserAppPassword(Base):
    """Per-user app passwords for HTTP Basic auth on OPDS / KOSync endpoints.

    OAuth users (Authentik / Authelia / Keycloak) can authenticate to the web UI
    via the IdP redirect flow but have no usable password for HTTP Basic auth.
    LDAP users may prefer not to expose their directory password to OPDS / KOSync
    clients. App passwords let any user mint a long random token bound to a
    label (e.g. "Kobo", "KOReader iPad"); the cleartext is shown once at create
    time. What is kept, and why a fast digest is safe for these secrets, is
    explained in ``cps/services/app_passwords.py``.

    See `notes/oauth-opds-app-passwords-DESIGN.md` and fork issue #95.
    """
    __tablename__ = 'user_app_password'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'),
                     nullable=False, index=True)
    label = Column(String, nullable=False)
    password_hash = Column(String, nullable=False)
    # SHA-256 hex of the cleartext: how sign-in finds the row. NULL on rows
    # saved before it existed until their first sign-in fills it in.
    token_digest = Column(String(64), index=True)
    # SHA-256 hex of the cleartext's MD5, for stock KOSync clients, which send
    # that MD5. NULL on older rows until their next sign-in.
    kosync_key_digest = Column(String(64))
    created_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.now(timezone.utc))
    last_used_at = Column(DateTime)
    revoked = Column(Boolean, nullable=False, default=False)


class ServiceToken(Base):
    """A scoped API token for a service, such as an invitation manager (#548).

    Unlike an app password it belongs to no account: it signs in as nobody and
    can do only what its scopes name, on the endpoints those scopes cover. An
    admin makes one, sees its cleartext once, and can revoke it. What is kept,
    and why a fast digest is safe, is explained in
    ``cps/services/service_tokens.py``.
    """
    __tablename__ = 'service_token'

    id = Column(Integer, primary_key=True)
    label = Column(String, nullable=False)
    # SHA-256 hex of the cleartext: how a request finds its token.
    token_digest = Column(String(64), nullable=False, unique=True, index=True)
    # Space-separated scope names, e.g. "users:provision".
    scopes = Column(String, nullable=False, default="")
    # Space-separated library roles an admin lets it manage as well, such as
    # "upload edit" (#3350). NULL or empty: reader accounts only.
    managed_roles = Column(String)
    created_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.now(timezone.utc))
    last_used_at = Column(DateTime)
    revoked = Column(Boolean, nullable=False, default=False)


class NewBook(Base):
    __tablename__ = 'new_book'
    # A cached cover URL must never point at another book after replacement.
    __table_args__ = {'sqlite_autoincrement': True}

    id = Column(Integer, primary_key=True)
    author = Column(String, nullable=False)
    author_id = Column(Integer, nullable=False)
    title = Column(String, nullable=False)
    year = Column(Integer, nullable=False)
    work_key = Column(String, unique=True, nullable=False)
    # Open Library's number for the picture; emptied when there turns out to be none.
    cover_id = Column(Integer)
    cover = deferred(Column(LargeBinary))
    cover_type = Column(String)


class NewBookLookup(Base):
    __tablename__ = 'new_book_lookup'

    id = Column(Integer, primary_key=True)
    last_run = Column(DateTime, nullable=False)
    last_error = Column(String)


class EventHook(Base):
    """An address to call when something happens (#2857, services/event_hooks.py)."""
    __tablename__ = 'event_hook'

    id = Column(Integer, primary_key=True)
    config_id = Column(String)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False, index=True)
    kind = Column(String(16), nullable=False)
    url = Column(String, nullable=False)
    token = Column(String)
    events = Column(String, nullable=False, default="")  # space-separated names
    enabled = Column(Boolean, nullable=False, default=True)
    # The address its owner opens the library at, for the links in a message.
    link_base = Column(String)
    # JSON: how far each source that is looked up has been reported.
    seen = Column(String)
    created_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.now(timezone.utc))
    last_at = Column(DateTime)
    last_error = Column(String)


class KOReaderPairing(Base):
    """One "connect this e-reader with a code" request (a device grant).

    The device shows ``user_code``; a signed-in reader types it on the website
    and approves or denies. The device polls with its ``device_code``, which
    is a 256-bit secret stored only as a SHA-256 digest. On the first poll
    after approval the device receives a freshly minted app password, exactly
    once; its cleartext is never stored. Rows live ten minutes and are swept
    by ``clean_database``. See ``cps/services/koreader_pairing.py``.
    """
    __tablename__ = 'koreader_pairing'

    id = Column(Integer, primary_key=True)
    user_code = Column(String(8), nullable=False, unique=True)
    device_code_hash = Column(String(64), nullable=False, unique=True)
    device_name = Column(String(100), nullable=False)
    # The id the device sends with every call: a device asking again replaces
    # its own waiting code instead of adding another.
    device_id = Column(String(100))
    requester_ip = Column(String(64))
    # What the waiting-code limit counts: the IPv4 address, or the IPv6 /64.
    requester_net = Column(String(64), index=True)
    status = Column(String(16), nullable=False, default="pending")
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'),
                     index=True)
    created_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    decided_at = Column(DateTime)
    claimed_at = Column(DateTime)
    last_poll_at = Column(DateTime)
    app_password_id = Column(Integer, ForeignKey('user_app_password.id',
                                                 ondelete='SET NULL'))


class BrowserSignIn(Base):
    """One new browser asking a signed-in one to let it in (the magic link).

    ``device_code_hash`` is the digest of the secret the new browser polls
    with. Rows live ten minutes. See ``cps/services/browser_sign_in.py``.
    """
    __tablename__ = 'browser_sign_in'

    id = Column(Integer, primary_key=True)
    user_code = Column(String(8), nullable=False, unique=True)
    device_code_hash = Column(String(64), nullable=False, unique=True)
    browser = Column(String(40))
    system = Column(String(40))
    requester_ip = Column(String(64))
    requester_net = Column(String(64), index=True)
    status = Column(String(16), nullable=False, default="pending")
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), index=True)
    created_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)


# Baseclass representing Shelfs in calibre-web in app.db
class Shelf(Base):
    __tablename__ = 'shelf'

    id = Column(Integer, primary_key=True)
    uuid = Column(String, default=lambda: str(uuid.uuid4()))
    name = Column(String)
    is_public = Column(Integer, default=0)
    user_id = Column(Integer, ForeignKey('user.id'))
    kobo_sync = Column(Boolean, default=False)
    books = relationship("BookShelf", backref="ub_shelf", cascade="all, delete-orphan", lazy="dynamic")
    created = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return '<Shelf %d:%r>' % (self.id, self.name)


# Baseclass representing Magic Shelfs in calibre-web in app.db
class MagicShelf(Base):
    __tablename__ = 'magic_shelf'

    id = Column(Integer, primary_key=True)
    uuid = Column(String, default=lambda: str(uuid.uuid4()))
    name = Column(String)
    is_public = Column(Integer, default=0)
    is_system = Column(Boolean, default=False)  # System-created template shelves
    user_id = Column(Integer, ForeignKey('user.id'))
    icon = Column(String, default="glyphicon-star")
    rules = Column(JSON, default={})
    kobo_sync = Column(Boolean, default=False)  # Sync to Kobo devices
    default_sort = Column(String)  # The order the shelf opens in; NULL: none chosen
    created = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('user_id', 'name', 'is_system', name='unique_user_system_shelf_name'),
    )

    def __repr__(self):
        return '<MagicShelf %d:%r>' % (self.id, self.name)


class MagicShelfRelativeDateMigration(Base):
    """Per-database marker committed atomically with the frozen-rule upgrade."""
    __tablename__ = 'magic_shelf_relative_date_migration'

    id = Column(Integer, primary_key=True)
    migrated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class MagicShelfCache(Base):
    __tablename__ = 'magic_shelf_cache'

    id = Column(Integer, primary_key=True)
    shelf_id = Column(Integer, ForeignKey('magic_shelf.id'), index=True)
    user_id = Column(Integer, ForeignKey('user.id'), index=True)
    sort_param = Column(String, default='stored')
    book_ids = Column(JSON)  # Stores [1, 45, 2, ...]
    total_count = Column(Integer)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Composite index for fast lookups
    __table_args__ = (
        Index('ix_magic_shelf_cache_lookup', 'shelf_id', 'user_id', 'sort_param'),
    )


class OpdsShelfExposure(Base):
    __tablename__ = 'opds_shelf_exposure'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False, index=True)
    shelf_id = Column(Integer, ForeignKey('shelf.id'), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint('user_id', 'shelf_id', name='unique_user_opds_shelf_exposure'),
    )


class OpdsMagicShelfExposure(Base):
    __tablename__ = 'opds_magic_shelf_exposure'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False, index=True)
    shelf_id = Column(Integer, ForeignKey('magic_shelf.id'), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint('user_id', 'shelf_id', name='unique_user_opds_magic_shelf_exposure'),
    )


class HiddenMagicShelfTemplate(Base):
    __tablename__ = 'hidden_magic_shelf_templates'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    template_key = Column(String, nullable=True)  # For system templates: 'recently_added', 'highly_rated', etc.
    shelf_id = Column(Integer, ForeignKey('magic_shelf.id'), nullable=True)  # For custom public shelves
    hidden_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        # Either template_key OR shelf_id must be set, but not both
        # User can only hide the same template/shelf once
        UniqueConstraint('user_id', 'template_key', name='unique_user_template_hidden'),
        UniqueConstraint('user_id', 'shelf_id', name='unique_user_shelf_hidden'),
    )

    def __repr__(self):
        if self.template_key:
            return '<HiddenMagicShelfTemplate %d: user=%d template=%s>' % (self.id, self.user_id, self.template_key)
        else:
            return '<HiddenMagicShelfTemplate %d: user=%d shelf_id=%d>' % (self.id, self.user_id, self.shelf_id)


class DismissedDuplicateGroup(Base):
    __tablename__ = 'dismissed_duplicate_groups'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    group_hash = Column(String(32), nullable=False)  # MD5 hash of title+author combo (display data; transitional)
    # D5: the stable identity of the group — the SHA-256 duplicate_key from
    # cwa_duplicate_book_keys. group_hash is derived from the DISPLAY
    # title/author of whichever book happens to sort first, so a new ingest or
    # a metadata edit changed it and dismissed groups resurfaced (and two
    # groups sharing a raw display title collided into one dismissal).
    # Dismissals match on duplicate_key when present; group_hash remains for
    # rows written before the migration and for the UI routes.
    duplicate_key = Column(String, nullable=True)
    dismissed_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        # User can only dismiss the same duplicate group once
        UniqueConstraint('user_id', 'group_hash', name='unique_user_duplicate_dismissed'),
    )

    def __repr__(self):
        return '<DismissedDuplicateGroup %d: user=%d hash=%s>' % (self.id, self.user_id, self.group_hash)


class MyLibraryAdminIntro(Base):
    """Server-wide state for the admin "Try My Library" intro card.

    Single-row table (id is always 1): the card's state is shared by every
    administrator and must survive sessions, so it lives in app.db rather than
    per-user rows or browser storage. ``snapshot_json`` holds the pre-enable
    restore point — {user_id: {"browse_global": bool, "has_own_library": bool}}
    for every account the enable action touched, plus a completion receipt and
    any last error for resumable setup — so Undo is a true restore
    rather than a re-derivation. Membership rows and the seed-once fence are
    deliberately NOT part of the snapshot: undo leaves each selection dormant
    (the keep-dormant guarantee), exactly like a per-user mode switch back to
    the global library.
    """
    __tablename__ = 'my_library_admin_intro'

    STATUS_NOT_ENABLED = 'not_enabled'
    STATUS_INCOMPLETE = 'incomplete'
    STATUS_ENABLED = 'enabled'

    id = Column(Integer, primary_key=True)
    status = Column(String(16), nullable=False, default=STATUS_NOT_ENABLED)
    dismissed = Column(Boolean, nullable=False, default=False)
    snapshot_json = Column(Text, nullable=True)
    updated_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return '<MyLibraryAdminIntro status=%s dismissed=%s>' % (self.status, self.dismissed)


# Baseclass representing Relationship between books and Shelfs in Calibre-Web in app.db (N:M)
class BookShelf(Base):
    __tablename__ = 'book_shelf_link'

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer)
    order = Column(Integer)
    shelf = Column(Integer, ForeignKey('shelf.id'))
    date_added = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return '<Book %r>' % self.id


# This table keeps track of deleted Shelves so that deletes can be propagated to any paired Kobo device.
class ShelfArchive(Base):
    __tablename__ = 'shelf_archive'

    id = Column(Integer, primary_key=True)
    uuid = Column(String)
    user_id = Column(Integer, ForeignKey('user.id'))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class ReadBook(Base):
    __tablename__ = 'book_read_link'

    STATUS_UNREAD = 0
    STATUS_FINISHED = 1
    STATUS_IN_PROGRESS = 2
    STATUS_DID_NOT_FINISH = 3
    STATUS_ON_HOLD = 4

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer, unique=False)
    user_id = Column(Integer, ForeignKey('user.id'), unique=False)
    read_status = Column(Integer, unique=False, default=STATUS_UNREAD, nullable=False)
    kobo_reading_state = relationship("KoboReadingState", uselist=False,
                                      primaryjoin="and_(ReadBook.user_id == foreign(KoboReadingState.user_id), "
                                                  "ReadBook.book_id == foreign(KoboReadingState.book_id))",
                                      cascade="all",
                                      backref=backref("book_read_link",
                                                      uselist=False))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    last_time_started_reading = Column(DateTime, nullable=True)
    times_started_reading = Column(Integer, default=0, nullable=False)
    # Explicit user intent is independent of device/status observation clocks.
    # Automatic-created rows have no choice; migration snapshots legacy clocks
    # once as an inferred historical baseline, never as a runtime fallback.
    read_status_choice_at = Column(DateTime, nullable=True)
    # The last transition into FINISHED, independent of explicit intent and
    # later device/progress updates. Legacy finishes are snapshotted at upgrade.
    read_finished_at = Column(DateTime, nullable=True)

    # Audit 2026-05-11: enforce per-(user, book) uniqueness so concurrent
    # Kobo PUTs can't produce duplicate rows. The Kobo state handler reads
    # via .one_or_none(); duplicates would surface as MultipleResultsFound.
    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_book_read_link_user_book'),
    )


class Bookmark(Base):
    __tablename__ = 'bookmark'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    book_id = Column(Integer)
    format = Column(String(collation='NOCASE'))
    bookmark_key = Column(String)
    updated_at = Column(DateTime)

    # Every read of this table is "this user, this book" — the reader opening a
    # book, the reader saving a position, and the "Recent" order asking when the
    # user last read each book on the page. Without it that last one is a full
    # scan per book listed. Not unique: one row per format.
    __table_args__ = (
        Index('ix_bookmark_user_book', 'user_id', 'book_id'),
    )


class PageBookmark(Base):
    """A page the reader marked in the web reader, to come back to.

    ``Bookmark`` above is the one place reading resumes from; this holds as
    many as the reader likes. ``chapter`` and ``excerpt`` are what the list
    shows, taken from the page when it was marked.
    """
    __tablename__ = 'page_bookmark'
    __table_args__ = (Index('ix_page_bookmark_user_book', 'user_id', 'book_id'),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    book_id = Column(Integer, nullable=False)
    cfi = Column(String, nullable=False)
    chapter = Column(String)
    excerpt = Column(String)
    percentage = Column(Float)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class CrossPointBookmark(Base):
    """A reader bookmark survives both an unmatched document and a deletion."""
    __tablename__ = 'crosspoint_bookmark'
    __table_args__ = (
        UniqueConstraint('user_id', 'document', 'item_id'),
        Index('ix_crosspoint_bookmark_user_book', 'user_id', 'book_id'),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    document = Column(String, nullable=False)
    book_id = Column(Integer)
    item_id = Column(String, nullable=False)
    layout = Column(JSON, nullable=False)
    deleted = Column(Boolean, nullable=False, default=False)
    revision = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)


class BookCoverLock(Base):
    """Per-book flag that prevents the cover from being overwritten by the
    metadata-fetch path on the edit page. Set/cleared from the cover-picker
    page at /book/<id>/cover. Resolves janeczku/calibre-web#2165 ("Option
    to keep existing book cover when fetching metadata", 8 hearts).

    Lock is per book, not per user — a cover is a property of the book,
    not of the viewer. ``locked_by`` and ``locked_at`` are audit metadata
    only; reads check ``locked``.
    """
    __tablename__ = 'book_cover_lock'

    book_id = Column(Integer, primary_key=True)
    locked = Column(Boolean, nullable=False, default=False)
    locked_by = Column(Integer)
    locked_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class MetadataValueRule(Base):
    """One rule of the admin-managed value map (#2438, Discussion #2481).

    ``incoming`` is the value as the admin typed it; ``incoming_key`` is its
    case- and accent-folded form, which is what incoming values are matched
    on. ``targets`` is a JSON list: one entry renames, several split, none
    drops the value. One stored map serves every list field it is used for;
    ``field`` says which (``tags`` or ``publishers``).
    """
    __tablename__ = 'metadata_value_rule'
    __table_args__ = (
        UniqueConstraint('field', 'incoming_key', name='uq_metadata_value_rule_field_key'),
    )

    id = Column(Integer, primary_key=True)
    field = Column(String(32), nullable=False)
    incoming = Column(String, nullable=False)
    incoming_key = Column(String, nullable=False)
    targets = Column(JSON, nullable=False, default=list)
    updated_by = Column(Integer)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class MetadataChangeSet(Base):
    """A reviewed batch of metadata changes: preview, apply, results, undo.

    ``source`` is what proposed it: ``cleanup``, ``tags_page`` or
    ``publishers_page`` (an edit on that page, stored already applied so it
    can be undone), ``ingest``,
    ``auto_fetch``, ``manual_fetch`` or ``batch``. ``status`` is ``proposed``, ``applied`` or
    ``undone``. Rows live in ``metadata_change``.
    """
    __tablename__ = 'metadata_change_set'

    id = Column(Integer, primary_key=True)
    source = Column(String(64), nullable=False)
    created_by = Column(Integer)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    status = Column(String(16), nullable=False, default='proposed')
    applied_at = Column(DateTime)


class MetadataChange(Base):
    """One book's change to one field inside a change set.

    ``old_value``/``new_value`` are JSON (a list for list fields). ``status``
    is ``proposed``, ``applied``, ``failed`` (``error`` says why), ``skipped``
    (excluded or changed since the preview), ``undone``, ``rejected`` (the
    allow list refused ``old_value`` at ingest or fetch; ``new_value`` null)
    or ``dismissed``. Keyed by the
    Calibre book id, like ``BookCoverLock``: metadata.db is never extended.
    """
    __tablename__ = 'metadata_change'
    __table_args__ = (Index('ix_metadata_change_set', 'set_id'),)

    id = Column(Integer, primary_key=True)
    set_id = Column(Integer, ForeignKey('metadata_change_set.id', ondelete='CASCADE'), nullable=False)
    book_id = Column(Integer, nullable=False)
    field = Column(String(32), nullable=False)
    old_value = Column(JSON)
    new_value = Column(JSON)
    status = Column(String(16), nullable=False, default='proposed')
    error = Column(Text)


class MetadataRuleChange(Base):
    """One value-map rule as a change set changed it: ``before``/``after`` are
    the rule's targets (JSON list), null when the rule did not exist. Lets Undo
    put the rules back as well as the books (a Tags page edit may record a rule
    and move others)."""
    __tablename__ = 'metadata_rule_change'
    __table_args__ = (Index('ix_metadata_rule_change_set', 'set_id'),)

    id = Column(Integer, primary_key=True)
    set_id = Column(Integer, ForeignKey('metadata_change_set.id', ondelete='CASCADE'), nullable=False)
    field = Column(String(32), nullable=False)
    incoming = Column(String, nullable=False)
    before = Column(JSON)
    after = Column(JSON)
    status = Column(String(16), nullable=False, default='applied')
    error = Column(Text)


class BookCoverPreview(Base):
    """Per-user-per-book override of the cover-preview fill style + color.

    Row exists only when the user has explicitly set fill/color for this
    book OR toggled the lock. No row = follows the user's default fill +
    default color (stored on the User row).

    user_id has FK with ON DELETE CASCADE.
    book_id references metadata.db's books.id but cannot be a SQL-level
    FK because the two databases are separate SQLite files; orphaned
    rows are swept by the daily cleanup task in
    cps/services/cover_preview_cleanup.py.
    """
    __tablename__ = "book_cover_preview"

    user_id = Column(Integer, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True)
    book_id = Column(Integer, primary_key=True)
    fill_mode = Column(String, nullable=False)
    custom_color = Column(String, nullable=True)
    locked = Column(Boolean, nullable=False, default=False)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    user = relationship("User", lazy="joined", backref="cover_previews")


# Baseclass representing books that are archived on the user's Kobo device.
class ArchivedBook(Base):
    __tablename__ = 'archived_book'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    book_id = Column(Integer)
    is_archived = Column(Boolean, unique=False)
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Audit 2026-05-11: enforce per-(user, book) uniqueness. Without it two
    # concurrent Kobo PUTs could create duplicate rows; later reads
    # (which use .one_or_none()) raise MultipleResultsFound -> 500.
    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_archived_book_user_book'),
    )


class UserHiddenBook(Base):
    """Per-user hidden books — fork issue #64.

    Distinct from ArchivedBook: archived is a deletion-track / sync-pause
    semantic; hidden is a personal-library declutter. Same shape (user_id +
    book_id pair, last_modified) but a separate table so the two semantics
    don't bleed into each other. The web UI exposes hide/unhide on the book
    detail page and a dedicated `/hidden` listing for un-hiding.

    common_filters() in cps/db.py reads this table and excludes hidden
    books from index, search, OPDS, and shelf listings (the same code path
    that already handles archived books).
    """
    __tablename__ = 'user_hidden_book'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'),
                     nullable=False, index=True)
    book_id = Column(Integer, nullable=False, index=True)
    hidden_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_user_hidden_book'),
    )


class FavoriteBook(Base):
    """Per-user favorited / starred books — fork #27.

    Presence-based (a row exists iff the user has starred that book), mirroring
    UserHiddenBook rather than ArchivedBook's boolean column: un-starring deletes
    the row. Starred books get a dedicated /favorites listing and a star badge on
    their cover. The per-(user, book) unique constraint keeps a fast double-tap
    from creating duplicate rows.
    """
    __tablename__ = 'favorite_book'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'),
                     nullable=False, index=True)
    book_id = Column(Integer, nullable=False, index=True)
    favorited_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_favorite_book'),
    )


class UserLibraryBook(Base):
    """A user's membership set over the one global Calibre library.

    Book ids deliberately have no foreign key: they belong to metadata.db,
    while this table lives in app.db. Removing a membership row never removes
    reading state, Kobo ownership, annotations, or the global book record.
    """
    __tablename__ = 'user_library_book'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'),
                     nullable=False, index=True)
    book_id = Column(Integer, nullable=False, index=True)
    added_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_user_library_book'),
    )


class UserLibraryRuleMatch(Base):
    """Books an account's My Library rule matched when it was last followed.

    A matching book that isn't in My Library was taken out by hand, and stays
    out. One that no longer matches is what the rule may take out again.
    """
    __tablename__ = 'user_library_rule_match'

    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), primary_key=True)
    book_id = Column(Integer, primary_key=True, index=True)


class BookRating(Base):
    """An account's score, independent of Calibre's shared metadata.

    Zero records an explicit clear. Keeping its clock prevents an older score
    from reappearing when duplicate books are merged.
    """
    __tablename__ = 'book_rating'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'),
                     nullable=False, index=True)
    book_id = Column(Integer, nullable=False, index=True)
    rating = Column(Integer, nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: datetime.now(timezone.utc))
    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_book_rating_user_book'),
        CheckConstraint('rating >= 0 AND rating <= 10', name='ck_book_rating_range'),
    )


class BookReview(Base):
    """A private plain-text review/note owned by one account for one book.

    ``book_id`` belongs to metadata.db, so it intentionally has no cross-db
    foreign key.  The unique pair makes concurrent creation safe and keeps a
    user's private note separate from Calibre's shared description.
    """
    __tablename__ = 'book_review'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'),
                     nullable=False, index=True)
    book_id = Column(Integer, nullable=False, index=True)
    text = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_book_review_user_book'),
    )


class UserBookCover(Base):
    """One viewer's cover choice for one global Calibre book.

    Image bytes live below CONFIG_DIR, never in the shared Calibre library.
    ``book_id`` cannot be a foreign key because metadata.db and app.db are
    separate databases.
    """
    __tablename__ = 'user_book_cover'

    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'),
                     primary_key=True)
    book_id = Column(Integer, primary_key=True)
    updated_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.now(timezone.utc))


class CoverDesignPreset(Base):
    """A named cover design somebody saved.

    Presets are only useful if a reader can add and remove their own, so the
    shipped ones are a starting point rather than the whole vocabulary. A row is
    owned by the user who saved it; an admin can additionally save one with
    ``scope='library'``, which offers it to everybody on the instance without
    taking away their ability to hide it again (see
    :class:`HiddenCoverDesignPreset`).

    The design is stored as JSON rather than as columns because it *is* a
    document — five styles' worth of colours, per-slot fonts and templates — and
    nothing here ever queries inside it. It is re-validated on the way out, so a
    design saved before a font was uninstalled still opens.
    """
    __tablename__ = 'cover_design_preset'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    scope = Column(String, nullable=False, default='user')
    name = Column(String, nullable=False)
    design = Column(String, nullable=False)
    position = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('user_id', 'scope', 'name', name='uq_cover_design_preset_name'),
    )


class HiddenCoverDesignPreset(Base):
    """One user's decision not to see one preset they cannot delete.

    Deleting a builtin preset, or a library preset somebody else saved, must not
    remove it for everyone — but a dropdown full of designs a reader will never
    use is exactly the complaint that made presets worth fixing. So a delete of
    something they do not own hides it for them alone, and the restore route
    brings it back.
    """
    __tablename__ = 'hidden_cover_design_preset'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    preset_key = Column(String, nullable=False)
    hidden_at = Column(DateTime, nullable=False,
                       default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('user_id', 'preset_key', name='uq_hidden_cover_design_preset'),
    )


class KoboSyncedBooks(Base):
    __tablename__ = 'kobo_synced_books'
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    book_id = Column(Integer)
    book_uuid = Column(String(64), nullable=True)

    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_kobo_synced_books_user_book'),
    )


class KoboDeviceBookEntitlement(Base):
    """Last stable entitlement delivered to one physical Kobo.

    Kobo's opaque sync token is device-owned and can disappear after an
    interrupted sync, firmware install, or USB interruption.  This server-side
    ledger is deliberately per-device (not per-user): it lets a known device
    suppress an identical entitlement replay without causing another Kobo on
    the same account to miss its first delivery or a later real change.
    """
    __tablename__ = 'kobo_device_book_entitlement'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(
        Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False,
    )
    # Cross-database identity: calibre's Books row lives in metadata.db, so
    # this cannot be a foreign key in app.db.
    book_id = Column(Integer, nullable=False)
    fingerprint = Column(String(64), nullable=False)
    payload_schema_version = Column(
        Integer, nullable=False, default=1, server_default="1",
    )
    # Canonical, constituent-preserving book/archive clock encoding that
    # justified the delivered entitlement. A declared renderer-schema
    # transition may replace the fingerprint only while this entire non-null
    # tuple is byte-identical. The one-time classification audit stamps it on
    # a kept #1925 row only when neither clock moved after the row was
    # written; any other NULL fails open on a changed payload.
    change_basis = Column(Text, nullable=True)
    # Set once, when this row is first written by a delivery that the Kobo's own
    # sync token shows was of a book newer than anything the Kobo knew of (the
    # book was created after the token's books_last_created, which was not the
    # reset value). Never changed by a later delivery. NULL means CWNG cannot
    # show the Kobo did not already hold the book (#3035).
    new_after_cursor_at = Column(DateTime, nullable=True)
    updated_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        UniqueConstraint(
            'device_id', 'book_id',
            name='uq_kobo_device_book_entitlement_device_book',
        ),
        Index('ix_kobo_device_book_entitlement_book', 'book_id'),
    )


class KoboDeviceBookDownload(Base):
    """Latest file download of one book by one physical Kobo (#1925 follow-up).

    Nickel discards a book's local annotations and reading position when it
    re-downloads the file, then asks ``/annotations`` for the replacement set.
    This row is the server-side memory that such a request is the first one
    after a download, so CWNG can answer it from its own rows instead of
    proxying to a Kobo cloud that never held them (OBSERVED 2026-09-11: the
    proxied answer was an empty set and the reader's 22 highlights vanished).
    ``restore_state`` is ``pending`` until that first request is answered.
    """
    __tablename__ = 'kobo_device_book_download'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(
        Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False,
    )
    # calibre's Books row lives in metadata.db: no cross-database foreign key.
    book_id = Column(Integer, nullable=False)
    book_format = Column(String(16), nullable=True)
    downloaded_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
    )
    restore_state = Column(
        String(16), nullable=False, default='pending', server_default='pending',
    )
    restored_at = Column(DateTime, nullable=True)
    restored_count = Column(Integer, nullable=True)
    # Share-place proof belongs to record_download, never restore arming.
    completed_at = Column(DateTime, nullable=True)
    kepub_file_identity = Column(String, nullable=True)
    # Set once, when this row is created by the first download CWNG ever sees
    # of this book on this Kobo (#3035): the Kobo's annotation set for the book
    # was empty then, so CWNG's own rows are its complete set from that point,
    # given every later upload and deletion is stored. Never set on a row that
    # already existed (a re-download, or a book re-sent to a Kobo that held it)
    # and never cleared by a later download.
    annotation_empty_start_at = Column(DateTime, nullable=True)
    # Set when the annotation GET that follows a download of this book found
    # evidence that CWNG's rows are the Kobo's set (#3035): the Kobo presented
    # no validator and CWNG had never served it a set, or it presented exactly
    # the ETag CWNG last served to it. Cleared whenever a download is staged
    # again or the book is re-sent, because Nickel replaces its set at download.
    annotation_set_proven_at = Column(DateTime, nullable=True)
    # The ``downloaded_at`` of the download that proof was earned for. Proof only
    # counts while it equals the row's current ``downloaded_at``, so a download
    # that starts while an earlier download's GET is still being answered cannot
    # inherit that GET's proof when it completes (#3035).
    annotation_set_proven_for = Column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            'device_id', 'book_id', name='uq_kobo_device_book_download_device_book',
        ),
        Index('ix_kobo_device_book_download_book', 'book_id'),
    )


class KoboDeviceDeletedEntitlement(Base):
    """Last hard-delete entitlement delivered to one physical Kobo.

    Hard-deleted books no longer have a calibre ``book_id``.  Keep their UUID
    replay state separate from the live-book ledger so a stale archive cursor
    cannot re-offer the same ``IsRemoved`` entitlement forever. Another device
    still has its own ledger, and an explicit Full Sync clears this row before
    requesting deliberate re-delivery.
    """
    __tablename__ = 'kobo_device_deleted_entitlement'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(
        Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False,
    )
    book_uuid = Column(String(64), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    payload_schema_version = Column(
        Integer, nullable=False, default=1, server_default="1",
    )
    change_basis = Column(Text, nullable=True)
    updated_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        UniqueConstraint(
            'device_id', 'book_uuid',
            name='uq_kobo_device_deleted_entitlement_device_uuid',
        ),
        Index('ix_kobo_device_deleted_entitlement_uuid', 'book_uuid'),
    )


class KoboDeviceEntitlementSeed(Base):
    """Marks completion of the one-time pre-#1925 ledger seed per device.

    A marker is necessary: inferring completeness from missing ledger rows
    would recreate rows deliberately cleared by resend, unsync, archive, or
    duplicate-merge operations and suppress the very delivery they request.
    """
    __tablename__ = 'kobo_device_entitlement_seed'

    device_id = Column(
        Integer, ForeignKey('device.id', ondelete='CASCADE'), primary_key=True,
    )
    seeded_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
    )
    # Version 1 means the one-time pre-#2025 audit has run for this device.
    # Version 0 rows were written by the shipped v4.1.43 seed, which copied
    # the user-wide flat history onto every Kobo it sealed, and by v4.1.43's
    # deliveries, recorded when sent.  The audit keeps the rows whose books
    # the account took delivery of, stamps the change basis each kept row can
    # vouch for, and clears every recorded tombstone.
    classification_version = Column(
        Integer, nullable=False, default=0, server_default="0",
    )


class KoboDevicePendingSyncPage(Base):
    """One unacknowledged Kobo sync response per physical device.

    The response body and wire headers are retained verbatim so a retry with
    the same incoming token can be replayed without consulting mutable library
    state.  ``confirmation_json`` contains only the bounded page state that is
    promoted after the device presents ``outgoing_token``.
    """
    __tablename__ = 'kobo_device_pending_sync_page'

    device_id = Column(
        Integer, ForeignKey('device.id', ondelete='CASCADE'), primary_key=True,
    )
    incoming_token_hash = Column(String(64), nullable=False, index=True)
    outgoing_token = Column(Text, nullable=False)
    response_body = Column(Text, nullable=False)
    response_headers_json = Column(Text, nullable=False, default="{}")
    confirmation_json = Column(Text, nullable=False, default="{}")
    created_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
    )


class NoticeEvent(Base):
    """Device-agnostic occurrence that may need to be shown to selected users.

    Book ids belong to calibre's separate metadata database, so they deliberately
    cannot be foreign keys here. ``occurrence_key`` makes recurrence explicit:
    dismissing one occurrence never suppresses a later event of the same type.
    """
    __tablename__ = "notice_event"

    id = Column(Integer, primary_key=True, autoincrement=True)
    notice_type = Column(String(80), nullable=False)
    occurrence_key = Column(String(64), nullable=False)
    scope = Column(String(16), nullable=False)
    book_id = Column(Integer, nullable=True)
    book_uuid = Column(String(64), nullable=True)
    title_snapshot = Column(String, nullable=True)
    payload_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    active = Column(Boolean, nullable=False, default=True)

    deliveries = relationship(
        "UserNoticeDelivery", back_populates="event",
        cascade="all, delete-orphan", passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("notice_type", "occurrence_key", name="uq_notice_event_occurrence"),
        CheckConstraint(
            "(scope = 'global' AND book_id IS NULL) OR "
            "(scope = 'book' AND book_id IS NOT NULL)",
            name="ck_notice_event_scope_book",
        ),
        Index("ix_notice_event_type_active", "notice_type", "active", "created_at"),
        Index("ix_notice_event_book", "book_id", "active"),
    )


class UserNoticeDelivery(Base):
    """Audience membership and permanent per-user dismissal for one event."""
    __tablename__ = "user_notice_delivery"

    event_id = Column(
        Integer, ForeignKey("notice_event.id", ondelete="CASCADE"), primary_key=True,
    )
    user_id = Column(Integer, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    first_presented_at = Column(DateTime, nullable=True)
    dismissed_at = Column(DateTime, nullable=True)

    event = relationship("NoticeEvent", back_populates="deliveries")

    __table_args__ = (
        Index("ix_user_notice_delivery_inbox", "user_id", "dismissed_at", "event_id"),
    )


class KepubPackageRepair(Base):
    """Durable cross-database/file state for one detected package repair."""
    __tablename__ = "kepub_package_repair"

    id = Column(Integer, primary_key=True, autoincrement=True)
    occurrence_key = Column(String(64), nullable=False, unique=True)
    book_id = Column(Integer, nullable=False, index=True)
    book_uuid = Column(String(64), nullable=True)
    source_sha256 = Column(String(64), nullable=False)
    source_size = Column(Integer, nullable=True)
    source_mtime_ns = Column(Integer, nullable=True)
    source_ctime_ns = Column(Integer, nullable=True)
    repair_version = Column(Integer, nullable=True)
    repaired_sha256 = Column(String(64), nullable=True)
    backup_path = Column(String, nullable=True)
    status = Column(String(24), nullable=False)
    error_message = Column(String, nullable=True)
    detected_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    file_repaired_at = Column(DateTime, nullable=True)
    metadata_bumped_at = Column(DateTime, nullable=True)
    notice_event_id = Column(Integer, ForeignKey("notice_event.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('detected', 'file_repaired', 'metadata_bumped', "
            "'completed', 'failed', 'unsupported')",
            name="ck_kepub_package_repair_status",
        ),
        Index("ix_kepub_package_repair_book_status", "book_id", "status"),
    )


class BookOriginalFilename(Base):
    """The filename a book arrived with in the ingest folder, captured at
    import time (fork #346, @BakaPhoenix + @magdalar). Ingest renames files
    to match their (possibly wrongly auto-matched) metadata, so the
    as-imported name is the one stable reference a user has for recognizing
    misidentified books while fixing tags.

    One row per book — the import that CREATED the book; later format
    additions never overwrite it (the ingest writer uses ON CONFLICT
    DO NOTHING). book_id refers to calibre's metadata.db (cross-database,
    so no FK). Row is removed by delete_whole_book with the other
    book-scoped ub rows.
    """
    __tablename__ = 'book_original_filename'

    book_id = Column(Integer, primary_key=True)
    filename = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class KoboDeletedBook(Base):
    """Tombstone table for books deleted from CW that need to be reported
    to Kobo devices as archived ChangedEntitlement entries on next sync.

    Why we need it: calibre's metadata.db row goes away the moment the
    book is deleted (cps/editbooks.py:delete_whole_book), and the
    KoboSyncedBooks table carries only (user_id, book_id) — no UUID. The
    Kobo protocol needs the book's UUID to address the ChangedEntitlement
    on the device. So we snapshot (user_id, book_uuid, deleted_at) at
    delete time, before the book row is gone.

    Lifecycle: rows live as long as the deletion is "newer than" any
    device's sync cursor. With cursor-based emission (advance
    archive_last_modified past deleted_at on emit), each device cursor moves
    beyond each ChangedEntitlement. Rows can be GC'd by a
    periodic cleanup once they're older than the oldest active sync
    token's archive_last_modified — left as a follow-up; current
    storage cost is one short row per deleted book per affected user.
    """
    __tablename__ = 'kobo_deleted_book'
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False, index=True)
    book_uuid = Column(String, nullable=False)
    deleted_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)

    __table_args__ = (
        UniqueConstraint('user_id', 'book_uuid', name='uq_kobo_deleted_book_user_uuid'),
    )


# CWA #1258 (backport for fork #153): per-user OPDS shelf-exposure helpers.
# Mirrors the kobo_only_shelves_sync pattern — the User-side flag is added
# in the User class above; the helpers below maintain the two exposure
# tables (regular shelves + magic shelves).
def is_opds_shelf_exposed_for_user(user_id, shelf_id, _session=None):
    s = _session if _session else session
    return s.query(OpdsShelfExposure).filter_by(user_id=user_id, shelf_id=shelf_id).first() is not None


def set_opds_shelf_exposed_for_user(user_id, shelf_id, exposed, _session=None):
    s = _session if _session else session
    existing = s.query(OpdsShelfExposure).filter_by(user_id=user_id, shelf_id=shelf_id).first()
    if exposed:
        if existing is None:
            s.add(OpdsShelfExposure(user_id=user_id, shelf_id=shelf_id))
    elif existing is not None:
        s.delete(existing)


def is_opds_magic_shelf_exposed_for_user(user_id, shelf_id, _session=None):
    s = _session if _session else session
    return s.query(OpdsMagicShelfExposure).filter_by(user_id=user_id, shelf_id=shelf_id).first() is not None


def set_opds_magic_shelf_exposed_for_user(user_id, shelf_id, exposed, _session=None):
    s = _session if _session else session
    existing = s.query(OpdsMagicShelfExposure).filter_by(user_id=user_id, shelf_id=shelf_id).first()
    if exposed:
        if existing is None:
            s.add(OpdsMagicShelfExposure(user_id=user_id, shelf_id=shelf_id))
    elif existing is not None:
        s.delete(existing)

# The Kobo ReadingState API keeps track of 4 timestamped entities:
#   ReadingState, StatusInfo, Statistics, CurrentBookmark
# Which we map to the following 4 tables:
#   KoboReadingState, ReadBook, KoboStatistics and KoboBookmark
class KoboReadingState(Base):
    __tablename__ = 'kobo_reading_state'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    book_id = Column(Integer)
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    priority_timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    current_bookmark = relationship("KoboBookmark", uselist=False, backref="kobo_reading_state", cascade="all, delete")
    statistics = relationship("KoboStatistics", uselist=False, backref="kobo_reading_state", cascade="all, delete")

    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_kobo_reading_state_user_book'),
    )


class KoboBookmark(Base):
    __tablename__ = 'kobo_bookmark'

    id = Column(Integer, primary_key=True)
    kobo_reading_state_id = Column(Integer, ForeignKey('kobo_reading_state.id'))
    created_at = Column(DateTime)
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    location_source = Column(String)
    location_type = Column(String)
    location_value = Column(String)
    progress_percent = Column(Float)
    content_source_progress_percent = Column(Float)
    # When the server received the place this row holds (Share my place
    # arbitration). ``last_modified`` is the reporting device's clock and is
    # never a receipt; this is stamped by the server on every write.
    server_modified_at = Column(DateTime, nullable=True,
                                default=lambda: datetime.now(timezone.utc),
                                onupdate=lambda: datetime.now(timezone.utc))

    # PR 3b: a KOReader-derived span is usable only for this KEPUB identity.
    shared_from_koreader = Column(Boolean, nullable=False, default=False, server_default='0')
    span_kepub_identity = Column(String, nullable=True)
    # Retain the native fallback before a converted span replaces Location.
    native_location_value = Column(String)
    native_location_source = Column(String)
    native_location_type = Column(String)
    native_progress_percent = Column(Float)
    native_content_source_progress_percent = Column(Float)

    # The parent FK is how every reader of this table reaches it. Unindexed,
    # SQLite reports "AUTOMATIC PARTIAL COVERING INDEX" — it rebuilds a
    # throwaway index on each statement (measured on the "Recent" order).
    # One place per reading state (#2783): ``current_bookmark`` is
    # ``uselist=False``, so a second row makes every reader pick one at random.
    __table_args__ = (
        Index('ix_kobo_bookmark_state', 'kobo_reading_state_id'),
        Index('uq_kobo_bookmark_state', 'kobo_reading_state_id', unique=True),
    )


class KoboStatistics(Base):
    __tablename__ = 'kobo_statistics'

    id = Column(Integer, primary_key=True)
    kobo_reading_state_id = Column(Integer, ForeignKey('kobo_reading_state.id'))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    remaining_time_minutes = Column(Integer)
    spent_reading_minutes = Column(Integer)

    __table_args__ = (
        Index('uq_kobo_statistics_state', 'kobo_reading_state_id', unique=True),
    )


class Device(Base):
    """User-visible device; raw hardware identifiers are never stored."""
    __tablename__ = 'device'

    id = Column(Integer, primary_key=True, autoincrement=True)
    public_id = Column(String(36), nullable=False, unique=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    kind = Column(String(32), nullable=False)
    display_name = Column(String(160), nullable=False)
    model = Column(String(160), nullable=True)
    platform = Column(String(80), nullable=True)
    firmware_version = Column(String(64), nullable=True)
    first_seen_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    last_seen_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    last_metadata_at = Column(DateTime, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    created_by = Column(String(32), nullable=False, default="auto")
    share_place = Column(Boolean, nullable=False, default=False, server_default='0')
    share_place_enabled_at = Column(DateTime, nullable=True)
    # Opt-in: one highlight set with the account's other ticked devices (#3310).
    share_highlights = Column(Boolean, nullable=False, default=False, server_default='0')
    # Opt-in, Kobo only: share this Kobo's place with the percentage that
    # CrossPoint computes at its span, not the device's whole number. It
    # changes the value that KOSync, Hardcover and the book page get.
    align_percent = Column(Boolean, nullable=False, default=False, server_default='0')
    cwng_header_seen_at = Column(DateTime, nullable=True)
    # NULL is the account setting. JSON retains deleted selection ids for the
    # fallback notice; it holds no foreign keys or reading state.
    book_scope = Column(Text, nullable=True)
    # Capability observations exist even before a reader chooses an image.
    sleep_screen_capability = Column(JSON, nullable=True)

    identities = relationship("DeviceIdentity", back_populates="device", cascade="all, delete-orphan")
    __table_args__ = (
        Index('ix_device_user_active_last_seen', 'user_id', 'active', 'last_seen_at'),
        Index('ix_device_user_display_name', 'user_id', 'display_name'),
        Index('uq_device_account_browser', 'user_id', unique=True,
              sqlite_where=text("kind = 'webreader' AND created_by = 'account-browser'")),
    )


class DeviceSleepScreen(Base):
    """One device's private image intent and revision-scoped receipt.

    Bounded source/rendition bytes publish and purge in the same transaction.
    Removal keeps a byte-free tombstone until the device restores its settings.
    """
    __tablename__ = 'device_sleep_screen'
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), primary_key=True)
    desired_revision = Column(String(36), nullable=False, default=lambda: str(uuid.uuid4()))
    state = Column(String(24), nullable=False, default='waiting_for_device')
    source_png = Column(LargeBinary, nullable=True)
    prepared_png = Column(LargeBinary, nullable=True)
    fit = Column(String(8), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    applied_revision = Column(String(36), nullable=True)
    applied_status = Column(String(16), nullable=True)
    applied_at = Column(DateTime, nullable=True)
    last_error = Column(String(64), nullable=True)
    error_revision = Column(String(36), nullable=True)


class KoboPlaceEchoGuard(Base):
    """An inexact delivery's held place, independent of the mutable journal."""
    __tablename__ = 'kobo_place_echo_guard'
    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    book_id = Column(Integer, nullable=False)
    location_value = Column(String)
    location_source = Column(String)
    progress_percent = Column(Float)
    content_source_progress_percent = Column(Float)
    shared_received_at = Column(DateTime)
    armed_at = Column(DateTime, nullable=False)
    __table_args__ = (UniqueConstraint('device_id', 'book_id'),)


class KoboSharePlaceNudge(Base):
    """Share my place turn-on nudge: send this book's shared reading state to
    this Kobo once, because the shared place won the arbiter against the
    device's own row when its box was turned on. Kept apart from the
    rehydrate latch so neither the confirmation echo nor the latch's PUT
    rules apply to it. Deleted when the page that carried it is acknowledged.
    """
    __tablename__ = 'kobo_share_place_nudge'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(
        Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False,
    )
    book_id = Column(Integer, nullable=False)
    armed_at = Column(DateTime, nullable=False,
                      default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('device_id', 'book_id',
                         name='uq_kobo_share_place_nudge_device_book'),
        # Ids are never reused, so acknowledging an old page cannot delete a
        # nudge armed after it (the page names the ids it carried).
        {'sqlite_autoincrement': True},
    )


class DeviceReadingPosition(Base):
    """One device's last reported position and read status for a Calibre book.

    ``book_id`` deliberately has no foreign key because the book lives in
    metadata.db while this journal lives in app.db. ``KoboReadingState`` stays
    the resolved, user-level carrier served on the Kobo wire; this table keeps
    the device observations that feed that resolution and the rehydrate latch.
    """
    __tablename__ = 'device_reading_position'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(
        Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False,
    )
    book_id = Column(Integer, nullable=False)
    location_source = Column(String, nullable=True)
    location_type = Column(String, nullable=True)
    location_value = Column(String, nullable=True)
    # The document KOReader named this place's book by, when that is not the
    # digest in ``location_source``: filename matching sends both (#324).
    location_document = deferred(Column(String, nullable=True))
    progress_percent = Column(Float, nullable=True)
    content_source_progress_percent = Column(Float, nullable=True)
    cfi = Column(Text, nullable=True)
    client_modified_at = Column(DateTime, nullable=True)
    server_modified_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
    )
    reading_status = Column(Integer, nullable=True)
    # The status observation's ordering key is (status_modified_at, the raw
    # client clock; status_received_at, its own receipt). The place's is
    # (client_modified_at, server_modified_at). Every status writer sets
    # status_received_at; migrate_device_share_place freezes one onto older
    # status rows (spec section 13a). A status row still without one reads
    # as main's key, (status_modified_at, status_modified_at).
    status_modified_at = Column(DateTime, nullable=True)
    status_received_at = Column(DateTime, nullable=True)
    rehydrate_needed = Column(
        Boolean, nullable=False, default=False, server_default='0',
    )

    # Delivery work has its own clock; it is never a reading observation.
    rehydrate_armed_at = deferred(Column(DateTime, nullable=True))
    # #2783: the receipt of the shared place last sent to this Kobo. A report
    # repeating the Kobo's own last place cannot replace a shared place it
    # was never sent. Delivery bookkeeping, never a reading observation.
    served_shared_received_at = deferred(Column(DateTime, nullable=True))
    # When (server clock) that place was sent. Only a report the Kobo clocked
    # after it can have seen it; an earlier-clocked one was queued before.
    served_shared_at = deferred(Column(DateTime, nullable=True))

    __table_args__ = (
        UniqueConstraint(
            'device_id', 'book_id',
            name='uq_device_reading_position_device_book',
        ),
        Index('ix_device_reading_position_book', 'book_id'),
        Index(
            'ix_device_reading_position_rehydrate',
            'device_id', 'rehydrate_needed',
        ),
    )


class KoboDeviceBookRemoval(Base):
    """Capture hold and post-download own-place work, separate from observations."""
    __tablename__ = 'kobo_device_book_removal'
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), primary_key=True)
    book_id = Column(Integer, primary_key=True)
    activity_received_at = Column(DateTime, nullable=True)
    annotation_uploaded_at = Column(DateTime, nullable=True)
    hold_syncs = Column(Integer, nullable=False, default=0, server_default='0')
    own_restore_until = Column(DateTime, nullable=True)
    legacy_marker_delivery = Column(Boolean, nullable=False, default=False, server_default='0')
    removal_acknowledged = Column(Boolean, nullable=False, default=False, server_default='0')


class KoboDeviceDeletionCapture(Base):
    """Minimal UUID-bound hold evidence surviving a permanent book purge.

    No retained reading content and no live book-id ownership: an unrelated
    book reusing the numeric id cannot inherit this deletion work.
    """
    __tablename__ = 'kobo_device_deletion_capture'
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), primary_key=True)
    book_uuid = Column(String, primary_key=True)
    book_id = Column(Integer, nullable=False)  # diagnostic only
    activity_received_at = Column(DateTime, nullable=True)
    annotation_uploaded_at = Column(DateTime, nullable=True)
    hold_syncs = Column(Integer, nullable=False, default=0, server_default='0')


class DeviceIdentity(Base):
    """Versioned, keyed derivation of an upstream device identifier."""
    __tablename__ = 'device_identity'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    scheme = Column(String(64), nullable=False)
    key_version = Column(Integer, nullable=False)
    fingerprint = Column(String(64), nullable=False)
    first_seen_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    last_seen_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    device = relationship("Device", back_populates="identities")
    __table_args__ = (
        UniqueConstraint('scheme', 'key_version', 'fingerprint',
                         name='uq_device_identity_scheme_version_fingerprint'),
        Index('ix_device_identity_device', 'device_id'),
    )


class DeviceInventoryReport(Base):
    """One complete inventory observation submitted by a registered device."""
    __tablename__ = 'device_inventory_report'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    observed_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    item_count = Column(Integer, nullable=False)
    matched_count = Column(Integer, nullable=False)
    device = relationship("Device")
    __table_args__ = (
        Index('ix_device_inventory_report_device_observed', 'device_id', 'observed_at'),
    )


class DeviceInventoryItem(Base):
    """A book observed on a device; absence from a later report is not deletion."""
    __tablename__ = 'device_inventory_item'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    lpath = Column(String(1024), nullable=False)
    checksum = Column(String(32), nullable=False)
    book_id = Column(Integer, nullable=True)
    size = Column(Integer, nullable=False)
    mtime = Column(Integer, nullable=False)
    first_seen_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    last_seen_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    last_report_id = Column(
        Integer, ForeignKey('device_inventory_report.id', ondelete='CASCADE'), nullable=False,
    )
    device = relationship("Device")
    last_report = relationship("DeviceInventoryReport")
    __table_args__ = (
        UniqueConstraint('device_id', 'lpath', 'checksum',
                         name='uq_device_inventory_item_observation'),
        Index('ix_device_inventory_item_device_report', 'device_id', 'last_report_id'),
        Index('ix_device_inventory_item_book_device', 'book_id', 'device_id'),
    )


class DeviceBookDelivery(Base):
    """One idempotent wanted-book entry for a registered device.

    ``book_id`` belongs to calibre's separate metadata database, so it is an
    ordinary integer rather than a foreign key. Ownership is derived through
    ``Device``; no duplicate user id is stored and the registry remains the
    authority for binding an opaque client identity to an account.
    """
    __tablename__ = 'device_book_delivery'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    book_id = Column(Integer, nullable=False)
    state = Column(String(24), nullable=False)
    format = Column(String(16), nullable=True)
    filename = Column(String(255), nullable=True)
    expected_size = Column(Integer, nullable=True)
    expected_checksum = Column(String(32), nullable=True)
    queued_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    claimed_at = Column(DateTime, nullable=True)
    claim_expires_at = Column(DateTime, nullable=True)
    claim_token = Column(String(96), nullable=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    completed_at = Column(DateTime, nullable=True)
    installed_lpath = Column(String(1024), nullable=True)
    installed_checksum = Column(String(32), nullable=True)
    installed_size = Column(Integer, nullable=True)
    installed_mtime = Column(Integer, nullable=True)
    failure_reason = Column(String(512), nullable=True)
    device = relationship("Device")
    __table_args__ = (
        UniqueConstraint('device_id', 'book_id', name='uq_device_book_delivery_book'),
        Index('ix_device_book_delivery_claim', 'device_id', 'state', 'claim_expires_at'),
    )


class KOReaderSentCopy(Base):
    """The copy of a book a KOReader device was last sent.

    ``source`` is the checksum of the library's file it was made from,
    ``version`` a digest of the details written into it, and ``checksum`` and
    ``size`` describe the bytes that went out (services/koreader_copy.py).
    """
    __tablename__ = 'koreader_sent_copy'

    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), primary_key=True)
    book_id = Column(Integer, primary_key=True, autoincrement=False)
    source = Column(String(32), nullable=False)
    version = Column(String(32), nullable=False)
    checksum = Column(String(32), nullable=False)
    size = Column(Integer, nullable=False)


class DeviceStorageSnapshot(Base):
    """A device-supplied point-in-time disk measurement."""
    __tablename__ = 'device_storage_snapshot'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    observed_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    free_bytes = Column(Integer, nullable=False)
    total_bytes = Column(Integer, nullable=False)
    device = relationship("Device")
    __table_args__ = (
        CheckConstraint('free_bytes >= 0', name='ck_device_storage_free_nonnegative'),
        CheckConstraint('total_bytes >= free_bytes', name='ck_device_storage_total_gte_free'),
        Index('ix_device_storage_device_observed', 'device_id', 'observed_at'),
    )


class DeviceBookDeletion(Base):
    """One explicit, exact file-removal request for a registered device."""
    __tablename__ = 'device_book_deletion'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    inventory_item_id = Column(
        Integer, ForeignKey('device_inventory_item.id', ondelete='SET NULL'), nullable=True,
    )
    book_id = Column(Integer, nullable=True)
    lpath = Column(String(1024), nullable=False)
    checksum = Column(String(32), nullable=False)
    state = Column(String(24), nullable=False)
    requested_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    claimed_at = Column(DateTime, nullable=True)
    claim_token = Column(String(96), nullable=False)
    completed_at = Column(DateTime, nullable=True)
    failure_reason = Column(String(512), nullable=True)
    device = relationship("Device")
    __table_args__ = (
        UniqueConstraint(
            'device_id', 'lpath', 'checksum',
            name='uq_device_book_deletion_named_target',
        ),
        Index('ix_device_book_deletion_claim', 'device_id', 'state', 'id'),
    )


class DeviceCollectionSync(Base):
    """Per-user, per-device delivery state for server shelf collections."""
    __tablename__ = 'device_collection_sync'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    scope_id = Column(String(36), nullable=False, default=lambda: str(uuid.uuid4()))
    revision = Column(Integer, nullable=False, default=1)
    snapshot_hash = Column(String(64), nullable=False)
    delivered_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    applied_at = Column(DateTime, nullable=True)
    device = relationship("Device")
    __table_args__ = (
        UniqueConstraint('user_id', 'device_id', name='uq_device_collection_user_device'),
        UniqueConstraint('scope_id', name='uq_device_collection_scope'),
        Index('ix_device_collection_device_user', 'device_id', 'user_id'),
    )


class AnnotationContentIdMigration(Base):
    """Exact undo journal for conservative content-id backfills."""
    __tablename__ = 'annotation_content_id_migration'

    id = Column(Integer, primary_key=True, autoincrement=True)
    annotation_row_id = Column(Integer, ForeignKey('annotation.id', ondelete='CASCADE'), nullable=False, unique=True)
    original_content_id = Column(Text, nullable=False)
    normalized_content_id = Column(Text, nullable=False)
    migrated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class Annotation(Base):
    """Per-user-per-annotation row. Canonical store for ALL highlight/note
    origins (Kobo device, web reader, KOReader plugin).

    Per-target sync state (Hardcover, future Readwise / Notion / etc.) lives
    in the AnnotationSyncTarget table — one row per (annotation, target).

    Renamed from KoboAnnotationSync as of 2026-05-21 — the table is no
    longer Kobo-specific. See
    notes/2026-05-21-annotation-decouple-source-target-DESIGN.md.
    """
    __tablename__ = 'annotation'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    annotation_id = Column(String, nullable=False)
    book_id = Column(Integer, nullable=False)
    # Origin tracking — where this annotation was created.
    source = Column(String, nullable=True)
    # Content
    highlighted_text = Column(String, nullable=True)
    highlight_color = Column(String, nullable=True)
    note_text = Column(String, nullable=True)
    # Position (Kobo-native; cfi_range is the canonical web-reader form).
    content_id = Column(String, nullable=True)
    start_container_path = Column(Text, nullable=True)
    start_container_child_index = Column(Integer, nullable=True)
    start_offset = Column(Integer, nullable=True)
    end_container_path = Column(Text, nullable=True)
    end_container_child_index = Column(Integer, nullable=True)
    end_offset = Column(Integer, nullable=True)
    context_string = Column(Text, nullable=True)
    chapter_progress = Column(Float, nullable=True)
    cfi_range = Column(String, nullable=True)
    # Sub-project (3)/(4) — polymorphic position support for non-CFI formats.
    # position_type values: 'cfi' (default for EPUB), 'pdf_quad', 'comic_page',
    # 'koreader_xpointer', and 'unanchored'.
    # NULL on legacy rows means EPUB CFI (backward compatible) — which is exactly
    # why 'unanchored' has to be an explicit non-NULL value: absence is already
    # taken, so a note with no anchor cannot be expressed by leaving this empty.
    # It would be resolved as a CFI instead. See #325.
    position_type = Column(String, nullable=True)
    pdf_page = Column(Integer, nullable=True)         # 1-indexed PDF page number
    pdf_quad_json = Column(Text, nullable=True)       # JSON: [[x,y,w,h], ...] in PDF user-space coords
    comic_page = Column(Integer, nullable=True)       # 1-indexed comic page (CBR/CBZ)
    # KOReader's native reflowable locator.  This is intentionally kept
    # separate from EPUB CFI: KOReader xpointers are engine-private and are
    # not safe to present to epub.js as CFIs.
    start_xpointer = Column(Text, nullable=True)
    end_xpointer = Column(Text, nullable=True)
    # The passage as a word-based client named it: JSON
    # ``{"exact", "prefix", "suffix"}`` (services/text_anchor). Kept after the
    # server places it, so the words go back to that client unchanged and an
    # unplaced one (``position_type`` 'text_quote') can be placed later.
    text_quote = Column(Text, nullable=True)
    # Phase 2 (KOReader bridge) — opaque per-device id of the row a device last
    # wrote/saw for this annotation (e.g. the KoboReader.sqlite Bookmark.BookmarkID
    # the plugin created). Lets the plugin dedup + suppress feedback loops without
    # the server knowing the device kind. NULL until a device materializes the row.
    device_origin_id = Column(String, nullable=True)
    # Lifecycle
    hidden = Column(Boolean, default=False, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    # Device-supplied modification clock. This is distinct from last_synced,
    # which remains the server's receipt/dispatch time.
    client_modified_at = Column(DateTime, nullable=True)
    origin_device_id = Column(Integer, ForeignKey('device.id', ondelete='SET NULL'), nullable=True)
    assigned_device_id = Column(Integer, ForeignKey('device.id', ondelete='SET NULL'), nullable=True)
    routing_revision = Column(Integer, nullable=False, default=1)
    # Stage 0 two-way-sync metadata.  Existing parsed position/content columns
    # remain the web reader's representation; these fields are additive.
    annotation_type = Column(String(32), nullable=True)
    content_revision = Column(Integer, nullable=False, default=1)
    server_modified_at = Column(DateTime, nullable=True)
    last_editor_device_id = Column(
        Integer, ForeignKey('device.id', ondelete='SET NULL'), nullable=True,
    )
    last_synced = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    sync_targets = relationship(
        "AnnotationSyncTarget",
        backref="annotation",
        cascade="all, delete-orphan",
        lazy="select",
        passive_deletes=True,
    )
    kobo_materialization = relationship(
        "KoboAnnotationMaterialization", back_populates="annotation",
        cascade="all, delete-orphan", uselist=False, single_parent=True,
    )
    crosspoint_clipping = relationship(
        "CrossPointClipping", back_populates="annotation",
        cascade="all, delete-orphan", uselist=False, single_parent=True,
    )

    __table_args__ = (
        Index('ix_annotation_user_annotation', 'user_id', 'annotation_id'),
        Index('ix_annotation_user_book', 'user_id', 'book_id'),
        Index('ix_annotation_user_book_origin', 'user_id', 'book_id', 'origin_device_id'),
        UniqueConstraint(
            'user_id', 'book_id', 'annotation_id',
            name='uq_annotation_user_book_annotation',
        ),
    )

    _VALID_SOURCES = {"kobo", "webreader", "koreader", "textquote", "crosspoint", "calibre", "clippings"}
    _VALID_POSITION_TYPES = {
        "cfi", "pdf_quad", "comic_page", "koreader_xpointer", "unanchored",
        "text_quote",
    }

    @validates("source")
    def _validate_source(self, _key, value):
        if value is not None and value not in self._VALID_SOURCES:
            raise ValueError(
                f"invalid annotation source: {value!r}; "
                f"expected one of {sorted(self._VALID_SOURCES)} or None"
            )
        return value

    @validates("position_type")
    def _validate_position_type(self, _key, value):
        if value is not None and value not in self._VALID_POSITION_TYPES:
            raise ValueError(
                f"invalid position_type: {value!r}; "
                f"expected one of {sorted(self._VALID_POSITION_TYPES)} or None"
            )
        return value

    def sync_target(self, target_name):
        """Return the AnnotationSyncTarget row for a specific target, or None."""
        for st in self.sync_targets:
            if st.target == target_name:
                return st
        return None

    def is_synced_to(self, target_name):
        """True iff there's a sync_target row for `target_name` with status='synced'."""
        st = self.sync_target(target_name)
        return st is not None and st.status == "synced"

    def __repr__(self):
        return f'<Annotation annotation_id={self.annotation_id} book_id={self.book_id}>'


class KoboAnnotationMaterialization(Base):
    """Byte-exact Kobo replay evidence for one generic annotation row."""
    __tablename__ = 'kobo_annotation_materialization'

    id = Column(Integer, primary_key=True, autoincrement=True)
    annotation_id = Column(
        Integer, ForeignKey('annotation.id', ondelete='CASCADE'),
        nullable=False, unique=True,
    )
    raw_annotation_json = Column(BLOB, nullable=False)
    raw_location_json = Column(BLOB, nullable=False)
    raw_client_modified_utc = Column(Text, nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    materialization_revision = Column(Integer, nullable=False, default=1)
    provenance = Column(String(24), nullable=False)
    attachments_state = Column(String(16), nullable=False)
    serveable = Column(Boolean, nullable=False, default=False)
    quarantine_reason = Column(String(64), nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))
    annotation = relationship("Annotation", back_populates="kobo_materialization")

    __table_args__ = (
        CheckConstraint(
            "provenance IN ('kobo_cloud_seed', 'kobo_patch', 'cwng_authored')",
            name='ck_kam_provenance',
        ),
        CheckConstraint(
            "attachments_state IN ('missing', 'empty', 'nonempty', 'invalid')",
            name='ck_kam_attachments_state',
        ),
        Index('ix_kam_serveable', 'annotation_id', 'serveable'),
    )


class CrossPointStat(Base):
    """A checkpoint or cumulative snapshot, including unmatched documents."""
    __tablename__ = 'crosspoint_stat'
    user_id = Column(Integer, ForeignKey('user.id'), primary_key=True)
    device_id = Column(String, primary_key=True)
    record_key = Column(String, primary_key=True)
    document = Column(String, nullable=False)
    book_id = Column(Integer, index=True)
    payload = Column(JSON, nullable=False)
    updated_at = Column(Integer, nullable=False)


class CrossPointClipping(Base):
    """The CrossPoint layout of one ``crosspoint`` annotation row, exactly as
    the reader sent it.

    The firmware replaces its own record with the server copy on the first
    pull after an upload, so every field here goes back unchanged, or the
    highlight moves. ``deleted`` is the tombstone the reader pulls; it is
    never undone. ``sync_revision`` comes from the owner's
    ``CrossPointClippingClock``. See notes/CROSSPOINT-CLIPPINGS-DESIGN.md.
    """
    __tablename__ = 'crosspoint_clipping'

    id = Column(Integer, primary_key=True, autoincrement=True)
    annotation_id = Column(
        Integer, ForeignKey('annotation.id', ondelete='CASCADE'),
        nullable=False, unique=True,
    )
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    # The document hash of the last upload: for logs only, the book is the key.
    document = Column(String(255), nullable=False)
    spine = Column(Integer, nullable=False)
    start_page = Column(Integer, nullable=False)
    end_page = Column(Integer, nullable=False)
    pages = Column(Integer, nullable=False)
    start_word = Column(Integer, nullable=False)
    end_word = Column(Integer, nullable=False)
    words = Column(Integer, nullable=False)
    para = Column(Integer, nullable=True)
    chapter = Column(String(64), nullable=False, default='')
    text = Column(Text, nullable=False)
    # The reader's own ``created_at``, in Unix seconds.
    created_epoch = Column(Integer, nullable=False)
    layout_signature = Column(Integer, nullable=False)
    start_offset = Column(Integer, nullable=True)
    end_offset = Column(Integer, nullable=True)
    deleted = Column(Boolean, nullable=False, default=False)
    sync_revision = Column(BigInteger, nullable=False)
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    # The readers that got this clipping from another device, as ",3,8,":
    # services/crosspoint_shared.
    given_to = Column(Text, nullable=False, default='', server_default='')
    annotation = relationship("Annotation", back_populates="crosspoint_clipping")

    __table_args__ = (
        UniqueConstraint('user_id', 'sync_revision', name='uq_crosspoint_clipping_revision'),
    )


class CrossPointClippingClock(Base):
    """Each account's CrossPoint clipping revision counter.

    The firmware pages one item at a time with ``revision > cursor``, so two
    items with one revision would make it skip one. A counter row, not
    ``MAX()+1``, so that a value is never given out again after a hard delete.
    """
    __tablename__ = 'crosspoint_clipping_clock'

    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), primary_key=True)
    revision = Column(BigInteger, nullable=False, default=0)


class KoboAnnotationBookState(Base):
    """Completeness and authoring-safety state for one user's Kobo book."""
    __tablename__ = 'kobo_annotation_book_state'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    book_id = Column(Integer, nullable=False)
    content_id = Column(String(64), nullable=False)
    authority_status = Column(String(24), nullable=False, default='unseeded')
    authority_revision = Column(Integer, nullable=False, default=0)
    ever_authoritative = Column(
        Boolean, nullable=False, default=False, server_default=text("0"),
    )
    generation_id = Column(String(36), nullable=False, default=lambda: str(uuid.uuid4()))
    set_digest = Column(String(64), nullable=True)
    current_etag = Column(Text, nullable=True)
    # Exact bytes from the last complete local replacement set.  Nickel can
    # treat an empty/error annotations GET as authoritative deletion, so this
    # is the durable fallback when both live render queries fail after Kobo's
    # cloud copy has become stale.
    # Snapshot scope is durable provenance, not a live Device relation: a
    # deleted device must not turn its private snapshot into an account set.
    # NULL identifies pre-upgrade/unresolved all-origin snapshot bytes.
    last_served_device_id = Column(Integer, nullable=True)
    last_served_body_gzip = Column(BLOB, nullable=True)
    last_served_body_sha256 = Column(String(64), nullable=True)
    last_served_etag = Column(Text, nullable=True)
    last_served_annotation_count = Column(Integer, nullable=True)
    last_served_authority_revision = Column(Integer, nullable=True)
    last_served_set_digest = Column(String(64), nullable=True)
    last_served_at = Column(DateTime, nullable=True)
    etag_kind = Column(String(24), nullable=True)
    upstream_seed_etag = Column(Text, nullable=True)
    opaque_content_status = Column(String(16), nullable=False, default='unknown')
    opaque_content_source = Column(String(32), nullable=True)
    opaque_content_checked_at = Column(DateTime, nullable=True)
    seeded_at = Column(DateTime, nullable=True)
    last_mutation_at = Column(DateTime, nullable=True)
    quarantine_reason = Column(String(64), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))
    user = relationship("User", back_populates="kobo_annotation_book_states")
    device_states = relationship(
        "KoboDeviceBookAnnotationState", back_populates="book_state",
        cascade="all, delete-orphan",
    )
    seed_captures = relationship(
        "KoboAnnotationSeedCapture", back_populates="book_state",
        cascade="all, delete-orphan",
    )
    page_snapshots = relationship(
        "KoboAnnotationPageSnapshot", back_populates="book_state",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='uq_kabs_user_book'),
        UniqueConstraint('user_id', 'content_id', name='uq_kabs_user_content'),
        CheckConstraint(
            "authority_status IN ('unseeded', 'seeding', 'authoritative', "
            "'quarantined', 'disabled')", name='ck_kabs_authority_status',
        ),
        CheckConstraint(
            "etag_kind IS NULL OR etag_kind IN ('kobo_manifest', 'cwng_revision')",
            name='ck_kabs_etag_kind',
        ),
        CheckConstraint(
            "opaque_content_status IN ('unknown', 'absent', 'present')",
            name='ck_kabs_opaque_content_status',
        ),
        CheckConstraint(
            "opaque_content_source IS NULL OR opaque_content_source IN "
            "('device_db_audit', 'wire_attachments', 'wire_attachments_verified')",
            name='ck_kabs_opaque_content_source',
        ),
        Index('ix_kabs_user_content', 'user_id', 'content_id'),
        Index('ix_kabs_authority', 'user_id', 'authority_status'),
    )


class KoboOpaqueContentPresentGuard(Base):
    """Durable knowledge that opaque Kobo content was observed for a book.

    The separate record survives deletion/reinsertion of mutable authority
    state, so raw SQL cannot turn ``present`` into ``absent`` by replacing the
    row.  Explicit user/book purges remove this evidence with the rest of that
    scope's data.
    """
    __tablename__ = 'kobo_opaque_content_present_guard'

    user_id = Column(
        Integer, ForeignKey('user.id', ondelete='CASCADE'), primary_key=True,
    )
    book_id = Column(Integer, primary_key=True)
    first_observed_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
    )
    user = relationship("User", back_populates="kobo_opaque_present_guards")


class KoboDeviceBookAnnotationState(Base):
    """Per-device delivery and later ETag-acknowledgment evidence."""
    __tablename__ = 'kobo_device_book_annotation_state'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    book_state_id = Column(
        Integer, ForeignKey('kobo_annotation_book_state.id', ondelete='CASCADE'), nullable=False,
    )
    last_declared_etag = Column(Text, nullable=True)
    last_declared_at = Column(DateTime, nullable=True)
    last_served_revision = Column(Integer, nullable=True)
    last_served_etag = Column(Text, nullable=True)
    last_ack_revision = Column(Integer, nullable=True)
    last_ack_at = Column(DateTime, nullable=True)
    book_state = relationship("KoboAnnotationBookState", back_populates="device_states")

    __table_args__ = (
        UniqueConstraint('device_id', 'book_state_id', name='uq_kdbas_device_book'),
        Index('ix_kdbas_book_ack', 'book_state_id', 'last_ack_revision'),
    )


class KoboAnnotationSeedCapture(Base):
    __tablename__ = 'kobo_annotation_seed_capture'

    id = Column(Integer, primary_key=True, autoincrement=True)
    book_state_id = Column(
        Integer, ForeignKey('kobo_annotation_book_state.id', ondelete='CASCADE'), nullable=False,
    )
    device_id = Column(Integer, ForeignKey('device.id', ondelete='SET NULL'), nullable=True)
    started_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    # Authority revision observed when this capture acquired the book-level
    # pending-owner slot. Reconciliation is refused if the shared set moved in
    # the meantime; a stale cloud snapshot may never overwrite newer state.
    started_authority_revision = Column(
        Integer, nullable=False, default=0, server_default=text("0"),
    )
    completed_at = Column(DateTime, nullable=True)
    device_etag = Column(Text, nullable=True)
    upstream_etag = Column(Text, nullable=True)
    response_sha256 = Column(String(64), nullable=True)
    annotation_count = Column(Integer, nullable=True)
    page_count = Column(Integer, nullable=True)
    result = Column(String(24), nullable=False, default='pending')
    seed_kind = Column(
        String(32), nullable=False, default='upstream_capture',
        server_default=text("'upstream_capture'"),
    )
    failure_reason = Column(String(64), nullable=True)
    reconciliation_conflict_count = Column(
        Integer, nullable=False, default=0, server_default=text("0"),
    )
    book_state = relationship("KoboAnnotationBookState", back_populates="seed_captures")
    pages = relationship(
        "KoboAnnotationSeedCapturePage", back_populates="seed_capture",
        cascade="all, delete-orphan",
    )
    row_baselines = relationship(
        "KoboAnnotationSeedRowBaseline", back_populates="seed_capture",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("result IN ('pending', 'accepted', 'rejected', 'failed')",
                        name='ck_kasc_result'),
        CheckConstraint(
            "seed_kind IN ('upstream_capture', 'routing_only')",
            name='ck_kasc_seed_kind',
        ),
        # A pending capture is the SQLite-enforced reconciliation lease. The
        # book_state row is already unique per (user, book), so this partial
        # unique index permits historical completed captures while allowing
        # only one live owner across all of the user's Kobo devices.
        Index(
            'uq_kasc_pending_book_owner', 'book_state_id', unique=True,
            sqlite_where=text("result = 'pending'"),
        ),
        Index('ix_kasc_book_time', 'book_state_id', 'started_at'),
    )


class KoboAnnotationSeedCapturePage(Base):
    __tablename__ = 'kobo_annotation_seed_capture_page'

    id = Column(Integer, primary_key=True, autoincrement=True)
    seed_capture_id = Column(
        Integer, ForeignKey('kobo_annotation_seed_capture.id', ondelete='CASCADE'), nullable=False,
    )
    page_number = Column(Integer, nullable=False)
    request_offset_token = Column(Text, nullable=True)
    response_body_gzip = Column(BLOB, nullable=False)
    response_sha256 = Column(String(64), nullable=False)
    response_etag = Column(Text, nullable=True)
    next_offset_token = Column(Text, nullable=True)
    seed_capture = relationship("KoboAnnotationSeedCapture", back_populates="pages")

    __table_args__ = (
        UniqueConstraint('seed_capture_id', 'page_number', name='uq_kascp_capture_page'),
        Index('ix_kascp_capture', 'seed_capture_id', 'page_number'),
    )


class KoboAnnotationSeedRowBaseline(Base):
    """Server-owned per-row CAS evidence for one upstream seed capture."""
    __tablename__ = 'kobo_annotation_seed_row_baseline'

    id = Column(Integer, primary_key=True, autoincrement=True)
    seed_capture_id = Column(
        Integer, ForeignKey('kobo_annotation_seed_capture.id', ondelete='CASCADE'),
        nullable=False,
    )
    annotation_key = Column(String, nullable=False)
    # Deliberately not a foreign key: deletion/reinsertion is itself CAS
    # divergence and the historical identity must survive to prove it.
    annotation_row_id = Column(Integer, nullable=True)
    content_revision = Column(Integer, nullable=False, default=0, server_default=text("0"))
    content_sha256 = Column(String(64), nullable=True)
    seed_capture = relationship(
        "KoboAnnotationSeedCapture", back_populates="row_baselines",
    )

    __table_args__ = (
        UniqueConstraint(
            'seed_capture_id', 'annotation_key',
            name='uq_kasrb_capture_annotation',
        ),
        Index('ix_kasrb_capture', 'seed_capture_id'),
    )


class KoboAnnotationPageSnapshot(Base):
    __tablename__ = 'kobo_annotation_page_snapshot'

    snapshot_id = Column(String(64), primary_key=True)
    book_state_id = Column(
        Integer, ForeignKey('kobo_annotation_book_state.id', ondelete='CASCADE'), nullable=False,
    )
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=True)
    authority_revision = Column(Integer, nullable=False)
    etag = Column(Text, nullable=False)
    ordered_payload_gzip = Column(BLOB, nullable=False)
    annotation_count = Column(Integer, nullable=False)
    page_size = Column(Integer, nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime, nullable=False)
    book_state = relationship("KoboAnnotationBookState", back_populates="page_snapshots")
    cursors = relationship(
        "KoboAnnotationPageCursor", back_populates="snapshot",
        cascade="all, delete-orphan",
    )

    __table_args__ = (Index('ix_kaps_expiry', 'expires_at'),)


class KoboAnnotationPageCursor(Base):
    __tablename__ = 'kobo_annotation_page_cursor'

    token = Column(String(64), primary_key=True)
    snapshot_id = Column(
        String(64), ForeignKey('kobo_annotation_page_snapshot.snapshot_id', ondelete='CASCADE'),
        nullable=False,
    )
    page_offset = Column(Integer, nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    snapshot = relationship("KoboAnnotationPageSnapshot", back_populates="cursors")

    __table_args__ = (
        UniqueConstraint('snapshot_id', 'page_offset', name='uq_kapc_snapshot_offset'),
        Index('ix_kapc_snapshot', 'snapshot_id'),
    )


_KOBO_OPAQUE_GUARD_TRIGGER_DDL = (
    """
    CREATE TRIGGER IF NOT EXISTS trg_kabs_opaque_present_sticky
    BEFORE UPDATE OF opaque_content_status ON kobo_annotation_book_state
    WHEN OLD.opaque_content_status = 'present'
         AND NEW.opaque_content_status <> 'present'
    BEGIN
      SELECT RAISE(ABORT, 'opaque_content_status present is sticky');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_kabs_opaque_present_guard_insert
    BEFORE INSERT ON kobo_annotation_book_state
    WHEN NEW.opaque_content_status <> 'present'
         AND EXISTS (
           SELECT 1 FROM kobo_opaque_content_present_guard g
           WHERE g.user_id = NEW.user_id AND g.book_id = NEW.book_id
         )
    BEGIN
      SELECT RAISE(ABORT, 'opaque_content_status present is sticky');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_kabs_opaque_present_record_insert
    AFTER INSERT ON kobo_annotation_book_state
    WHEN NEW.opaque_content_status = 'present'
    BEGIN
      INSERT OR IGNORE INTO kobo_opaque_content_present_guard
        (user_id, book_id, first_observed_at)
      VALUES (NEW.user_id, NEW.book_id, CURRENT_TIMESTAMP);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_kabs_opaque_present_record_update
    AFTER UPDATE OF opaque_content_status ON kobo_annotation_book_state
    WHEN NEW.opaque_content_status = 'present'
    BEGIN
      INSERT OR IGNORE INTO kobo_opaque_content_present_guard
        (user_id, book_id, first_observed_at)
      VALUES (NEW.user_id, NEW.book_id, CURRENT_TIMESTAMP);
    END
    """,
)

# SQLAlchemy create_all is the fresh-install path and normally has no concept
# of SQLite triggers.  Attach the guards to table creation so first boot has
# the same DB-boundary behavior as an upgraded database.
for _trigger_ddl in _KOBO_OPAQUE_GUARD_TRIGGER_DDL:
    event.listen(
        KoboAnnotationBookState.__table__, "after_create", DDL(_trigger_ddl),
    )


class AnnotationDeviceState(Base):
    """Per-device delivery intent/telemetry; reassignment never deletes it."""
    __tablename__ = 'annotation_device_state'

    id = Column(Integer, primary_key=True, autoincrement=True)
    annotation_id = Column(Integer, ForeignKey('annotation.id', ondelete='CASCADE'), nullable=False)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    native_annotation_id = Column(String, nullable=True)
    desired = Column(Boolean, nullable=False, default=False)
    delivery_status = Column(String(32), nullable=False, default='pending')
    first_seen_revision = Column(Integer, nullable=True)
    last_delivered_revision = Column(Integer, nullable=True)
    last_ack_revision = Column(Integer, nullable=True)
    last_seen_present_at = Column(DateTime, nullable=True)
    content_fingerprint = Column(String(64), nullable=True)
    native_metadata_json = Column(Text, nullable=True)
    last_error_code = Column(String(64), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('annotation_id', 'device_id', name='uq_annotation_device_state'),
        Index('ix_annotation_device_state_device_desired', 'device_id', 'desired'),
    )


class DeviceRetiredAssignment(Base):
    """Undo snapshot for assignments cleared by a device soft-delete."""
    __tablename__ = 'device_retired_assignment'

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(Integer, ForeignKey('device.id', ondelete='CASCADE'), nullable=False)
    annotation_id = Column(Integer, ForeignKey('annotation.id', ondelete='CASCADE'), nullable=False)
    retired_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (
        UniqueConstraint('device_id', 'annotation_id', name='uq_device_retired_assignment'),
    )


class AnnotationSyncTarget(Base):
    """Per-(annotation, target) row tracking sync state to a single remote
    destination (Hardcover today; Readwise / Notion / etc. later).

    Status state machine: pending -> synced/failed -> tombstone. See
    notes/2026-05-21-annotation-decouple-source-target-DESIGN.md.
    """
    __tablename__ = 'annotation_sync_target'

    id = Column(Integer, primary_key=True, autoincrement=True)
    annotation_id = Column(
        Integer,
        ForeignKey('annotation.id', ondelete='CASCADE'),
        nullable=False,
    )
    target = Column(String, nullable=False)
    target_record_id = Column(String, nullable=True)
    status = Column(String, nullable=False)
    error_message = Column(Text, nullable=True)
    last_attempt = Column(DateTime, nullable=True)
    last_synced = Column(DateTime, nullable=True)
    created_at = Column(
        DateTime, nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime, nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        UniqueConstraint('annotation_id', 'target', name='uq_ast_annotation_target'),
        Index('ix_ast_target_status', 'target', 'status'),
    )

    def __repr__(self):
        return (f'<AnnotationSyncTarget annotation_id={self.annotation_id} '
                f'target={self.target} status={self.status}>')


class KoboAnnotationBackup(Base):
    """Per-`(user_id, book_id)` index of gzipped annotation snapshots
    on disk. See ``cps/services/annotation_backup.py`` and fork #240.

    The actual annotation payload lives in
    ``/config/annotation-backups/<user_id>/<book_id>/<UTC-iso>.json.gz``
    — this table just indexes them so retention queries
    (``ORDER BY created_at DESC LIMIT 3``) hit an index, not the
    filesystem.
    """
    __tablename__ = 'kobo_annotation_backup'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    book_id = Column(Integer, nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    content_hash = Column(String(64), nullable=False)
    file_path = Column(String, nullable=False)
    size_bytes = Column(Integer, nullable=False, default=0)
    annotation_count = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index('ix_kobo_annotation_backup_user_book_created',
              'user_id', 'book_id', 'created_at'),
    )

    def __repr__(self):
        return (f'<KoboAnnotationBackup user_id={self.user_id} '
                f'book_id={self.book_id} created_at={self.created_at}>')


class HardcoverBookBlacklist(Base):
    """Track book-level blacklisting for hardcover sync features."""
    __tablename__ = 'hardcover_book_blacklist'

    id = Column(Integer, primary_key=True, autoincrement=True)
    book_id = Column(Integer, nullable=False, unique=True)  # Calibre book ID
    blacklist_annotations = Column(Boolean, default=False)  # Block annotation syncing
    blacklist_reading_progress = Column(Boolean, default=False)  # Block reading progress syncing

    def __repr__(self):
        return f'<HardcoverBookBlacklist book_id={self.book_id} annotations={self.blacklist_annotations} progress={self.blacklist_reading_progress}>'


class HardcoverMatchQueue(Base):
    """Queue for ambiguous Hardcover metadata matches requiring manual review."""
    __tablename__ = 'hardcover_match_queue'
    __table_args__ = (
        Index(
            'ix_hardcover_match_queue_review_state_book',
            'reviewed', 'review_action', 'book_id',
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    book_id = Column(Integer, nullable=False)
    book_title = Column(String, nullable=False)
    book_authors = Column(String, nullable=False)
    search_query = Column(String, nullable=False)
    hardcover_results = Column(String, nullable=False)  # JSON array of MetaRecord candidates
    confidence_scores = Column(String, nullable=False)  # JSON array of [score, reason] tuples
    created_at = Column(String, nullable=False)
    reviewed = Column(Integer, default=0, nullable=False)  # 0=pending, 1=reviewed
    selected_result_id = Column(String, default=None)  # Hardcover ID if manually selected
    review_action = Column(String, default=None)  # 'accept', 'reject', 'skip'
    reviewed_at = Column(String, default=None)
    reviewed_by = Column(String, default=None)

    def __repr__(self):
        return f'<HardcoverMatchQueue book_id={self.book_id} title="{self.book_title}" reviewed={bool(self.reviewed)}>'


# Updates the last_modified timestamp in the KoboReadingState table if any of its children tables are modified,
# and adds a KoboBookmark's created_at the first time it records progress > 0 ("started reading").
@event.listens_for(Session, 'before_flush')
def receive_before_flush(session, flush_context, instances):
    # Computed lazily on the first Kobo-related change so unrelated flushes don't
    # pay for a timestamp they never use; reused across the flush once set.
    ts = None
    for change in itertools.chain(session.new, session.dirty):
        if isinstance(change, User) and change in session.dirty:
            names = inspect(change).attrs.name.history
            if names.has_changes() and (not names.deleted or names.deleted[0].lower() != change.name.lower()):
                session.query(EventHook).filter(EventHook.user_id == change.id,
                                                EventHook.config_id.isnot(None)).delete()
        if isinstance(change, (ReadBook, KoboStatistics, KoboBookmark)):
            if ts is None:
                ts = (g.kobo_reading_state_lm
                      if has_request_context() and getattr(g, 'kobo_reading_state_lm', None)
                      else datetime.now(timezone.utc))
            if change.kobo_reading_state:
                change.kobo_reading_state.last_modified = ts
                change.kobo_reading_state.priority_timestamp = ts
            if isinstance(change, KoboBookmark) and not change.created_at and (change.progress_percent or 0) > 0:
                change.created_at = ts
            if isinstance(change, ReadBook):
                attrs = inspect(change).attrs
                if attrs.read_status.history.has_changes():
                    if change.read_status != ReadBook.STATUS_FINISHED:
                        change.read_finished_at = None
                    elif not attrs.read_finished_at.history.has_changes():
                        clocks = [getattr(change, field) for field in
                                  ("last_modified", "read_status_choice_at")
                                  if getattr(attrs, field).history.has_changes()
                                  and getattr(change, field) is not None]
                        change.read_finished_at = max(
                            clocks, key=lambda stamp: stamp.replace(tzinfo=None),
                        ) if clocks else datetime.now(timezone.utc)

    # Maintain the last_modified_bit for the Shelf table.
    for change in itertools.chain(session.new, session.deleted):
        if isinstance(change, BookShelf):
            change.ub_shelf.last_modified = datetime.now(timezone.utc)


# Annotation backup safety net (fork #240): every INSERT or UPDATE to
# ``KoboAnnotationSync`` schedules a per-`(user, book)` snapshot on the
# background worker. Lives here so it captures every writer (Hardcover
# sync, the H1 import endpoint, the web-reader create path) without
# each caller having to remember.
#
# Two-phase wiring: ``after_flush`` collects keys onto a per-session
# attribute, ``after_commit`` dispatches them to the worker. This avoids
# the race where the worker thread queries before the source thread's
# commit lands. ``after_rollback`` drops the pending set so a rolled-back
# transaction doesn't trigger a phantom backup.
@event.listens_for(Session, 'after_flush')
def _collect_annotation_writes_for_backup(session, flush_context):
    try:
        from .services.annotation_backup import collect_annotation_writes
        collect_annotation_writes(session, flush_context)
    except Exception as e:
        log.error("annotation_backup collect hook failed: %s", e)


@event.listens_for(Session, 'after_commit')
def _dispatch_annotation_backup_writes(session):
    try:
        from .services.annotation_backup import dispatch_pending_writes
        dispatch_pending_writes(session)
    except Exception as e:
        log.error("annotation_backup dispatch hook failed: %s", e)


@event.listens_for(Session, 'after_rollback')
def _discard_annotation_backup_writes(session):
    try:
        from .services.annotation_backup import discard_pending_writes
        discard_pending_writes(session)
    except Exception as e:
        log.error("annotation_backup rollback hook failed: %s", e)


# Notifications (#2857): the same three steps. See cps/services/event_hooks.py.
@event.listens_for(Session, 'after_flush')
def _collect_event_hooks(session, flush_context):
    try:
        from .services import event_hooks
        event_hooks.collect(session)
    except Exception as e:
        log.error("event_hooks collect hook failed: %s", e)


@event.listens_for(Session, 'after_commit')
def _dispatch_event_hooks(session):
    try:
        from .services import event_hooks
        event_hooks.dispatch(session)
    except Exception as e:
        log.error("event_hooks dispatch hook failed: %s", e)


@event.listens_for(Session, 'after_rollback')
def _discard_event_hooks(session):
    try:
        from .services import event_hooks
        event_hooks.discard(session)
    except Exception as e:
        log.error("event_hooks rollback hook failed: %s", e)


# Baseclass representing Downloads from calibre-web in app.db
class Downloads(Base):
    __tablename__ = 'downloads'

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer)
    user_id = Column(Integer, ForeignKey('user.id'))

    def __repr__(self):
        return '<Download %r' % self.book_id


# Baseclass representing allowed domains for registration
class Registration(Base):
    __tablename__ = 'registration'

    id = Column(Integer, primary_key=True)
    domain = Column(String)
    allow = Column(Integer)

    def __repr__(self):
        return "<Registration('{0}')>".format(self.domain)


class RemoteAuthToken(Base):
    __tablename__ = 'remote_auth_token'

    id = Column(Integer, primary_key=True)
    auth_token = Column(String, unique=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    verified = Column(Boolean, default=False)
    expiration = Column(DateTime)
    token_type = Column(Integer, default=0)

    def __init__(self):
        super().__init__()
        self.auth_token = (hexlify(os.urandom(16))).decode('utf-8')
        self.expiration = datetime.now() + timedelta(minutes=10)  # 10 min from now

    def __repr__(self):
        return '<Token %r>' % self.id


def filename(context):
    """Generate deterministic filename for thumbnails.

    Prefer the pattern:
        cover thumbnails:  book_<entity_id>_r<resolution>.<ext>
        series thumbnails: series_<entity_id>_r<resolution>.<ext>

    Fallback to legacy uuid-based naming if required fields are missing.
    This keeps previously generated files valid while making new ones easier
    to reason about and purge selectively.
    """
    params = context.get_current_parameters()
    file_format = params.get('format', 'jpeg')
    entity_id = params.get('entity_id')
    resolution = params.get('resolution')
    thumb_type = params.get('type')  # cover or series
    uuid_val = params.get('uuid')

    # map format 'jpeg' -> extension jpg
    if file_format == 'jpeg':
        ext = 'jpg'
    else:
        ext = file_format

    try:
        if entity_id is not None and resolution is not None and thumb_type is not None:
            if thumb_type == constants.THUMBNAIL_TYPE_COVER:
                return f"book_{entity_id}_r{resolution}.{ext}"
            elif thumb_type == constants.THUMBNAIL_TYPE_SERIES:
                return f"series_{entity_id}_r{resolution}.{ext}"
    except Exception:
        # fall back to uuid naming if anything unexpected occurs
        pass

    # legacy fallback
    return f"{uuid_val}.{ext}" if uuid_val else f"legacy_unknown.{ext}"


class Thumbnail(Base):
    __tablename__ = 'thumbnail'
    __table_args__ = (
        Index('ix_thumbnail_cover_lookup', 'type', 'entity_id', 'resolution', 'format'),
    )

    id = Column(Integer, primary_key=True)
    entity_id = Column(Integer)
    uuid = Column(String, default=lambda: str(uuid.uuid4()), unique=True)
    format = Column(String, default='jpeg')
    type = Column(SmallInteger, default=constants.THUMBNAIL_TYPE_COVER)
    resolution = Column(SmallInteger, default=constants.COVER_THUMBNAIL_SMALL)
    filename = Column(String, default=filename)
    generated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    expiration = Column(DateTime, nullable=True)


# Add missing tables during migration of database
def add_missing_tables(engine, _session):
    # Local import: progress_syncing.models imports Base from this module, so a
    # module-level import would be circular. Every other table below is defined
    # in this file; this one is not, and referencing it as a bare global raised
    # NameError on any app.db missing kosync_progress (a fresh install).
    from .progress_syncing.models import KOSyncProgress

    tables = (
        ("archived_book", ArchivedBook.__table__),
        ("thumbnail", Thumbnail.__table__),
        ("kosync_progress", KOSyncProgress.__table__),
        ("magic_shelf", MagicShelf.__table__),
        ("magic_shelf_cache", MagicShelfCache.__table__),
        ("magic_shelf_relative_date_migration", MagicShelfRelativeDateMigration.__table__),
        ("opds_shelf_exposure", OpdsShelfExposure.__table__),
        ("book_original_filename", BookOriginalFilename.__table__),
        ("opds_magic_shelf_exposure", OpdsMagicShelfExposure.__table__),
        ("hidden_magic_shelf_templates", HiddenMagicShelfTemplate.__table__),
        ("kobo_annotation_backup", KoboAnnotationBackup.__table__),
        ("favorite_book", FavoriteBook.__table__),
        ("user_library_book", UserLibraryBook.__table__),
        ("user_library_rule_match", UserLibraryRuleMatch.__table__),
        ("user_book_cover", UserBookCover.__table__),
        ("device_inventory_report", DeviceInventoryReport.__table__),
        ("device_inventory_item", DeviceInventoryItem.__table__),
        ("device_book_delivery", DeviceBookDelivery.__table__),
        ("koreader_sent_copy", KOReaderSentCopy.__table__),
        ("device_storage_snapshot", DeviceStorageSnapshot.__table__),
        ("device_book_deletion", DeviceBookDeletion.__table__),
        ("device_collection_sync", DeviceCollectionSync.__table__),
        ("event_hook", EventHook.__table__),
        ("new_book", NewBook.__table__),
        ("new_book_lookup", NewBookLookup.__table__),
    )
    kobo_entitlement_tables = (
        ("kobo_device_book_entitlement", KoboDeviceBookEntitlement.__table__),
        ("kobo_device_deleted_entitlement", KoboDeviceDeletedEntitlement.__table__),
        ("kobo_device_entitlement_seed", KoboDeviceEntitlementSeed.__table__),
        ("kobo_device_pending_sync_page", KoboDevicePendingSyncPage.__table__),
        ("kobo_device_book_download", KoboDeviceBookDownload.__table__),
    )
    for table_name, table in tables + kobo_entitlement_tables:
        # Explicit transaction control means even schema inspection begins a
        # real read transaction. Close it before opening the separate DDL
        # transaction or the inspection connection can block its commit.
        with engine.connect() as connection:
            table_exists = engine.dialect.has_table(connection, table_name)
        if not table_exists:
            table.create(bind=engine, checkfirst=True)

    _add_column_if_missing(engine, "event_hook", "config_id", "config_id TEXT")


def migrate_kobo_entitlement_ledger_columns(engine, _session):
    """Add #1953 replay-ledger provenance before any mapped-row load.

    ``add_missing_tables`` creates the complete current tables on fresh app.db
    files.  Existing #1925 tables need additive columns, and SQLAlchemy selects
    every mapped column when a ledger entity is loaded.  Keep this migration
    immediately after table creation in ``migrate_Database`` so no ORM query
    can observe the old physical shape (the same ordering invariant as #1950).
    """
    for table_name in (
        "kobo_device_book_entitlement",
        "kobo_device_deleted_entitlement",
    ):
        _add_column_if_missing(
            engine,
            table_name,
            "payload_schema_version",
            "payload_schema_version INTEGER NOT NULL DEFAULT 1",
        )
        _add_column_if_missing(
            engine,
            table_name,
            "change_basis",
            "change_basis TEXT",
        )
    # #3035: when a delivery showed the Kobo could not have held the book.
    _add_column_if_missing(
        engine,
        "kobo_device_book_entitlement",
        "new_after_cursor_at",
        "new_after_cursor_at DATETIME",
    )
    _add_column_if_missing(
        engine,
        "kobo_device_entitlement_seed",
        "classification_version",
        "classification_version INTEGER NOT NULL DEFAULT 0",
    )


# migrate all settings missing in registration table
def migrate_registration_table(engine, _session):
    try:
        # Handle table exists, but no content
        cnt = _session.query(Registration).count()
        if not cnt:
            _session.add(Registration(domain='%.%', allow=1))
        # The inspection SELECT now opens a real transaction. Commit on the
        # same session both to persist the seed row and to release its read
        # lock before later migrations use independent engine connections.
        _session.commit()
    except exc.OperationalError:  # Database is not writeable
        _session.rollback()
        print('Settings database is not writeable. Exiting...')
        sys.exit(2)


def migrate_user_session_table(engine, _session):
    try:
        _session.query(exists().where(User_Sessions.random)).scalar()
        _session.commit()
    except exc.OperationalError:  # Database is not compatible, some columns are missing
        _safe_session_rollback(_session, "user_session")
        _run_ddl_with_retry(
            engine,
            [
                "ALTER TABLE user_session ADD column 'random' String",
                "ALTER TABLE user_session ADD column 'expiry' Integer",
            ],
        )


def migrate_user_hardcover_token_constraint(engine):
    """Remove the fresh-install-only UNIQUE constraint on Hardcover tokens.

    Older upgrades received this column through ``ALTER TABLE`` without a
    constraint. Fresh databases created from the former model instead have a
    SQLite autoindex, which can only be removed by rebuilding the table.
    """
    connection = engine.raw_connection()
    cursor = connection.cursor()
    foreign_keys_enabled = False
    try:
        cursor.execute("PRAGMA busy_timeout=5000")
        foreign_keys_enabled = bool(cursor.execute("PRAGMA foreign_keys").fetchone()[0])

        unique_token_indexes = set()
        token_autoindex_present = False
        for index_row in cursor.execute("PRAGMA index_list('user')").fetchall():
            # index_list columns: seq, name, unique, origin, partial
            if not index_row[2]:
                continue
            index_name = index_row[1].replace('"', '""')
            indexed_columns = [
                row[2]
                for row in cursor.execute(
                    f'PRAGMA index_info("{index_name}")'
                ).fetchall()
            ]
            if indexed_columns == ["hardcover_token"]:
                unique_token_indexes.add(index_row[1])
                token_autoindex_present = token_autoindex_present or index_row[3] != "c"
        if not unique_token_indexes:
            return False

        table_sql_row = cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='user'"
        ).fetchone()
        if not table_sql_row or not table_sql_row[0]:
            raise RuntimeError("Could not read CREATE TABLE SQL for user")
        table_sql = table_sql_row[0]

        replacement_sql, inline_replacements = re.subn(
            r'(?i)(["`\[]?hardcover_token["`\]]?\s+[^,]*?)\s+UNIQUE\b',
            r'\1',
            table_sql,
            count=1,
        )
        replacement_sql, table_replacements = re.subn(
            r'(?i),\s*(?:CONSTRAINT\s+["`\[]?\w+["`\]]?\s+)?UNIQUE\s*'
            r'\(\s*["`\[]?hardcover_token["`\]]?\s*\)',
            '',
            replacement_sql,
            count=1,
        )
        if token_autoindex_present and inline_replacements + table_replacements != 1:
            raise RuntimeError(
                "Detected an automatic unique hardcover_token index but could "
                "not safely remove its UNIQUE constraint"
            )
        replacement_sql, create_table_replacements = re.subn(
            r'(?i)^(\s*CREATE\s+TABLE\s+)["`\[]?user["`\]]?',
            r'\1user_new',
            replacement_sql,
            count=1,
        )
        if create_table_replacements != 1:
            raise RuntimeError("Could not safely rename user table in CREATE SQL")

        columns = [row[1] for row in cursor.execute("PRAGMA table_info('user')").fetchall()]
        if not columns:
            raise RuntimeError("Cannot rebuild user table without columns")
        quoted_columns = ", ".join(
            '"{}"'.format(column.replace('"', '""')) for column in columns
        )
        schema_objects = [
            row
            for row in cursor.execute(
                "SELECT type, name, sql FROM sqlite_master "
                "WHERE tbl_name='user' AND type IN ('index', 'trigger') "
                "AND sql IS NOT NULL ORDER BY type, name"
            ).fetchall()
            if row[1] not in unique_token_indexes
        ]
        row_count_before = cursor.execute("SELECT COUNT(*) FROM user").fetchone()[0]
        foreign_key_violations_before = cursor.execute("PRAGMA foreign_key_check").fetchall()

        # PRAGMA foreign_keys is a no-op inside a transaction, so set it first.
        connection.commit()
        cursor.execute("PRAGMA foreign_keys=OFF")
        connection.commit()
        cursor.execute("BEGIN IMMEDIATE")
        if cursor.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='user_new'"
        ).fetchone():
            raise RuntimeError("Refusing to overwrite pre-existing user_new table")
        cursor.execute(replacement_sql)
        cursor.execute(
            f"INSERT INTO user_new ({quoted_columns}) "
            f"SELECT {quoted_columns} FROM user"
        )
        row_count_copied = cursor.execute("SELECT COUNT(*) FROM user_new").fetchone()[0]
        if row_count_copied != row_count_before:
            raise RuntimeError(
                f"User-table rebuild copied {row_count_copied} of {row_count_before} rows"
            )
        cursor.execute("DROP TABLE user")
        cursor.execute("ALTER TABLE user_new RENAME TO user")
        for _object_type, _name, object_sql in schema_objects:
            cursor.execute(object_sql)

        row_count_after = cursor.execute("SELECT COUNT(*) FROM user").fetchone()[0]
        if row_count_after != row_count_before:
            raise RuntimeError(
                f"User-table rebuild retained {row_count_after} of {row_count_before} rows"
            )
        foreign_key_violations_after = cursor.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_violations_after != foreign_key_violations_before:
            raise RuntimeError("User-table rebuild changed foreign-key integrity")
        for index_row in cursor.execute("PRAGMA index_list('user')").fetchall():
            if index_row[2]:
                index_name = index_row[1].replace('"', '""')
                indexed_columns = [
                    row[2]
                    for row in cursor.execute(
                        f'PRAGMA index_info("{index_name}")'
                    ).fetchall()
                ]
                if indexed_columns == ["hardcover_token"]:
                    raise RuntimeError("Unique hardcover_token index survived rebuild")
        connection.commit()
        log.info(
            "Removed unique Hardcover token constraint while preserving %d user row(s)",
            row_count_after,
        )
        return True
    except Exception:
        connection.rollback()
        log.exception("Failed to remove unique Hardcover token constraint; rebuild rolled back")
        raise
    finally:
        try:
            cursor.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys_enabled else 'OFF'}")
            connection.commit()
        finally:
            cursor.close()
            connection.close()


def migrate_user_table(engine, _session):
    _ensure_kobo_two_way_gate_columns(engine)
    try:
        _session.query(exists().where(User.hardcover_token)).scalar()
        _session.commit()
    except exc.OperationalError:  # Database is not compatible, some columns are missing
        _safe_session_rollback(_session, "user.hardcover_token")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'hardcover_token' String")

    migrate_user_hardcover_token_constraint(engine)

    try:
        _session.query(exists().where(User.opds_only_shelves_sync)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.opds_only_shelves_sync")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'opds_only_shelves_sync' Integer DEFAULT 0")

    try:
        _session.query(exists().where(User.opds_shelves_newest_first)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.opds_shelves_newest_first")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'opds_shelves_newest_first' Integer DEFAULT 0")

    # Migration for per-user theme column
    try:
        _session.query(exists().where(User.theme)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.theme")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'theme' Integer DEFAULT 0")

    # Migration for auto-send feature columns
    try:
        _session.query(exists().where(User.auto_send_enabled)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.auto_send_enabled")
        try:
            _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'auto_send_enabled' Boolean DEFAULT 0")
        except Exception as e:
            db_hint = app_DB_path or str(engine.url)
            log.error(
                "Failed to add auto_send_enabled column to user table in app.db (%s). "
                "Check file permissions, locks, and CALIBRE_DBPATH mapping. Error: %s",
                db_hint,
                e,
            )

    # Migration for per-user additional eReader email address permission
    try:
        _session.query(exists().where(User.allow_additional_ereader_emails)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.allow_additional_ereader_emails")
        try:
            _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'allow_additional_ereader_emails' Boolean DEFAULT 1")
        except Exception as e:
            db_hint = app_DB_path or str(engine.url)
            log.error(
                "Failed to add allow_additional_ereader_emails column to user table in app.db (%s). "
                "Check file permissions, locks, and CALIBRE_DBPATH mapping. Error: %s",
                db_hint,
                e,
            )

    # Migration to add per-user email subject for Kindle sending
    try:
        _session.query(exists().where(User.kindle_mail_subject)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.kindle_mail_subject")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'kindle_mail_subject' String DEFAULT ''")

    # Blank emails are stored as NULL, not '' (#2153): the UNIQUE constraint
    # would otherwise allow only one account without an address. Because of
    # that same constraint at most one row can hold '', and this is a no-op
    # once it has run.
    try:
        _session.execute(text("UPDATE user SET email = NULL WHERE email = ''"))
        _session.commit()
    except exc.OperationalError as e:
        _safe_session_rollback(_session, "user.email blank-to-NULL")
        log.error("Failed to convert blank user emails to NULL in app.db: %s", e)

    # Migration for cover-preview per-user preference columns (Phase 2 of
    # cover-normalization — see notes/COVER-NORMALIZATION-DESIGN.md).
    # Existing users default to False on upgrade so the rollout is silent;
    # new users default True per the column-level default.
    try:
        _session.query(exists().where(User.show_ereader_previews)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.show_ereader_previews")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'show_ereader_previews' Boolean DEFAULT 1")
        try:
            updated = _session.query(User).update({User.show_ereader_previews: 0})
            _session.commit()
            print(f"[cover-preview-migration] Defaulted show_ereader_previews=0 for {updated} existing user(s) to preserve current view on upgrade.", flush=True)
        except Exception as e:
            print(f"[cover-preview-migration] Could not back-fill show_ereader_previews=0 for existing users: {e}", flush=True)
            _session.rollback()

    try:
        _session.query(exists().where(User.preview_preset)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.preview_preset")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'preview_preset' String DEFAULT 'kobo_libra_color'")

    try:
        _session.query(exists().where(User.preview_default_fill)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.preview_default_fill")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'preview_default_fill' String DEFAULT 'edge_mirror'")

    try:
        _session.query(exists().where(User.preview_default_color)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.preview_default_color")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'preview_default_color' String")

    # #701 — user-selectable UI font presets.
    try:
        _session.query(exists().where(User.ui_font_body)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.ui_font_body")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'ui_font_body' String DEFAULT ''")

    try:
        _session.query(exists().where(User.ui_font_display)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.ui_font_display")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'ui_font_display' String DEFAULT ''")

    # #3462: per-user date and time region. Existing rows stay on Automatic.
    try:
        _session.query(exists().where(User.date_region)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.date_region")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'date_region' String DEFAULT ''")

    # #1939 — named per-user library mode. Existing rows remain in monolibrary
    # mode, which is byte-for-byte the historical global-library behavior.
    try:
        _session.query(exists().where(User.has_own_library)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.has_own_library")
        _run_ddl_with_retry(
            engine,
            "ALTER TABLE user ADD column 'has_own_library' Boolean "
            "NOT NULL DEFAULT 0",
        )

    # Seed completion is durable and independent of membership row count.
    # Adding this column never changes an account's mode: upgrades remain in
    # whole-library mode until an administrator or permitted user opts in.
    try:
        _session.query(exists().where(User.user_library_seeded)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.user_library_seeded")
        _run_ddl_with_retry(
            engine,
            "ALTER TABLE user ADD column 'user_library_seeded' Boolean "
            "NOT NULL DEFAULT 0",
        )

    try:
        _session.query(exists().where(User.my_library_intro_dismissed)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.my_library_intro_dismissed")
        _run_ddl_with_retry(
            engine,
            "ALTER TABLE user ADD column 'my_library_intro_dismissed' Boolean "
            "NOT NULL DEFAULT 0",
        )

    # #2791 — adding new books to My Library automatically; off for everyone.
    try:
        _session.query(exists().where(User.library_auto_add_after)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.library_auto_add_after")
        _run_ddl_with_retry(
            engine, "ALTER TABLE user ADD column 'library_auto_add_after' Integer")

    # #3271 — a rule that fills My Library; nobody has one.
    try:
        _session.query(exists().where(User.library_rule)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.library_rule")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'library_rule' JSON")

    # #1734 — publishing a user's own shelves is independent of the existing
    # edit-public-shelves role. Preserve current behavior for existing users.
    migrate_user_share_shelfs(engine)

    # Keep full User entity loads below every additive User-column migration.
    # SQLAlchemy selects every mapped column for query(User), so loading rows
    # before a later ALTER makes populated older schemas fail on undeclared
    # physical columns even when the migration only reads role/sidebar_view.

    # Migration to enable duplicates sidebar for existing admin users (one-time)
    try:
        from . import constants
        SIDEBAR_DUPLICATES = constants.SIDEBAR_DUPLICATES

        migration_dir = os.path.join(constants.CONFIG_DIR, ".cwa_migrations")
        migration_marker = os.path.join(migration_dir, "duplicates_sidebar_v1")

        if not os.path.isfile(migration_marker):
            # Check if any admin users don't have duplicates enabled
            admin_users = _session.query(User).filter(
                User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN
            ).all()
            for user in admin_users:
                if not (user.sidebar_view & SIDEBAR_DUPLICATES):
                    user.sidebar_view |= SIDEBAR_DUPLICATES
                    print(f"[Migration] Enabled duplicates sidebar for admin user: {user.name}")

            _session.commit()
            try:
                os.makedirs(migration_dir, exist_ok=True)
                with open(migration_marker, "w", encoding="utf-8") as marker:
                    marker.write(datetime.now(timezone.utc).isoformat())
            except Exception as marker_error:
                print(
                    f"[Migration] Warning: Could not persist duplicates sidebar migration marker: {marker_error}",
                    flush=True,
                )
    except Exception as e:
        print(f"[Migration] Warning: Could not update duplicates sidebar setting: {e}")

    # Migration to enable favorites sidebar for existing users (one-time) — fork #27
    try:
        from . import constants
        SIDEBAR_FAVORITES = constants.SIDEBAR_FAVORITES

        migration_dir = os.path.join(constants.CONFIG_DIR, ".cwa_migrations")
        migration_marker = os.path.join(migration_dir, "favorites_sidebar_v1")

        if not os.path.isfile(migration_marker):
            # Favorites is a general per-user feature, so enable it for every
            # existing user (not just admins) — otherwise the new sidebar bit
            # would be off for accounts created before this release.
            for user in _session.query(User).all():
                if not (user.sidebar_view & SIDEBAR_FAVORITES):
                    user.sidebar_view |= SIDEBAR_FAVORITES
            _session.commit()
            try:
                os.makedirs(migration_dir, exist_ok=True)
                with open(migration_marker, "w", encoding="utf-8") as marker:
                    marker.write(datetime.now(timezone.utc).isoformat())
            except Exception as marker_error:
                print(
                    f"[Migration] Warning: Could not persist favorites sidebar migration marker: {marker_error}",
                    flush=True,
                )
    except Exception as e:
        print(f"[Migration] Warning: Could not update favorites sidebar setting: {e}")
        _session.rollback()


def rollback_user_library_schema(engine):
    """Remove the #1939 schema additions, safely and idempotently.

    This is an explicit downgrade hook because this project uses startup
    migrations rather than Alembic. Membership data is discarded by design;
    all Kobo ownership, annotations, shelves, and progress tables are left
    untouched. Supported SQLite versions provide ``DROP COLUMN``.
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    tables = set(inspector.get_table_names())
    if "user" in tables:
        # Strip the permission bit before older code (which does not know it)
        # reads the role mask.
        _run_ddl_with_retry(
            engine,
            "UPDATE user SET role = role & -513 WHERE role & 512 = 512",
        )
        user_columns = {column["name"] for column in inspector.get_columns("user")}
        for column_name in (
            "library_auto_add_after",
            "library_rule",
            "my_library_intro_dismissed",
            "user_library_seeded",
            "has_own_library",
        ):
            if column_name in user_columns:
                _run_ddl_with_retry(
                    engine, "ALTER TABLE user DROP COLUMN %s" % column_name
                )
    if "user_library_book" in tables:
        _run_ddl_with_retry(engine, "DROP TABLE user_library_book")
    if "user_library_rule_match" in tables:
        _run_ddl_with_retry(engine, "DROP TABLE user_library_rule_match")

def migrate_oauth_provider_table(engine, _session):
    """Ensure every migration-managed column on oauthProvider exists.

    Instances upgraded across several releases can reach a *partial* column
    state — e.g. ``oauth_base_url`` present but ``oauth_authorize_url`` missing.
    Introspect the live schema and add only the columns that are actually
    missing, one ALTER per statement, so the migration repairs any partial
    state and stays idempotent across restarts (fork #354).

    The old probe-by-proxy form queried a single column as a stand-in for its
    whole group, so a partially-migrated DB passed the probe and the missing
    columns were never added — OAuth init then failed on the missing column
    and ``/admin/config`` returned 500.
    """
    from sqlalchemy import inspect as sa_inspect
    inspector = sa_inspect(engine)
    if "oauthProvider" not in inspector.get_table_names():
        return  # table is created fresh from the model with every column present
    existing = {c["name"] for c in inspector.get_columns("oauthProvider")}
    managed_columns = [
        ("oauth_base_url", "String DEFAULT NULL"),
        ("oauth_authorize_url", "String DEFAULT NULL"),
        ("oauth_token_url", "String DEFAULT NULL"),
        ("oauth_userinfo_url", "String DEFAULT NULL"),
        ("oauth_admin_group", "String DEFAULT NULL"),
        ("oauth_group_claim", "String DEFAULT 'groups'"),
        ("oauth_allowed_groups", "String DEFAULT NULL"),
        ("oauth_require_group", "Boolean DEFAULT 0"),
        ("oauth_default_role", "SmallInteger DEFAULT NULL"),
        ("metadata_url", "String DEFAULT NULL"),
        ("scope", "String DEFAULT 'openid profile email'"),
        ("username_mapper", "String DEFAULT 'preferred_username'"),
        ("email_mapper", "String DEFAULT 'email'"),
        ("login_button", "String DEFAULT 'OpenID Connect'"),
    ]
    for col, coltype in managed_columns:
        if col not in existing:
            # One ALTER per call so a stray duplicate column can't roll back the
            # rest, and tolerate "duplicate column name" per column: a concurrent
            # boot (gunicorn pre-fork) or a column present-but-absent-from-snapshot
            # can make ADD COLUMN raise it. Without swallowing it here the error
            # propagates and aborts every remaining column for a full boot cycle
            # (fork #354 / PR #355 hardening). Treat it as already-applied.
            try:
                _run_ddl_with_retry(engine, "ALTER TABLE oauthProvider ADD column '{}' {}".format(col, coltype))
            except exc.OperationalError as e:
                if "duplicate column name" not in str(e).lower():
                    raise


def migrate_config_table(engine, _session):
    """Migrate configuration table to add new authentication columns"""
    _ensure_kobo_two_way_gate_columns(engine)
    if not engine or not _session:
            _safe_session_rollback(_session, "settings.config_reverse_proxy_auto_create_users")
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE settings ADD column 'config_reverse_proxy_auto_create_users' Boolean DEFAULT 0",
            )
    try:
        # Test if the new column exists
        _session.execute(text("SELECT config_oauth_redirect_host FROM settings LIMIT 1"))
        _session.commit()
    except exc.OperationalError:  # Column doesn't exist
        try:
            with engine.connect() as conn:
                trans = conn.begin()
                conn.execute(text("ALTER TABLE settings ADD column 'config_oauth_redirect_host' String DEFAULT ''"))
                trans.commit()
        except Exception as e:
            log.error("Failed to add config_oauth_redirect_host column: %s", e)
            # Don't raise - let CWA continue without this feature
            pass

    # Add reverse proxy auto-create users configuration
    try:
        # Test if the new column exists
        _session.execute(text("SELECT config_reverse_proxy_auto_create_users FROM settings LIMIT 1"))
        _session.commit()
    except exc.OperationalError:  # Column doesn't exist
        try:
            with engine.connect() as conn:
                trans = conn.begin()
                conn.execute(text("ALTER TABLE settings ADD column 'config_reverse_proxy_auto_create_users' Boolean DEFAULT 0"))
                trans.commit()
        except Exception as e:
            log.error("Failed to add config_reverse_proxy_auto_create_users column: %s", e)
            # Don't raise - let CWA continue without this feature
            pass

    # Fork #225 (@froggybottomboys): server-wide announcement banner.
    try:
        _session.execute(text("SELECT config_server_announcement FROM settings LIMIT 1"))
        _session.commit()
    except exc.OperationalError:  # Column doesn't exist
        try:
            _safe_session_rollback(_session, "settings.config_server_announcement")
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE settings ADD column 'config_server_announcement' String DEFAULT ''",
            )
        except Exception as e:
            log.error("Failed to add config_server_announcement column: %s", e)
            pass

    # Fork #323 (@olskar): admin-set custom CSS injected site-wide.
    try:
        _session.execute(text("SELECT config_custom_css FROM settings LIMIT 1"))
        _session.commit()
    except exc.OperationalError:  # Column doesn't exist
        try:
            _safe_session_rollback(_session, "settings.config_custom_css")
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE settings ADD column 'config_custom_css' String DEFAULT ''",
            )
        except Exception as e:
            log.error("Failed to add config_custom_css column: %s", e)
            pass

    # Issue #1402: support destinations must retain the current project-link
    # behavior on upgrade. The PRAGMA-guarded helper makes startup re-entry safe
    # and ensures legacy rows receive the same default as newly-created settings.
    for column_name, ddl in (
        ("config_show_project_support", "config_show_project_support BOOLEAN NOT NULL DEFAULT 1"),
        ("config_support_url", "config_support_url VARCHAR DEFAULT ''"),
        ("config_support_label", "config_support_label VARCHAR DEFAULT ''"),
    ):
        try:
            _add_column_if_missing(engine, "settings", column_name, ddl)
        except Exception as error:
            log.error("Failed to add %s column: %s", column_name, error)

    # Add LDAP auto-create users configuration
    try:
        # Test if the new column exists
        _session.execute(text("SELECT config_ldap_auto_create_users FROM settings LIMIT 1"))
        _session.commit()
    except exc.OperationalError:  # Column doesn't exist
        try:
            _safe_session_rollback(_session, "settings.config_ldap_auto_create_users")
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE settings ADD column 'config_ldap_auto_create_users' Boolean DEFAULT 1",
            )
        except Exception as e:
            log.error("Failed to add config_ldap_auto_create_users column: %s", e)
            # Don't raise - let CWA continue without this feature
            pass


def migrate_magic_shelf_table(engine, _session):
    """Migrate magic_shelf table to add new columns."""
    # Check and add is_system column
    try:
        _session.query(exists().where(MagicShelf.is_system)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "magic_shelf.is_system")
        _run_ddl_with_retry(engine, "ALTER TABLE magic_shelf ADD column 'is_system' Boolean DEFAULT 0")
    
    # Check and add kobo_sync column
    try:
        _session.query(exists().where(MagicShelf.kobo_sync)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "magic_shelf.kobo_sync")
        _run_ddl_with_retry(engine, "ALTER TABLE magic_shelf ADD column 'kobo_sync' Boolean DEFAULT 0")

    # Check and add default_sort column
    try:
        _session.query(exists().where(MagicShelf.default_sort.isnot(None))).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "magic_shelf.default_sort")
        _run_ddl_with_retry(engine, "ALTER TABLE magic_shelf ADD column 'default_sort' String")


def _magic_shelf_utc_naive(value):
    """Compare stored timestamps as naive UTC whether or not tzinfo survived."""
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def migrate_magic_shelf_relative_dates(_session):
    """Upgrade only recognizable, unchanged frozen system rules, once per DB."""
    try:
        if _session.get(MagicShelfRelativeDateMigration, 1) is not None:
            _session.commit()  # Release the read transaction before later DDL.
            return

        # The frozen legacy shape, deliberately not read from
        # SYSTEM_SHELF_TEMPLATES: later template edits must not change what
        # this one-shot upgrade recognises.
        legacy_templates = {
            'Recently Added': ('timestamp', 30),
            'Recent Publications': ('pubdate', 730),
        }
        shelves = _session.query(MagicShelf).filter(
            MagicShelf.is_system.is_(True),
            MagicShelf.name.in_(legacy_templates),
        ).all()
        updated = 0
        for shelf in shelves:
            created = _magic_shelf_utc_naive(shelf.created)
            # A Kobo-synced shelf has been delivering every book since its
            # frozen date. Narrowing it would archive those books off the
            # device on the next sync, so its owner opts in by editing it.
            if created is None or shelf.kobo_sync:
                continue
            field, days = legacy_templates[shelf.name]
            expected = {'condition': 'AND', 'rules': [{
                'id': field, 'field': field, 'type': 'date', 'input': 'text',
                'operator': 'greater', 'value': None,
            }]}
            rules = shelf.rules
            try:
                rule = rules['rules'][0]
                frozen = datetime.strptime(rule['value'], '%Y-%m-%d').date()
                creation_cutoff = (created - timedelta(days=days)).date()
            except (KeyError, IndexError, TypeError, ValueError, OverflowError):
                continue
            # Saving unchanged through the classic editor adds valid=true and
            # reports the field's schema type, datetime; the rule is the same.
            expected['rules'][0].update(value=rule['value'], type=rule.get('type'))
            if rule.get('type') not in ('date', 'datetime'):
                continue
            if {key: value for key, value in rules.items() if key != 'valid'} != expected:
                continue
            # The old default froze its date when the server process imported
            # the template, which is at or before the shelf was created. A
            # shelf created during a startup migration carries exactly
            # created - days; one created for an account added days later
            # carries an earlier date. That earlier date is only trusted when
            # the row was never modified after insert: an owner may have typed
            # their own date into the editor, and that must not be overwritten.
            modified = _magic_shelf_utc_naive(shelf.last_modified)
            untouched = modified is not None and abs(modified - created) <= timedelta(seconds=5)
            if frozen != creation_cutoff and not (frozen < creation_cutoff and untouched):
                continue
            expected['rules'][0].update(
                type='datetime', operator='in_last_days', value=str(days),
            )
            shelf.rules = expected
            updated += 1
            # The cache needs no reset: shelf reads re-run the live query.

        _session.add(MagicShelfRelativeDateMigration(id=1))
        _session.commit()
        log.info("Updated %d frozen system magic shelves to rolling dates", updated)
    except (exc.SQLAlchemyError, ValueError, TypeError):
        _session.rollback()
        log.exception("Rolling system magic shelf migration failed; will retry next startup")


def migrate_kobo_synced_book_uuid(engine, _session):
    """Add delivery-time UUID retention to the existing Kobo sync ledger."""
    with engine.begin() as conn:
        table = conn.execute(text(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='kobo_synced_books'"
        )).fetchone()
        if table is None:
            return
        columns = {
            row[1] for row in conn.execute(
                text("PRAGMA table_info(kobo_synced_books)"))
        }
        if "book_uuid" in columns:
            return
    try:
        _run_ddl_with_retry(
            engine,
            "ALTER TABLE kobo_synced_books ADD COLUMN book_uuid VARCHAR(64)",
        )
    except exc.OperationalError as error:
        if "duplicate column" not in str(error).lower():
            raise


def migrate_kobo_unique_constraints(engine, _session):
    """One-time migration: dedupe + uniquify (user_id, book_id) on Kobo
    state tables (audit 2026-05-11).

    Race condition: ``get_or_create_reading_state`` does read-then-write
    without locking, so two concurrent Kobo PUTs to /v1/library/<uuid>/state
    can both miss the existing row and both insert. The next read returns
    multiple rows -> ``.one_or_none()`` raises MultipleResultsFound ->
    500 to the device, which then retries forever.

    The fix has two parts:

    1. This migration: dedupe any existing duplicates, then create a
       UNIQUE index on (user_id, book_id) so the DB rejects future races.
       Winner per duplicate group is the row with the newest
       ``last_modified`` (so the user's most recent reading position
       survives). Child rows (KoboBookmark, KoboStatistics) are
       reparented to the winning KoboReadingState; orphaned child rows
       (the losers' children) are deleted only after their non-null
       fields are merged into the winner's children — newest LM wins
       per child too.

    2. ``get_or_create_reading_state`` switches to an atomic
       INSERT ... ON CONFLICT(user_id, book_id) DO NOTHING upsert so
       the race itself can't produce a duplicate even before the DB
       constraint trips.

    Idempotent: gated by a marker file in CONFIG_DIR/.cwa_migrations/
    so it runs at most once per install.
    """
    from sqlalchemy import inspect as sa_inspect
    marker_path = os.path.join(constants.CONFIG_DIR, ".cwa_migrations",
                               "kobo_unique_constraints_v1")
    if os.path.isfile(marker_path):
        return

    inspector = sa_inspect(engine)
    tables_present = set(inspector.get_table_names())

    # All four tables share the (user_id, book_id) shape. Dedupe rules
    # differ slightly per table; see _dedupe_* helpers below.
    plan = [
        ("kobo_reading_state", _dedupe_kobo_reading_state,
         "uq_kobo_reading_state_user_book"),
        ("book_read_link", _dedupe_book_read_link,
         "uq_book_read_link_user_book"),
        ("kobo_synced_books", _dedupe_kobo_synced_books,
         "uq_kobo_synced_books_user_book"),
        ("archived_book", _dedupe_archived_book,
         "uq_archived_book_user_book"),
    ]

    try:
        for table_name, dedupe_fn, index_name in plan:
            if table_name not in tables_present:
                continue
            removed = dedupe_fn(_session)
            if removed:
                log.info(
                    "[kobo-unique-migration] %s: merged %d duplicate row(s)",
                    table_name, removed,
                )
        _session.commit()
    except Exception as e:
        log.error("[kobo-unique-migration] dedupe failed: %s", e)
        _safe_session_rollback(_session, "kobo_unique_constraints/dedupe")
        return

    # Now that duplicates are gone, create the UNIQUE indexes. SQLite
    # doesn't support ALTER TABLE ADD CONSTRAINT; a UNIQUE INDEX has
    # equivalent semantics for INSERT ... ON CONFLICT routing and is
    # what SQLAlchemy's UniqueConstraint generates on new installs.
    ddl = [
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_kobo_reading_state_user_book "
        "ON kobo_reading_state(user_id, book_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_book_read_link_user_book "
        "ON book_read_link(user_id, book_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_kobo_synced_books_user_book "
        "ON kobo_synced_books(user_id, book_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_archived_book_user_book "
        "ON archived_book(user_id, book_id)",
    ]
    # Skip statements for tables that don't exist yet (fresh install path
    # where add_missing_tables hasn't run create_all on a particular
    # table — defensive only; current order has add_missing_tables first).
    ddl = [s for s in ddl
           if s.split(" ON ")[1].split("(")[0] in tables_present]
    try:
        _run_ddl_with_retry(engine, ddl)
    except Exception as e:
        log.error("[kobo-unique-migration] index creation failed: %s", e)
        return

    try:
        os.makedirs(os.path.dirname(marker_path), exist_ok=True)
        with open(marker_path, "w", encoding="utf-8") as fh:
            fh.write(datetime.now(timezone.utc).isoformat())
    except OSError as e:
        # Marker is a perf optimization, not correctness — the migration
        # is idempotent because the indexes already exist and dedupe is
        # a no-op on a clean DB. Log but continue.
        log.warning(
            "[kobo-unique-migration] could not write marker %s: %s",
            marker_path, e,
        )


def _dedupe_kobo_reading_state(_session):
    """Pick winner per (user, book): newest last_modified. Reparent
    KoboBookmark + KoboStatistics children to the winner, merging
    non-null fields from losers' children (newest LM wins per child).
    Returns count of losing rows deleted.
    """
    dup_groups = _find_duplicate_groups(_session, KoboReadingState)
    deleted = 0
    for (user_id, book_id), rows in dup_groups.items():
        # Sort by last_modified DESC, NULL last; then id DESC as tiebreak.
        rows.sort(
            key=lambda r: (
                r.last_modified or datetime.min.replace(tzinfo=timezone.utc),
                r.id,
            ),
            reverse=True,
        )
        winner, losers = rows[0], rows[1:]
        for loser in losers:
            _merge_kobo_bookmark(_session, winner, loser)
            _merge_kobo_statistics(_session, winner, loser)
            _session.delete(loser)
            deleted += 1
    if deleted:
        _session.flush()
    return deleted


def _merge_kobo_bookmark(_session, winner, loser):
    """Merge loser.current_bookmark into winner.current_bookmark.
    Newest last_modified wins per field; non-null beats null when LM
    is missing. Loser's bookmark is left dangling (will be cascade-
    deleted when loser KoboReadingState is deleted).
    """
    if loser.current_bookmark is None:
        return
    if winner.current_bookmark is None:
        # Steal the row outright. Re-point its FK.
        loser.current_bookmark.kobo_reading_state_id = winner.id
        winner.current_bookmark = loser.current_bookmark
        loser.current_bookmark = None
        return
    winning, losing = winner.current_bookmark, loser.current_bookmark
    if (losing.created_at
            and (not winning.created_at
                 or losing.created_at < winning.created_at)):
        winning.created_at = losing.created_at
    if _loser_wins_lm(losing, winning):
        for attr in ("location_source", "location_type", "location_value",
                     "progress_percent", "content_source_progress_percent",
                     "last_modified"):
            setattr(winning, attr, getattr(losing, attr))
    else:
        # Even if winner's bookmark is newer overall, prefer non-null
        # losing fields if the winner has nulls there (defensive).
        for attr in ("location_source", "location_type", "location_value",
                     "progress_percent", "content_source_progress_percent"):
            if (getattr(winning, attr) is None
                    and getattr(losing, attr) is not None):
                setattr(winning, attr, getattr(losing, attr))


def _merge_kobo_statistics(_session, winner, loser):
    if loser.statistics is None:
        return
    if winner.statistics is None:
        loser.statistics.kobo_reading_state_id = winner.id
        winner.statistics = loser.statistics
        loser.statistics = None
        return
    winning, losing = winner.statistics, loser.statistics
    if _loser_wins_lm(losing, winning):
        for attr in ("remaining_time_minutes", "spent_reading_minutes",
                     "last_modified"):
            setattr(winning, attr, getattr(losing, attr))
    else:
        for attr in ("remaining_time_minutes", "spent_reading_minutes"):
            if (getattr(winning, attr) is None
                    and getattr(losing, attr) is not None):
                setattr(winning, attr, getattr(losing, attr))


def _dedupe_book_read_link(_session):
    """Preserve legacy status ordering unless a paused choice is involved.

    When any duplicate is paused, the newest explicit choice clock wins, so neither a
    paused choice nor a later explicit resume is lost. Sum start counters from
    losers into the winner so the user doesn't lose their read-counter total.
    """
    dup_groups = _find_duplicate_groups(_session, ReadBook)
    deleted = 0
    for (user_id, book_id), rows in dup_groups.items():
        has_paused = any(r.read_status in (ReadBook.STATUS_DID_NOT_FINISH,
                                           ReadBook.STATUS_ON_HOLD) for r in rows)
        rows.sort(
            key=lambda r: (
                # Paused states are choices, not ordinal progress. A newer
                # explicit resume must also survive duplicate recovery.
                (0 if has_paused else r.read_status or 0),
                ((r.read_status_choice_at if has_paused else r.last_modified)
                 or datetime.min).replace(tzinfo=None),
                (r.read_status in (ReadBook.STATUS_DID_NOT_FINISH,
                                   ReadBook.STATUS_ON_HOLD)) if has_paused else False,
                r.times_started_reading or 0,
                r.id,
            ),
            reverse=True,
        )
        winner, losers = rows[0], rows[1:]
        chosen_clock = winner.last_modified
        if winner.read_status == ReadBook.STATUS_FINISHED:
            finishes = [r.read_finished_at for r in rows
                        if r.read_status == ReadBook.STATUS_FINISHED and r.read_finished_at is not None]
            if finishes:
                winner.read_finished_at = max(finishes, key=lambda stamp: stamp.replace(tzinfo=None))
        if not has_paused:
            known_choices = [r.read_status_choice_at for r in rows if r.read_status_choice_at is not None]
            if known_choices:
                winner.read_status_choice_at = max(known_choices, key=lambda stamp: stamp.replace(tzinfo=None))
        for loser in losers:
            winner.times_started_reading = (
                (winner.times_started_reading or 0)
                + (loser.times_started_reading or 0)
            )
            if (loser.last_time_started_reading is not None and
                (winner.last_time_started_reading is None or
                 loser.last_time_started_reading > winner.last_time_started_reading)):
                winner.last_time_started_reading = loser.last_time_started_reading
            _session.delete(loser)
            deleted += 1
        if has_paused:
            winner.last_modified = chosen_clock
            flag_modified(winner, "last_modified")
    if deleted:
        _session.flush()
    return deleted


def _dedupe_kobo_synced_books(_session):
    """No payload to merge — just keep one row (lowest id) per (user, book)."""
    dup_groups = _find_duplicate_groups(_session, KoboSyncedBooks)
    deleted = 0
    for (user_id, book_id), rows in dup_groups.items():
        rows.sort(key=lambda r: r.id)
        for loser in rows[1:]:
            _session.delete(loser)
            deleted += 1
    if deleted:
        _session.flush()
    return deleted


def _dedupe_archived_book(_session):
    """ArchivedBook winner: is_archived=True takes precedence over False
    (archived is the more-recent semantic signal), then newest LM, then
    highest id.
    """
    dup_groups = _find_duplicate_groups(_session, ArchivedBook)
    deleted = 0
    for (user_id, book_id), rows in dup_groups.items():
        rows.sort(
            key=lambda r: (
                1 if r.is_archived else 0,
                r.last_modified or datetime.min.replace(tzinfo=timezone.utc),
                r.id,
            ),
            reverse=True,
        )
        for loser in rows[1:]:
            _session.delete(loser)
            deleted += 1
    if deleted:
        _session.flush()
    return deleted


def _find_duplicate_groups(_session, model):
    """Return dict {(user_id, book_id): [rows]} for groups with size >= 2."""
    from sqlalchemy import func as sa_func
    dup_keys = (
        _session.query(model.user_id, model.book_id)
        .group_by(model.user_id, model.book_id)
        .having(sa_func.count(model.id) > 1)
        .all()
    )
    groups = {}
    for user_id, book_id in dup_keys:
        rows = (
            _session.query(model)
            .filter(model.user_id == user_id, model.book_id == book_id)
            .all()
        )
        groups[(user_id, book_id)] = rows
    return groups


def _loser_wins_lm(loser, winner):
    """True if loser.last_modified > winner.last_modified (strictly newer)."""
    lo = getattr(loser, "last_modified", None)
    wn = getattr(winner, "last_modified", None)
    if lo is None:
        return False
    if wn is None:
        return True
    return lo > wn


def migrate_kobo_deleted_book(engine, _session):
    """Create the kobo_deleted_book tombstone table if it doesn't exist.

    Idempotent: gated by a marker file in CONFIG_DIR/.cwa_migrations/ so
    it runs at most once per install. The marker is a perf optimization,
    not correctness — the underlying DDL uses CREATE TABLE IF NOT EXISTS
    so re-running is safe.

    Why this table exists: see the KoboDeletedBook model docstring.
    Captures (user_id, book_uuid, deleted_at) at the moment a book is
    deleted, so HandleSyncRequest can emit an archived ChangedEntitlement on the
    next sync per affected user — the existing two-way deletion logic
    can only handle books removed from kobo_sync shelves, not hard
    deletes from the calibre library.
    """
    from sqlalchemy import inspect as sa_inspect
    marker_path = os.path.join(constants.CONFIG_DIR, ".cwa_migrations",
                               "kobo_deleted_book_v1")
    if os.path.isfile(marker_path):
        return

    inspector = sa_inspect(engine)
    if "kobo_deleted_book" not in inspector.get_table_names():
        try:
            KoboDeletedBook.__table__.create(engine, checkfirst=True)
        except Exception as e:
            log.error("[kobo-deleted-book-migration] create_all failed: %s", e)
            return

    # Indexes for the sync query path: (user_id, deleted_at) covers the
    # "rows for current_user where deleted_at > cursor" pattern.
    try:
        _run_ddl_with_retry(
            engine,
            "CREATE INDEX IF NOT EXISTS idx_kobo_deleted_book_user_deleted "
            "ON kobo_deleted_book(user_id, deleted_at)",
        )
    except Exception as e:
        log.warning("[kobo-deleted-book-migration] index creation failed: %s", e)

    try:
        os.makedirs(os.path.dirname(marker_path), exist_ok=True)
        with open(marker_path, "w", encoding="utf-8") as fh:
            fh.write(datetime.now(timezone.utc).isoformat())
    except OSError as e:
        log.warning(
            "[kobo-deleted-book-migration] could not write marker %s: %s",
            marker_path, e,
        )


def migrate_kobo_magic_shelf_intent(engine, _session):
    """One-time: turn on the global 'Sync Magic Shelves to Kobo' setting on
    installs where per-shelf intent already exists (fork #359).

    config_kobo_sync_magic_shelves ships default-False, but the magic-shelf
    edit UI let users tick the per-shelf "Enable Kobo sync" checkbox with the
    global flag off — the intent was then silently swallowed: no delivery, no
    collections, and a DeletedTag tombstone per shelf on every sync.
    @recruiterguy lived this across v4.0.76 → v4.0.155 (#359). The per-shelf
    checkbox IS the user's expressed intent; where any shelf carries it, the
    feature should be on.

    Runs once per install (marker file), so an admin who later disables the
    global setting deliberately is never re-flipped. If the settings table
    doesn't yet have the column (upgrade from a pre-flag schema — config_sql
    adds it AFTER ub migrations on first boot), the OperationalError path
    leaves the marker unwritten so the flip retries on the next boot.
    """
    marker_path = os.path.join(constants.CONFIG_DIR, ".cwa_migrations",
                               "kobo_magic_shelf_intent_v1")
    if os.path.isfile(marker_path):
        return

    def _write_marker():
        os.makedirs(os.path.dirname(marker_path), exist_ok=True)
        with open(marker_path, "w", encoding="utf-8") as fh:
            fh.write(datetime.now(timezone.utc).isoformat())

    try:
        with engine.connect() as conn:
            intent = conn.execute(text(
                "SELECT COUNT(*) FROM magic_shelf WHERE kobo_sync = 1"
            )).scalar()
            if intent:
                flipped = conn.execute(text(
                    "UPDATE settings SET config_kobo_sync_magic_shelves = 1 "
                    "WHERE config_kobo_sync_magic_shelves = 0 "
                    "   OR config_kobo_sync_magic_shelves IS NULL"
                ))
                # Marker BEFORE commit: the flip and its never-again guard
                # must land together. If the marker can't be written (e.g.
                # read-only /config), abort WITHOUT committing — flipping
                # while unable to record it would re-override a deliberate
                # admin disable on every subsequent boot (Greptile P1 on
                # PR #372). Not flipping is the safe failure: the gated
                # checkbox UI tells users how to enable the setting manually.
                try:
                    _write_marker()
                except OSError as e:
                    log.warning(
                        "[kobo-magic-shelf-intent-migration] marker %s not "
                        "writable (%s) — NOT applying the flag flip; will "
                        "retry next boot.", marker_path, e,
                    )
                    return  # no commit → UPDATE rolls back with the connection
                conn.commit()
                if getattr(flipped, "rowcount", 0):
                    log.info(
                        "[kobo-magic-shelf-intent-migration] %s magic shelves "
                        "are marked for Kobo sync but the global 'Sync Magic "
                        "Shelves to Kobo' setting was off — enabled it so the "
                        "existing per-shelf intent takes effect (#359).",
                        intent,
                    )
                return  # marker already written above
    except exc.OperationalError as e:
        # magic_shelf table or settings column missing — pre-flag schema
        # mid-upgrade. Retry next boot (marker intentionally not written).
        log.warning(
            "[kobo-magic-shelf-intent-migration] deferred (schema not ready "
            "yet, will retry next boot): %s", e,
        )
        return

    # No-intent path: record the decision so it isn't re-evaluated every
    # boot. A marker-write failure here is harmless (re-evaluating "no
    # intent" is a no-op) — log and move on.
    try:
        _write_marker()
    except OSError as e:
        log.warning(
            "[kobo-magic-shelf-intent-migration] could not write marker %s: %s",
            marker_path, e,
        )


def migrate_shelf_table(engine, _session):
    """Ensure Shelf.kobo_sync column exists; backfill DDL if not (legacy
    fork branch — predates the dedicated kobo_sync migrations elsewhere).
    Called from migrate_Database below."""
    try:
        _session.query(exists().where(Shelf.kobo_sync)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "shelf.kobo_sync")
        _run_ddl_with_retry(engine, "ALTER TABLE shelf ADD column 'kobo_sync' Boolean DEFAULT 0")


# Migrate database to current version, has to be updated after every database change. Currently migration from
# maybe 4/5 versions back to current should work.
# Migration is done by checking if relevant columns are existing, and then adding rows with SQL commands
def migrate_user_view_settings_null(engine, _session):
    """One-time normalization of legacy User.view_settings = NULL to '{}'.

    `view_settings` is `Column(JSON, default={})` but SQLAlchemy's
    `default=` only applies on INSERT through the ORM. Rows imported
    from older schemas (pre-2025-01-14 when this column was added
    upstream), or inserted via raw SQL or external admin tools, can
    land with NULL — which then 500s every page consulting
    view_settings (layout.html cover-settings cog, sort prefs, etc.)
    via the unguarded `self.view_settings.get(page)` call in
    get_view_property.

    Idempotent: the UPDATE matches zero rows on subsequent runs.
    No-op when there are no NULL rows. Logs the rowcount so operators
    can see in container logs whether any legacy NULLs existed.
    """
    try:
        result = _session.execute(
            text("UPDATE user SET view_settings = '{}' WHERE view_settings IS NULL")
        )
        _session.commit()
        if getattr(result, "rowcount", 0):
            log.info(
                "[view-settings-null-migration] normalized %d user(s) with NULL view_settings to '{}'",
                result.rowcount,
            )
    except Exception as ex:
        _session.rollback()
        log.error("[view-settings-null-migration] failed: %s", ex)


def migrate_dismissed_duplicate_groups_table(engine, _session):
    """Add the D5 ``duplicate_key`` column to dismissed_duplicate_groups.

    Introspects the live schema and adds only what's missing, so the
    migration is idempotent and repairs partial states (same pattern as
    migrate_oauth_provider_table, fork #354). Existing rows keep a NULL
    duplicate_key and are lazily backfilled by filter_dismissed_groups when
    their group_hash next matches a live group.
    """
    from sqlalchemy import inspect as sa_inspect
    try:
        inspector = sa_inspect(engine)
        if "dismissed_duplicate_groups" not in inspector.get_table_names():
            return  # created fresh from the model with every column present
        existing = {col["name"] for col in inspector.get_columns("dismissed_duplicate_groups")}
        if "duplicate_key" not in existing:
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE dismissed_duplicate_groups ADD COLUMN duplicate_key TEXT",
            )
            print("[dup-dismiss-migration] Added duplicate_key column to dismissed_duplicate_groups", flush=True)
    except Exception as e:
        print(f"[dup-dismiss-migration] Failed to add duplicate_key column: {e}", flush=True)


def migrate_hardcover_match_queue_dedup(engine, _session):
    """Keep only the newest pending Hardcover review row for each book.

    Reviewed history is never selected by the DELETE. The set-based aggregate
    is bounded by the queue table rather than issuing one query per book, and
    the indexes make both runtime exclusion and pending-row upserts efficient.
    Re-running performs no deletes and both index statements are no-ops.
    """
    with engine.begin() as connection:
        table_exists = connection.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' "
            "AND name = 'hardcover_match_queue'"
        )).first()
        if not table_exists:
            return
        deleted = connection.execute(text("""
            DELETE FROM hardcover_match_queue
            WHERE reviewed = 0
              AND id NOT IN (
                  SELECT MAX(queue.id)
                  FROM hardcover_match_queue AS queue
                  JOIN (
                      SELECT book_id, MAX(created_at) AS newest_created_at
                      FROM hardcover_match_queue
                      WHERE reviewed = 0
                      GROUP BY book_id
                  ) AS newest
                    ON newest.book_id = queue.book_id
                   AND newest.newest_created_at = queue.created_at
                  WHERE queue.reviewed = 0
                  GROUP BY queue.book_id
              )
        """)).rowcount

    _run_ddl_with_retry(engine, (
        "CREATE INDEX IF NOT EXISTS "
        "ix_hardcover_match_queue_review_state_book "
        "ON hardcover_match_queue(reviewed, review_action, book_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS "
        "uq_hardcover_match_queue_pending_book "
        "ON hardcover_match_queue(book_id) WHERE reviewed = 0",
    ))
    if deleted:
        log.info(
            "[hardcover-match-queue-migration] removed %d duplicate pending row(s)",
            deleted,
        )


def migrate_my_library_admin_intro_table(engine, _session):
    """Create the single-row my_library_admin_intro table idempotently.

    Fresh installs get it from Base.metadata.create_all; this covers upgraded
    databases. checkfirst=True makes the call a no-op once the table exists.
    """
    try:
        Base.metadata.create_all(
            engine, tables=[MyLibraryAdminIntro.__table__], checkfirst=True,
        )
    except Exception as e:
        print(f"[my-library-intro-migration] Failed to create table: {e}", flush=True)


def migrate_book_cover_preview_table(engine, _session):
    """Create the book_cover_preview table if it doesn't exist.
    Idempotent — `BookCoverPreview.__table__.create(engine, checkfirst=True)`
    no-ops if the table already exists.
    """
    try:
        with engine.connect() as conn:
            has_table = engine.dialect.has_table(conn, "book_cover_preview")
    except Exception:
        # Fall back to the SQLAlchemy 2.0-friendly form if dialect.has_table
        # signature differs across versions.
        has_table = False
    if not has_table:
        BookCoverPreview.__table__.create(engine, checkfirst=True)
        try:
            _run_ddl_with_retry(
                engine,
                "CREATE INDEX IF NOT EXISTS idx_bcp_user_locked ON book_cover_preview(user_id, locked)",
            )
        except Exception as e:
            print(f"[cover-preview-migration] Could not create idx_bcp_user_locked: {e}", flush=True)


def migrate_metadata_value_rule_table(engine, _session):
    """Create the value-map and change-set tables on upgraded app.db files."""
    Base.metadata.create_all(
        engine,
        tables=[MetadataValueRule.__table__, MetadataChangeSet.__table__, MetadataChange.__table__,
                MetadataRuleChange.__table__],
        checkfirst=True,
    )


def migrate_page_bookmark_table(engine, _session):
    """Create the web reader's page bookmarks on upgraded app.db files."""
    Base.metadata.create_all(engine, tables=[PageBookmark.__table__, CrossPointBookmark.__table__], checkfirst=True)


def migrate_user_book_cover_table(engine, _session):
    """Create per-user cover metadata on upgraded app.db files."""
    Base.metadata.create_all(
        engine, tables=[UserBookCover.__table__], checkfirst=True,
    )


def migrate_koreader_pairing_table(engine, _session):
    """Create the e-reader pairing (device grant) table on upgraded app.db
    files, and give one made by an earlier build the columns it lacks.

    Rows already there get NULL in the new columns; they live ten minutes.
    """
    Base.metadata.create_all(
        engine, tables=[KOReaderPairing.__table__], checkfirst=True,
    )
    with engine.connect() as connection:
        columns = {row[1] for row in connection.execute(
            text("PRAGMA table_info(koreader_pairing)"))}
    for name, kind in (("device_id", "VARCHAR(100)"), ("requester_net", "VARCHAR(64)")):
        if name in columns:
            continue
        try:
            _run_ddl_with_retry(
                engine, "ALTER TABLE koreader_pairing ADD COLUMN %s %s" % (name, kind))
        except exc.OperationalError as error:
            if "duplicate column" not in str(error).lower():
                raise
    _run_ddl_with_retry(
        engine,
        "CREATE INDEX IF NOT EXISTS ix_koreader_pairing_requester_net "
        "ON koreader_pairing (requester_net)",
    )


def migrate_user_session_details(engine, _session):
    """Add what the list of signed-in browsers shows to ``user_session``."""
    with engine.connect() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(user_session)"))}
    for name, kind in (("way", "VARCHAR"), ("browser", "VARCHAR"), ("system", "VARCHAR"),
                       ("created_at", "DATETIME"), ("last_used_at", "DATETIME")):
        if not columns or name in columns:
            continue
        try:
            _run_ddl_with_retry(engine, f"ALTER TABLE user_session ADD COLUMN {name} {kind}")
        except exc.OperationalError as error:  # another process may have just added it
            if "duplicate column" not in str(error).lower():
                raise


def migrate_browser_sign_in_table(engine, _session):
    """Create the magic-link request table on upgraded app.db files."""
    Base.metadata.create_all(
        engine, tables=[BrowserSignIn.__table__], checkfirst=True,
    )


def migrate_service_token_table(engine, _session):
    """Create the service-token table (#548) on upgraded app.db files, and add
    ``managed_roles`` (#3350) to one made before it. Tokens already there keep
    NULL, which allows no extra role."""
    Base.metadata.create_all(
        engine, tables=[ServiceToken.__table__], checkfirst=True,
    )
    with engine.connect() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(service_token)"))}
    if "managed_roles" in columns:
        return
    try:
        _run_ddl_with_retry(engine, "ALTER TABLE service_token ADD COLUMN managed_roles VARCHAR")
    except exc.OperationalError as error:  # another process may have just added it
        if "duplicate column" not in str(error).lower():
            raise


def migrate_user_app_password_digest(engine, _session):
    """Give app passwords the digests sign-in looks them up by, on upgraded app.db files.

    Rows already there keep NULL digests; the first sign-in with each fills
    them in (``cps/services/app_passwords.py``). ``IF NOT EXISTS`` and the
    duplicate-column tolerance make this safe on every boot.
    """
    with engine.connect() as connection:
        columns = {row[1] for row in connection.execute(
            text("PRAGMA table_info(user_app_password)"))}
    if not columns:
        return
    for column in ("token_digest", "kosync_key_digest"):
        if column in columns:
            continue
        try:
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE user_app_password ADD COLUMN %s VARCHAR(64)" % column,
            )
        except exc.OperationalError as error:
            if "duplicate column" not in str(error).lower():
                raise
    _run_ddl_with_retry(
        engine,
        "CREATE INDEX IF NOT EXISTS ix_user_app_password_token_digest "
        "ON user_app_password (token_digest)",
    )


def migrate_cover_design_preset_tables(engine, _session):
    """Create the saved-cover-design tables on upgraded app.db files."""
    Base.metadata.create_all(
        engine,
        tables=[CoverDesignPreset.__table__, HiddenCoverDesignPreset.__table__],
        checkfirst=True,
    )


def migrate_notice_tables(engine, _session):
    """Create the generic notice inbox and resumable repair journal idempotently."""
    Base.metadata.create_all(
        engine,
        tables=[
            NoticeEvent.__table__,
            UserNoticeDelivery.__table__,
            KepubPackageRepair.__table__,
        ],
        checkfirst=True,
    )


def migrate_kepub_package_repair_disposition(engine, _session):
    """Add nullable cheap-identity/version fields for terminal dispositions."""
    with engine.begin() as conn:
        table = conn.execute(text(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='kepub_package_repair'"
        )).fetchone()
        if table is None:
            return
        existing = {
            row[1] for row in conn.execute(
                text("PRAGMA table_info(kepub_package_repair)"))
        }

    columns = {
        "source_size": "INTEGER",
        "source_mtime_ns": "INTEGER",
        "source_ctime_ns": "INTEGER",
        "repair_version": "INTEGER",
    }
    for column, column_type in columns.items():
        if column in existing:
            continue
        try:
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE kepub_package_repair ADD COLUMN {} {}".format(
                    column, column_type),
            )
        except exc.OperationalError as error:
            if "duplicate column" not in str(error).lower():
                raise


def migrate_kobo_annotation_sync_h1_columns(engine, _session):
    """H1 Phase 1: extend ``kobo_annotation_sync`` with position + source
    tracking columns for the Kobo highlight import / view / web-reader
    sync pipeline (see notes/KOBO-WEB-READER-ANNOTATIONS-DESIGN.md §1.1).

    Pre-H1 the table only carried Hardcover-sync fields (CWA #1166, #1324):
    ``synced_to_hardcover`` + ``hardcover_journal_id`` + inline
    ``highlighted_text`` / ``highlight_color`` / ``note_text``. H1 reuses
    the same table as the source-of-truth for ALL highlight ingestion
    paths; the columns added here are nullable so existing Hardcover-sync
    rows keep working untouched.

    All ADDs are individually conditional on column-existence, so this
    migration is idempotent — re-running it is a no-op.
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "kobo_annotation_sync" not in inspector.get_table_names():
        # Fresh install — Base.metadata.create_all already produced the
        # full schema; nothing to migrate.
        return

    existing_cols = {c["name"] for c in inspector.get_columns("kobo_annotation_sync")}

    # column name → DDL fragment (must omit leading "ALTER TABLE foo ADD COLUMN")
    pending = [
        ("content_id",                  "content_id VARCHAR"),
        ("start_container_path",        "start_container_path TEXT"),
        ("start_container_child_index", "start_container_child_index INTEGER"),
        ("start_offset",                "start_offset INTEGER"),
        ("end_container_path",          "end_container_path TEXT"),
        ("end_container_child_index",   "end_container_child_index INTEGER"),
        ("end_offset",                  "end_offset INTEGER"),
        ("context_string",              "context_string TEXT"),
        ("chapter_progress",            "chapter_progress REAL"),
        ("cfi_range",                   "cfi_range VARCHAR"),
        ("source",                      "source VARCHAR"),
        ("hidden",                      "hidden BOOLEAN DEFAULT 0"),
    ]

    statements = [
        f"ALTER TABLE kobo_annotation_sync ADD COLUMN {ddl}"
        for col, ddl in pending
        if col not in existing_cols
    ]
    if not statements:
        return

    try:
        _run_ddl_with_retry(engine, statements)
    except Exception as e:
        log.error("[kobo-annotation-sync-h1-migration] ADD COLUMN failed: %s", e)
        return

    # Backfill source='hardcover' for pre-H1 rows so the import path can
    # distinguish them from new ingestion sources without scanning all
    # five Hardcover-specific columns. Only touches rows that didn't get
    # a source set later (idempotent under re-runs).
    try:
        with engine.connect() as conn:
            trans = conn.begin()
            conn.execute(text(
                "UPDATE kobo_annotation_sync SET source = 'hardcover' "
                "WHERE source IS NULL AND synced_to_hardcover = 1"
            ))
            trans.commit()
    except Exception as e:
        log.warning(
            "[kobo-annotation-sync-h1-migration] source backfill failed: %s", e
        )


def _migrate_step1_create_target_table(conn):
    """Create annotation_sync_target table + indexes if not present."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS annotation_sync_target (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            annotation_id     INTEGER NOT NULL,
            target            VARCHAR NOT NULL,
            target_record_id  VARCHAR,
            status            VARCHAR NOT NULL,
            error_message     TEXT,
            last_attempt      DATETIME,
            last_synced       DATETIME,
            created_at        DATETIME NOT NULL,
            updated_at        DATETIME NOT NULL,
            UNIQUE (annotation_id, target),
            FOREIGN KEY (annotation_id) REFERENCES annotation(id) ON DELETE CASCADE
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_ast_target_status "
        "ON annotation_sync_target (target, status)"
    ))


def _migrate_step2_backfill_sync_state(conn):
    """Copy synced_to_hardcover=1 rows into annotation_sync_target.

    Idempotent — WHERE NOT EXISTS so re-runs insert nothing new.
    Returns the row-count actually inserted.
    """
    result = conn.execute(text("""
        INSERT INTO annotation_sync_target
            (annotation_id, target, target_record_id, status,
             last_synced, last_attempt, created_at, updated_at)
        SELECT
            kas.id,
            'hardcover',
            CAST(kas.hardcover_journal_id AS VARCHAR),
            'synced',
            kas.last_synced,
            kas.last_synced,
            kas.last_synced,
            kas.last_synced
        FROM kobo_annotation_sync kas
        WHERE kas.synced_to_hardcover = 1
          AND NOT EXISTS (
              SELECT 1 FROM annotation_sync_target ast
              WHERE ast.annotation_id = kas.id AND ast.target = 'hardcover'
          )
    """))
    return result.rowcount


def _migrate_step3_fix_source_values(conn):
    """Correct source='hardcover' rows to source='kobo'. Idempotent."""
    result = conn.execute(text(
        "UPDATE kobo_annotation_sync SET source = 'kobo' WHERE source = 'hardcover'"
    ))
    return result.rowcount


def _migrate_step4_sanity_check(conn):
    """Refuse destructive steps unless every synced legacy row was backfilled.

    Verifies backfill *completeness* — that no ``synced_to_hardcover = 1`` row
    was left without a matching ``annotation_sync_target`` row — rather than a
    total-count equality. ``annotation_sync_target`` can already hold organic
    ``'hardcover'`` rows written by the live annotation-sync pipeline before
    the rename completed, so its total 'hardcover' count legitimately exceeds
    the legacy synced count. The old ``pre == post`` check falsely assumed the
    target table starts empty and crash-looped on any DB that had ever synced
    annotations to Hardcover (issue #684). This check is anchored on the legacy
    table's synced rows, so unrelated organic rows can't trip it.
    """
    missing = conn.execute(text("""
        SELECT COUNT(*) FROM kobo_annotation_sync kas
        WHERE kas.synced_to_hardcover = 1
          AND NOT EXISTS (
              SELECT 1 FROM annotation_sync_target ast
              WHERE ast.annotation_id = kas.id AND ast.target = 'hardcover'
          )
    """)).scalar()
    if missing:
        raise RuntimeError(
            f"[annotation-decouple-migration] backfill incomplete: "
            f"{missing} synced_to_hardcover=1 row(s) have no matching "
            f"annotation_sync_target 'hardcover' row"
        )


def _migrate_step5_rename_table(conn):
    """Rename kobo_annotation_sync -> annotation."""
    conn.execute(text("ALTER TABLE kobo_annotation_sync RENAME TO annotation"))


def _migrate_step6_rename_indexes(conn):
    """SQLite doesn't have ALTER INDEX RENAME; drop + create."""
    conn.execute(text("DROP INDEX IF EXISTS ix_kobo_annotation_sync_user_annotation"))
    conn.execute(text("DROP INDEX IF EXISTS ix_kobo_annotation_sync_user_book"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_annotation_user_annotation "
        "ON annotation (user_id, annotation_id)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_annotation_user_book "
        "ON annotation (user_id, book_id)"
    ))


def _migrate_step7_drop_old_columns(conn):
    """Drop synced_to_hardcover + hardcover_journal_id columns.

    SQLite >= 3.35 supports DROP COLUMN. Each DROP is guarded by
    column-existence so re-runs are no-ops.
    """
    from sqlalchemy import inspect as sa_inspect
    inspector = sa_inspect(conn)
    cols = {c["name"] for c in inspector.get_columns("annotation")}
    if "synced_to_hardcover" in cols:
        conn.execute(text("ALTER TABLE annotation DROP COLUMN synced_to_hardcover"))
    if "hardcover_journal_id" in cols:
        conn.execute(text("ALTER TABLE annotation DROP COLUMN hardcover_journal_id"))


def migrate_annotation_polymorphic_position(engine, _session):
    """Sub-projects (3)/(4) — add polymorphic position columns to annotation.

    Adds position_type, pdf_page, pdf_quad_json, comic_page. Idempotent.

    Runs AFTER the decouple migration. We query the live SQLite catalog
    via `PRAGMA table_info` (NOT SQLAlchemy's inspector) because the
    inspector's reflection cache can be stale after the preceding
    decouple migration's RENAME — observed on v4.0.130 household host deployment
    where the inspector still saw the dropped `annotation` placeholder
    columns and incorrectly reported `position_type` as already present
    OR (more likely) reported the old kobo_annotation_sync columns
    AND THEN ADD COLUMN failed because the actual table came from
    create_all which had the polymorphic columns from the model.

    Per-statement try/except gives belt-and-suspenders idempotency:
    a duplicate-column-name error on any individual ADD COLUMN is
    caught, logged at INFO, and skipped — the migration completes the
    rest of the columns instead of aborting the whole transaction.
    """
    with engine.begin() as conn:
        # Bail out cleanly if the annotation table doesn't exist yet
        # (fresh install — create_all already produced the full schema).
        rows = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='annotation'"
        )).fetchall()
        if not rows:
            return

        # Query the actual live column set via PRAGMA — the SQLAlchemy
        # inspector cache is unreliable across migrations that RENAME tables.
        existing = {
            row[1] for row in conn.execute(text(
                "PRAGMA table_info(annotation)"
            )).fetchall()
        }
        pending = [
            ("position_type",   "position_type VARCHAR"),
            ("pdf_page",        "pdf_page INTEGER"),
            ("pdf_quad_json",   "pdf_quad_json TEXT"),
            ("comic_page",      "comic_page INTEGER"),
        ]
        added = 0
        for col, ddl in pending:
            if col in existing:
                continue
            try:
                conn.execute(text(f"ALTER TABLE annotation ADD COLUMN {ddl}"))
                added += 1
            except exc.OperationalError as e:
                # Duplicate-column-name means another concurrent path
                # already added it; treat as success, log + continue.
                if "duplicate column" in str(e).lower():
                    log.info(
                        "[annotation-polymorphic-position] column %s already "
                        "present despite PRAGMA check; treating as idempotent",
                        col,
                    )
                    continue
                raise
        if added:
            log.info(
                "[annotation-polymorphic-position] added %d columns", added,
            )


def migrate_annotation_device_origin(engine, _session):
    """Phase 2 (KOReader bridge) — add the nullable ``device_origin_id`` column
    to ``annotation``. Idempotent.

    Same PRAGMA-guarded, per-statement try/except shape as
    :func:`migrate_annotation_polymorphic_position` — query the live SQLite
    catalog (NOT the SQLAlchemy inspector, whose reflection cache is stale
    across the decouple migration's RENAME) so the existence check sees the
    same view as the DDL. Nullable column, zero data risk.
    """
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='annotation'"
        )).fetchall()
        if not rows:
            return
        existing = {
            row[1] for row in conn.execute(text(
                "PRAGMA table_info(annotation)"
            )).fetchall()
        }
        if "device_origin_id" in existing:
            return
        try:
            conn.execute(text("ALTER TABLE annotation ADD COLUMN device_origin_id VARCHAR"))
            log.info("[annotation-device-origin] added device_origin_id column")
        except exc.OperationalError as e:
            if "duplicate column" in str(e).lower():
                log.info(
                    "[annotation-device-origin] column already present despite "
                    "PRAGMA check; treating as idempotent"
                )
            else:
                raise


def migrate_multi_device_annotation_safe_slice(engine, _session):
    """Create the additive registry and timestamp schema.

    The content-id backfill runs only after the Calibre database is available;
    startup reaches this migration before ``calibre_db.init_db()``, so this
    stage cannot prove an annotation's authoritative book UUID.
    """
    Base.metadata.create_all(
        engine,
        tables=[Device.__table__, DeviceIdentity.__table__, AnnotationContentIdMigration.__table__],
        checkfirst=True,
    )
    with engine.begin() as conn:
        if not conn.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='annotation'"
        )).first():
            return
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(annotation)"))}
        if "client_modified_at" not in columns:
            try:
                conn.execute(text("ALTER TABLE annotation ADD COLUMN client_modified_at DATETIME"))
            except exc.OperationalError as error:
                if "duplicate column" not in str(error).lower():
                    raise


def backfill_annotation_content_ids(engine, book_uuid_lookup):
    """Journal and normalize only book-verified legacy annotation ids.

    ``book_uuid_lookup(book_id)`` reads Calibre's authoritative book record.
    Missing books, lookup errors, malformed UUIDs, and filename/book mismatches
    leave the stored value byte-for-byte unchanged. The repair block also
    reverses an earlier unsafe migration when its journaled canonical UUID does
    not belong to the row's actual book and nobody edited the value afterward.
    """
    from .services.annotation_content_id import (
        ContentIdError,
        normalize_content_id,
        normalize_content_id_for_backfill,
    )
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ))}
        if not {"annotation", "annotation_content_id_migration"} <= tables:
            return
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(annotation)"))}
        if not {"id", "book_id", "content_id"} <= columns:
            return
        rows = conn.execute(text(
            "SELECT a.id, a.book_id, a.content_id, "
            "m.original_content_id, m.normalized_content_id "
            "FROM annotation a LEFT JOIN annotation_content_id_migration m "
            "ON m.annotation_row_id=a.id WHERE a.content_id IS NOT NULL"
        )).fetchall()
        changed = 0
        repaired = 0
        for row_id, book_id, current, journal_original, journal_normalized in rows:
            try:
                book_uuid = book_uuid_lookup(book_id)
            except Exception:
                log.warning(
                    "[annotation-content-id] book lookup failed for book %s",
                    book_id, exc_info=True,
                )
                continue
            if not book_uuid:
                continue
            if journal_normalized is not None:
                if current != journal_normalized:
                    continue
                try:
                    normalize_content_id(journal_normalized, book_uuid=book_uuid)
                except ContentIdError:
                    conn.execute(text(
                        "UPDATE annotation SET content_id=:original "
                        "WHERE id=:row_id AND content_id=:normalized"
                    ), {"original": journal_original, "row_id": row_id,
                        "normalized": journal_normalized})
                    conn.execute(text(
                        "DELETE FROM annotation_content_id_migration "
                        "WHERE annotation_row_id=:row_id"
                    ), {"row_id": row_id})
                    current = journal_original
                    repaired += 1
                else:
                    continue
            normalized = normalize_content_id_for_backfill(
                current, book_uuid=book_uuid,
            )
            if normalized == current:
                continue
            conn.execute(text(
                "INSERT OR IGNORE INTO annotation_content_id_migration "
                "(annotation_row_id, original_content_id, normalized_content_id, migrated_at) "
                "VALUES (:row_id, :original, :normalized, :migrated_at)"
            ), {"row_id": row_id, "original": current, "normalized": normalized,
                "migrated_at": datetime.now(timezone.utc)})
            result = conn.execute(text(
                "UPDATE annotation SET content_id=:normalized "
                "WHERE id=:row_id AND content_id=:original"
            ), {"normalized": normalized, "row_id": row_id, "original": current})
            changed += result.rowcount
        if changed or repaired:
            log.info(
                "[annotation-content-id] normalized %d verified row(s); "
                "repaired %d unsafe prior migration(s)", changed, repaired,
            )


def migrate_device_management_slice(engine, _session):
    """Add nullable attribution/routing columns and per-device state."""
    Base.metadata.create_all(
        engine,
        tables=[AnnotationDeviceState.__table__, DeviceRetiredAssignment.__table__],
        checkfirst=True,
    )
    with engine.begin() as conn:
        if not conn.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='annotation'"
        )).first():
            return
        existing = {row[1] for row in conn.execute(text("PRAGMA table_info(annotation)"))}
        additions = (
            ("origin_device_id", "origin_device_id INTEGER REFERENCES device(id) ON DELETE SET NULL"),
            ("assigned_device_id", "assigned_device_id INTEGER REFERENCES device(id) ON DELETE SET NULL"),
            ("routing_revision", "routing_revision INTEGER NOT NULL DEFAULT 1"),
        )
        for name, ddl in additions:
            if name not in existing:
                try:
                    conn.execute(text(f"ALTER TABLE annotation ADD COLUMN {ddl}"))
                except exc.OperationalError as error:
                    if "duplicate column" not in str(error).lower():
                        raise
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_annotation_origin_device ON annotation(origin_device_id)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_annotation_assigned_device ON annotation(assigned_device_id)"
        ))


def migrate_webreader_device_identity_slice(engine, _session):
    """Add the M1 composite origin lookup without loading ORM rows."""
    with engine.begin() as conn:
        if not conn.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='annotation'"
        )).first():
            return
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_annotation_user_book_origin "
            "ON annotation(user_id, book_id, origin_device_id)"
        ))


def migrate_device_reading_position_slice(engine, _session):
    """Install M3's additive per-device position journal before ORM use."""
    Base.metadata.create_all(
        engine,
        tables=[DeviceReadingPosition.__table__],
        checkfirst=True,
    )
    with engine.begin() as conn:
        if not conn.execute(text(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='device_reading_position'"
        )).first():
            return
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_device_reading_position_book "
            "ON device_reading_position(book_id)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_device_reading_position_rehydrate "
            "ON device_reading_position(device_id, rehydrate_needed)"
        ))


def migrate_kobo_device_removal(engine, _session):
    from .migrations.versions.kobo_device_removal import upgrade
    with engine.begin() as connection:
        upgrade(connection)


def migrate_device_sleep_screen(engine, _session):
    """Add a capability observation without changing existing devices."""
    _add_column_if_missing(engine, "device", "sleep_screen_capability",
                           "sleep_screen_capability JSON")
    DeviceSleepScreen.__table__.create(engine, checkfirst=True)
    _add_column_if_missing(engine, "device_sleep_screen", "fit", "fit VARCHAR(8)")


def migrate_device_share_place(engine, _session):
    """Add opt-in sharing and nullable device status without rewriting rows.

    SQLite's column default makes every existing device (and future raw SQL
    insert) start off. Only missing columns are added, so repeated or partial
    upgrades preserve subsequent sharing choices and recorded status.
    """
    # Keep this legacy device-upgrade entry point compatible with the current
    # Device model, including callers upgrading an old schema directly.
    if _table_columns(engine, "device"):
        from .migrations.versions.device_book_scope import upgrade as upgrade_device_scope
        with engine.begin() as connection:
            upgrade_device_scope(connection)
    for table, name, ddl in (
        ("device", "share_place", "share_place BOOLEAN NOT NULL DEFAULT 0"),
        ("device", "share_place_enabled_at", "share_place_enabled_at DATETIME"),
        ("device", "align_percent", "align_percent BOOLEAN NOT NULL DEFAULT 0"),
        ("device", "share_highlights", "share_highlights BOOLEAN NOT NULL DEFAULT 0"),
        ("device", "cwng_header_seen_at", "cwng_header_seen_at DATETIME"),
        ("device_reading_position", "reading_status", "reading_status INTEGER"),
        ("device_reading_position", "status_modified_at", "status_modified_at DATETIME"),
        # Spec section 13: the status observation's own receipt (PR 3a).
        ("device_reading_position", "status_received_at", "status_received_at DATETIME"),
    ):
        _add_column_if_missing(engine, table, name, ddl)
    # Spec section 13a: freeze a receipt onto status rows written before
    # status_received_at existed (PR 2, unreleased main). Their own clock keeps
    # main's key exactly; a clockless status takes the row's receipt once, so a
    # later place write cannot re-time it. Idempotent: only NULL receipts move.
    columns = _table_columns(engine, "device_reading_position")
    if columns and {"reading_status", "status_modified_at",
                    "status_received_at"} <= columns:
        _run_ddl_with_retry(engine, (
            "UPDATE device_reading_position SET status_received_at = "
            "COALESCE(status_modified_at, server_modified_at) "
            "WHERE reading_status IS NOT NULL AND status_received_at IS NULL"))


def migrate_kosync_web_place(engine, _session):
    """Bind web exactness additively, without guessing a historical shared CFI."""
    _add_column_if_missing(engine, "kosync_progress", "web_cfi", "web_cfi TEXT")


def migrate_kobo_place_delivery(engine, _session):
    """PR 3b additive, idempotent provenance and inexact-delivery guard."""
    for name, ddl in (
        ("shared_from_koreader", "shared_from_koreader BOOLEAN NOT NULL DEFAULT 0"),
        ("span_kepub_identity", "span_kepub_identity TEXT"),
        ("native_location_value", "native_location_value TEXT"),
        ("native_location_source", "native_location_source TEXT"),
        ("native_location_type", "native_location_type TEXT"),
        ("native_progress_percent", "native_progress_percent FLOAT"),
        ("native_content_source_progress_percent", "native_content_source_progress_percent FLOAT"),
    ):
        _add_column_if_missing(engine, "kobo_bookmark", name, ddl)
    for name, ddl in (
        ("completed_at", "completed_at DATETIME"),
        ("kepub_file_identity", "kepub_file_identity TEXT"),
        ("annotation_empty_start_at", "annotation_empty_start_at DATETIME"),
        ("annotation_set_proven_at", "annotation_set_proven_at DATETIME"),
        ("annotation_set_proven_for", "annotation_set_proven_for DATETIME"),
    ):
        _add_column_if_missing(engine, "kobo_device_book_download", name, ddl)
    _add_column_if_missing(engine, "device_reading_position",
                           "served_shared_received_at",
                           "served_shared_received_at DATETIME")
    _add_column_if_missing(engine, "device_reading_position",
                           "served_shared_at", "served_shared_at DATETIME")
    _add_column_if_missing(engine, "device_reading_position",
                           "location_document", "location_document VARCHAR")
    _run_ddl_with_retry(engine, (
        "CREATE TABLE IF NOT EXISTS kobo_place_echo_guard ("
        "id INTEGER NOT NULL PRIMARY KEY, "
        "device_id INTEGER NOT NULL REFERENCES device (id) ON DELETE CASCADE, "
        "book_id INTEGER NOT NULL, location_value TEXT, location_source TEXT, "
        "progress_percent FLOAT, content_source_progress_percent FLOAT, "
        "shared_received_at DATETIME, armed_at DATETIME NOT NULL, "
        "UNIQUE (device_id, book_id))"))


def migrate_kobo_bookmark_receipt(engine, _session):
    """Add the shared Kobo bookmark's receipt clock and the turn-on nudges.

    Additive, idempotent and resumable. Every writer stamps a receipt, so a
    NULL receipt only ever means a row from before the column existed; each
    startup gives those rows their stored clock capped at that startup's
    instant (no report can have been received later), and leaves every
    receipt already written alone. A startup interrupted after ADD COLUMN is
    therefore completed by the next one. The nudge table is created with
    IF NOT EXISTS so two workers migrating at once both succeed.
    """
    _add_column_if_missing(
        engine, "kobo_bookmark", "server_modified_at",
        "server_modified_at DATETIME")
    _run_ddl_with_retry(engine, (
        "CREATE TABLE IF NOT EXISTS kobo_share_place_nudge ("
        "id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, "
        "device_id INTEGER NOT NULL REFERENCES device (id) ON DELETE CASCADE, "
        "book_id INTEGER NOT NULL, "
        "armed_at DATETIME NOT NULL, "
        "CONSTRAINT uq_kobo_share_place_nudge_device_book "
        "UNIQUE (device_id, book_id))"))
    columns = _table_columns(engine, "kobo_bookmark")
    if not columns or "server_modified_at" not in columns:
        return
    startup_at = datetime.now(timezone.utc).replace(tzinfo=None).strftime(
        "%Y-%m-%d %H:%M:%S.%f")
    # ``startup_at`` is formatted here from the clock, never from input.
    _run_ddl_with_retry(engine, (
        "UPDATE kobo_bookmark SET server_modified_at = CASE "
        f"WHEN last_modified IS NULL OR last_modified > '{startup_at}' "
        f"THEN '{startup_at}' ELSE last_modified END "
        "WHERE server_modified_at IS NULL"))


def migrate_kobo_annotation_seed_pipeline(engine, _session):
    """Install M2's sticky-authority and capture-kind columns before ORM use."""
    Base.metadata.create_all(
        engine,
        tables=[
            KoboAnnotationBookState.__table__,
            KoboAnnotationSeedCapture.__table__,
            KoboAnnotationSeedCapturePage.__table__,
            KoboAnnotationSeedRowBaseline.__table__,
        ],
        checkfirst=True,
    )
    with engine.begin() as conn:
        table_names = {
            row[0] for row in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
                "('kobo_annotation_book_state', 'kobo_annotation_seed_capture')"
            ))
        }
        additions = (
            (
                "kobo_annotation_book_state",
                "ever_authoritative",
                "ever_authoritative BOOLEAN NOT NULL DEFAULT 0",
            ),
            (
                "kobo_annotation_book_state",
                "last_served_device_id",
                "last_served_device_id INTEGER",
            ),
            (
                "kobo_annotation_book_state",
                "last_served_body_gzip",
                "last_served_body_gzip BLOB",
            ),
            (
                "kobo_annotation_book_state",
                "last_served_body_sha256",
                "last_served_body_sha256 VARCHAR(64)",
            ),
            (
                "kobo_annotation_book_state",
                "last_served_etag",
                "last_served_etag TEXT",
            ),
            (
                "kobo_annotation_book_state",
                "last_served_annotation_count",
                "last_served_annotation_count INTEGER",
            ),
            (
                "kobo_annotation_book_state",
                "last_served_authority_revision",
                "last_served_authority_revision INTEGER",
            ),
            (
                "kobo_annotation_book_state",
                "last_served_set_digest",
                "last_served_set_digest VARCHAR(64)",
            ),
            (
                "kobo_annotation_book_state",
                "last_served_at",
                "last_served_at DATETIME",
            ),
            (
                "kobo_annotation_seed_capture",
                "seed_kind",
                "seed_kind TEXT NOT NULL DEFAULT 'upstream_capture' "
                "CHECK (seed_kind IN ('upstream_capture', 'routing_only'))",
            ),
            (
                "kobo_annotation_seed_capture",
                "started_authority_revision",
                "started_authority_revision INTEGER NOT NULL DEFAULT 0",
            ),
            (
                "kobo_annotation_seed_capture",
                "reconciliation_conflict_count",
                "reconciliation_conflict_count INTEGER NOT NULL DEFAULT 0",
            ),
        )
        for table_name, column_name, ddl in additions:
            if table_name not in table_names:
                continue
            existing = {
                row[1] for row in conn.execute(
                    text(f"PRAGMA table_info({table_name})")
                )
            }
            if column_name in existing:
                continue
            try:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {ddl}"))
            except exc.OperationalError as error:
                if "duplicate column" not in str(error).lower():
                    raise

        # Preserve the safety history of databases that reached authority by
        # the hand-run M2 precursor. Raw SQL keeps this pre-ORM per #1950.
        conn.execute(text(
            "UPDATE kobo_annotation_book_state SET ever_authoritative=1 "
            "WHERE authority_status='authoritative' AND ever_authoritative=0"
        ))
        # Before M2, an accepted empty capture with no page evidence could only
        # be the runbook's routing-only seed. Captured empty upstream sets have
        # page evidence and are therefore not rewritten here.
        conn.execute(text(
            "UPDATE kobo_annotation_seed_capture SET seed_kind='routing_only' "
            "WHERE result='accepted' AND annotation_count=0 "
            "AND NOT EXISTS (SELECT 1 FROM kobo_annotation_seed_capture_page p "
            "WHERE p.seed_capture_id=kobo_annotation_seed_capture.id)"
        ))
        # Retain only the newest legacy pending capture for each book before
        # installing the partial unique owner index. Superseded rows are
        # diagnostic history, not reconciliation candidates.
        conn.execute(text(
            "UPDATE kobo_annotation_seed_capture SET result='failed', "
            "completed_at=COALESCE(completed_at, CURRENT_TIMESTAMP), "
            "failure_reason='seed_capture_superseded' "
            "WHERE result='pending' AND id NOT IN ("
            "SELECT MAX(id) FROM kobo_annotation_seed_capture "
            "WHERE result='pending' GROUP BY book_state_id)"
        ))
        conn.execute(text(
            "UPDATE kobo_annotation_seed_capture "
            "SET started_authority_revision=COALESCE(("
            "SELECT authority_revision FROM kobo_annotation_book_state s "
            "WHERE s.id=kobo_annotation_seed_capture.book_state_id), 0) "
            "WHERE started_authority_revision=0 AND result='pending'"
        ))
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_kasc_pending_book_owner "
            "ON kobo_annotation_seed_capture(book_state_id) "
            "WHERE result='pending'"
        ))


_KOBO_TWO_WAY_TABLES = (
    KoboAnnotationMaterialization.__table__,
    KoboAnnotationBookState.__table__,
    KoboOpaqueContentPresentGuard.__table__,
    KoboDeviceBookAnnotationState.__table__,
    KoboAnnotationSeedCapture.__table__,
    KoboAnnotationSeedCapturePage.__table__,
    KoboAnnotationSeedRowBaseline.__table__,
    KoboAnnotationPageSnapshot.__table__,
    KoboAnnotationPageCursor.__table__,
)

_KOBO_TWO_WAY_TABLE_NAMES = tuple(table.name for table in _KOBO_TWO_WAY_TABLES)


def _table_columns(engine, table_name):
    with engine.connect() as conn:
        if not conn.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=:name"
        ), {"name": table_name}).first():
            return None
        return {row[1] for row in conn.execute(text(f"PRAGMA table_info({table_name})"))}


def _add_column_if_missing(engine, table_name, column_name, ddl):
    """PRAGMA-guarded additive DDL with duplicate-column race recovery."""
    columns = _table_columns(engine, table_name)
    if columns is None or column_name in columns:
        return False
    try:
        _run_ddl_with_retry(engine, f"ALTER TABLE {table_name} ADD COLUMN {ddl}")
    except exc.OperationalError as error:
        if "duplicate column" not in str(error).lower():
            raise
        log.info(
            "[kobo-two-way-stage0] %s.%s appeared during migration; treating as idempotent",
            table_name, column_name,
        )
    return True


def migrate_user_share_shelfs(engine):
    """Add the independent own-shelf sharing capability, defaulting on."""
    if engine is None:
        return False
    return _add_column_if_missing(
        engine,
        "user",
        "share_shelfs",
        "share_shelfs BOOLEAN NOT NULL DEFAULT 1",
    )


def _ensure_kobo_two_way_gate_columns(engine):
    """Install both persisted opt-ins without assuming either table exists."""
    if engine is None:
        return
    _add_column_if_missing(
        engine, "user", "kobo_two_way_annotation_sync",
        "kobo_two_way_annotation_sync BOOLEAN NOT NULL DEFAULT 0",
    )
    _add_column_if_missing(
        engine, "settings", "config_kobo_two_way_annotation_sync",
        "config_kobo_two_way_annotation_sync BOOLEAN NOT NULL DEFAULT 0",
    )
    _add_column_if_missing(
        engine, "user", "kobo_two_way_annotation_scope",
        "kobo_two_way_annotation_scope VARCHAR(16) NOT NULL DEFAULT 'all'",
    )
    has_user = _table_columns(engine, "user") is not None
    has_settings = _table_columns(engine, "settings") is not None
    with engine.begin() as conn:
        if has_user:
            conn.execute(text(
                "UPDATE user SET kobo_two_way_annotation_sync=0 "
                "WHERE kobo_two_way_annotation_sync IS NULL"
            ))
            conn.execute(text(
                "UPDATE user SET kobo_two_way_annotation_scope='all' "
                "WHERE kobo_two_way_annotation_scope IS NULL"
            ))
        if has_settings:
            conn.execute(text(
                "UPDATE settings SET config_kobo_two_way_annotation_sync=0 "
                "WHERE config_kobo_two_way_annotation_sync IS NULL"
            ))


def _kobo_stage0_foreign_key_errors(conn):
    """Return only FK violations attributable to Stage 0-owned schema.

    Long-lived app databases can contain unrelated historical orphans because
    SQLite foreign-key enforcement is normally disabled.  Checking the whole
    database here would make an additive migration responsible for data it did
    not create.  Stage 0 owns its seven new tables and the nullable
    ``annotation.last_editor_device_id`` reference; the annotation table's
    older foreign keys are deliberately outside this check.
    """
    existing_tables = {
        row[0] for row in conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ))
    }
    errors = set()
    for table_name in _KOBO_TWO_WAY_TABLE_NAMES:
        if table_name not in existing_tables:
            continue
        try:
            for row in conn.execute(text(f"PRAGMA foreign_key_check({table_name})")):
                errors.add((table_name, *tuple(row)))
        except exc.OperationalError:
            # A pre-existing malformed/rebuilt table can make SQLite reject
            # the diagnostic itself (for example, a lost parent PK). Keep a
            # structural sentinel in the before/after comparison; capability
            # inspection will remain false, but trigger healing can continue.
            errors.add((table_name, "foreign_key_check_unavailable"))

    annotation_columns = (
        {row[1] for row in conn.execute(text("PRAGMA table_info(annotation)"))}
        if "annotation" in existing_tables else set()
    )
    if "last_editor_device_id" in annotation_columns and "device" in existing_tables:
        for row in conn.execute(text(
            "SELECT a.id, a.last_editor_device_id FROM annotation a "
            "LEFT JOIN device d ON d.id=a.last_editor_device_id "
            "WHERE a.last_editor_device_id IS NOT NULL AND d.id IS NULL"
        )):
            errors.add(("annotation.last_editor_device_id", *tuple(row)))
    return errors


def _ensure_kobo_opaque_present_guards(engine):
    """Install and heal the durable opaque-content downgrade guards."""
    statements = [
        "DROP TRIGGER IF EXISTS trg_kabs_opaque_present_sticky",
        "INSERT OR IGNORE INTO kobo_opaque_content_present_guard "
        "(user_id, book_id, first_observed_at) "
        "SELECT user_id, book_id, CURRENT_TIMESTAMP "
        "FROM kobo_annotation_book_state "
        "WHERE opaque_content_status='present'",
        *_KOBO_OPAQUE_GUARD_TRIGGER_DDL,
    ]
    _run_ddl_with_retry(engine, statements)


def backfill_legacy_annotation_types(engine):
    """Fill only NULL types derivable from a recorded web-reader branch.

    The scan and its complete counts are logged before a write transaction is
    opened. Existing values, including future vocabulary this version does not
    know, always win: the candidate scan ignores them and the UPDATE repeats an
    ``annotation_type IS NULL`` guard in case a concurrent writer supplies a
    value after the scan. Rows without a recorded web-reader branch discriminator
    remain NULL, where NULL deliberately means unknown.

    Re-running is safe: after a derived value is stored it is no longer a
    candidate, and no non-NULL value is ever overwritten.
    """
    from .services.annotation_types import derive_legacy_annotation_type

    counts = {
        "total": 0,
        "already_typed": 0,
        "null": 0,
        "derived_note": 0,
        "derived_highlight": 0,
        "unknown": 0,
        "would_update": 0,
        "updated": 0,
    }
    required_columns = {"id", "position_type", "annotation_type"}
    annotation_columns = _table_columns(engine, "annotation")
    if annotation_columns is None or not required_columns.issubset(annotation_columns):
        log.info(
            "[annotation-type-backfill] scan total=0 already_typed=0 null=0 "
            "derived_note=0 derived_highlight=0 unknown=0 would_update=0; "
            "annotation schema is not eligible"
        )
        return counts

    candidates = []
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT id, position_type, annotation_type "
            "FROM annotation ORDER BY id"
        )).fetchall()

    counts["total"] = len(rows)
    for row_id, position_type, annotation_type in rows:
        if annotation_type is not None:
            counts["already_typed"] += 1
            continue
        counts["null"] += 1
        derived = derive_legacy_annotation_type(
            position_type=position_type,
        )
        if derived is None:
            counts["unknown"] += 1
            continue
        counts[f"derived_{derived}"] += 1
        candidates.append({"row_id": row_id, "annotation_type": derived})

    counts["would_update"] = len(candidates)
    log.info(
        "[annotation-type-backfill] scan total=%d already_typed=%d null=%d "
        "derived_note=%d derived_highlight=%d unknown=%d would_update=%d",
        counts["total"],
        counts["already_typed"],
        counts["null"],
        counts["derived_note"],
        counts["derived_highlight"],
        counts["unknown"],
        counts["would_update"],
    )

    if candidates:
        with engine.begin() as conn:
            for candidate in candidates:
                result = conn.execute(text(
                    "UPDATE annotation SET annotation_type=:annotation_type "
                    "WHERE id=:row_id AND annotation_type IS NULL"
                ), candidate)
                counts["updated"] += result.rowcount
    log.info(
        "[annotation-type-backfill] applied=%d planned=%d",
        counts["updated"], counts["would_update"],
    )
    return counts


def migrate_kobo_two_way_annotation_sync(engine, _session):
    """Stage 0 additive schema and conservative legacy-state backfill.

    Existing annotation values are preserved. The only legacy type values
    filled are NULLs whose recorded web-reader branch reproduces today's exact
    writer decision; all other types remain unknown. Every legacy book is
    represented as unseeded/unknown rather than being promoted to authority.
    """
    # Capture existing Stage 0-scoped violations so a repeated or partially
    # completed migration never claims responsibility for historical data.
    with engine.connect() as conn:
        foreign_key_errors_before = _kobo_stage0_foreign_key_errors(conn)
    if foreign_key_errors_before:
        log.warning(
            "[kobo-two-way-stage0] %d pre-existing foreign-key violation(s) "
            "already exist in Stage 0-owned schema; continuing without "
            "attributing them to this migration",
            len(foreign_key_errors_before),
        )

    _ensure_kobo_two_way_gate_columns(engine)

    Base.metadata.create_all(engine, tables=list(_KOBO_TWO_WAY_TABLES), checkfirst=True)

    annotation_columns = _table_columns(engine, "annotation")
    if annotation_columns is not None:
        additions = (
            ("annotation_type", "annotation_type VARCHAR(32)"),
            ("content_revision", "content_revision INTEGER NOT NULL DEFAULT 1"),
            ("server_modified_at", "server_modified_at DATETIME"),
            (
                "last_editor_device_id",
                "last_editor_device_id INTEGER REFERENCES device(id) ON DELETE SET NULL",
            ),
        )
        for column_name, ddl in additions:
            _add_column_if_missing(engine, "annotation", column_name, ddl)

        backfill_legacy_annotation_types(engine)

        with engine.begin() as conn:
            row_count_before = conn.execute(text("SELECT COUNT(*) FROM annotation")).scalar_one()
            conn.execute(text(
                "UPDATE annotation SET content_revision=1 WHERE content_revision IS NULL"
            ))
            conn.execute(text(
                "UPDATE annotation SET server_modified_at=COALESCE(last_synced, created_at) "
                "WHERE server_modified_at IS NULL"
            ))

            existing_states = {
                (row[0], row[1]): row[2]
                for row in conn.execute(text(
                    "SELECT user_id, book_id, content_id FROM kobo_annotation_book_state"
                ))
            }
            used_content_ids = {
                (row[0], row[1]) for row in conn.execute(text(
                    "SELECT user_id, content_id FROM kobo_annotation_book_state"
                ))
            }
            all_group_count = conn.execute(text(
                "SELECT COUNT(*) FROM ("
                "SELECT user_id, book_id FROM annotation GROUP BY user_id, book_id)"
            )).scalar_one()
            groups = conn.execute(text(
                "SELECT a.user_id, a.book_id "
                "FROM annotation a JOIN user u ON u.id=a.user_id "
                "WHERE a.user_id IS NOT NULL AND a.book_id IS NOT NULL "
                "GROUP BY a.user_id, a.book_id"
            )).fetchall()
            skipped_group_count = all_group_count - len(groups)
            if skipped_group_count:
                log.warning(
                    "[kobo-two-way-stage0] skipped %d legacy annotation book "
                    "group(s) with a NULL key or no current user; rows unchanged",
                    skipped_group_count,
                )
            inserted_state_ids = []
            for user_id, book_id in groups:
                if (user_id, book_id) in existing_states:
                    continue
                # annotation.content_id is chapter-scoped (book!!chapter),
                # never the bare Kobo book content id.  Use an explicit
                # non-wire sentinel until a later seed binds live evidence.
                candidate = f"legacy-book:{book_id}"
                if (user_id, candidate) in used_content_ids:
                    candidate = f"legacy-book:{book_id}"
                # Keep the schema's bounded content-id contract even for a
                # non-protocol placeholder.  It remains unseeded and is never
                # emitted to a Kobo device.
                candidate = str(candidate)[:64]
                suffix = 1
                base = candidate
                while (user_id, candidate) in used_content_ids:
                    tail = f":{suffix}"
                    candidate = base[:64 - len(tail)] + tail
                    suffix += 1
                result = conn.execute(text(
                    "INSERT INTO kobo_annotation_book_state "
                    "(user_id, book_id, content_id, authority_status, authority_revision, "
                    "ever_authoritative, "
                    "generation_id, opaque_content_status, updated_at) VALUES "
                    "(:user_id, :book_id, :content_id, 'unseeded', 0, 0, :generation_id, "
                    "'unknown', :updated_at)"
                ), {
                    "user_id": user_id,
                    "book_id": book_id,
                    "content_id": candidate,
                    "generation_id": str(uuid.uuid4()),
                    "updated_at": datetime.now(timezone.utc),
                })
                inserted_state_ids.append(result.lastrowid)
                used_content_ids.add((user_id, candidate))

            row_count_after = conn.execute(text("SELECT COUNT(*) FROM annotation")).scalar_one()
            if row_count_after != row_count_before:
                raise RuntimeError(
                    "Kobo Stage 0 migration changed the annotation row count "
                    f"({row_count_before} -> {row_count_after})"
                )
            missing_states = conn.execute(text(
                "SELECT COUNT(*) FROM ("
                "SELECT a.user_id, a.book_id FROM annotation a "
                "JOIN user u ON u.id=a.user_id "
                "LEFT JOIN kobo_annotation_book_state s "
                "ON s.user_id=a.user_id AND s.book_id=a.book_id "
                "WHERE a.user_id IS NOT NULL AND a.book_id IS NOT NULL "
                "GROUP BY a.user_id, a.book_id HAVING COUNT(DISTINCT s.id) <> 1)"
            )).scalar_one()
            if missing_states:
                # The INSERT path above either creates a row or raises.  A
                # surviving non-one cardinality therefore came from a partial
                # historical table that lacks the current unique constraint.
                log.warning(
                    "[kobo-two-way-stage0] %d eligible legacy annotation book "
                    "group(s) have pre-existing non-canonical authority state; "
                    "no state was promoted by this migration",
                    missing_states,
                )
            unsafe_legacy_state = 0
            if inserted_state_ids:
                inserted_id_sql = ",".join(str(int(row_id)) for row_id in inserted_state_ids)
                unsafe_legacy_state = conn.execute(text(
                    "SELECT COUNT(*) FROM kobo_annotation_book_state "
                    f"WHERE id IN ({inserted_id_sql}) AND ("
                    "authority_status <> 'unseeded' "
                    "OR opaque_content_status <> 'unknown')"
                )).scalar_one()
            if unsafe_legacy_state:
                raise RuntimeError(
                    "Kobo Stage 0 migration created a legacy book state beyond "
                    "unseeded/unknown; refusing an unsafe authority result"
                )
            foreign_key_errors_after = _kobo_stage0_foreign_key_errors(conn)
            new_foreign_key_errors = (
                foreign_key_errors_after - foreign_key_errors_before
            )
            if new_foreign_key_errors:
                raise RuntimeError(
                    "Kobo Stage 0 migration created foreign-key violation(s) "
                    f"for {len(new_foreign_key_errors)} row(s)"
                )
            try:
                global_foreign_key_errors = conn.execute(
                    text("PRAGMA foreign_key_check")
                ).fetchall()
            except exc.OperationalError:
                global_foreign_key_errors = []
                log.warning(
                    "[kobo-two-way-stage0] database-wide foreign-key "
                    "diagnostic is unavailable for a pre-existing schema "
                    "shape; Stage 0 capability remains fail-closed"
                )
            unrelated_foreign_key_errors = [
                row for row in global_foreign_key_errors
                if row[0] not in _KOBO_TWO_WAY_TABLE_NAMES
            ]
            if unrelated_foreign_key_errors:
                log.warning(
                    "[kobo-two-way-stage0] %d pre-existing foreign-key "
                    "violation(s) remain outside Stage 0-owned tables; continuing",
                    len(unrelated_foreign_key_errors),
                )

    # The mutable row plus durable per-book guard cover UPDATE, replacement,
    # and delete/reinsert downgrade attempts.  A deliberate privacy purge
    # erases both records; ordinary state deletion leaves the knowledge guard.
    _ensure_kobo_opaque_present_guards(engine)

    # Drop any memoised Stage 0 capability verdict for this engine. (The cache
    # also revalidates against SQLite's schema_version, so this is belt and
    # braces for the explicit "migration ran" signal.)
    from .services import kobo_annotation_stage0
    kobo_annotation_stage0.invalidate_schema_capable_cache(engine)

    log.info("[kobo-two-way-stage0] additive schema ready; runtime ownership unchanged")


def downgrade_device_management_slice(engine):
    """Manual rollback for the additive, NULL-backfilled management schema."""
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS device_retired_assignment"))
        conn.execute(text("DROP TABLE IF EXISTS annotation_device_state"))
        conn.execute(text("DROP INDEX IF EXISTS ix_annotation_assigned_device"))
        conn.execute(text("DROP INDEX IF EXISTS ix_annotation_origin_device"))
        existing = {row[1] for row in conn.execute(text("PRAGMA table_info(annotation)"))}
        for name in ("routing_revision", "assigned_device_id", "origin_device_id"):
            if name in existing:
                conn.execute(text(f"ALTER TABLE annotation DROP COLUMN {name}"))


def downgrade_multi_device_annotation_safe_slice(engine):
    """Manual rollback; refuses to clobber content ids edited after migration."""
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ))}
        if "annotation_content_id_migration" in tables:
            conflicts = conn.execute(text(
                "SELECT COUNT(*) FROM annotation_content_id_migration m JOIN annotation a "
                "ON a.id=m.annotation_row_id WHERE a.content_id != m.normalized_content_id"
            )).scalar()
            if conflicts:
                raise RuntimeError("content ids changed after migration; refusing lossy downgrade")
            conn.execute(text(
                "UPDATE annotation SET content_id=(SELECT original_content_id FROM "
                "annotation_content_id_migration m WHERE m.annotation_row_id=annotation.id) "
                "WHERE id IN (SELECT annotation_row_id FROM annotation_content_id_migration)"
            ))
            conn.execute(text("DROP TABLE annotation_content_id_migration"))
        if "device_identity" in tables:
            conn.execute(text("DROP TABLE device_identity"))
        if "device" in tables:
            conn.execute(text("DROP TABLE device"))
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(annotation)"))}
        if "client_modified_at" in columns:
            conn.execute(text("ALTER TABLE annotation DROP COLUMN client_modified_at"))


def migrate_annotation_koreader_identity(engine, _session):
    """Add KOReader-native locator columns and enforce merge identity.

    The unique index makes parallel device pushes converge on one canonical
    row.  Existing duplicates are not guessed away: aborting the transaction
    is rollback-safe and leaves an operator-visible data repair requirement.
    """
    with engine.begin() as conn:
        if not conn.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='annotation'"
        )).first():
            return
        duplicate = conn.execute(text(
            "SELECT user_id, book_id, annotation_id, COUNT(*) AS n "
            "FROM annotation GROUP BY user_id, book_id, annotation_id "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )).first()
        if duplicate:
            raise RuntimeError(
                "annotation identity migration found duplicate "
                f"(user={duplicate[0]}, book={duplicate[1]}, id={duplicate[2]!r})"
            )
        existing = {row[1] for row in conn.execute(text("PRAGMA table_info(annotation)"))}
        for name in ("start_xpointer", "end_xpointer"):
            if name not in existing:
                try:
                    conn.execute(text(f"ALTER TABLE annotation ADD COLUMN {name} TEXT"))
                except exc.OperationalError as e:
                    if "duplicate column" not in str(e).lower():
                        raise
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_annotation_user_book_annotation "
            "ON annotation(user_id, book_id, annotation_id)"
        ))


def migrate_annotation_text_quote(engine, _session):
    """Add the nullable ``text_quote`` column to ``annotation``. Idempotent."""
    with engine.begin() as conn:
        if not conn.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='annotation'"
        )).first():
            return
        existing = {row[1] for row in conn.execute(text("PRAGMA table_info(annotation)"))}
        if "text_quote" in existing:
            return
        try:
            conn.execute(text("ALTER TABLE annotation ADD COLUMN text_quote TEXT"))
        except exc.OperationalError as e:
            if "duplicate column" not in str(e).lower():
                raise


def migrate_crosspoint_clippings(engine, _session):
    """Create the CrossPoint clipping sidecar and clock tables on upgraded
    app.db files. Idempotent."""
    Base.metadata.create_all(
        engine,
        tables=[CrossPointClipping.__table__, CrossPointClippingClock.__table__],
        checkfirst=True,
    )
    with engine.begin() as connection:
        if "given_to" not in {row[1] for row in connection.execute(
                text("PRAGMA table_info(crosspoint_clipping)"))}:
            connection.execute(text(
                "ALTER TABLE crosspoint_clipping ADD COLUMN given_to TEXT NOT NULL DEFAULT ''"))


def migrate_annotation_decouple_source_target(engine, _session):
    """Decouple annotation origin from sync target.

    8-step transactional migration. Idempotent. See
    notes/2026-05-21-annotation-decouple-source-target-DESIGN.md §4.

    Refuses destructive steps if the sanity check (step 4) finds a
    ``synced_to_hardcover`` row left without a matching
    ``annotation_sync_target`` row (an incomplete backfill) — DB stays in
    pre-migration state in that case. Organic pipeline-written target rows
    are ignored, so a Hardcover-synced server no longer trips the check.

    Note on co-existence: ``add_missing_tables`` (which runs before this
    migration in ``migrate_Database``) creates an empty ``annotation``
    table via ``Base.metadata.create_all``. We detect that case + drop
    the empty placeholder before renaming the real ``kobo_annotation_sync``
    onto it.
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    tables = set(inspector.get_table_names())

    # Idempotency check: migration is already complete when the legacy
    # table is gone AND the target table exists.
    if "kobo_annotation_sync" not in tables and "annotation" in tables:
        log.info("[annotation-decouple-migration] target schema already in place; skip")
        return
    if "kobo_annotation_sync" not in tables and "annotation" not in tables:
        log.info("[annotation-decouple-migration] fresh install; nothing to migrate")
        return

    if "annotation" in tables:
        with engine.connect() as conn:
            used = conn.execute(text("SELECT 1 FROM annotation LIMIT 1")).fetchone()
        if used:
            # Ours has been in use, so this was done long ago and CWA has been here since:
            # it makes its table anew. from_cwa5 reads it; CWA needs it when it returns.
            log.info("[annotation-decouple-migration] kobo_annotation_sync is Calibre-Web-Automated's; left alone")
            return

    log.info("[annotation-decouple-migration] starting")
    try:
        with engine.begin() as conn:
            _migrate_step1_create_target_table(conn)
            inserted = _migrate_step2_backfill_sync_state(conn)
            updated = _migrate_step3_fix_source_values(conn)
            _migrate_step4_sanity_check(conn)
            # Drop the empty ORM-created annotation placeholder so RENAME
            # below has a clean target. The placeholder has zero rows
            # because add_missing_tables only just created it this boot.
            if "annotation" in tables:
                conn.execute(text("DROP TABLE annotation"))
            _migrate_step5_rename_table(conn)
            _migrate_step6_rename_indexes(conn)
            _migrate_step7_drop_old_columns(conn)
            log.info(
                "[annotation-decouple-migration] complete: "
                "%d sync_target rows backfilled, %d source values corrected",
                inserted, updated,
            )
    except Exception:
        log.exception("[annotation-decouple-migration] failed; rolling back")
        raise


def migrate_kobo_bookmark_created_at(engine, _session):
    """Add the nullable ``created_at`` column to ``kobo_bookmark`` — the
    "started reading" date, stamped on the first sync with progress > 0.
    Idempotent.

    PRAGMA-guarded like `migrate_annotation_device_origin`, but deliberately
    two-step: the column check commits first, then the ALTER runs through
    `_run_ddl_with_retry` (which owns its connection and retries
    "database is locked"). The window between the two is closed by treating
    a duplicate-column error from the ADD COLUMN as a no-op. Nullable
    column, zero data risk.
    """
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='kobo_bookmark'"
        )).fetchall()
        if not rows:
            return
        existing = {
            row[1] for row in conn.execute(text(
                "PRAGMA table_info(kobo_bookmark)"
            )).fetchall()
        }
        if "created_at" in existing:
            return
    try:
        _run_ddl_with_retry(engine, "ALTER TABLE kobo_bookmark ADD COLUMN created_at DATETIME")
        log.info("[kobo_bookmark] added created_at column")
    except exc.OperationalError as e:
        if "duplicate column" in str(e).lower():
            log.info(
                "[kobo_bookmark] column already present despite "
                "PRAGMA check; treating as idempotent"
            )
        else:
            raise


def migrate_bookmark_updated_at(engine, _session):
    """Keep old CFI timestamps unknown; future saves record their own clock."""
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(bookmark)"))}
    if not columns or "updated_at" in columns:
        return
    try:
        _run_ddl_with_retry(engine, "ALTER TABLE bookmark ADD COLUMN updated_at DATETIME")
    except exc.OperationalError as error:
        if "duplicate column" not in str(error).lower():
            raise


def migrate_bookmark_format_lowercase(engine, _session):
    """Normalize legacy Bookmark formats and merge case-only duplicates.

    Old classic-reader writes used uppercase formats while the SPA uses
    lowercase.  SQLite installations upgraded from an older schema can retain
    both values despite the current NOCASE column declaration.  The largest id
    is the newest-write proxy because both writers replace rows on save.
    """
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='bookmark'"
        )).fetchall()
        if not rows:
            return

        ambiguous = conn.execute(text(
            "SELECT user_id, book_id, lower(format), COUNT(*) "
            "FROM bookmark GROUP BY user_id, book_id, lower(format) HAVING COUNT(*) > 1"
        )).fetchall()
        merged = conn.execute(text(
            "DELETE FROM bookmark WHERE id NOT IN ("
            "SELECT MAX(id) FROM bookmark GROUP BY user_id, book_id, lower(format))"
        )).rowcount
        # COLLATE BINARY forces a case-SENSITIVE comparison: the ``format``
        # column is declared ``COLLATE NOCASE``, so a bare ``format <>
        # lower(format)`` compares case-insensitively and is always false —
        # the UPDATE would silently no-op on every NOCASE database and leave
        # stray uppercase rows behind. Binary comparison lowercases them too.
        updated = conn.execute(text(
            "UPDATE bookmark SET format = lower(format) "
            "WHERE format <> lower(format) COLLATE BINARY"
        )).rowcount
        if ambiguous:
            log.warning("[bookmark-format-migration] merged %d ambiguous case-only groups", len(ambiguous))
        if merged or updated:
            log.info("[bookmark-format-migration] merged %d rows; lowercased %d rows", merged, updated)


def migrate_thumbnail_lookup_index(engine, _session):
    """Ensure the current app.db has the cover-thumbnail lookup index.

    Do not gate this on a CONFIG_DIR marker: callers can select or restore a
    different app.db while keeping the same config directory. The database-
    scoped ``IF NOT EXISTS`` is the idempotency guard.
    """
    try:
        _run_ddl_with_retry(
            engine,
            "CREATE INDEX IF NOT EXISTS ix_thumbnail_cover_lookup "
            "ON thumbnail(type, entity_id, resolution, format)",
        )
    except Exception as error:
        log.warning(
            "[thumbnail-lookup-index-migration] index creation failed: %s",
            error,
        )


#: (table, survivor order, unique index) for :func:`migrate_kobo_bookmark_one_per_state`.
_ONE_PER_STATE_TABLES = (
    ("kobo_bookmark",
     "server_modified_at IS NULL, server_modified_at DESC, "
     "last_modified IS NULL, last_modified DESC, id DESC",
     "uq_kobo_bookmark_state"),
    ("kobo_statistics",
     "last_modified IS NULL, last_modified DESC, id DESC",
     "uq_kobo_statistics_state"),
)


def migrate_kobo_bookmark_one_per_state(engine, _session):
    """Leave each Kobo reading state with one bookmark and one statistics row (#2783).

    ``KoboReadingState.current_bookmark`` and ``.statistics`` are one-to-one in
    the ORM, but nothing in the schema enforced it. With two bookmark rows for
    one state SQLAlchemy returns whichever row SQLite yields first, so the
    Share my place arbitration compared a new place against a stale one and a
    Kobo was sent nothing.

    The repair removes rows whose state is NULL or gone (a state created later
    must not adopt them), keeps the bookmark the server received last
    (``server_modified_at``; the device clock only breaks ties) while keeping the
    earliest ``created_at`` of the group, keeps the newest statistics row, and
    then adds a UNIQUE index so a second row is refused from now on.

    Not gated on a CONFIG_DIR marker: a restored or swapped app.db under the
    same config directory must be repaired too. Every step is a no-op on a
    clean database, and ``IF NOT EXISTS`` guards the indexes.
    """
    from sqlalchemy import inspect as sa_inspect
    try:
        tables = set(sa_inspect(engine).get_table_names())
    except Exception as error:
        log.warning("[kobo-one-per-state] could not list tables: %s", error)
        return
    if "kobo_reading_state" not in tables:
        return

    for table, order, index_name in _ONE_PER_STATE_TABLES:
        if table not in tables:
            continue
        orphan_sql = (
            "DELETE FROM {t} WHERE kobo_reading_state_id IS NULL "
            "OR kobo_reading_state_id NOT IN (SELECT id FROM kobo_reading_state)"
        ).format(t=table)
        duplicate_sql = (
            "DELETE FROM {t} WHERE id IN (SELECT id FROM ("
            "SELECT id, ROW_NUMBER() OVER (PARTITION BY kobo_reading_state_id "
            "ORDER BY {o}) AS rn FROM {t}) WHERE rn > 1)"
        ).format(t=table, o=order)
        statements = [orphan_sql]
        if table == "kobo_bookmark":
            # The survivor keeps the group's first "started reading" date.
            statements.append(
                "UPDATE kobo_bookmark SET created_at = ("
                "SELECT MIN(b2.created_at) FROM kobo_bookmark b2 "
                "WHERE b2.kobo_reading_state_id = kobo_bookmark.kobo_reading_state_id) "
                "WHERE kobo_reading_state_id IN (SELECT kobo_reading_state_id "
                "FROM kobo_bookmark GROUP BY kobo_reading_state_id HAVING COUNT(*) > 1)"
            )
        statements.append(duplicate_sql)
        statements.append(
            "CREATE UNIQUE INDEX IF NOT EXISTS {i} ON {t}(kobo_reading_state_id)"
            .format(i=index_name, t=table)
        )
        try:
            with engine.connect() as conn:
                before = conn.execute(text("SELECT COUNT(*) FROM %s" % table)).scalar()
            _run_ddl_with_retry(engine, statements)
            with engine.connect() as conn:
                after = conn.execute(text("SELECT COUNT(*) FROM %s" % table)).scalar()
        except Exception as error:
            log.error("[kobo-one-per-state] %s repair failed: %s", table, error)
            _safe_session_rollback(_session, "kobo_one_per_state")
            continue
        if before != after:
            log.info(
                "[kobo-one-per-state] %s: removed %d orphaned or duplicate row(s)",
                table, before - after,
            )


def migrate_reading_activity_indexes(engine, _session):
    """Index the two reading-position tables by how they are actually read.

    ``book_read_link`` and ``kobo_reading_state`` already carry UNIQUE(user_id,
    book_id); these two never carried anything. Every lookup of a position is
    "this user, this book" (the reader) or "this reading state" (the Kobo sync
    and the "Recent" order), so unindexed they cost a scan of the whole table
    per book — and the "Recent" order evaluates them once per book on the page.

    Not gated on a CONFIG_DIR marker, for the same reason
    :func:`migrate_thumbnail_lookup_index` is not: a different app.db can be
    selected or restored under the same config directory. ``IF NOT EXISTS`` is
    the idempotency guard.
    """
    try:
        _run_ddl_with_retry(
            engine,
            [
                "CREATE INDEX IF NOT EXISTS ix_bookmark_user_book "
                "ON bookmark(user_id, book_id)",
                "CREATE INDEX IF NOT EXISTS ix_kobo_bookmark_state "
                "ON kobo_bookmark(kobo_reading_state_id)",
            ],
        )
    except Exception as error:
        log.warning(
            "[reading-activity-index-migration] index creation failed: %s",
            error,
        )


def migrate_acquisition_schema(engine, metadata=None):
    # Keep services initialization out of ub's module import: cps imports ub
    # before app/config globals exist. Bootstrap invokes this before create_all.
    from .services.acquisition.migration import migrate_acquisition_schema as migrate
    return migrate(engine, metadata if metadata is not None else Base.metadata)


def migrate_read_status_choice_at(engine, _session):
    """Snapshot legacy activity clocks once, without inventing later choices.

    Legacy app.db cannot recover which old status timestamps came from user
    intent. Preserve them as an inferred upgrade baseline. New automatic rows
    remain NULL, and subsequent boots never backfill those unknown choices.
    The explicit SQLite transaction makes ADD and snapshot one atomic step.
    """
    with engine.connect() as connection:
        columns = {row[1] for row in connection.execute(
            text("PRAGMA table_info(book_read_link)"))}
    if not columns or "read_status_choice_at" in columns:
        return
    try:
        _run_ddl_with_retry(engine, [
            "BEGIN IMMEDIATE",
            "ALTER TABLE book_read_link ADD COLUMN read_status_choice_at DATETIME",
            "UPDATE book_read_link SET read_status_choice_at = last_modified",
        ])
    except exc.OperationalError as error:
        if "duplicate column" not in str(error).lower():
            raise
    log.info("[read-status-choice] added independent choice clock with historical baseline")


def migrate_read_finished_at(engine, _session):
    """Freeze the best available legacy finish date once, atomically."""
    with engine.connect() as connection:
        columns = {row[1] for row in connection.execute(
            text("PRAGMA table_info(book_read_link)"))}
    if not columns or "read_finished_at" in columns:
        return
    try:
        _run_ddl_with_retry(engine, [
            "BEGIN IMMEDIATE",
            "ALTER TABLE book_read_link ADD COLUMN read_finished_at DATETIME",
            "UPDATE book_read_link SET read_finished_at = last_modified WHERE read_status = 1",
        ])
    except exc.OperationalError as error:
        if "duplicate column" not in str(error).lower():
            raise
    log.info("[read-finished-at] preserved historical finish dates")


def migrate_Database(_session):
    engine = _session.bind
    migrate_acquisition_schema(engine, Base.metadata)
    add_missing_tables(engine, _session)
    migrate_read_status_choice_at(engine, _session)
    migrate_read_finished_at(engine, _session)
    migrate_kobo_entitlement_ledger_columns(engine, _session)
    migrate_thumbnail_lookup_index(engine, _session)
    migrate_reading_activity_indexes(engine, _session)
    migrate_hardcover_match_queue_dedup(engine, _session)
    migrate_registration_table(engine, _session)
    migrate_user_session_table(engine, _session)
    migrate_user_table(engine, _session)
    # Normalize legacy NULL view_settings → '{}' so get_view_property can't
    # 500 the entire web UI for any user whose row was imported pre-default.
    migrate_user_view_settings_null(engine, _session)
    migrate_shelf_table(engine, _session)
    migrate_oauth_provider_table(engine, _session)
    migrate_config_table(engine, _session)
    migrate_magic_shelf_table(engine, _session)
    migrate_magic_shelf_relative_dates(_session)
    migrate_kobo_synced_book_uuid(engine, _session)
    migrate_kobo_unique_constraints(engine, _session)
    migrate_kobo_deleted_book(engine, _session)
    migrate_kobo_bookmark_created_at(engine, _session)
    migrate_bookmark_updated_at(engine, _session)
    migrate_bookmark_format_lowercase(engine, _session)
    # Must run before config_sql.load_configuration (it does — ub.init_db
    # precedes config load in cps/__init__.py) so the flipped value is live
    # the same boot.
    migrate_kobo_magic_shelf_intent(engine, _session)
    migrate_kobo_annotation_sync_h1_columns(engine, _session)
    migrate_annotation_decouple_source_target(engine, _session)
    migrate_annotation_polymorphic_position(engine, _session)
    migrate_annotation_device_origin(engine, _session)
    migrate_annotation_koreader_identity(engine, _session)
    migrate_multi_device_annotation_safe_slice(engine, _session)
    migrate_device_management_slice(engine, _session)
    migrate_webreader_device_identity_slice(engine, _session)
    migrate_device_reading_position_slice(engine, _session)
    migrate_kobo_device_removal(engine, _session)
    migrate_device_share_place(engine, _session)
    migrate_device_sleep_screen(engine, _session)
    migrate_kobo_bookmark_receipt(engine, _session)
    # After the created_at/server_modified_at columns exist: it reads both (#2783).
    migrate_kobo_bookmark_one_per_state(engine, _session)
    migrate_kobo_place_delivery(engine, _session)
    migrate_kosync_web_place(engine, _session)
    migrate_kobo_annotation_seed_pipeline(engine, _session)
    migrate_kobo_two_way_annotation_sync(engine, _session)
    migrate_annotation_text_quote(engine, _session)
    migrate_crosspoint_clippings(engine, _session)
    CrossPointStat.__table__.create(engine, checkfirst=True)
    from .services.browser_source import migrate_account_browser_source
    migrate_account_browser_source(engine)
    migrate_book_cover_preview_table(engine, _session)
    migrate_user_book_cover_table(engine, _session)
    migrate_koreader_pairing_table(engine, _session)
    migrate_browser_sign_in_table(engine, _session)
    migrate_user_session_details(engine, _session)
    migrate_user_app_password_digest(engine, _session)
    migrate_service_token_table(engine, _session)
    migrate_cover_design_preset_tables(engine, _session)
    migrate_notice_tables(engine, _session)
    migrate_kepub_package_repair_disposition(engine, _session)
    migrate_dismissed_duplicate_groups_table(engine, _session)
    migrate_my_library_admin_intro_table(engine, _session)
    migrate_metadata_value_rule_table(engine, _session)
    migrate_page_bookmark_table(engine, _session)

    # Ensure progress syncing tables in app.db (user-related tables).
    # Schema invariant — must not be gated on KOReader sync being enabled.
    # See fork #219.
    from .progress_syncing.models import ensure_app_db_tables
    ensure_app_db_tables(engine.raw_connection())
    
    # Migrate system magic shelves for existing users
    try:
        from . import magic_shelf
        
        # Get all valid current template names
        current_template_names = {template['name'] for template in magic_shelf.SYSTEM_SHELF_TEMPLATES.values()}
        
        log.info("Migrating system magic shelves...")
        users = _session.query(User).filter(User.role != constants.ROLE_ANONYMOUS).all()
        total_deleted = 0
        total_created = 0
        
        for user in users:
            # Get all system shelves for this user
            user_system_shelves = _session.query(MagicShelf).filter(
                MagicShelf.user_id == user.id,
                MagicShelf.is_system.is_(True)
            ).all()
            
            # Delete system shelves that don't match current templates
            for shelf in user_system_shelves:
                if shelf.name not in current_template_names:
                    # This is an old/deprecated system shelf - delete it
                    _session.query(MagicShelfCache).filter_by(shelf_id=shelf.id).delete()
                    _session.query(HiddenMagicShelfTemplate).filter_by(shelf_id=shelf.id).delete()
                    _session.delete(shelf)
                    total_deleted += 1
                    log.debug(f"Deleted deprecated system shelf '{shelf.name}' (ID: {shelf.id}) for user {user.id}")
            
            # Get user's template-based hide preferences (not shelf-specific)
            hidden_templates = _session.query(HiddenMagicShelfTemplate.template_key).filter(
                HiddenMagicShelfTemplate.user_id == user.id,
                HiddenMagicShelfTemplate.template_key.isnot(None)
            ).all()
            hidden_keys = {ht.template_key for ht in hidden_templates}
            
            # Create missing current templates
            templates_to_create = []
            for template_key, template_data in magic_shelf.SYSTEM_SHELF_TEMPLATES.items():
                # Skip if user has hidden this template type
                if template_key in hidden_keys:
                    continue
                
                # Check if user already has this current template
                has_template = _session.query(MagicShelf).filter(
                    MagicShelf.user_id == user.id,
                    MagicShelf.name == template_data['name'],
                    MagicShelf.is_system.is_(True)
                ).first()
                
                if not has_template:
                    templates_to_create.append(template_key)
            
            # Create missing templates
            if templates_to_create:
                created = magic_shelf.create_system_magic_shelves(user.id, templates_to_create)
                total_created += created
        
        # Even a no-op pass performed SELECTs and therefore owns a real read
        # transaction under explicit BEGIN handling. End it before the trigger
        # guard below opens a separate DDL transaction on the same database.
        _session.commit()
        if total_deleted > 0 or total_created > 0:
            log.info(f"System shelf migration complete: {total_deleted} old shelves removed, {total_created} new shelves created")
    except Exception as e:
        log.error(f"Error during system shelf migration: {e}")
        _session.rollback()

    # Keep trigger-backed invariants intact if any current or future startup
    # migration rebuilt the guarded table after the Stage 0 migration ran.
    _ensure_kobo_opaque_present_guards(engine)


def clean_database(_session):
    # Remove expired remote login tokens
    now = datetime.now()
    try:
        _session.query(RemoteAuthToken).filter(now > RemoteAuthToken.expiration).\
            filter(RemoteAuthToken.token_type != 1).delete()
        # Pairing requests are useless once expired; stored times are UTC.
        _session.query(KOReaderPairing).filter(
            KOReaderPairing.expires_at
            < datetime.now(timezone.utc).replace(tzinfo=None)).delete()
        _session.query(BrowserSignIn).filter(
            BrowserSignIn.expires_at
            < datetime.now(timezone.utc).replace(tzinfo=None)).delete()
        _session.commit()
    except exc.OperationalError:  # Database is not writeable
        print('Settings database is not writeable. Exiting...')
        sys.exit(2)


def purge_orphaned_accounts(_session):
    # Accounts deleted before #2314 left their devices, KOReader positions,
    # magic shelves and more behind, with no user row (#2563).
    from . import user_account_data
    try:
        user_account_data.purge_orphaned_accounts(_session)
        _session.commit()
    except Exception as e:  # leftover rows are inert; never block startup
        _session.rollback()
        log.error("Could not remove data left by deleted accounts: %s", e)


def remove_guest_read_marks(_session):
    # Guests share one account and could mark books read for each other until
    # #3337. They can't change marks any more, so what they left goes.
    try:
        guests = _session.query(User.id).filter(
            User.role.op('&')(constants.ROLE_ANONYMOUS) == constants.ROLE_ANONYMOUS)
        for mark in _session.query(ReadBook).filter(ReadBook.user_id.in_(guests.subquery().select())):
            _session.delete(mark)
        _session.commit()
    except Exception as e:  # never block startup over old marks
        _session.rollback()
        log.error("Could not remove read marks left by guests: %s", e)


# Save downloaded books per user in calibre-web's own database
def update_download(book_id, user_id, _session=None):
    s = _session if _session else session
    check = s.query(Downloads).filter(Downloads.user_id == user_id).filter(Downloads.book_id == book_id).first()

    if not check:
        new_download = Downloads(user_id=user_id, book_id=book_id)
        s.add(new_download)
        try:
            s.commit()
        except exc.OperationalError:
            s.rollback()


# Delete non existing downloaded books in calibre-web's own database
def delete_download(book_id):
    session.query(Downloads).filter(book_id == Downloads.book_id).delete()
    try:
        session.commit()
    except exc.OperationalError:
        session.rollback()

# Generate user Guest (translated text), as anonymous user, no rights
def create_anonymous_user(_session):
    user = User()
    user.name = "Guest"
    user.kobo_only_shelves_sync = 0
    user.email = 'no@email'
    user.role = constants.ROLE_ANONYMOUS
    user.password = ''

    _session.add(user)
    try:
        _session.commit()
        # Note: Anonymous users don't get system shelves
        # They will be created if/when the user registers
    except Exception:
        _session.rollback()


# Generate User admin with admin123 password, and access to everything
def create_admin_user(_session):
    user = User()
    user.name = "admin"
    user.email = "admin@example.org"
    user.role = constants.ADMIN_USER_ROLES
    user.sidebar_view = constants.ADMIN_USER_SIDEBAR

    user.password = generate_password_hash(constants.DEFAULT_PASSWORD)

    _session.add(user)
    try:
        _session.commit()
        # Create system magic shelves for admin user
        try:
            from . import magic_shelf
            magic_shelf.create_system_magic_shelves(user.id)
        except Exception as e:
            log.error(f"Failed to create system magic shelves for admin: {e}")
    except Exception:
        _session.rollback()


def create_system_magic_shelves_for_user(user_id):
    """
    Create system magic shelves for a user if they don't already exist.
    Should be called after user creation.
    """
    try:
        from . import magic_shelf
        return magic_shelf.create_system_magic_shelves(user_id)
    except Exception as e:
        log.error(f"Failed to create system magic shelves for user {user_id}: {e}")
        return 0


def _request_app_db_wal(dbapi_connection):
    """Request WAL on a raw sqlite3 connection, before SQLAlchemy autobegins."""
    cursor = dbapi_connection.cursor()
    try:
        row = cursor.execute("PRAGMA journal_mode=WAL").fetchone()
        return (row[0] if row else None), None
    except sqlite3.Error as error:
        return None, error
    finally:
        cursor.close()


def begin_contained_nested(db_session):
    """Open a SAVEPOINT inside a real outer SQLite transaction.

    sqlite3's legacy transaction control does not emit BEGIN for SELECT or
    SAVEPOINT. If a session has only read before ``Session.begin_nested()``,
    releasing that SAVEPOINT commits its writes and a later outer rollback
    cannot undo them. Start an immediate transaction on that same connection
    only when the driver has no real transaction yet, then let SQLAlchemy open
    the nested transaction normally.

    Localizing BEGIN IMMEDIATE here is essential: applying it to every outer
    SQLAlchemy transaction makes read-only sessions reserve the writer slot and
    block unrelated pooled connections for their entire lifetime.
    """
    connection = db_session.connection()
    if connection.dialect.name == 'sqlite':
        driver_connection = connection.connection.driver_connection
        if not driver_connection.in_transaction:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
    return db_session.begin_nested()


def _create_app_db_engine(app_db_path, **engine_options):
    """Create an app.db engine with WAL and legacy sqlite3 transactions.

    Python's sqlite3 legacy transaction mode emits BEGIN for DML only. A
    SAVEPOINT reached after SELECTs therefore has no enclosing transaction,
    and releasing it makes its writes durable before Session.commit(). The
    ``begin_contained_nested`` helper fixes that locally at SAVEPOINT call sites
    without changing transaction behavior for every request and startup step.

    WAL support is decided once per engine. If the first raw connection cannot
    enable it (for example, app.db is on a network share), the engine remains in
    rollback-journal mode and warns once. Every connection retains sqlite3's
    legacy transaction control in either journal mode.
    """
    engine = create_engine(
        'sqlite:///{0}'.format(app_db_path),
        echo=False,
        connect_args={'timeout': 30},
        **engine_options,
    )
    wal_mode = {'configured': False}
    wal_mode_lock = threading.Lock()
    network_share_mode = network_share_mode_enabled()

    @event.listens_for(engine, 'connect')
    def _configure_app_db_journal_mode(dbapi_connection, _connection_record):
        if not wal_mode['configured']:
            with wal_mode_lock:
                if not wal_mode['configured']:
                    # What NETWORK_SHARE_MODE does is logged once, at startup
                    # (sqlite_utils.log_sqlite_modes).
                    if not network_share_mode:
                        journal_mode, wal_error = _request_app_db_wal(dbapi_connection)
                        wal_enabled = str(journal_mode).lower() == 'wal'
                        if not wal_enabled:
                            reason = ("PRAGMA journal_mode=WAL failed: {}".format(wal_error)
                                      if wal_error is not None
                                      else "SQLite kept journal_mode={!r}".format(journal_mode))
                            log.warning(
                                "SQLite WAL is unavailable for app.db %s (%s). Using a "
                                "rollback journal with legacy sqlite3 transaction control; "
                                "call sites requiring contained SAVEPOINTs acquire a local "
                                "write transaction.",
                                app_db_path, reason,
                            )
                    wal_mode['configured'] = True

    return engine


def init_db_thread():
    return sessionmaker(bind=_shared_app_db_engine())()


def owned_session():
    """Return a new Session on app.db's engine for code off the serving thread.

    ``session`` belongs to the web requests: every request greenlet shares that
    one object on the thread that serves HTTP, and a SQLAlchemy Session is not
    thread-safe.  WorkerThread and scheduler code that reads or writes app.db
    through it can fail a request mid-query ("This session is in 'prepared'
    state") or commit a request's unfinished changes.  The caller owns the
    returned Session and closes it (it is a context manager).  It shares the
    task engine instead of building one per call as ``init_db_thread()`` once
    did.
    """
    return sessionmaker(bind=_shared_app_db_engine())()


_task_engine = None
_task_engine_lock = threading.Lock()


def _shared_app_db_engine():
    """The one app.db engine for sessions opened off the serving thread.

    An engine per session kept each connection it opened (and its WAL files)
    until the process exited. This engine does not pool: closing a session
    closes its connection. It is also not the web requests' engine, so a task
    stuck in an image library while holding a connection takes nothing from
    the pool every request draws on.
    """
    global _task_engine
    if not app_DB_path:
        # Without this guard, 'sqlite:///{}'.format(None) builds the URL
        # 'sqlite:///None' and SQLite silently creates (and writes real
        # data into) a phantom DB file literally named 'None' in the
        # working directory — that's how the stray 0-byte 'None' file got
        # committed in #440 (the annotation-backup worker fires this in
        # contexts where init_db() was never called, e.g. unit tests).
        raise RuntimeError(
            "an app.db task session was requested before ub.init_db(); "
            "app_DB_path is unset, refusing to create a stray 'None' SQLite file")
    with _task_engine_lock:
        if _task_engine is None or _task_engine.url.database != app_DB_path:
            if _task_engine is not None:
                _task_engine.dispose()
            _task_engine = _create_app_db_engine(app_DB_path, poolclass=NullPool)
        return _task_engine


def _track_search_settings_file(engine):
    """Record the file opened by each request connection for search validation."""
    @event.listens_for(engine, 'do_connect')
    def _identify_settings_open(dialect, record, args, kwargs):
        settings = CatalogFile.at_path(args[0])
        if settings.identity is None:
            return None  # Let SQLite create app.db during initialization.

        connection = None
        try:
            with guard_catalog_open((settings,), watch=True, allow_unwatched=True) as watched:
                if watched:
                    connection = dialect.connect(settings.resolved, *args[1:], **kwargs)
        except CatalogOpenChanged:
            # Keep the regular app connection usable but withhold proof from search.
            pass
        else:
            if connection is not None:
                record.info['search_settings_file'] = settings
        return connection


def set_aside_cwa5_book_review(engine):
    """Free the name ``book_review`` in a library that Calibre-Web-Automated 5 has opened.

    Its table of that name lists new books waiting for a check, so ours was never
    created and every review failed. The rows are kept under another name. Where we
    were here before it, it has renamed ours to ``nextgen_book_review``, indexes
    included, and we couldn't start; that one gets its name back.
    """
    inspector = inspect(engine)
    columns = {name: {column["name"] for column in inspector.get_columns(name)}
               for name in ("book_review", "nextgen_book_review") if inspector.has_table(name)}
    with engine.begin() as connection:
        if "book_review" in columns and "user_id" not in columns["book_review"]:
            kept = "cwa5_book_review"
            number = 2
            while inspector.has_table(kept):
                kept, number = f"cwa5_book_review_{number}", number + 1
            connection.execute(text(f"ALTER TABLE book_review RENAME TO {kept}"))
            log.info("Kept Calibre-Web-Automated's list of new books to check as %s", kept)
            del columns["book_review"]
        if "user_id" in columns.get("nextgen_book_review", ()):
            if "book_review" in columns:  # an interrupted start has made an empty one
                connection.execute(text(
                    "INSERT OR REPLACE INTO nextgen_book_review (user_id, book_id, text, created_at, updated_at) "
                    "SELECT user_id, book_id, text, created_at, updated_at FROM book_review"))
                connection.execute(text("DROP TABLE book_review"))
            connection.execute(text("ALTER TABLE nextgen_book_review RENAME TO book_review"))
            log.info("Took back the reviews that Calibre-Web-Automated had set aside")


def init_db(app_db_path):
    # Open session for database connection
    global session
    global app_DB_path

    app_DB_path = app_db_path
    database_exists = os.path.exists(app_db_path)
    engine = _create_app_db_engine(app_db_path)
    track_search_settings = search_worker_enabled() and local_catalog_paths(app_db_path)
    if track_search_settings:
        _track_search_settings_file(engine)

    Session = scoped_session(sessionmaker())
    Session.configure(bind=engine)
    session = Session()

    _healthcheck_app_db(app_db_path)

    # Must precede create_all: it creates user_library_book, erasing whether
    # bit9 meant legacy Store access or the current Global Library capability.
    migrate_acquisition_schema(engine, Base.metadata)
    if database_exists:
        set_aside_cwa5_book_review(engine)
        Base.metadata.create_all(engine)
        migrate_Database(session)
        clean_database(session)
        purge_orphaned_accounts(session)
        remove_guest_read_marks(session)
        from . import from_cwa5
        from_cwa5.carry_over(app_db_path)
    else:
        Base.metadata.create_all(engine)
        migrate_hardcover_match_queue_dedup(engine, session)
        _ensure_kobo_opaque_present_guards(engine)
        create_admin_user(session)
        create_anonymous_user(session)
        if track_search_settings:
            # The first connection created app.db. Requests need an observed open.
            session.close()
            engine.dispose()


def _healthcheck_app_db(app_db_path: str) -> None:
    """Basic startup checks for app.db path, permissions, and integrity."""
    try:
        if not app_db_path:
            log.error("app.db path is empty; cannot validate settings database")
            return
        if os.path.isdir(app_db_path):
            log.error("app.db path points to a directory: %s", app_db_path)
            return
        if not os.path.exists(app_db_path):
            log.warning("app.db not found at %s; it will be created on first run", app_db_path)
            return
        if not os.access(app_db_path, os.W_OK):
            log.error("app.db is not writable: %s", app_db_path)
        if network_share_mode_enabled():
            log.info("Skipping PRAGMA quick_check for app.db due to NETWORK_SHARE_MODE=true")
            return
        try:
            with sqlite3.connect(app_db_path, timeout=5) as con:
                con.execute("PRAGMA quick_check;")
        except sqlite3.OperationalError as e:
            log.error("app.db integrity/lock check failed for %s: %s", app_db_path, e)
    except Exception as e:
        log.error("app.db healthcheck failed for %s: %s", app_db_path, e)

def password_change(user_credentials=None):
    if user_credentials:
        username, password = user_credentials.split(':', 1)
        user = session.query(User).filter(func.lower(User.name) == username.lower()).first()
        if user:
            if not password:
                print("Empty password is not allowed")
                sys.exit(4)
            try:
                from .helper import valid_password
                user.password = generate_password_hash(valid_password(password))
            except Exception:
                print("Password doesn't comply with password validation rules")
                sys.exit(4)
            session.query(User_Sessions).filter(User_Sessions.user_id == user.id).delete(synchronize_session=False)
            # #1318: this used to read `session_commit() == ""`, which was
            # unconditionally true, so the failure branch below was dead and an
            # admin whose write rolled back was told the password changed and
            # got exit 0 — locked out, believing otherwise.
            if session_commit():
                print("Password for user '{}' changed".format(username))
                sys.exit(0)
            else:
                print("Failed changing password")
                sys.exit(3)
        else:
            print("Username '{}' not valid, can't change password".format(username))
            sys.exit(3)


def get_new_session_instance():
    return scoped_session(sessionmaker(bind=_shared_app_db_engine()))


def dispose():
    global session, _task_engine

    with _task_engine_lock:
        if _task_engine is not None:
            _task_engine.dispose()
            _task_engine = None
    old_session = session
    session = None
    if old_session:
        try:
            old_session.close()
        except Exception:
            pass
        if old_session.bind:
            try:
                old_session.bind.dispose()
            except Exception:
                pass

def session_commit(success=None, _session=None):
    """Commit, reporting honestly whether the write landed.

    Returns ``True`` when the transaction committed and ``False`` when it was
    rolled back.  Most callers commit-and-forget and can keep ignoring this;
    callers whose answer to the user depends on the write actually landing MUST
    check it (#1318 — the previous ``""`` return could not express failure, so
    a rolled-back bookmark was still answered 201 and a failed admin password
    reset still exited 0).

    The caught set is deliberately unchanged: anything else — an
    ``IntegrityError`` from a racing writer, say — still propagates, because
    callers such as ``services/reading_position`` contain exactly that in a
    savepoint of their own.
    """
    s = _session if _session else session
    try:
        s.commit()
        if success:
            log.info(success)
        return True
    except (exc.OperationalError, exc.InvalidRequestError) as e:
        s.rollback()
        log.error_or_exception(e)
        return False


def session_flush(_session=None):
    """Settle pending writes, reporting honestly whether they landed.

    The ``session_commit`` shape, one step earlier.  A route that needs its own
    write settled before opening a savepoint for an optional follow-up write
    uses this, so a failure belonging to the required write is raised where it
    is owned rather than inside the optional write's guard (#1318).

    Broader than ``session_commit`` on purpose: a flush is where constraint
    violations surface, and any flush failure means the write did not land.
    """
    s = _session if _session else session
    try:
        s.flush()
        return True
    except exc.SQLAlchemyError as e:
        s.rollback()
        log.error_or_exception(e)
        return False
