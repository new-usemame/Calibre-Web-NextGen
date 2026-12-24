# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import re
import json
import threading
from contextlib import closing
from datetime import datetime, timezone
from urllib.parse import quote
import unidecode
from pathlib import Path
from weakref import WeakSet, WeakKeyDictionary
from uuid import uuid4
import time
import sqlite3
from sqlalchemy import case, create_engine, event
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy import Table, Column, ForeignKey, CheckConstraint
from sqlalchemy import String, Integer, Boolean, TIMESTAMP, Float
from sqlalchemy.orm import relationship, sessionmaker, scoped_session, joinedload, object_session
from sqlalchemy.orm.collections import InstrumentedList
from sqlalchemy.ext.declarative import DeclarativeMeta
from sqlalchemy.exc import OperationalError, SQLAlchemyError
try:
    # Compatibility with sqlalchemy 2.0
    from sqlalchemy.orm import declarative_base
except ImportError:
    from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.pool import StaticPool
from sqlalchemy.sql.expression import and_, true, false, text, func, literal, or_, select, union_all, bindparam
try:
    # Scope key for the session registry, see _make_session_factory. greenlet is
    # a pinned dependency (pyproject.toml) and a hard dependency of gevent;
    # the fallback exists only for the tornado path, where there are no
    # greenlets and the default thread scope is already correct.
    from greenlet import getcurrent as _current_greenlet
except ImportError:  # pragma: no cover - greenlet is pinned in pyproject.toml
    _current_greenlet = None
from sqlalchemy.ext.associationproxy import association_proxy
from .cw_login import current_user
from flask_babel import gettext as _
from flask_babel import get_locale
from flask import flash, url_for, has_request_context, g

from . import logger, ub, isoLanguages, hierarchy
from .catalog_files import (CatalogFile, CatalogOpenChanged, guard_catalog_open,
                            local_catalog_paths, open_readers, search_worker_enabled,
                            searches_stopped)
from .pagination import Pagination
from .string_helper import strip_whitespaces, title_sort_name
from .sqlite_utils import network_share_mode_enabled
from .unicode_collation import unicode_initial, unicode_sort_key
from .services.restriction_columns import restriction_predicate

log = logger.create()


class FilteredBookVisibilityUnavailable(RuntimeError):
    """The configured filtered-library policy could not be resolved safely."""


def _restriction_datatype(value_model):
    """Return the policy-relevant datatype for a dynamic custom column.

    Text and enumeration columns both retain their literal-string matching;
    only Boolean columns need three-state interpretation.
    """
    return "bool" if isinstance(
        value_model.value.property.columns[0].type, Boolean
    ) else "text"


# Rate-limit author-sort drift diagnostics. Books.author_sort is denormalized
# from Authors.sort and can drift after an Authors edit; the divergence is
# visual-only (within-book ordering falls back to Authors.id), but the log
# fires from every page render. Module-level set so we warn once per process
# per drifted sort string. See fork issue #108.
_AUTHOR_SORT_DRIFT_WARNED: set = set()
_SQLITE_JSON_CAPABILITY = None
_SQLITE_JSON_CAPABILITY_LOCK = threading.Lock()


def _sqlite_json_available(app_session, metadata_session):
    """Detect JSON SQL functions once; bare-metal SQLite may omit them."""
    global _SQLITE_JSON_CAPABILITY
    if _SQLITE_JSON_CAPABILITY is not None:
        return _SQLITE_JSON_CAPABILITY
    with _SQLITE_JSON_CAPABILITY_LOCK:
        if _SQLITE_JSON_CAPABILITY is not None:
            return _SQLITE_JSON_CAPABILITY
        try:
            for session in (app_session, metadata_session):
                with session.get_bind().connect() as connection:
                    connection.exec_driver_sql(
                        "SELECT json_array(1), json_group_array(1)"
                    ).one()
            _SQLITE_JSON_CAPABILITY = True
        except (SQLAlchemyError, AttributeError):
            _SQLITE_JSON_CAPABILITY = False
            log.warning(
                "SQLite JSON functions are unavailable; My Library will use "
                "the compatible expanded-id predicate"
            )
    return _SQLITE_JSON_CAPABILITY


def user_library_membership_filter(app_session, metadata_session, user_id,
                                   include=True):
    """Build the cross-database membership predicate without a join."""
    user_id = int(user_id)
    if _sqlite_json_available(app_session, metadata_session):
        member_ids_json = (app_session.query(
            func.json_group_array(ub.UserLibraryBook.book_id)
        ).filter(
            ub.UserLibraryBook.user_id == user_id
        ).scalar() or "[]")
        membership_values = (
            func.json_each(member_ids_json)
            .table_valued("value")
            .alias("my_library_membership")
        )
        membership_ids = select(membership_values.c.value)
    else:
        # Correct portability fallback for SQLite builds without JSON1. It is
        # slower for very large sets but never turns a supported bare-metal
        # installation into listing 500s.
        membership_ids = [int(row.book_id) for row in (
            app_session.query(ub.UserLibraryBook.book_id)
            .filter(ub.UserLibraryBook.user_id == user_id).all()
        )]
    if include:
        return Books.id.in_(membership_ids)
    return Books.id.notin_(membership_ids)


def public_shelf_book_filter(app_session, metadata_session):
    """Build a cross-database predicate for books on explicit public shelves."""
    public_books = (app_session.query(ub.BookShelf.book_id)
                    .join(ub.Shelf, ub.Shelf.id == ub.BookShelf.shelf)
                    .filter(ub.Shelf.is_public == 1))
    if _sqlite_json_available(app_session, metadata_session):
        book_ids_json = (public_books.with_entities(
            func.json_group_array(ub.BookShelf.book_id)
        ).scalar() or "[]")
        values = (func.json_each(book_ids_json)
                  .table_valued("value")
                  .alias("public_shelf_books"))
        book_ids = select(values.c.value)
    else:
        book_ids = [int(row.book_id) for row in public_books.all()]
    return Books.id.in_(book_ids)


def _cross_database_book_id_filter(metadata_session, app_session, values, *, include):
    """Filter metadata IDs from another DB without expanding large ID lists.

    Keep the legacy literal predicate on SQLite builds without JSON1. When
    JSON1 is available, consume each nonempty cross-database set through one
    bind. The statement may contain both archived and hidden exclusions, so a
    per-list threshold would not bound their combined bind count.
    """
    values = sorted({int(value) for value in values if value is not None})
    if not values:
        return false() if include else true()
    if _sqlite_json_available(app_session, metadata_session):
        json_values = json.dumps(values, separators=(",", ":"))
        value_table = func.json_each(
            bindparam("cross_database_book_ids", json_values, unique=True)
        ).table_valued("value").alias("cross_database_book_ids")
        ids = select(value_table.c.value)
    else:
        ids = values
    return Books.id.in_(ids) if include else Books.id.notin_(ids)


def _attach_search_catalog(connection, metadata, settings):
    """Attach validated paths and record worker proof only after a watched open."""
    with guard_catalog_open((metadata, settings), watch=True, allow_unwatched=True) as watched:
        for schema, file in (("calibre", metadata), ("app_settings", settings)):
            mode = "rw" if os.access(file.resolved, os.W_OK) else "ro"
            connection.exec_driver_sql(f"ATTACH DATABASE ? AS {schema}",
                                       (Path(file.resolved).as_uri() + f"?mode={mode}",))
    if watched:
        connection.info["catalog_attachments"] = {"calibre": metadata, "app_settings": settings}


def _search_catalog_opens(metadata):
    """Check a replacement library while the current one stays open.

    ``immutable`` keeps SQLite off metadata.db-wal and -shm. The open library
    uses the same two paths, and closing it afterwards would drop the locks of
    a second connection to them in this process.
    """
    try:
        with guard_catalog_open((metadata,), watch=local_catalog_paths(metadata.resolved), allow_unwatched=True):
            with closing(sqlite3.connect(Path(metadata.resolved).as_uri() + "?immutable=1", uri=True)) as connection:
                connection.execute("SELECT id, datatype FROM custom_columns LIMIT 0")
                connection.execute("SELECT id, title FROM books LIMIT 0")
    except (CatalogOpenChanged, sqlite3.Error) as ex:
        log.warning("The replaced metadata.db can't be opened yet: %s", ex)
        return False
    return True


def _register_sqlite_udfs(dbapi_connection, _connection_record):
    """Register Python UDFs (lower, uuid4, title_sort) once per SQLite
    connection — installed as a SQLAlchemy ``connect`` event listener.

    Eliminates the GIL+SQLite deadlock vector behind CWA #1256: previously,
    request handlers (``cps/web.py:get_matching_tags``, edit-book paths,
    admin config saves, search/typeahead/check_exists) called
    ``calibre_db.create_functions()`` mid-request. With ``StaticPool``
    sharing one connection across all threads, that ``conn.create_function``
    call held the GIL while a concurrent worker thread mid-query (e.g.
    duplicate-scan SQL using ``func.lower``) was waiting for the GIL to
    invoke the registered UDF. Classic deadlock — neither thread could
    proceed and the gevent hub stalled.

    Registering UDFs at connection time means they're available for every
    SQL statement on the connection, no per-request re-registration needed.
    ``StaticPool`` reuses one connection for the engine's lifetime, so this
    listener fires exactly once unless the engine is disposed and
    re-created (e.g. via ``setup_db`` after config changes).

    ``title_sort`` reads ``CalibreDB.config.config_title_regex`` at call
    time via a closure, so admin updates to the regex are picked up without
    needing to re-register the UDF.
    """
    try:
        dbapi_connection.create_function("lower", 1, lcase)
    except Exception:
        pass
    try:
        dbapi_connection.create_function("uuid4", 0, lambda: str(uuid4()))
    except Exception:
        pass
    try:
        dbapi_connection.create_function("ng_sort_key", 1, unicode_sort_key)
        dbapi_connection.create_function("ng_initial", 1, unicode_initial)
        dbapi_connection.create_function("ng_sort_key", 2, unicode_sort_key)
        dbapi_connection.create_function("ng_initial", 2, unicode_initial)
    except Exception:
        pass

    def _title_sort(title):
        cfg = CalibreDB.config
        regex = getattr(cfg, 'config_title_regex', None) if cfg is not None else None
        return title_sort_name(title, regex)

    try:
        dbapi_connection.create_function("title_sort", 1, _title_sort)
    except Exception:
        pass


class _SerializedSqliteCursor(sqlite3.Cursor):
    """Cursor half of the GIL↔sqlite-mutex deadlock guard.

    Every method that enters sqlite C code takes the owning connection's
    re-entrant lock first — see ``_SerializedSqliteConnection`` for the
    deadlock this breaks.
    """

    def execute(self, *args, **kwargs):
        with self.connection._cwa_sqlite_lock:
            return super().execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        with self.connection._cwa_sqlite_lock:
            return super().executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        with self.connection._cwa_sqlite_lock:
            return super().executescript(*args, **kwargs)

    def fetchone(self):
        with self.connection._cwa_sqlite_lock:
            return super().fetchone()

    def fetchmany(self, *args, **kwargs):
        with self.connection._cwa_sqlite_lock:
            return super().fetchmany(*args, **kwargs)

    def fetchall(self):
        with self.connection._cwa_sqlite_lock:
            return super().fetchall()

    def __next__(self):
        with self.connection._cwa_sqlite_lock:
            return super().__next__()

    def close(self):
        with self.connection._cwa_sqlite_lock:
            return super().close()


class _SerializedSqliteConnection(sqlite3.Connection):
    """sqlite3.Connection whose C entry points are serialized behind one
    re-entrant per-connection lock — passed as ``factory`` in ``connect_args``
    on both calibre engines.

    Why: with sqlite compiled in serialized mode (Linux CPython builds,
    ``sqlite3.threadsafety == 3``), EVERY ``sqlite3_*`` API call internally
    takes the per-connection mutex — including the short calls pysqlite makes
    while HOLDING the GIL (``sqlite3_reset``/``bind``/``finalize``/
    ``create_function``); only prepare/step release it. With ``StaticPool``
    sharing one connection across real OS threads (web greenlets live on the
    main thread; ``WorkerThread``/APScheduler tasks are real threads) and
    Python UDFs registered (``lower``/``title_sort``/``uuid4``), this AB-BA
    deadlock becomes reachable:

      thread A: holds GIL → blocks on connection mutex (GIL-held short call)
      thread B: holds connection mutex mid-step → UDF trampoline waits for GIL

    Neither yields; every other thread starves on the GIL; the entire process
    freezes until SIGKILL. Observed live: CI runs 27071666487 + 27074461288
    (silent 10-minute walls pytest-timeout couldn't interrupt) and reproduced
    in <20s with py-spy stack evidence in
    ``notes/fix-udf-gil-deadlock-DESIGN.md``.

    Taking THIS lock (GIL released while waiting) before entering C means no
    thread ever blocks on the sqlite mutex while holding the GIL, so the UDF
    trampoline's GIL wait always completes. RLock so a UDF callback that
    re-enters the same connection on the same thread can't self-deadlock.
    ``interrupt()`` is deliberately NOT wrapped: ``sqlite3_interrupt`` is
    documented mutex-free-safe to call cross-thread, and wrapping it would
    defeat its purpose (breaking a stuck statement).

    Any new code path that touches the raw DBAPI connection must either use
    these wrapped methods or take ``_cwa_sqlite_lock`` itself.
    """

    def __init__(self, *args, **kwargs):
        # Lock first: cursor()/execute() may be entered as soon as any other
        # thread can see this object.
        self._cwa_sqlite_lock = threading.RLock()
        super().__init__(*args, **kwargs)

    def cursor(self, factory=None):
        with self._cwa_sqlite_lock:
            return super().cursor(factory or _SerializedSqliteCursor)

    def execute(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().executescript(*args, **kwargs)

    def commit(self):
        with self._cwa_sqlite_lock:
            return super().commit()

    def rollback(self):
        with self._cwa_sqlite_lock:
            return super().rollback()

    def close(self):
        with self._cwa_sqlite_lock:
            return super().close()

    def create_function(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().create_function(*args, **kwargs)

    def create_aggregate(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().create_aggregate(*args, **kwargs)

    def create_collation(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().create_collation(*args, **kwargs)

    def backup(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().backup(*args, **kwargs)

    def set_authorizer(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().set_authorizer(*args, **kwargs)

    def set_progress_handler(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().set_progress_handler(*args, **kwargs)

    def set_trace_callback(self, *args, **kwargs):
        with self._cwa_sqlite_lock:
            return super().set_trace_callback(*args, **kwargs)

    @property
    def isolation_level(self):
        return sqlite3.Connection.isolation_level.__get__(self)

    @isolation_level.setter
    def isolation_level(self, value):
        # The C setter can run an implicit commit (reset/finalize short calls,
        # GIL-held) — same hazard class as the methods above.
        with self._cwa_sqlite_lock:
            sqlite3.Connection.isolation_level.__set__(self, value)


cc_exceptions = ['composite', 'series']
cc_classes = {}

Base = declarative_base()

books_authors_link = Table('books_authors_link', Base.metadata,
                           Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                           Column('author', Integer, ForeignKey('authors.id'), primary_key=True)
                           )

books_tags_link = Table('books_tags_link', Base.metadata,
                        Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                        Column('tag', Integer, ForeignKey('tags.id'), primary_key=True)
                        )

books_series_link = Table('books_series_link', Base.metadata,
                          Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                          Column('series', Integer, ForeignKey('series.id'), primary_key=True)
                          )

books_ratings_link = Table('books_ratings_link', Base.metadata,
                           Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                           Column('rating', Integer, ForeignKey('ratings.id'), primary_key=True)
                           )

books_languages_link = Table('books_languages_link', Base.metadata,
                             Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                             Column('lang_code', Integer, ForeignKey('languages.id'), primary_key=True)
                             )

books_publishers_link = Table('books_publishers_link', Base.metadata,
                              Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                              Column('publisher', Integer, ForeignKey('publishers.id'), primary_key=True)
                              )


# Calibre has no separate transactional sidecar table for per-source ingest
# commits. The ingest helper therefore records its retry marker alongside book
# identifiers so the book write and marker share one database transaction.
# These rows are application state, not bibliographic identifiers. Keep the
# default Books.identifiers relationship public-only so every ORM consumer gets
# the safe view without remembering its own filter. Code that genuinely needs
# ingest state must opt into Books.internal_identifiers by name.
INTERNAL_IDENTIFIER_PREFIX = "cwng_ingest_sha256_"


def is_internal_identifier_type(identifier_type):
    return str(identifier_type or "").lower().startswith(INTERNAL_IDENTIFIER_PREFIX)


class Library_Id(Base):
    __tablename__ = 'library_id'
    id = Column(Integer, primary_key=True)
    uuid = Column(String, nullable=False)


class Identifiers(Base):
    __tablename__ = 'identifiers'

    id = Column(Integer, primary_key=True)
    type = Column(String(collation='NOCASE'), nullable=False, default="isbn")
    val = Column(String(collation='NOCASE'), nullable=False)
    book = Column(Integer, ForeignKey('books.id'), nullable=False)

    def __init__(self, val, id_type, book):
        super().__init__()
        self.val = val
        self.type = id_type
        self.book = book

    def format_type(self):
        format_type = self.type.lower()
        if format_type == 'amazon':
            return "Amazon"
        elif format_type.startswith("amazon_"):
            return "Amazon.{0}".format(format_type[7:].lower().replace("uk","co.uk"))
        elif format_type == "isbn":
            return "ISBN"
        elif format_type == "doi":
            return "DOI"
        elif format_type == "douban":
            return "Douban"
        elif format_type == "goodreads":
            return "Goodreads"
        elif format_type == "babelio":
            return "Babelio"
        elif format_type == "google":
            return "Google Books"
        elif format_type == "kobo":
            return "Kobo"
        elif format_type == "barnesnoble":
            return "Barnes & Noble"
        elif format_type == "litres":
            return "ЛитРес"
        elif format_type == "issn":
            return "ISSN"
        elif format_type == "isfdb":
            return "ISFDB"
        elif format_type == "lubimyczytac":
            return "Lubimyczytac"
        elif format_type == "databazeknih":
            return "Databáze knih"
        elif format_type == "hardcover-slug":
            return "Hardcover"
        elif format_type == "storygraph":
            return "StoryGraph"
        elif format_type == "smashwords":
            return "Smashwords"
        elif format_type == "ebooks":
            return "Ebooks.com"
        else:
            return self.type

    def __repr__(self):
        format_type = self.type.lower()
        if format_type == "amazon" or format_type == "asin":
            return "https://amazon.com/dp/{0}".format(self.val)
        elif format_type.startswith('amazon_'):
            return "https://amazon.{0}/dp/{1}".format(format_type[7:].lower().replace("uk","co.uk"), self.val)
        elif format_type == "isbn":
            return "https://www.worldcat.org/isbn/{0}".format(self.val)
        elif format_type == "doi":
            return "https://dx.doi.org/{0}".format(self.val)
        elif format_type == "goodreads":
            return "https://www.goodreads.com/book/show/{0}".format(self.val)
        elif format_type == "babelio":
            return "https://www.babelio.com/livres/titre/{0}".format(self.val)
        elif format_type == "douban":
            return "https://book.douban.com/subject/{0}".format(self.val)
        elif format_type == "google":
            return "https://books.google.com/books?id={0}".format(self.val)
        elif format_type == "kobo":
            return "https://www.kobo.com/ebook/{0}".format(self.val)
        elif format_type == "barnesnoble":
            return "https://www.barnesandnoble.com/w/{0}".format(self.val)
        elif format_type == "lubimyczytac":
            return "https://lubimyczytac.pl/ksiazka/{0}/ksiazka".format(self.val)
        elif format_type == "litres":
            return "https://www.litres.ru/{0}".format(self.val)
        elif format_type == "issn":
            return "https://portal.issn.org/resource/ISSN/{0}".format(self.val)
        elif format_type == "isfdb":
            return "https://www.isfdb.org/cgi-bin/pl.cgi?{0}".format(self.val)
        elif format_type == "databazeknih":
            return "https://www.databazeknih.cz/knihy/{0}".format(self.val)
        elif format_type == "hardcover-slug":
            return "https://hardcover.app/books/{0}".format(self.val)
        elif format_type == "ibdb":
            return "https://ibdb.dev/book/{0}".format(self.val)
        elif format_type == "storygraph":
            return "https://app.thestorygraph.com/books/{0}".format(self.val)
        elif format_type == "smashwords":
            return "https://www.smashwords.com/books/view/{0}".format(self.val)
        elif format_type == "ebooks":
            return "https://www.ebooks.com/en-{0}".format(self.val)
        elif self.val.lower().startswith("javascript:"):
            return quote(self.val)
        elif self.val.lower().startswith("data:"):
            link, __, __ = str.partition(self.val, ",")
            return link
        else:
            return "{0}".format(self.val)


class Comments(Base):
    __tablename__ = 'comments'

    id = Column(Integer, primary_key=True)
    book = Column(Integer, ForeignKey('books.id'), nullable=False, unique=True)
    text = Column(String(collation='NOCASE'), nullable=False)

    def __init__(self, comment, book):
        super().__init__()
        self.text = comment
        self.book = book

    def get(self):
        return self.text

    def __repr__(self):
        return "<Comments({0})>".format(self.text)


class Tags(Base):
    __tablename__ = 'tags'

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(collation='NOCASE'), unique=True, nullable=False)

    def __init__(self, name):
        super().__init__()
        self.name = name

    def get(self):
        return self.name

    def __eq__(self, other):
        return self.name == other

    def __repr__(self):
        return "<Tags('{0})>".format(self.name)


class Authors(Base):
    __tablename__ = 'authors'

    id = Column(Integer, primary_key=True)
    name = Column(String(collation='NOCASE'), unique=True, nullable=False)
    sort = Column(String(collation='NOCASE'))
    link = Column(String, nullable=False, default="")

    def __init__(self, name, sort, link=""):
        super().__init__()
        self.name = name
        self.sort = sort
        self.link = link

    def get(self):
        return self.name

    def __eq__(self, other):
        return self.name == other

    def __repr__(self):
        return "<Authors('{0},{1}{2}')>".format(self.name, self.sort, self.link)


class Series(Base):
    __tablename__ = 'series'

    id = Column(Integer, primary_key=True)
    name = Column(String(collation='NOCASE'), unique=True, nullable=False)
    sort = Column(String(collation='NOCASE'))

    def __init__(self, name, sort):
        super().__init__()
        self.name = name
        self.sort = sort

    def get(self):
        return self.name

    def __eq__(self, other):
        return self.name == other

    def __repr__(self):
        return "<Series('{0},{1}')>".format(self.name, self.sort)


class Ratings(Base):
    __tablename__ = 'ratings'

    id = Column(Integer, primary_key=True)
    rating = Column(Integer, CheckConstraint('rating>-1 AND rating<11'), unique=True)

    def __init__(self, rating):
        super().__init__()
        self.rating = rating

    def get(self):
        return self.rating

    def __eq__(self, other):
        return self.rating == other

    def __repr__(self):
        return "<Ratings('{0}')>".format(self.rating)


class Languages(Base):
    __tablename__ = 'languages'

    id = Column(Integer, primary_key=True)
    lang_code = Column(String(collation='NOCASE'), nullable=False, unique=True)

    def __init__(self, lang_code):
        super().__init__()
        self.lang_code = lang_code

    def get(self):
        if hasattr(self, "language_name"):
            return self.language_name
        else:
            return self.lang_code

    def __eq__(self, other):
        return self.lang_code == other

    def __repr__(self):
        return "<Languages('{0}')>".format(self.lang_code)


class Publishers(Base):
    __tablename__ = 'publishers'

    id = Column(Integer, primary_key=True)
    name = Column(String(collation='NOCASE'), nullable=False, unique=True)
    sort = Column(String(collation='NOCASE'))

    def __init__(self, name, sort):
        super().__init__()
        self.name = name
        self.sort = sort

    def get(self):
        return self.name

    def __eq__(self, other):
        return self.name == other

    def __repr__(self):
        return "<Publishers('{0},{1}')>".format(self.name, self.sort)


class Data(Base):
    __tablename__ = 'data'
    __table_args__ = {'schema': 'calibre'}

    id = Column(Integer, primary_key=True)
    book = Column(Integer, ForeignKey('books.id'), nullable=False)
    format = Column(String(collation='NOCASE'), nullable=False)
    uncompressed_size = Column(Integer, nullable=False)
    name = Column(String, nullable=False)

    def __init__(self, book, book_format, uncompressed_size, name):
        super().__init__()
        self.book = book
        self.format = book_format
        self.uncompressed_size = uncompressed_size
        self.name = name

    # ToDo: Check
    def get(self):
        return self.name

    def __repr__(self):
        return "<Data('{0},{1}{2}{3}')>".format(self.book, self.format, self.uncompressed_size, self.name)


class Metadata_Dirtied(Base):
    __tablename__ = 'metadata_dirtied'
    id = Column(Integer, primary_key=True, autoincrement=True)
    book = Column(Integer, ForeignKey('books.id'), nullable=False, unique=True)

    def __init__(self, book):
        super().__init__()
        self.book = book


class BookMetadataEdit(Base):
    """The latest uninterrupted run of metadata-only edits to a book."""

    __tablename__ = "cwng_book_metadata_edit"
    __table_args__ = {"schema": "calibre"}

    book_id = Column(Integer, ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    book_uuid = Column(String, nullable=False)
    first_modified = Column(TIMESTAMP, nullable=False)
    last_modified = Column(TIMESTAMP, nullable=False)


def record_book_metadata_edit(session, book, previous):
    """Join contiguous metadata edits in the transaction that stamps the book."""
    table = BookMetadataEdit.__table__
    first_modified = previous.astimezone(timezone.utc).replace(tzinfo=None)
    last_modified = book.last_modified.astimezone(timezone.utc).replace(tzinfo=None)
    if not book.uuid or last_modified <= first_modified:
        return
    insert = sqlite_insert(table).values(
        book_id=book.id, book_uuid=book.uuid,
        first_modified=first_modified, last_modified=last_modified,
    )
    session.execute(insert.on_conflict_do_update(
        index_elements=[table.c.book_id],
        set_={
            "book_uuid": insert.excluded.book_uuid,
            "first_modified": case(
                (and_(table.c.book_uuid == insert.excluded.book_uuid,
                      table.c.last_modified == insert.excluded.first_modified),
                 table.c.first_modified),
                else_=insert.excluded.first_modified,
            ),
            "last_modified": insert.excluded.last_modified,
        },
    ))


# Import BookFormatChecksum from progress_syncing.models to keep model definition centralized
# Import directly from models module to avoid triggering progress_syncing/__init__.py chain
# which would cause circular import (models needs Base from db, but progress_syncing imports kosync)
from .progress_syncing import models as _progress_models  # noqa: E402
BookFormatChecksum = _progress_models.BookFormatChecksum


class Books(Base):
    __tablename__ = 'books'

    DEFAULT_PUBDATE = datetime(101, 1, 1, 0, 0, 0, 0)  # ("0101-01-01 00:00:00+00:00")
    _has_isbn_column = None

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(collation='NOCASE'), nullable=False, default='Unknown')
    sort = Column(String(collation='NOCASE'))
    author_sort = Column(String(collation='NOCASE'))
    timestamp = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))
    pubdate = Column(TIMESTAMP, default=DEFAULT_PUBDATE)
    series_index = Column(String, nullable=False, default="1.0")
    last_modified = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))
    path = Column(String, default="", nullable=False)
    has_cover = Column(Integer, default=0)
    uuid = Column(String)

    # Eager loading strategy: selectin, not subquery. Fork issues #184 + #185.
    # `lazy='selectin'` (introduced upstream PR #1279, fork PR #40 / bc9386c)
    # produced intermittent empty .authors / .tags / .languages / .comments on
    # books returned through `fill_indexpage`-shaped queries — the post-load's
    # inner subselect reproduces the parent FROM/WHERE/ORDER/LIMIT, so any
    # query-compile-state leak across the captured `CalibreDB.session` could
    # cause some books' relationships to be skipped (template renders missing
    # <summary> / <author> / <dcterms:language> / <category>). `lazy='selectin'`
    # is the modern SQLAlchemy 2.0 recommendation for collection eager loads:
    # one extra `WHERE parent_id IN (...)` query per relationship, atomic, no
    # dependence on parent SQL. Still eager, so PR #40's DetachedInstanceError
    # case (upstream #1067 / #1130 / #1139) remains covered. See
    # notes/184-185-DESIGN.md for the live SQL trace + verification.
    authors = relationship(Authors, secondary=books_authors_link, backref='books', lazy='selectin')
    tags = relationship(Tags, secondary=books_tags_link, backref='books', order_by="Tags.name", lazy='selectin')
    comments = relationship(Comments, backref='books', lazy='selectin')
    data = relationship(Data, backref='books', lazy='selectin')
    series = relationship(Series, secondary=books_series_link, backref='books', lazy='selectin')
    ratings = relationship(Ratings, secondary=books_ratings_link, backref='books', lazy='selectin')
    languages = relationship(Languages, secondary=books_languages_link, backref='books', lazy='selectin')
    publishers = relationship(Publishers, secondary=books_publishers_link, backref='books', lazy='selectin')
    identifiers = relationship(
        Identifiers,
        primaryjoin=lambda: and_(
            Books.id == Identifiers.book,
            func.substr(
                func.lower(Identifiers.type), 1, len(INTERNAL_IDENTIFIER_PREFIX)
            ) != INTERNAL_IDENTIFIER_PREFIX,
        ),
        backref='books',
        lazy='selectin',
    )
    internal_identifiers = relationship(
        Identifiers,
        primaryjoin=lambda: and_(
            Books.id == Identifiers.book,
            func.substr(
                func.lower(Identifiers.type), 1, len(INTERNAL_IDENTIFIER_PREFIX)
            ) == INTERNAL_IDENTIFIER_PREFIX,
        ),
        viewonly=True,
        lazy='select',
    )

    def __init__(self, title, sort, author_sort, timestamp, pubdate, series_index, last_modified, path, has_cover,
                 authors, tags, languages=None):
        super().__init__()
        self.title = title
        self.sort = sort
        self.author_sort = author_sort
        self.timestamp = timestamp
        self.pubdate = pubdate
        self.series_index = series_index
        self.last_modified = last_modified
        self.path = path
        self.has_cover = (has_cover is not None)

    def __repr__(self):
        return "<Books('{0},{1}{2}{3}{4}{5}{6}{7}{8}')>".format(self.title, self.sort, self.author_sort,
                                                                self.timestamp, self.pubdate, self.series_index,
                                                                self.last_modified, self.path, self.has_cover)

    @property
    def atom_timestamp(self):
        # OPDS atom:updated is defined as "the most recent instant in time
        # when the entry was modified". Books.timestamp is the date added and
        # never changes after import, so metadata and cover edits were
        # invisible to OPDS sync clients. Use last_modified, which Calibre
        # updates on every metadata or cover change; fall back to timestamp
        # only if last_modified happens to be missing.
        t = self.last_modified or self.timestamp
        if t is None:
            return ''
        return t.strftime('%Y-%m-%dT%H:%M:%S+00:00') or ''

    @property
    def isbn(self):
        for identifier in self.identifiers:
            if identifier.type and identifier.type.lower() == "isbn":
                return identifier.val or ""
        if self._has_isbn_column:
            session = object_session(self)
            if session is not None:
                try:
                    value = session.execute(text("SELECT isbn FROM books WHERE id = :id"),
                                            {"id": self.id}).scalar()
                    return value or ""
                except Exception:
                    Books._has_isbn_column = False
                    return ""
        return ""


class CustomColumns(Base):
    __tablename__ = 'custom_columns'

    id = Column(Integer, primary_key=True)
    label = Column(String)
    name = Column(String)
    datatype = Column(String)
    mark_for_delete = Column(Boolean)
    editable = Column(Boolean)
    display = Column(String)
    is_multiple = Column(Boolean)
    normalized = Column(Boolean)

    def get_display_dict(self):
        display_dict = json.loads(self.display)
        return display_dict

    def to_json(self, value, extra, sequence):
        content = dict()
        content['table'] = "custom_column_" + str(self.id)
        content['column'] = "value"
        content['datatype'] = self.datatype
        content['is_multiple'] = None if not self.is_multiple else "|"
        content['kind'] = "field"
        content['name'] = self.name
        content['search_terms'] = ['#' + self.label]
        content['label'] = self.label
        content['colnum'] = self.id
        content['display'] = self.get_display_dict()
        content['is_custom'] = True
        content['is_category'] = self.datatype in ['text', 'rating', 'enumeration', 'series']
        content['link_column'] = "value"
        content['category_sort'] = "value"
        content['is_csp'] = False
        content['is_editable'] = self.editable
        content['rec_index'] = sequence + 22     # toDo why ??
        if isinstance(value, datetime):
            content['#value#'] = {"__class__": "datetime.datetime",
                                  "__value__": value.strftime("%Y-%m-%dT%H:%M:%S+00:00")}
        else:
            content['#value#'] = value
        content['#extra#'] = extra
        content['is_multiple2'] = {} if not self.is_multiple else {"cache_to_list": "|", "ui_to_list": ",",
                                                                   "list_to_ui": ", "}
        return json.dumps(content, ensure_ascii=False)


class AlchemyEncoder(json.JSONEncoder):

    def default(self, o):
        if isinstance(o.__class__, DeclarativeMeta):
            # an SQLAlchemy class
            fields = {}
            for field in [x for x in dir(o) if not x.startswith('_') and x != 'metadata' and x != "password"]:
                if field == 'books':
                    continue
                data = o.__getattribute__(field)
                try:
                    if isinstance(data, str):
                        data = data.replace("'", "\'")
                    elif isinstance(data, InstrumentedList):
                        el = list()
                        # ele = None
                        for ele in data:
                            if hasattr(ele, 'value'):       # converter for custom_column values
                                if isinstance(ele.value, datetime):
                                    el.append(ele.value.date().isoformat() if ele.value.year > 101 else "")
                                elif ele.value is None:
                                    el.append("")
                                else:
                                    el.append(str(ele.value))
                            elif ele.get:
                                el.append(ele.get())
                            else:
                                el.append(json.dumps(ele, cls=AlchemyEncoder))
                        if field == 'authors':
                            data = " & ".join(el)
                        else:
                            data = ",".join(el)
                        if data == '[]':
                            data = ""
                    else:
                        json.dumps(data)
                    fields[field] = data
                except Exception:
                    fields[field] = ""
            # a json-encodable dict
            return fields

        return json.JSONEncoder.default(self, o)


def _make_session_factory(engine):
    """Build the calibre ``scoped_session``, scoped to the current *greenlet*.

    SQLAlchemy's default scope is the OS thread. That is the wrong unit here.
    CWNG serves every request from a gevent greenlet and deliberately does not
    call ``monkey.patch_all()`` (notes/561-embed-gevent-hub-block-DESIGN.md), so
    every concurrent request runs on the *same* OS thread and, under the default
    scope, shares one Session. ``shutdown_session`` (``cps/__init__.py``) then
    calls ``remove()`` on every request teardown, which closes that shared
    Session -- expunging the ORM objects other in-flight requests are still
    reading from. The victim fails wherever it happens to be, typically with
    ``InvalidRequestError: Instance ... is not persistent within this Session``
    (fork #1150).

    ``greenlet.getcurrent()`` returns a distinct object per greenlet, and a
    distinct root greenlet per OS thread, so this scope *subsumes* thread
    scoping: background ``WorkerThread``s stay isolated from request handlers
    exactly as before (fork #1121), and request greenlets are now isolated from
    each other as well. Per-request ``remove()`` becomes correct rather than
    destructive, because it can only reach the caller's own Session.

    Passing any ``scopefunc`` swaps SQLAlchemy's ``ThreadLocalRegistry`` (a
    ``threading.local``, freed with its thread) for a plain dict, which would
    retain a Session for every greenlet that never reaches a teardown. Measured:
    50 dead greenlets leave 50 entries with a plain dict and 0 with weak keys,
    so the map is weak-keyed. Sessions still die with their greenlet.

    Note this does not make transaction boundaries per-greenlet: ``StaticPool``
    keeps one DBAPI connection process-wide (required, see
    notes/fix-udf-gil-deadlock-DESIGN.md), so a ``commit()`` still commits any
    other in-flight write. That is unchanged by this function -- it was equally
    true when every greenlet shared a single Session -- and is tracked
    separately. What changes is that identity maps are no longer shared, and no
    request can close another's Session.
    """
    factory = scoped_session(sessionmaker(autocommit=False,
                                          autoflush=True,
                                          bind=engine, future=True),
                             scopefunc=_current_greenlet)
    if _current_greenlet is not None:
        factory.registry.registry = WeakKeyDictionary()
    return factory


def rank_typeahead_names(names, query):
    """Order typeahead suggestions best-match-first: exact, then prefix, then
    anywhere, alphabetical within each rank.

    The suggestion query is a `LIKE %query%`, which on its own returns whatever
    order the name index yields. That put "Conduct of life -- Fiction" ahead of
    the tag "Life" and "Paranormal Romance" ahead of "Romance" (#1398), and the
    editor pre-selects the first row, so Enter applied a tag the user had not
    typed. Callers cap the list AFTER ranking, so an exact match can no longer
    be truncated away by a library with many partial matches.

    Ordering only -- nothing is filtered out, so free-text entry of a genuinely
    new value is unaffected.
    """
    needle = (query or '').strip().lower()
    if not needle:
        return sorted(names, key=lambda name: name.lower())

    def sort_key(name):
        lowered = name.lower()
        if lowered == needle:
            rank = 0
        elif lowered.startswith(needle):
            rank = 1
        else:
            rank = 2
        return rank, lowered

    return sorted(names, key=sort_key)


# How often a request may stat metadata.db for an outside replacement, and how
# old a replacement must be before it is trusted to be completely written.
METADATA_DB_REPLACEMENT_CHECK_SECONDS = 5.0
METADATA_DB_SETTLE_SECONDS = 2.0


class CalibreDB:
    _init = False
    engine = None
    config = None
    session_factory = None
    _desktop_compat = False
    book_metadata_edits_available = False
    # This is a WeakSet so that references here don't keep other CalibreDB
    # instances alive once they reach the end of their respective scopes
    instances = WeakSet()
    _reconnect_lock = threading.RLock()  # Reentrant lock to prevent concurrent reconnect operations
    # The metadata.db this process opened, as (path, (st_dev, st_ino)). A sync tool
    # that swaps in a new file leaves the open connection on the old one (#2291).
    _metadata_db_path = None
    _guarded_catalog_file = None
    _metadata_db_identity = None
    _metadata_db_content = None
    # The engine's one SQLite connection, the WAL path it writes to, and the last
    # data_version it saw (SQLite changes it when another connection commits).
    _catalog_handle = None
    _catalog_data_version = None
    _checkpointed_changes = None
    _replacement_checked_at = None
    _replacement_candidate = None
    _replacement_check_gate = threading.Lock()

    def __init__(self, expire_on_commit=True, init=False):
        """ Initialize a new CalibreDB session
        """
        # Per-thread storage for an *explicitly assigned* session (see the
        # ``session`` property). Not the sessions themselves — those live in
        # ``session_factory``'s own thread-local registry. Assigning
        # ``self.session = None`` here would run the setter and tear down the
        # calling thread's session, which matters because ``CalibreDB()`` is
        # constructed inside request handlers (e.g. ``cps/web.py``).
        self._session_local = threading.local()
        self._expire_on_commit = expire_on_commit
        if init:
            self.init_db(expire_on_commit)

    # -- session resolution (#1121) ------------------------------------------
    #
    # ``session_factory`` is a ``scoped_session``, which hands each thread its
    # own Session. Storing the result of calling it on a plain attribute threw
    # that away: whichever thread called ``init_session()`` last published its
    # Session onto the shared attribute, and all ~270 ``calibre_db.session``
    # call sites then read *that* thread's Session. CWNG runs gevent without
    # ``monkey.patch_all()``, so ``WorkerThread`` is a real OS thread — two
    # genuinely concurrent users of one Session and one SQLite connection.
    #
    # ``session`` is now a property that resolves through the registry on every
    # read, so thread-locality survives. The setter is kept because callers
    # assign to it: ``cps/editbooks.py`` drops a poisoned session with
    # ``calibre_db.session = None``, and tests substitute stubs. Those
    # assignments are now scoped to the assigning thread instead of leaking to
    # every other one.

    @property
    def _local(self):
        """Thread-local override slot, created on demand.

        Built lazily rather than only in ``__init__`` because instances reach
        this property without ``__init__`` having run — ``order_authors`` and
        friends are exercised via ``CalibreDB.__new__(CalibreDB)`` to avoid
        needing a Flask app. A property that raises AttributeError on a
        partially constructed instance would be a worse contract than the
        plain attribute it replaced.
        """
        local = self.__dict__.get("_session_local")
        if local is None:
            local = threading.local()
            self.__dict__["_session_local"] = local
        return local

    def _peek_session(self):
        """The thread's current session, or None. Never creates one."""
        local = self._local
        if getattr(local, "override_set", False):
            return local.override
        factory = type(self).session_factory
        if factory is None:
            return None
        try:
            if not factory.registry.has():
                return None
        except Exception:
            return None
        return factory()

    def _clear_session_override(self):
        local = self._local
        local.override = None
        local.override_set = False

    @property
    def session(self):
        local = self._local
        if getattr(local, "override_set", False):
            return local.override
        factory = type(self).session_factory
        if factory is None:
            return None
        # ``scoped_session`` creates this thread's Session on first call and
        # returns the same one thereafter. Apply expire_on_commit only on
        # creation so we don't stomp a setting another holder chose.
        try:
            fresh = not factory.registry.has()
        except Exception:
            fresh = False
        session = factory()
        if fresh:
            session.expire_on_commit = getattr(self, "_expire_on_commit", True)
        return session

    @session.setter
    def session(self, value):
        if value is None:
            # "Drop what this thread was using." Clear any override and
            # discard the thread's registry entry so the next read builds a
            # fresh Session from the *current* factory — which is what makes
            # reconnects visible to threads other than the one that ran them.
            self._clear_session_override()
            factory = type(self).session_factory
            if factory is not None:
                try:
                    factory.remove()
                except Exception:
                    pass
            return
        local = self._local
        local.override = value
        local.override_set = True

    @session.deleter
    def session(self):
        """Drop this thread's override and go back to the registry.

        Needed because ``session`` used to be a plain instance attribute:
        ``mock.patch.object(calibre_db, "session", ...)`` records that it was
        absent from ``__dict__`` and restores by deleting it. Without a
        deleter every such patch raises on exit. Unlike assigning ``None``
        this does not remove the thread's Session — it only stops overriding
        how it is looked up.
        """
        self._clear_session_override()

    def init_db(self, expire_on_commit=True):
        if self._init:
            self.init_session(expire_on_commit)

        self.instances.add(self)

    def init_session(self, expire_on_commit=True):
        if self.session_factory is None:
            log.error("Cannot init session: session_factory is None")
            return
        self._expire_on_commit = expire_on_commit
        # Drop any override so this instance goes back to the shared registry,
        # then materialise this thread's Session.
        self._clear_session_override()
        session = self.session_factory()
        session.expire_on_commit = expire_on_commit
        # UDFs (lower/uuid4/title_sort) are registered once per SQLite
        # connection via the engine-level ``connect`` event listener
        # (``_register_sqlite_udfs``); no per-Session call needed.

    def ensure_session(self, expire_on_commit=True):
        """Ensure a valid SQLAlchemy session exists.
        This protects against brief windows where dispose() nulled the session during a reconnect.
        Holds lock during entire recreation to prevent race conditions.
        """
        if self.session is not None:
            return  # Fast path - session already exists
        
        # Session is None - need to recreate it
        # Acquire lock to ensure atomic recreation (no interruption by dispose)
        with self._reconnect_lock:
            # Double-check after acquiring lock (another thread may have recreated it)
            if self.session is not None:
                return
            
            # Try to recreate session from factory
            if self.session_factory is not None:
                try:
                    self.init_session(expire_on_commit)
                    return  # Success
                except Exception as ex:
                    log.error(f"Failed to init session from factory: {ex}")
            
            # Factory is None or init failed - try to rebuild entire database setup
            if self.config and getattr(self.config, 'config_calibre_dir', None):
                try:
                    log.warning("Session factory unavailable, attempting to rebuild database setup")
                    # Note: setup_db will call dispose() which is safe because we hold _reconnect_lock (RLock is reentrant)
                    self.setup_db(self.config.config_calibre_dir, ub.app_DB_path)
                    # After setup_db, session_factory should exist, try to init session
                    if self.session is None and self.session_factory is not None:
                        self.init_session(expire_on_commit)
                        if self.session is not None:
                            return
                except Exception as ex:
                    log.error(f"Failed to rebuild database setup in ensure_session: {ex}")

            # Fallback: attempt to initialize from app.db if config is missing or setup failed
            if self.session is None and ub.app_DB_path:
                try:
                    log.warning("Session still unavailable; attempting init from app.db")
                    from .calibre_init import init_calibre_db_from_app_db
                    if init_calibre_db_from_app_db(ub.app_DB_path):
                        self.init_session(expire_on_commit)
                        if self.session is not None:
                            return
                except Exception as ex:
                    log.error(f"Failed to init session from app.db in ensure_session: {ex}")
            
            # If we still don't have a session, log warning
            # Don't raise exception - let caller handle AttributeError if they try to use None session
            if self.session is None:
                log.error("ensure_session: Unable to create session - session factory and config unavailable")

    @classmethod
    def setup_db_cc_classes(cls, cc):
        cc_ids = []
        books_custom_column_links = {}
        for row in cc:
            if row.datatype not in cc_exceptions:
                if row.datatype == 'series':
                    dicttable = {'__tablename__': 'books_custom_column_' + str(row.id) + '_link',
                                 'id': Column(Integer, primary_key=True),
                                 'book': Column(Integer, ForeignKey('books.id'),
                                                primary_key=True),
                                 'map_value': Column('value', Integer,
                                                     ForeignKey('custom_column_' +
                                                                str(row.id) + '.id'),
                                                     primary_key=True),
                                 'extra': Column(Float),
                                 'asoc': relationship('custom_column_' + str(row.id), uselist=False),
                                 'value': association_proxy('asoc', 'value')
                                 }
                    books_custom_column_links[row.id] = type(str('books_custom_column_' + str(row.id) + '_link'),
                                                             (Base,), dicttable)
                if row.datatype in ['rating', 'text', 'enumeration']:
                    books_custom_column_links[row.id] = Table('books_custom_column_' + str(row.id) + '_link',
                                                              Base.metadata,
                                                              Column('book', Integer, ForeignKey('books.id'),
                                                                     primary_key=True),
                                                              Column('value', Integer,
                                                                     ForeignKey('custom_column_' +
                                                                                str(row.id) + '.id'),
                                                                     primary_key=True)
                                                              )
                cc_ids.append([row.id, row.datatype])

                ccdict = {'__tablename__': 'custom_column_' + str(row.id),
                          'id': Column(Integer, primary_key=True)}
                if row.datatype == 'float':
                    ccdict['value'] = Column(Float)
                elif row.datatype == 'int':
                    ccdict['value'] = Column(Integer)
                elif row.datatype == 'datetime':
                    ccdict['value'] = Column(TIMESTAMP)
                elif row.datatype == 'bool':
                    ccdict['value'] = Column(Boolean)
                else:
                    ccdict['value'] = Column(String)
                if row.datatype in ['float', 'int', 'bool', 'datetime', 'comments']:
                    ccdict['book'] = Column(Integer, ForeignKey('books.id'))
                cc_classes[row.id] = type(str('custom_column_' + str(row.id)), (Base,), ccdict)

        for cc_id in cc_ids:
            if cc_id[1] in ['bool', 'int', 'float', 'datetime', 'comments']:
                setattr(Books,
                        'custom_column_' + str(cc_id[0]),
                        relationship(cc_classes[cc_id[0]],
                                     primaryjoin=(
                                         Books.id == cc_classes[cc_id[0]].book),
                                     backref='books'))
            elif cc_id[1] == 'series':
                setattr(Books,
                        'custom_column_' + str(cc_id[0]),
                        relationship(books_custom_column_links[cc_id[0]],
                                     backref='books'))
            else:
                setattr(Books,
                        'custom_column_' + str(cc_id[0]),
                        relationship(cc_classes[cc_id[0]],
                                     secondary=books_custom_column_links[cc_id[0]],
                                     backref='books'))

        return cc_classes

    @classmethod
    def check_valid_db(cls, config_calibre_dir, app_db_path, config_calibre_uuid):
        if not config_calibre_dir:
            return False, False
        dbpath = os.path.join(config_calibre_dir, "metadata.db")
        if not os.path.exists(dbpath):
            return False, False
        db_writable = os.access(dbpath, os.W_OK)
        try:
            check_engine = create_engine('sqlite://',
                                         echo=False,
                                         isolation_level="SERIALIZABLE",
                                         # factory: GIL↔sqlite-mutex deadlock
                                         # guard, see _SerializedSqliteConnection
                                         connect_args={'check_same_thread': False, 'timeout': 30,
                                                       'factory': _SerializedSqliteConnection},
                                         poolclass=StaticPool)
            event.listen(check_engine, "connect", _register_sqlite_udfs)
            with check_engine.begin() as connection:
                connection.execute(text("attach database '{}' as calibre;".format(dbpath)))
                connection.execute(text("attach database '{}' as app_settings;".format(app_db_path)))
                # Try enabling WAL to improve concurrency unless running on a network share
                # Controlled by env var NETWORK_SHARE_MODE (default False)
                try:
                    nsm = network_share_mode_enabled()
                    dc = os.getenv('DESKTOP_COMPAT_MODE', 'False').lower() in ('1', 'true', 'yes', 'on')
                    if not nsm and not dc and db_writable:
                        connection.execute(text("PRAGMA calibre.journal_mode=WAL"))
                        connection.execute(text("PRAGMA app_settings.journal_mode=WAL"))
                    else:
                        if nsm or dc:
                            reason = "NETWORK_SHARE_MODE=true" if nsm else "DESKTOP_COMPAT_MODE=true"
                        else:
                            reason = "metadata.db not writable"
                        log.warning("WAL mode disabled for calibre/app_settings (%s)", reason)
                except Exception:
                    pass
                # Wait up to 60s for any external writer (calibredb during
                # ingest) instead of failing fast on contention. Required
                # for fork issue #192 — without this, transient locks on
                # mergerfs/SMB/NFS surface as immediate OperationalError.
                try:
                    connection.execute(text("PRAGMA busy_timeout=60000"))
                except Exception:
                    pass
                local_session = scoped_session(sessionmaker())
                local_session.configure(bind=connection)
                database_uuid = local_session().query(Library_Id).one_or_none()
                # local_session.dispose()

            check_engine.connect()
            db_change = config_calibre_uuid != database_uuid.uuid
        except Exception:
            return False, False
        return True, db_change

    @classmethod
    def update_config(cls, config):
        cls.config = config

    def reapply_title_sort(self):
        """Recompute the stored ``sort`` column for every book using the
        current ``config_title_regex``.

        Calibre's ``metadata.db`` only recomputes a book's ``sort`` value
        when its *title* changes — the ``books_update_trg`` trigger fires
        ``UPDATE books SET sort=title_sort(NEW.title) WHERE OLD.title <>
        NEW.title``. Changing the title-sort regex in the admin view
        therefore leaves every existing row's ``sort`` stale until the book
        is edited, so UI/OPDS listings keep the old order (issue #522).

        ``UPDATE books SET sort = title_sort(title)`` re-derives every row
        through the registered ``title_sort`` UDF, which reads the now-updated
        regex from ``CalibreDB.config`` at call time. This mirrors Calibre
        desktop's "regex change recalculates all title-sort values". The
        statement leaves ``title`` untouched, so ``books_update_trg`` does not
        fire (and ``PRAGMA recursive_triggers`` is off regardless). Returns
        the number of rows updated, and re-raises after rolling back if the
        update fails so the caller can surface the failure instead of silently
        reporting a zero-row success while listings stay stale.
        """
        if self.session is None:
            return 0
        try:
            result = self.session.execute(
                text("UPDATE books SET sort = title_sort(title)"))
            self.session.commit()
            return result.rowcount
        except OperationalError as ex:
            self.session.rollback()
            log.error("Failed to recompute title sort: {}".format(ex))
            raise

    @classmethod
    def setup_db(cls, config_calibre_dir, app_db_path):
        # Wrap entire method in lock to ensure atomic setup operation
        # RLock is reentrant, so nested calls (e.g., from reconnect_db) are safe
        with cls._reconnect_lock:
            # Always call dispose to clean up old sessions/connections
            cls.dispose()
            cls._catalog_handle = None
            cls._checkpointed_changes = None
            cls.book_metadata_edits_available = False

            if not config_calibre_dir:
                log.error("setup_db failed: config_calibre_dir is None or empty")
                if cls.config:
                    cls.config.invalidate()
                return None

            dbpath = os.path.join(config_calibre_dir, "metadata.db")
            if not os.path.exists(dbpath):
                log.error(f"setup_db failed: metadata.db not found at {dbpath}")
                if cls.config:
                    if hasattr(cls.config, "invalidate"):
                        cls.config.invalidate()
                return None

            db_writable = os.access(dbpath, os.W_OK)
            nsm = network_share_mode_enabled()
            desktop_compat = os.getenv('DESKTOP_COMPAT_MODE', 'False').lower() in ('1', 'true', 'yes', 'on')

            catalog_paths = None
            if search_worker_enabled():
                metadata, settings = CatalogFile.at_path(dbpath), CatalogFile.at_path(app_db_path)
                if local_catalog_paths(metadata.resolved, settings.resolved):
                    catalog_paths = (metadata, settings)

            try:
                if desktop_compat:
                    # DESKTOP_COMPAT_MODE: use NullPool so every SQLAlchemy session
                    # gets its own SQLite connection that is fully closed when the
                    # Flask request ends (teardown_appcontext calls
                    # session_factory.remove()). This releases the SQLite file lock
                    # after each request, allowing calibre desktop to open the same
                    # library between web requests. Intended for use alongside
                    # NETWORK_SHARE_MODE=true where WAL is disabled and a persistent
                    # StaticPool connection would otherwise hold the lock indefinitely.
                    #
                    # Trade-off: each request pays one extra SMB open/close round-trip.
                    # Under contention a Flask worker thread blocks for up to busy_timeout
                    # (60s) — heavy calibre desktop use while the server is active can stall
                    # the web UI. They serialise rather than corrupt.
                    from sqlalchemy.pool import NullPool

                    # Capture paths in a closure so the connect listener can reach them
                    # without keeping a reference to cls (avoids accidental retention).
                    _dbpath = dbpath
                    _app_db_path = app_db_path

                    def _attach_and_configure(dbapi_connection, connection_record):
                        _register_sqlite_udfs(dbapi_connection, connection_record)
                        cur = dbapi_connection.cursor()
                        try:
                            cur.execute("ATTACH DATABASE ? AS calibre", (_dbpath,))
                            cur.execute("ATTACH DATABASE ? AS app_settings", (_app_db_path,))
                            cur.execute("PRAGMA busy_timeout=60000")
                        finally:
                            cur.close()

                    # One-time startup only: per-connection mode switches checkpoint the WAL
                    # and destroy any frames Calibre desktop wrote, corrupting its transactions.
                    if nsm and db_writable:
                        import sqlite3 as _sqlite3
                        import time as _time
                        for _dbfile in (dbpath, app_db_path):
                            for attempt in range(10):
                                try:
                                    _startup_conn = _sqlite3.connect(_dbfile, timeout=6)
                                    try:
                                        mode = _startup_conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
                                    finally:
                                        _startup_conn.close()
                                    if mode == 'delete':
                                        break
                                    # Mode didn't switch (another connection holds WAL); retry.
                                except Exception:
                                    pass
                                _time.sleep(1)
                            else:
                                log.warning("DESKTOP_COMPAT_MODE: could not convert %s to DELETE "
                                            "journal mode after 10 attempts; WAL may still be active.", _dbfile)

                    cls.engine = create_engine('sqlite://',
                                               echo=False,
                                               isolation_level="SERIALIZABLE",
                                               connect_args={'check_same_thread': False, 'timeout': 30,
                                                             'factory': _SerializedSqliteConnection},
                                               poolclass=NullPool)
                    event.listen(cls.engine, "connect", _attach_and_configure)
                    cls._desktop_compat = True
                    log.warning(
                        "DESKTOP_COMPAT_MODE=true: using per-request SQLite connections. "
                        "calibre desktop can access the library between web requests. "
                        "WAL mode remains disabled (NETWORK_SHARE_MODE behaviour).")
                    if not nsm:
                        log.warning(
                            "DESKTOP_COMPAT_MODE=true without NETWORK_SHARE_MODE=true: "
                            "behaviour is technically valid on a local library but untested.")
                else:
                    cls._desktop_compat = False
                    cls.engine = create_engine('sqlite://',
                                               echo=False,
                                               isolation_level="SERIALIZABLE",
                                               # factory: GIL↔sqlite-mutex deadlock
                                               # guard, see _SerializedSqliteConnection
                                               connect_args={'check_same_thread': False, 'timeout': 30,
                                                             'factory': _SerializedSqliteConnection,
                                                             'uri': bool(catalog_paths)},
                                               poolclass=StaticPool)
                    event.listen(cls.engine, "connect", _register_sqlite_udfs)
                    with cls.engine.begin() as connection:
                        if catalog_paths:
                            _attach_search_catalog(connection, *catalog_paths)
                        else:
                            connection.execute(text("attach database '{}' as calibre;".format(dbpath)))
                            connection.execute(text("attach database '{}' as app_settings;".format(app_db_path)))
                        # Try enabling WAL to improve concurrency unless running on a network share
                        # Controlled by env var NETWORK_SHARE_MODE (default False)
                        try:
                            if not nsm and db_writable:
                                connection.execute(text("PRAGMA calibre.journal_mode=WAL"))
                                connection.execute(text("PRAGMA app_settings.journal_mode=WAL"))
                            else:
                                reason = "NETWORK_SHARE_MODE=true" if nsm else "metadata.db not writable"
                                log.warning("WAL mode disabled for calibre/app_settings (%s)", reason)
                        except Exception:
                            pass
                        # Wait up to 60s for any external writer (calibredb
                        # during ingest) before failing the query. Required
                        # for fork issue #192 — without this, transient
                        # locks on mergerfs/SMB/NFS surface as immediate
                        # apsw.BusyError and crash the import.
                        try:
                            connection.execute(text("PRAGMA busy_timeout=60000"))
                        except Exception:
                            pass

                conn = cls.engine.connect()
                # conn.text_factory = lambda b: b.decode(errors = 'ignore') possible fix for #1302
            except Exception as ex:
                log.error(f"setup_db failed during engine creation: {ex}")
                if cls.config:
                    if hasattr(cls.config, "invalidate"):
                        cls.config.invalidate(ex)
                return None

            if cls.config:
                cls.config.db_configured = True

            if not cc_classes:
                try:
                    cc = conn.execute(text("SELECT id, datatype FROM custom_columns"))
                    cls.setup_db_cc_classes(cc)
                except OperationalError as e:
                    log.error_or_exception(e)
                    if cls.config:
                        if hasattr(cls.config, "invalidate"):
                            cls.config.invalidate(e)
                    return None

            try:
                cols = conn.execute(text("PRAGMA calibre.table_info(books)")).fetchall()
                Books._has_isbn_column = any(row[1] == "isbn" for row in cols)
            except Exception:
                Books._has_isbn_column = False

            cls.session_factory = _make_session_factory(cls.engine)
            for inst in cls.instances:
                inst.init_session()

            # Ensure progress syncing tables exist in metadata.db (book checksums).
            # The table is a schema invariant — its existence must not depend on
            # KOReader sync being enabled, because three writers in scripts/
            # (ingest_processor, cover_enforcer, kindle_epub_fixer) historically
            # fire on every ingest. The table is small and empty when sync is
            # off; the writers themselves are gated separately. See fork #219.
            # A library shared with other programs (NETWORK_SHARE_MODE,
            # DESKTOP_COMPAT_MODE) gets no table it didn't ask for, so there it
            # waits for KOReader sync, which cannot match a push to a book
            # without it (#3125).
            from .progress_syncing.models import ensure_calibre_db_tables
            from .progress_syncing.settings import is_koreader_sync_enabled
            shared_library = nsm or desktop_compat
            if db_writable and (not shared_library or is_koreader_sync_enabled()):
                ensure_calibre_db_tables(conn)
            if db_writable and not shared_library:
                try:
                    BookMetadataEdit.__table__.create(conn, checkfirst=True)
                    conn.commit()
                    cls.book_metadata_edits_available = True
                except SQLAlchemyError:
                    conn.rollback()
                    log.warning("Book metadata edit tracking is unavailable", exc_info=True)

            # With NullPool (DESKTOP_COMPAT_MODE) the setup connection is not the
            # shared persistent connection — close it so the file lock is released
            # before normal request handling begins.
            if desktop_compat:
                try:
                    conn.close()
                except Exception:
                    pass
            elif conn.execute(text("PRAGMA calibre.journal_mode")).scalar() == "wal":
                # Last, because switching to WAL changes data_version too.
                cls._catalog_data_version = conn.execute(text("PRAGMA calibre.data_version")).scalar()
                cls._catalog_handle = (conn.connection.dbapi_connection, os.path.realpath(dbpath) + "-wal")

            attachments = conn.info.get("catalog_attachments", {}) if catalog_paths else {}
            cls._guarded_catalog_file = attachments.get("calibre")
            try:
                st = os.stat(dbpath)
                cls._metadata_db_identity = (st.st_dev, st.st_ino)
                cls._metadata_db_content = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                cls._metadata_db_path = dbpath
            except OSError:
                cls._metadata_db_identity = None
            if cls._guarded_catalog_file is not None:
                cls._metadata_db_identity = cls._guarded_catalog_file.identity
                cls._metadata_db_path = dbpath
            cls._replacement_candidate = None

            cls._init = True
        # End of with cls._reconnect_lock

    @classmethod
    def reconnect_if_metadata_db_replaced(cls, app_db_path):
        """Reconnect when metadata.db on disk is no longer the file we opened.

        Copy and sync tools (rsync, Syncthing, most NAS sync apps) write a new
        file and rename it over metadata.db. The engine's connection stays on
        the replaced file, so new books stay invisible until a manual
        "Reconnect Calibre Database" (#2291). SQLite itself never replaces the
        file, so a changed device/inode always means an outside copy.

        Cheap enough for every request: one stat per interval, and requests
        that arrive while another one is checking skip the check. A file that
        was modified in the last few seconds may still be being written, so it
        is only adopted once it is seen unchanged on a later check.
        """
        path = cls._metadata_db_path
        if not path or cls._metadata_db_identity is None or cls.config is None:
            return False
        now = time.monotonic()
        checked_at = cls._replacement_checked_at
        if checked_at is not None and now - checked_at < METADATA_DB_REPLACEMENT_CHECK_SECONDS:
            return False
        if not cls._replacement_check_gate.acquire(blocking=False):
            return False
        try:
            cls._replacement_checked_at = now
            # First, while the connection still belongs to whichever file it
            # opened: what stays in the WAL overwrites a file synced over it.
            wal_empty = cls._empty_catalog_wal()
            try:
                st = os.stat(path)
            except OSError:
                # Mid-swap (deleted, not yet recreated): look again next time.
                cls._replacement_candidate = None
                return False
            content = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            search_source = cls._guarded_catalog_file if search_worker_enabled() else None
            identity = (st.st_dev, st.st_ino)
            resolved = os.path.realpath(path) if search_source else None
            if identity == cls._metadata_db_identity and (not search_source or resolved == search_source.resolved):
                cls._metadata_db_content = content
                cls._replacement_candidate = None
                return False
            if search_source and open_readers:
                # These searches have the old file open and can only fail now.
                with searches_stopped(closing=True):
                    wal_empty = cls._empty_catalog_wal()
            if not search_source and content == cls._metadata_db_content:
                # Same file under a new inode number: SMB mounts with
                # noserverino renumber files the client re-looks-up. A copy can
                # keep the size and modified time but not the change time, and
                # SQLite refuses to edit through a connection to the old file
                # (#3302). While the old WAL is in use the file stays unknown
                # and a reconnect is still refused.
                if wal_empty:
                    cls._metadata_db_identity = (st.st_dev, st.st_ino)
                return False
            observation = (*identity, *content, resolved)
            settled = (observation == cls._replacement_candidate
                       or time.time() - st.st_mtime >= METADATA_DB_SETTLE_SECONDS)
            if not settled:
                cls._replacement_candidate = observation
                return False
            if not wal_empty:
                # Opening the new file now would replay the old WAL over it.
                log.warning("metadata.db at %s was replaced on disk, but the previous file is "
                            "still in use; reconnecting once it is free", path)
                return False
            if search_source:
                if open_readers:
                    # A search still has the old file open, and with it metadata.db-shm.
                    # Closing it after we switch would drop the new library's locks
                    # there. No search can open the old file now, so wait for this one.
                    return False
                replacement = CatalogFile.at_path(path, identity)
                # SQLite applies a journal found beside the file to it. When the same
                # file moved, the journals at its former name still belong to it.
                if (replacement.has_journal() or not _search_catalog_opens(replacement)
                        or (identity == search_source.identity and search_source.has_journal(wal=True))):
                    return False
            log.info("metadata.db at %s was replaced on disk (e.g. by a sync tool); "
                     "reconnecting to the new file", path)
            if not cls._reconnect(cls.config, app_db_path):
                return False
            if cls._metadata_db_identity != observation[:2] and not search_source:
                # setup_db could not open the new file and logged why. Stop
                # retrying this file every interval; a later swap is new work.
                # A worker's library opened a moment ago, so its path moved: retry.
                cls._metadata_db_identity = observation[:2]
            return True
        finally:
            cls._replacement_check_gate.release()

    def get_book(self, book_id):
        self.ensure_session()
        return self.session.query(Books).filter(Books.id == book_id).first()

    def get_filtered_book(self, book_id, allow_show_archived=False,
                          allow_show_hidden=False, allow_show_global=False,
                          user=None, allow_public_shelf_books=False):
        self.ensure_session()
        # Every relationship still loads eagerly, through the model's
        # lazy='selectin' (one indexed `WHERE book IN (?)` query each), so a
        # detached book stays readable. No joinedload here (#2699): SQLite
        # materializes each `LEFT JOIN (link JOIN table)` by scanning the whole
        # table first, which cost ~4s per cover on a 272k-book library.
        # allow_show_hidden=True: covers/read/edit/download flows for a user's
        # OWN hidden book must reach it (hidden is a listing exclusion, not an
        # access revocation — otherwise the detail page's action buttons all
        # error 'unavailable' and the listing shows no covers). See #319.
        return (self.session.query(Books)
                .filter(Books.id == book_id)
                .filter(self.common_filters(
                    allow_show_archived,
                    allow_show_hidden=allow_show_hidden,
                    allow_show_global=allow_show_global,
                    user=user,
                    allow_public_shelf_books=allow_public_shelf_books,
                ))
                .first())

    def get_filtered_book_ids_for_users(self, users, visibility_state,
                                        candidates_by_user,
                                        allow_show_global=False):
        """Resolve candidate books in several users' current filtered views.

        ``common_filters`` intentionally performs app-database lookups for one
        user.  A cross-user board must not repeat those lookups per account, so
        its caller supplies the archived/hidden/membership rows prefetched once
        per table.  The predicates below are the same policy expressed against
        that immutable request snapshot; the metadata query is one UNION ALL
        execution.  Every branch is constrained to IDs that already have
        device data, so the admin board never evaluates an owner's policy over
        the entire Calibre library.
        """
        self.ensure_session()
        users = list(users)
        if not users:
            return {}
        if has_request_context():
            g._common_filters_user_specific = True

        branches = []
        for filter_user in users:
            user_id = int(filter_user.id)
            candidate_ids = tuple(sorted({
                int(book_id)
                for book_id in candidates_by_user.get(user_id, ())
                if book_id is not None
            }))
            if not candidate_ids:
                continue
            state = visibility_state.get(user_id, {})
            archived_ids = tuple(state.get("archived", ()))
            hidden_ids = (
                () if filter_user.is_anonymous
                else tuple(state.get("hidden", ()))
            )
            membership_ids = tuple(state.get("membership", ()))

            language = filter_user.filter_language()
            language_filter = (
                true() if language == "all"
                else Books.languages.any(Languages.lang_code == language)
            )
            denied_tags = filter_user.list_denied_tags()
            allowed_tags = filter_user.list_allowed_tags()
            denied_tags_filter = (
                false() if denied_tags == [""]
                else Books.tags.any(Tags.name.in_(denied_tags))
            )
            allowed_tags_filter = (
                true() if allowed_tags == [""]
                else Books.tags.any(Tags.name.in_(allowed_tags))
            )

            if self.config.config_restricted_column:
                try:
                    column = getattr(
                        Books,
                        "custom_column_" + str(self.config.config_restricted_column),
                    )
                    values = cc_classes[self.config.config_restricted_column]
                    allowed_values = filter_user.list_allowed_column_values()
                    denied_values = filter_user.list_denied_column_values()
                    column_policy = restriction_predicate(
                        column,
                        values,
                        _restriction_datatype(values),
                        allowed_values,
                        denied_values,
                    )
                    # Invalid persisted Boolean values fail closed inside the
                    # shared predicate rather than broadening this user's view.
                    allowed_column_filter = column_policy
                    denied_column_filter = false()
                except (KeyError, AttributeError, IndexError):
                    log.error(
                        "Custom Column No.%s does not exist in calibre database",
                        self.config.config_restricted_column,
                    )
                    raise FilteredBookVisibilityUnavailable(
                        "configured restricted column is unavailable"
                    )
            else:
                allowed_column_filter = true()
                denied_column_filter = false()

            membership_filter = true()
            if (not allow_show_global
                    and bool(getattr(filter_user, "has_own_library", False))):
                membership_filter = Books.id.in_(membership_ids)

            candidate_values = func.json_each(
                json.dumps(candidate_ids),
            ).table_valued("value").alias()

            branches.append(select(
                literal(user_id).label("user_id"),
                Books.id.label("book_id"),
            ).where(and_(
                Books.id.in_(select(candidate_values.c.value)),
                language_filter,
                allowed_tags_filter,
                ~denied_tags_filter,
                allowed_column_filter,
                ~denied_column_filter,
                Books.id.notin_(archived_ids),
                Books.id.notin_(hidden_ids),
                membership_filter,
            )))

        result = {int(user.id): frozenset() for user in users}
        if not branches:
            return result
        visible = union_all(*branches).subquery("device_visible_books")
        rows = self.session.execute(select(
            visible.c.user_id,
            visible.c.book_id,
        )).all()
        mutable = {user_id: set() for user_id in result}
        for user_id, book_id in rows:
            mutable[int(user_id)].add(int(book_id))
        result = {
            user_id: frozenset(book_ids)
            for user_id, book_ids in mutable.items()
        }
        return result

    def get_book_read_archived(
        self,
        book_id,
        read_column,
        allow_show_archived=False,
        allow_show_hidden=False,
        allow_show_global=False,
        allow_public_shelf_books=False,
    ):
        self.ensure_session()
        if not read_column:
            bd = (self.session.query(Books, ub.ReadBook.read_status, ub.ArchivedBook.is_archived).select_from(Books)
                  .join(ub.ReadBook, and_(ub.ReadBook.user_id == int(current_user.id), ub.ReadBook.book_id == book_id),
                  isouter=True))
        else:
            try:
                read_column = cc_classes[read_column]
                bd = (self.session.query(Books, read_column.value, ub.ArchivedBook.is_archived).select_from(Books)
                      .join(read_column, read_column.book == book_id,
                      isouter=True))
            except (KeyError, AttributeError, IndexError):
                log.error("Custom Column No.{} does not exist in calibre database".format(read_column))
                # Skip linking read column and return None instead of read status
                bd = self.session.query(Books, None, ub.ArchivedBook.is_archived)
        # Eagerly load the data relationship to prevent session errors
        bd = bd.options(joinedload(Books.data))
        return (bd.filter(Books.id == book_id)
                .join(ub.ArchivedBook, and_(Books.id == ub.ArchivedBook.book_id,
                                            int(current_user.id) == ub.ArchivedBook.user_id), isouter=True)
                .filter(self.common_filters(
                    allow_show_archived,
                    allow_show_hidden=allow_show_hidden,
                    allow_show_global=allow_show_global,
                    allow_public_shelf_books=allow_public_shelf_books,
                )).first())

    def get_book_by_uuid(self, book_uuid):
        self.ensure_session()
        return self.session.query(Books).filter(Books.uuid == book_uuid).first()

    def get_book_by_uuid_for_kobo(self, book_uuid, *, enforce_policy):
        """Return the Books row by uuid for the Kobo blueprint.

        ``enforce_policy=True``: applies ``common_filters`` (hidden,
        denied-tags, language, custom-column ACL) so policy-restricted
        books are invisible — symmetric with what the web UI / OPDS /
        sync push show. Pass on policy-boundary endpoints (metadata GET,
        shelf-add).

        ``enforce_policy=False``: bypasses filters. Use on device-
        trailing endpoints (state GET/PUT) and on destructive user-
        initiated ops (shelf-remove, book DELETE) so the device can
        always clean up and keep sync state working for books already
        on the device.

        ``allow_show_archived=True`` always on the Kobo path — the
        ``ArchivedBook`` table doubles as the Kobo's "deleted locally"
        track. Filtering on it would 404 the device's own deletions.

        Decision matrix: notes/KOBO-B4-COMMON-FILTERS-POLICY.md.
        """
        self.ensure_session()
        q = self.session.query(Books).filter(Books.uuid == book_uuid)
        if enforce_policy:
            q = q.filter(self.common_filters(allow_show_archived=True))
        return q.first()

    def get_book_format(self, book_id, file_format):
        self.ensure_session()
        return self.session.query(Data).filter(Data.book == book_id).filter(Data.format == file_format).first()

    def get_author_by_name(self, name):
        self.ensure_session()
        return self.session.query(Authors).filter(Authors.name == name).first()

    def get_tag_by_name(self, name):
        self.ensure_session()
        return self.session.query(Tags).filter(Tags.name == name).first()

    def get_series_by_name(self, name):
        self.ensure_session()
        return self.session.query(Series).filter(Series.name == name).first()

    def get_publisher_by_name(self, name):
        self.ensure_session()
        return self.session.query(Publishers).filter(Publishers.name == name).first()

    def set_metadata_dirty(self, book_id):
        self.ensure_session()
        if not self.session.query(Metadata_Dirtied).filter(Metadata_Dirtied.book == book_id).one_or_none():
            self.session.add(Metadata_Dirtied(book_id))

    def delete_dirty_metadata(self, book_id):
        self.ensure_session()
        try:
            self.session.query(Metadata_Dirtied).filter(Metadata_Dirtied.book == book_id).delete()
            self.session.commit()
        except (OperationalError) as e:
            self.session.rollback()
            log.error("Database error: {}".format(e))

    # Language and content filters for displaying in the UI
    def common_filters(
        self,
        allow_show_archived=False,
        return_all_languages=False,
        viewing_tag_id=None,
        allow_show_hidden=False,
        extra_filter=None,
        allow_show_global=False,
        allow_public_shelf_books=False,
        user=None,
    ):
        filter_user = user or current_user
        if has_request_context():
            # Every result built through this funnel can vary by account
            # (language, tag rules, archived/hidden state, and library mode).
            # The app-wide after_request hook turns this marker into explicit
            # private/no-store + Vary headers, including header-login requests
            # that never touch Flask's session cookie.
            g._common_filters_user_specific = True
        if not allow_show_archived:
            archived_books = (ub.session.query(ub.ArchivedBook)
                              .filter(ub.ArchivedBook.user_id==int(filter_user.id))
                              .filter(ub.ArchivedBook.is_archived.is_(True))
                              .all())
            archived_book_ids = [archived_book.book_id for archived_book in archived_books]
            archived_filter = _cross_database_book_id_filter(
                self.session, ub.session, archived_book_ids, include=False
            )
        else:
            archived_filter = true()

        # Per-user hidden books — fork issue #64. allow_show_hidden=True is the
        # /hidden listing's escape hatch (so users can see + unhide).
        if not allow_show_hidden and not filter_user.is_anonymous:
            hidden_books = (ub.session.query(ub.UserHiddenBook.book_id)
                            .filter(ub.UserHiddenBook.user_id == int(filter_user.id)))
            hidden_book_ids = [book_id for (book_id,) in hidden_books]
            hidden_filter = _cross_database_book_id_filter(
                self.session, ub.session, hidden_book_ids, include=False
            )
        else:
            hidden_filter = true()

        if filter_user.filter_language() == "all" or return_all_languages:
            lang_filter = true()
        else:
            lang_filter = Books.languages.any(Languages.lang_code == filter_user.filter_language())
        negtags_list = filter_user.list_denied_tags()
        postags_list = filter_user.list_allowed_tags()
        neg_content_tags_filter = false() if negtags_list == [''] else Books.tags.any(Tags.name.in_(negtags_list))
        
        # Issue #906: When viewing a specific tag category, include that tag in allowed tags
        if viewing_tag_id is not None and postags_list != ['']:
            # Get the tag name for the viewing_tag_id
            viewing_tag = self.session.query(Tags).filter(Tags.id == viewing_tag_id).first()
            if viewing_tag and viewing_tag.name not in postags_list:
                # Temporarily add the viewed tag to the allowed list for this query
                postags_list = postags_list + [viewing_tag.name]
        
        pos_content_tags_filter = true() if postags_list == [''] else Books.tags.any(Tags.name.in_(postags_list))
        if self.config.config_restricted_column:
            try:
                column = getattr(
                    Books,
                    'custom_column_' + str(self.config.config_restricted_column),
                )
                values = cc_classes[self.config.config_restricted_column]
                column_policy = restriction_predicate(
                    column,
                    values,
                    _restriction_datatype(values),
                    filter_user.allowed_column_value,
                    filter_user.denied_column_value,
                )
                pos_content_cc_filter = column_policy
                neg_content_cc_filter = false()
            except (KeyError, AttributeError, IndexError):
                pos_content_cc_filter = false()
                neg_content_cc_filter = true()
                log.error("Custom Column No.{} does not exist in calibre database".format(
                    self.config.config_restricted_column))
                flash(_("Custom Column No.%(column)d does not exist in calibre database",
                        column=self.config.config_restricted_column),
                      category="error")

        else:
            pos_content_cc_filter = true()
            neg_content_cc_filter = false()

        # #1939: keep this predicate inside the canonical policy funnel. It
        # must remain a raw book-id lookup over UserLibraryBook. Never derive
        # membership by calling magic-shelf rules or common_filters here: magic
        # shelves already re-enter common_filters, which would recurse forever.
        # The
        # app and Calibre databases use separate engines, so a cross-engine
        # join is unavailable. A single JSON bind consumed by SQLite json_each
        # avoids expanding an entire 20k-book library into SQL parameters.
        # Cache the expression per request because common_filters is often
        # called several times for counts, random books, and the page itself.
        membership_filter = true()
        # The persisted boolean is the mode selector: false is intentionally
        # Monolibrary mode, not an unspecified or disabled feature state.
        membership_mode_value = getattr(
            filter_user, "has_own_library", False
        )
        membership_enabled = (
            isinstance(membership_mode_value, (bool, int))
            and bool(membership_mode_value)
        )
        if not allow_show_global and membership_enabled:
            user_id = int(filter_user.id)
            cache = None
            if has_request_context():
                cache = getattr(g, "_user_library_filter_cache", None)
                if cache is None:
                    cache = {}
                    g._user_library_filter_cache = cache
                membership_filter = cache.get(user_id)
            if membership_filter is None or cache is None:
                # SQLite aggregates directly into one JSON bind when possible;
                # the helper falls back to an expanded predicate without JSON.
                membership_filter = user_library_membership_filter(
                    ub.session, self.session, user_id
                )
                if cache is not None:
                    cache[user_id] = membership_filter
            if allow_public_shelf_books:
                public_shelf_filter = None
                if has_request_context():
                    public_shelf_filter = getattr(
                        g, "_public_shelf_book_filter_cache", None
                    )
                if public_shelf_filter is None:
                    public_shelf_filter = public_shelf_book_filter(
                        ub.session, self.session
                    )
                    if has_request_context():
                        g._public_shelf_book_filter_cache = public_shelf_filter
                membership_filter = or_(membership_filter, public_shelf_filter)
        if extra_filter is None:
            extra_filter = true()
        return and_(lang_filter, pos_content_tags_filter, ~neg_content_tags_filter,
                    pos_content_cc_filter, ~neg_content_cc_filter, archived_filter,
                    hidden_filter, membership_filter, extra_filter)

    def generate_linked_query(self, config_read_column, database, user=None):
        # Safety: session can be briefly None during DB reconnects
        self.ensure_session()
        linked_user = user or current_user
        if not config_read_column:
            query = (self.session.query(database, ub.ArchivedBook.is_archived, ub.ReadBook.read_status)
                     .select_from(Books)
                     .outerjoin(ub.ReadBook,
                                and_(ub.ReadBook.user_id == int(linked_user.id), ub.ReadBook.book_id == Books.id)))
        else:
            try:
                read_column = cc_classes[config_read_column]
                query = (self.session.query(database, ub.ArchivedBook.is_archived, read_column.value)
                         .select_from(Books)
                         .outerjoin(read_column, read_column.book == Books.id))
            except (KeyError, AttributeError, IndexError):
                log.error("Custom Column No.{} does not exist in calibre database".format(config_read_column))
                # Skip linking read column and return None instead of read status
                query = self.session.query(database, None, ub.ArchivedBook.is_archived)
        return query.outerjoin(ub.ArchivedBook, and_(Books.id == ub.ArchivedBook.book_id,
                                                     int(linked_user.id) == ub.ArchivedBook.user_id))

    @staticmethod
    def get_checkbox_sorted(inputlist, state, offset, limit, order, combo=False):
        outcome = list()
        if combo:
            elementlist = {ele[0].id: ele for ele in inputlist}
        else:
            elementlist = {ele.id: ele for ele in inputlist}
        for entry in state:
            try:
                outcome.append(elementlist[entry])
            except KeyError:
                pass
            del elementlist[entry]
        for entry in elementlist:
            outcome.append(elementlist[entry])
        if order == "asc":
            outcome.reverse()
        return outcome[offset:offset + limit]

    # Fill indexpage with all requested data from database
    def fill_indexpage(self, page, pagesize, database, db_filter, order,
                       join_archive_read=False, config_read_column=0, *join, **kwargs):
        self.ensure_session()
        # Opt-in passthrough for callers that need archived rows while retaining
        # the historical default for classic/OPDS/Kobo/shelf callers.
        allow_show_archived = kwargs.pop('allow_show_archived', False)
        return self.fill_indexpage_with_archived_books(page, database, pagesize, db_filter, order,
                                                       allow_show_archived,
                                                       join_archive_read, config_read_column, *join, **kwargs)

    def fill_indexpage_with_archived_books(self, page, database, pagesize, db_filter, order, allow_show_archived,
                                           join_archive_read, config_read_column, *join, **kwargs):
        self.ensure_session()
        ids_only = kwargs.pop('ids_only', False)
        viewing_tag_id = kwargs.get('viewing_tag_id')
        allow_show_hidden = kwargs.get('allow_show_hidden', False)
        allow_show_global = kwargs.get('allow_show_global', False)
        allow_public_shelf_books = kwargs.get('allow_public_shelf_books', False)
        extra_filter = kwargs.get('extra_filter')
        pagesize = pagesize or self.config.config_books_per_page
        if current_user.show_detail_random() and not ids_only:
            random_query = self.generate_linked_query(config_read_column, database)
            random_extra_filter = extra_filter
            if database == Books:
                # Every Classic random strip is a Discover feed. Keep it on
                # the same per-user source as /discover without changing the
                # listing filter or granting extra visibility.
                from .services import discover_source
                discover_filter, _source_available = discover_source.filter_for(current_user)
                random_extra_filter = and_(
                    discover_filter,
                    extra_filter if extra_filter is not None else true(),
                )
            # Template relationships load eagerly through the model's
            # lazy='selectin', so a torn-down scoped session cannot leave them
            # unloaded. No joinedload: see get_filtered_book (#2699).
            randm = (random_query.filter(self.common_filters(allow_show_archived,
                                                             viewing_tag_id=viewing_tag_id,
                                                             allow_show_hidden=allow_show_hidden,
                                                             allow_show_global=allow_show_global,
                                                             allow_public_shelf_books=allow_public_shelf_books,
                                                             extra_filter=random_extra_filter))
                     .order_by(func.random())
                     .limit(self.config.config_random_books).all())
        else:
            randm = false()
        if join_archive_read:
            query = self.generate_linked_query(config_read_column, database)
        else:
            query = self.session.query(database)
        
        # Template relationships load eagerly through the model's
        # lazy='selectin' (one indexed `WHERE book IN (<page ids>)` query
        # each), which prevents DetachedInstanceError during rendering under
        # concurrent status/notification requests. A joinedload here made
        # SQLite read the whole authors/tags/series tables for every page,
        # about 3s per page on a 270k-book library (#2699).
        
        off = int(int(pagesize) * (page - 1))

        indx = len(join)
        element = 0
        while indx:
            if indx >= 3:
                query = query.outerjoin(join[element], join[element+1]).outerjoin(join[element+2])
                indx -= 3
                element += 3
            elif indx == 2:
                query = query.outerjoin(join[element], join[element+1])
                indx -= 2
                element += 2
            elif indx == 1:
                query = query.outerjoin(join[element])
                indx -= 1
                element += 1
        query = query.filter(db_filter)\
            .filter(self.common_filters(allow_show_archived,
                                        viewing_tag_id=viewing_tag_id,
                                        allow_show_hidden=allow_show_hidden,
                                        allow_show_global=allow_show_global,
                                        allow_public_shelf_books=allow_public_shelf_books,
                                        extra_filter=extra_filter))
        discover_series = kwargs.get('discover_series', False)
        if discover_series:
            from .services import discover_source
            query = discover_source.prefer_next_volume(query)
        entries = list()
        pagination = list()
        try:
            if not discover_series:
                total_count = (query.with_entities(Books.id).distinct().count()
                               if database == Books else query.count())
                pagination = Pagination(page, pagesize, total_count)
            if ids_only:
                entries = [row[0] for row in query.with_entities(database.id).distinct()
                           .order_by(*order).offset(off).limit(pagesize).all()]
            else:
                entries = query.order_by(*order).offset(off).limit(pagesize).all()
        except Exception as ex:
            log.error_or_exception(ex)
            # Selection is an all-or-nothing operation. Returning the empty
            # fallback used by legacy browse callers could silently turn a
            # failed ID query into a partial selection.
            # A Python SQLite function failure invalidates the whole ordered
            # cohort. Reporting an empty library hides a collation/key fault.
            udf_failed = (isinstance(ex, OperationalError) and
                          isinstance(ex.orig, sqlite3.OperationalError) and
                          str(ex.orig) == 'user-defined function raised exception')
            if ids_only or udf_failed:
                raise
        if discover_series:
            # Discover returns one sample. Avoid ranking the same series again to count it.
            pagination = Pagination(page, pagesize, len(entries))
        if ids_only:
            return entries, false(), pagination
        # display authors in right order
        entries = self.order_authors(entries, True, join_archive_read)
        return entries, randm, pagination

    # Orders all Authors in the list according to authors sort
    def order_authors(self, entries, list_return=False, combined=False):
        # Render-side ordering: consult only the already-loaded
        # `book.authors` collection. The pre-#234 implementation re-queried
        # `Authors` here on every page render, which opened a race window
        # during concurrent ingest — a torn-down join could surface a None
        # entry in `book.authors` (or a None row in the re-query result)
        # and the downstream `r.id` access crashed the whole page with
        # `AttributeError: 'NoneType' object has no attribute 'id'`.
        # Tolerate None authors, None/empty author_sort, and stale sort
        # entries without raising.
        self.ensure_session()
        for entry in entries:
            if combined:
                book = entry.Books
            else:
                book = entry

            sort_authors = (getattr(book, 'author_sort', None) or '').split('&')
            authors_list = [a for a in (getattr(book, 'authors', None) or [])
                            if a is not None]

            authors_by_sort = {}
            authors_by_id = {}
            for a in authors_list:
                if a.sort:
                    authors_by_sort[a.sort] = a
                if a.id is not None:
                    authors_by_id[a.id] = a

            authors_ordered = []
            ids_remaining = list(authors_by_id.keys())
            for auth in sort_authors:
                auth = strip_whitespaces(auth)
                # Skip empty author strings to prevent spurious lookups.
                if not auth:
                    continue
                ordered = authors_by_sort.get(auth)
                if ordered is None:
                    # Books.author_sort drifted from Authors.sort. Warn
                    # once per process per drifted sort string so the log
                    # doesn't fill on busy pages — the unmatched author
                    # still appears in the book via the id-fallback below
                    # (continue, not break, so other authors on this same
                    # book that DO have a valid sort still get ordered).
                    if auth not in _AUTHOR_SORT_DRIFT_WARNED:
                        _AUTHOR_SORT_DRIFT_WARNED.add(auth)
                        # Give the operator the exact book AND a direct edit
                        # path (@auspex, #801: the old message named no book
                        # and pointed at an author-admin UI that doesn't
                        # exist). The app-relative /admin/book/<id> page is
                        # where re-saving the Authors field regenerates
                        # Books.author_sort from Authors.sort — the repair.
                        book_id = getattr(book, 'id', None)
                        book_title = getattr(book, 'title', None) or 'untitled'
                        if book_id is None:
                            edit_path = "the book's edit page"
                        else:
                            # Resolve via url_for so the link honours a
                            # reverse-proxy subpath mount (SCRIPT_NAME set
                            # from X-Script-Name / PROXY_SCRIPT_NAME — see
                            # cps/reverseproxy.py); a hard-coded
                            # "/admin/book/<id>" would drop the prefix and
                            # 404 under that supported deployment. The warn
                            # is normally emitted mid-render (a request
                            # context is active), but order_authors is also
                            # reachable from context-free callers (duplicate
                            # scans), so fall back to the app-relative path.
                            if has_request_context():
                                try:
                                    edit_path = url_for(
                                        'edit-book.show_edit_book',
                                        book_id=book_id)
                                except Exception:
                                    edit_path = "/admin/book/{}".format(book_id)
                            else:
                                edit_path = "/admin/book/{}".format(book_id)
                        log.warning(
                            "Author sort '%s' from Books.author_sort has no "
                            "match in linked authors for book %s ('%s'). "
                            "Falling back to Authors.id order for this "
                            "author. To repair the mismatch, open %s and "
                            "re-save the book's Authors field (its author "
                            "sort is regenerated on save), or correct the "
                            "book in Calibre.",
                            auth,
                            book_id if book_id is not None else 'unknown',
                            book_title, edit_path)
                    continue
                authors_ordered.append(ordered)
                if ordered.id in ids_remaining:
                    ids_remaining.remove(ordered.id)

            # Append any authors that weren't placed by the sort pass —
            # preserves the pre-fix invariant that every linked Author
            # appears in ordered_authors. Iteration order of dict keys is
            # insertion order in CPython 3.7+, so this is stable across
            # runs for the same input.
            for author_id in ids_remaining:
                authors_ordered.append(authors_by_id[author_id])

            # Last-resort fallback: if every sort entry was stale AND no
            # ids remain (e.g. book.authors was empty), keep the linked
            # authors so the book renders with its author list rather
            # than appearing author-less.
            if not authors_ordered:
                authors_ordered = authors_list

            if list_return:
                if combined:
                    book.authors = authors_ordered
                else:
                    entry.ordered_authors = authors_ordered
            else:
                return authors_ordered
        return entries

    def get_typeahead(self, database, query, replace=('', ''), tag_filter=true()):
        self.ensure_session()
        query = query or ''
        entries = self.session.query(database).filter(tag_filter). \
            filter(func.lower(database.name).ilike("%" + query + "%")).all()
        # Ranked here rather than in one caller so the classic editor and the SPA
        # editor agree on which suggestion is the best match (#1398).
        names = rank_typeahead_names([r.name.replace(*replace) for r in entries], query)
        # json_dumps = json.dumps([dict(name=escape(name)) for name in names])
        json_dumps = json.dumps([dict(name=name) for name in names])
        return json_dumps

    def check_exists_book(self, authr, title):
        self.ensure_session()
        q = list()
        author_terms = re.split(r'\s*&\s*', authr)
        for author_term in author_terms:
            q.append(Books.authors.any(func.lower(Authors.name).ilike("%" + author_term + "%")))

        return self.session.query(Books) \
            .filter(and_(Books.authors.any(and_(*q)), func.lower(Books.title).ilike("%" + title + "%"))).first()

    def search_query(self, term, config, *join, allow_show_hidden=False, user=None,
                     eager_data=True, viewing_tag_id=None):
        self.ensure_session()
        # ``lower()`` on this connection is the Python ``lcase`` (lower case plus
        # unidecode). Fold the term here once and match each name table in an
        # uncorrelated subquery, then keep the books linked to a matching name
        # (#2720). The old predicate was a correlated EXISTS per book that
        # folded every linked name for every book, twice (``ilike`` wraps
        # ``lower()`` in another ``lower()``), and probed each book against
        # every matching name: 8.6 to 11.6 million ``lower()`` calls and 3 to
        # 7 seconds per query on 270,000 books. ``lcase`` is idempotent, so
        # ``lower(x) LIKE lcase(t)`` finds the rows ``lower(x) ILIKE t`` did.
        def folded_like(column, needle):
            return func.lower(column).like("%" + lcase(needle) + "%")

        def names(table, column, needle):
            return select(table.id).where(folded_like(column, needle)).scalar_subquery()

        def linked(link_book, link_name, table, column, needle):
            return Books.id.in_(
                select(link_book).where(link_name.in_(names(table, column, needle))).scalar_subquery()
            )

        def custom_column_match(cc_id, needle):
            value_table = cc_classes[cc_id]
            prop = getattr(Books, 'custom_column_' + str(cc_id)).property
            if prop.secondary is not None:  # text, enumeration: books_custom_column_N_link
                link = prop.secondary
                return linked(link.c.book, link.c.value, value_table, value_table.value, needle)
            # comments: one value row per book (custom series columns are never mapped)
            return Books.id.in_(
                select(value_table.book).where(folded_like(value_table.value, needle)).scalar_subquery()
            )

        # Every word must match an author of the book (not necessarily the same one).
        author_matches = [linked(books_authors_link.c.book, books_authors_link.c.author,
                                 Authors, Authors.name, author_term)
                          for author_term in re.split("[, ]+", term)]
        query = self.generate_linked_query(config.config_read_column, Books, user=user)
        if len(join) == 6:
            query = query.outerjoin(join[0], join[1]).outerjoin(join[2]).outerjoin(join[3], join[4]).outerjoin(join[5])
        elif len(join) == 5:
            query = query.outerjoin(join[0], join[1]).outerjoin(join[2]).outerjoin(join[3], join[4])
        elif len(join) == 3:
            query = query.outerjoin(join[0], join[1]).outerjoin(join[2])
        elif len(join) == 2:
            query = query.outerjoin(join[0], join[1])
        elif len(join) == 1:
            query = query.outerjoin(join[0])

        cc = self.get_cc_columns(config, filter_config_custom_read=True)
        filter_expression = [linked(books_tags_link.c.book, books_tags_link.c.tag, Tags, Tags.name, term),
                             linked(books_series_link.c.book, books_series_link.c.series, Series, Series.name, term),
                             and_(*author_matches),
                             linked(books_publishers_link.c.book, books_publishers_link.c.publisher,
                                    Publishers, Publishers.name, term),
                             folded_like(Books.title, term)]
        for c in cc:
            if c.datatype not in ["datetime", "rating", "bool", "int", "float"]:
                filter_expression.append(custom_column_match(c.id, term))
        # Eagerly load the data relationship to prevent session errors.
        # Bounded export iterators use selectinload instead: joinedload on a
        # collection requires result uniquing and is incompatible with yield_per.
        if eager_data:
            query = query.options(joinedload(Books.data))
        return query.filter(self.common_filters(
            True, allow_show_hidden=allow_show_hidden, user=user,
            viewing_tag_id=viewing_tag_id,
        )) \
            .filter(or_(*filter_expression))

    def get_cc_columns(self, config, filter_config_custom_read=False, fail_on_error=False):
        """Custom-column display definitions, or ``[]`` if they can't be read.

        Primary browse and upgrade callers use fail_on_error to retry a failed
        read. Optional metadata callers retain the historical empty-list fallback.

        Degrading here rather than at each callsite is deliberate: five callers
        (book detail page, book detail API, books table, and both search
        surfaces) all want "the custom columns, if there are any", and none of
        them can do anything useful with a DB error. Letting it propagate meant
        an unreadable ``custom_columns`` table took whole pages down with a 500
        over supplementary fields -- while the rest of the library read fine.

        That happens whenever the metadata DB opens but its schema does not:
        a library mid-write, a moved or renamed library path, ``custom_columns``
        mid-migration, a partly restored library. An empty list is the same
        thing these callers already handle for a library with no custom columns
        at all, so the degraded page is a shape they all render correctly.
        """
        try:
            self.ensure_session()
            session = self.session
            # no_autoflush because this is a read of definitions, and the
            # session may be carrying a caller's pending mutation. With
            # autoflush on, our SELECT would flush *their* write first, so an
            # unrelated IntegrityError would surface here, get swallowed as
            # "no custom columns", and leave the session needing a rollback for
            # the rest of the request. Not reachable from today's five callers
            # (all read paths), but the failure would be silent and remote from
            # its cause, so don't leave it available to the sixth.
            with session.no_autoflush:
                tmp_cc = (session.query(CustomColumns)
                          .filter(CustomColumns.datatype.notin_(cc_exceptions)).all())
        except (SQLAlchemyError, AttributeError):
            # AttributeError: the session is absent rather than unreadable --
            # `session` is None whenever session_factory is (before init_db, or
            # after an explicit `session = None`), and None.query() is an
            # AttributeError rather than a SQLAlchemyError.
            if fail_on_error:
                raise
            log.warning("Custom-column definitions unavailable; continuing without them",
                        exc_info=True)
            return []
        cc = []
        r = None
        if config.config_columns_to_ignore:
            r = re.compile(config.config_columns_to_ignore)

        for col in tmp_cc:
            if filter_config_custom_read and config.config_read_column and config.config_read_column == col.id:
                continue
            if r and r.match(col.name):
                continue
            cc.append(col)

        return cc

    def hierarchical_cc_filter(self, col_id, node):
        """SQLAlchemy filter matching a hierarchy node and all of its descendants.

        Matches the exact stored spellings the tree counted under ``node``
        (see hierarchy.subtree_values), so ``Computers..DB`` or
        ``Fiction . Mystery`` list the same books the tree counts, a
        different-case ``computers.DB`` stays under its own node, and
        ``ComputersX`` never matches ``Computers``.
        """
        cc = cc_classes[col_id]
        return cc.value.in_(hierarchy.subtree_values(node))

    def flat_cc_filter(self, col_id, value):
        """SQLAlchemy filter matching one exact stored value of a flat column.

        The counterpart to ``hierarchical_cc_filter``: a flat column's stored
        value is an opaque atomic string. Dewey ``778.3`` is ONE
        classification, not a ``778`` node with a ``3`` child, so there is
        deliberately no prefix expansion and no LIKE here. A node that happens
        to be a valid hierarchical path (``778.3`` where ``778`` also exists)
        must not pull in its "descendants".
        """
        return cc_classes[col_id].value == value

    def is_flat_cc_column(self, col_id, fail_on_error=False):
        """Resolve an explicit admin mode before Calibre's automatic mode."""
        if col_id not in cc_classes:
            return False
        from . import cc_sidecar
        verdict = cc_sidecar.hierarchy_verdict(col_id)
        if verdict.value is not None:
            return not verdict.value
        return col_id not in self.get_hierarchical_column_ids(fail_on_error=fail_on_error)

    def get_hierarchical_column_ids(self, ttl=300, fail_on_error=False):
        """Resolve mode once per request, scoped to the active library engine."""
        self.ensure_session()
        engine = self.session.get_bind()
        cache = getattr(g, '_cc_hierarchy_modes', {}) if has_request_context() else {}
        if engine in cache:
            return cache[engine]
        try:
            ids = set(self._read_hierarchical_column_ids(ttl))
            from . import cc_sidecar
            for col_id, hierarchical in cc_sidecar.hierarchy_overrides().items():
                if col_id in cc_classes:
                    if hierarchical:
                        ids.add(col_id)
                    else:
                        ids.discard(col_id)
        except SQLAlchemyError:
            if fail_on_error:
                raise
            # Supplementary metadata must not break a book detail page. An
            # unreadable setting is no evidence of a configured hierarchy.
            log.warning("Calibre hierarchy preferences unavailable", exc_info=True)
            return set()
        if has_request_context():
            cache[engine] = ids
            g._cc_hierarchy_modes = cache
        return ids

    def _read_hierarchical_column_ids(self, ttl=300):
        """Read Calibre's hierarchy configuration, without changing its schema.

        Calibre stores category names such as ``#subjects`` in the JSON
        ``categories_using_hierarchy`` preference. Book values do not decide
        the mode: an empty configured tree stays a tree and dotted identifiers
        stay atomic. Read the small preference on each request so a Calibre
        setting change or a library switch cannot reuse a stale process cache.
        Libraries predating the preferences table retain legacy detection.
        """
        self.ensure_session()
        attached = self.session.execute(text("PRAGMA database_list")).all()
        # Runtime sessions attach metadata.db as calibre to an in-memory main
        # database. Bare-library sessions use main instead. The schema comes
        # only from this fixed allowlist, never from user input.
        schema = "calibre" if any(row[1] == "calibre" for row in attached) else "main"
        has_preferences = self.session.execute(text(
            "SELECT 1 FROM " + schema + ".sqlite_master WHERE type='table' AND name='preferences'"
        )).first()
        if not has_preferences:
            return self.get_legacy_hierarchical_column_ids(ttl, fail_on_error=True)
        raw = self.session.execute(text(
            "SELECT val FROM " + schema + ".preferences WHERE key='categories_using_hierarchy'"
        )).scalar()
        try:
            categories = json.loads(raw) if raw is not None else []
        except (TypeError, ValueError):
            log.warning("Invalid Calibre categories_using_hierarchy preference")
            return set()
        if not isinstance(categories, list):
            return set()
        configured = {value for value in categories if isinstance(value, str)}
        return {row.id for row in self.session.query(CustomColumns).filter(
            CustomColumns.datatype.in_(('text', 'enumeration')),
            or_(CustomColumns.mark_for_delete == 0, CustomColumns.mark_for_delete.is_(None)),
        ) if '#' + row.label in configured and row.id in cc_classes}

    def get_legacy_hierarchical_column_ids(self, ttl=300, fail_on_error=False):
        """Compatibility scan for old libraries and one-time visibility upgrade."""
        now = time.monotonic()
        library = self.session.get_bind()
        cached = getattr(self, '_legacy_hier_cache', None)
        if cached is not None and cached[0] is library and now - cached[1] < ttl:
            return cached[2]
        ids = set()
        try:
            text_ids = {row.id for row in self.session.query(CustomColumns.id).filter(
                CustomColumns.datatype.in_(('text', 'enumeration')))}
        except SQLAlchemyError:
            if fail_on_error:
                raise
            return set()
        for cid in text_ids:
            cc = cc_classes.get(cid)
            if cc is None:
                continue
            try:
                values = [r[0] for r in self.session.query(cc.value).distinct()]
            except SQLAlchemyError:
                if fail_on_error:
                    raise
                continue
            if hierarchy.is_hierarchical_value_set(values):
                ids.add(cid)
        self._legacy_hier_cache = (library, now, ids)
        return ids

    def get_hierarchical_tree(self, col_id, apply_common_filters=True, book_filter=None, fail_on_error=False):
        """Return the nested tree (list of root nodes) for custom column `col_id`,
        honouring user visibility filters (``book_filter`` replaces the default
        ``common_filters()``, e.g. OPDS's shelf restriction). See
        cps/hierarchy.py for the node shape.
        """
        cc = cc_classes.get(col_id)
        if cc is None:
            return []
        rel = getattr(Books, 'custom_column_' + str(col_id))
        # A value nobody carries yet ("Create new" makes one deliberately) must
        # still be listed, or it could not be found again to assign books to.
        #
        # This cannot be done with a join. Books.custom_column_<id> is a
        # RELATIONSHIP, so `select_from(cc).join(rel)` emits
        # `FROM books JOIN custom_column_<id>` -- the relationship decides the
        # FROM and silently discards the select_from. A LEFT OUTER JOIN in that
        # direction is still book-driven, so a bookless value never appears.
        #
        # So: two queries, merged here. Only genuinely unassigned values are added separately. Values attached
        # exclusively to restricted books stay private, just as their counts do.
        book_q = (self.session.query(Books.id, cc.value)
            .select_from(Books)
            .join(rel)
            .distinct())
        if book_filter is not None:
            book_q = book_q.filter(book_filter)
        elif apply_common_filters:
            book_q = book_q.filter(self.common_filters())
        try:
            rows = book_q.all()
            every_value = [r[0] for r in self.session.query(cc.value)
                           .filter(~cc.books.any()).distinct().all()]
        except SQLAlchemyError:
            if fail_on_error:
                raise
            log.error("Failed to read custom column %s for hierarchy tree", col_id)
            return []
        seen = {value for _, value in rows if value}
        # A value with no book still belongs in the tree, but must not
        # inflate a count. parse_tag_hierarchy derives counts from distinct book
        # keys, so an unmatched value needs a key -- and any key it is given
        # counts as one book. They are therefore added AFTER parsing, as nodes
        # with count 0, and their parents' totals are left alone: a subtree
        # containing nothing visible must not report one visible book.
        #
        # `order` is the curated sibling order from the app.db sidecar. It is
        # fetched once for the whole column rather than per parent: the tree is
        # about to sort every level, and one query beats one query per level.
        # Empty on any install where nobody has reordered, in which case the
        # sort is the pre-sidecar alphabetical one and nothing moves.
        #
        # Imported here rather than at module scope: cps.cc_sidecar imports
        # calibre_db and db, so a top-level import would close the cycle.
        from . import cc_sidecar
        order = cc_sidecar.stored_order(col_id)
        nodes = hierarchy.parse_tag_hierarchy(rows, order)
        hierarchy.add_bookless_nodes(nodes,
                                     [v for v in every_value if v and v not in seen],
                                     order)
        return nodes

    def get_cc_flat_list(self, col_id, apply_common_filters=True, book_filter=None, fail_on_error=False):
        """Return the distinct ``(value, book_count)`` rows of a flat column.

        The flat counterpart to ``get_hierarchical_tree``, shaped so the same
        node contract serves both modes: each entry carries ``path == name ==
        value`` and ``children == []``, so the existing hierarchy macros render
        it as a plain list without ever splitting anything. Dewey ``778.3`` is
        one entry -- never a ``778`` parent with a ``3`` child.

        Sorted lexically by the complete stored value, ignoring case.

        ``book_filter`` replaces the default ``common_filters()`` (OPDS's
        shelf restriction). Omitting it would leak books from a restricted
        shelf into a value list, so every caller must pass the same filter
        its book queries use.
        """
        cc = cc_classes.get(col_id)
        if cc is None:
            return []
        rel = getattr(Books, 'custom_column_' + str(col_id))
        # Same two-query shape as get_hierarchical_tree, and for the same
        # reason: `rel` is a relationship, so joining from the value side does
        # not work -- SQLAlchemy puts books in the FROM regardless and a
        # bookless value disappears. Counts and assigned values stay book-filtered; only genuinely unused
        # values are added with zero counts.
        count_q = (self.session.query(cc.value, func.count(func.distinct(Books.id)))
            .select_from(Books)
            .join(rel)
            .group_by(cc.value))
        if book_filter is not None:
            count_q = count_q.filter(book_filter)
        elif apply_common_filters:
            count_q = count_q.filter(self.common_filters())
        try:
            counts = dict(count_q.all())
            every_value = [r[0] for r in self.session.query(cc.value)
                           .filter(~cc.books.any()).distinct().all()]
        except SQLAlchemyError:
            if fail_on_error:
                raise
            log.error("Failed to read custom column %s for flat list", col_id)
            return []
        entries = []
        for value in set(counts) | set(every_value):
            if value is None or not str(value).strip():
                continue
            count = counts.get(value, 0)
            entries.append({'name': value, 'path': value, 'count': count,
                            'total_count': count, 'children': []})
        # A flat column has one level, so a curated order still applies to it. Local
        # import for the same reason as in get_hierarchical_tree.
        from . import cc_sidecar
        order = cc_sidecar.stored_order(col_id)
        entries.sort(key=lambda e: hierarchy._order_key(order, e))
        return entries

    # read search results from calibre-database and return it (function is used for feed and simple search
    def get_search_results(self, term, config, offset=None, order=None, limit=None, *join,
                           allow_show_hidden=False):
        self.ensure_session()
        order = order[0] if order else [Books.sort]
        pagination = None
        result = self.search_query(term, config, *join,
                                   allow_show_hidden=allow_show_hidden).order_by(*order).all()
        result_count = len(result)
        if offset is not None and limit is not None:
            offset = int(offset)
            limit_all = offset + int(limit)
            pagination = Pagination((offset / (int(limit)) + 1), limit, result_count)
        else:
            offset = 0
            limit_all = result_count

        ub.store_combo_ids(result)
        entries = self.order_authors(result[offset:limit_all], list_return=True, combined=True)

        return entries, result_count, pagination

    # Creates for all stored languages a translated speaking name in the array for the UI
    def speaking_language(self, languages=None, return_all_languages=False, with_count=False, reverse_order=False):
        self.ensure_session()

        if with_count:
            if not languages:
                languages = self.session.query(Languages, func.count('books_languages_link.book'))\
                    .join(books_languages_link).join(Books)\
                    .filter(self.common_filters(return_all_languages=return_all_languages)) \
                    .group_by(text('books_languages_link.lang_code')).all()
            tags = list()
            for lang in languages:
                tag = Category(isoLanguages.get_language_name(get_locale(), lang[0].lang_code), lang[0].lang_code)
                tags.append([tag, lang[1]])
            # Append all books without language to list
            if not return_all_languages:
                no_lang_count = (self.session.query(Books)
                                 .outerjoin(books_languages_link).outerjoin(Languages)
                                 .filter(Languages.lang_code.is_(None))
                                 .filter(self.common_filters())
                                 .count())
                if no_lang_count:
                    tags.append([Category(_("None"), "none"), no_lang_count])
            return sorted(tags, key=lambda x: x[0].name.lower(), reverse=reverse_order)
        else:
            if not languages:
                languages = self.session.query(Languages) \
                    .join(books_languages_link) \
                    .join(Books) \
                    .filter(self.common_filters(return_all_languages=return_all_languages)) \
                    .group_by(text('books_languages_link.lang_code')).all()
            for lang in languages:
                lang.name = isoLanguages.get_language_name(get_locale(), lang.lang_code)
            return sorted(languages, key=lambda x: x.name, reverse=reverse_order)

    def create_functions(self, config=None):
        """Backward-compatible no-op.

        UDFs (lower/uuid4/title_sort) are now registered once per SQLite
        connection by ``_register_sqlite_udfs`` via the engine ``connect``
        event listener. Per-request callsites in ``cps/web.py``,
        ``cps/editbooks.py``, ``cps/admin.py``, ``cps/helper.py``, and
        ``cps/search.py`` previously called this method on hot paths,
        creating the GIL+SQLite deadlock vector behind CWA #1256 when a
        worker thread mid-``func.lower`` query collided with a request
        thread mid-``conn.create_function``. The new model registers UDFs
        at connect time so request handlers never re-register.

        Method is preserved as a no-op so any external caller (e.g.
        downstream plugins or tests) doesn't break. The class attribute
        ``config`` is updated if provided so legacy callers' intent (set
        the title-sort regex source) is preserved.
        """
        if config is not None:
            type(self).config = config

    @classmethod
    def _empty_catalog_wal(cls, wait_ms=0):
        """Copy the catalog's WAL into the file we have open, then empty it.

        SQLite names the WAL after the path (metadata.db-wal). When a sync tool
        renames a new metadata.db over the open one, SQLite will not checkpoint
        or delete that WAL on close, and the next open of metadata.db by any
        program replays the old file's pages over the new one. An empty WAL
        replays nothing.

        Returns False when the library is in use, so this is no time to close
        it: an edit is unfinished, or another program's reader kept the WAL from
        being emptied within ``wait_ms``.
        """
        if cls._catalog_handle is None:
            # Not in WAL mode: network share mode, desktop compatibility.
            return True
        if cls._checkpoint_catalog(wait_ms):
            return True
        handle = cls._catalog_handle[0]
        if (handle.in_transaction or handle.total_changes == cls._checkpointed_changes
                or not any(reader.reads for reader in tuple(open_readers))):
            return False
        # A search may read for seconds, and until it ends our edit is in the WAL.
        with searches_stopped():
            return cls._catalog_handle is None or cls._checkpoint_catalog(wait_ms)

    @classmethod
    def _checkpoint_catalog(cls, wait_ms):
        handle, wal_path = cls._catalog_handle
        # The raw handle, not engine.connect(): returning a pooled connection
        # rolls it back, and every greenlet shares this one, so that would drop
        # another request's uncommitted edit.
        try:
            with handle._cwa_sqlite_lock:
                if handle.in_transaction:
                    return False  # an edit on our own connection is unfinished
                previous = handle.execute("PRAGMA busy_timeout").fetchone()[0]
                handle.execute(f"PRAGMA busy_timeout = {int(wait_ms)}")
                try:
                    if cls._wal_is_for_the_new_file(handle, wal_path):
                        return True
                    busy = (os.path.getsize(wal_path)
                            and handle.execute("PRAGMA calibre.wal_checkpoint(TRUNCATE)").fetchone()[0])
                    if not busy:
                        cls._checkpointed_changes = handle.total_changes
                finally:
                    handle.execute(f"PRAGMA busy_timeout = {int(previous)}")
            return not busy
        except sqlite3.OperationalError as ex:
            if "locked" in str(ex):
                return False  # a query on our own connection is unfinished
            log.debug("metadata.db checkpoint skipped: %s", ex)
        except FileNotFoundError:
            pass  # no WAL
        except (OSError, sqlite3.Error) as ex:
            log.debug("metadata.db checkpoint skipped: %s", ex)
        return True

    @classmethod
    def _wal_is_for_the_new_file(cls, handle, wal_path):
        """Whether another program has already edited the metadata.db that replaced ours.

        It writes to the same WAL path, so a checkpoint from our connection
        would move its commits into the old file. They are its commits when
        they came from another connection and after the rename, which is what
        sets the new file's ctime.
        """
        version = handle.execute("PRAGMA calibre.data_version").fetchone()[0]
        if version != cls._catalog_data_version:
            try:
                st = os.stat(cls._metadata_db_path)
                if ((st.st_dev, st.st_ino) != cls._metadata_db_identity
                        and os.stat(wal_path).st_mtime_ns >= st.st_ctime_ns):
                    return True  # keep the old version, so the next check agrees
            except (OSError, TypeError):
                pass  # no library file or no WAL at the moment
            cls._catalog_data_version = version
        return False

    @classmethod
    def dispose(cls):
        # global session
        # Use lock to prevent concurrent dispose/reconnect operations
        with searches_stopped(closing=True), cls._reconnect_lock:
            binds = []
            for inst in cls.instances:
                # _peek_session, not `inst.session`: reading the property would
                # *create* a Session for this thread just so we could close it.
                old_session = inst._peek_session()
                inst.session = None
                if old_session:
                    try:
                        old_session.close()
                    except Exception:
                        pass
                    if old_session.bind:
                        binds.append(old_session.bind)
            # Before any connection closes: once it has, the checkpoint would
            # open metadata.db again and could read a swapped-in file.
            # Under gevent a wait blocks every request, so keep it short.
            if not cls._empty_catalog_wal(wait_ms=1000):
                log.warning("Could not empty the metadata.db write-ahead log before closing "
                            "the library: it is still in use")
            for bind in binds:
                try:
                    bind.dispose()
                except Exception:
                    pass

            for attr in list(Books.__dict__.keys()):
                if attr.startswith("custom_column_"):
                    setattr(Books, attr, None)

            for db_class in cc_classes.values():
                Base.metadata.remove(db_class.__table__)
            cc_classes.clear()

        for table in reversed(Base.metadata.sorted_tables):
            name = table.key
            if name.startswith("custom_column_") or name.startswith("books_custom_column_"):
                if table is not None:
                    Base.metadata.remove(table)

    def reconnect_db(self, config, app_db_path):
        """Reopen the library. False means it stayed open, see _reconnect."""
        return self._reconnect(config, app_db_path)

    @classmethod
    def _metadata_db_replaced(cls):
        """Whether metadata.db on disk is another file than the one we have open."""
        if not cls._metadata_db_path or cls._metadata_db_identity is None:
            return False
        try:
            st = os.stat(cls._metadata_db_path)
        except OSError:
            return True  # mid-swap: deleted, not yet recreated
        return (st.st_dev, st.st_ino) != cls._metadata_db_identity

    @classmethod
    def _reconnect(cls, config, app_db_path):
        # Use lock to ensure atomic reconnect operation
        with searches_stopped(closing=True), cls._reconnect_lock:
            if cls._metadata_db_replaced() and not cls._empty_catalog_wal(wait_ms=1000):
                # Opening the new file now would replay the old WAL over it.
                log.warning("metadata.db at %s was replaced on disk, but the previous file is still "
                            "in use; not reconnecting until it is free", cls._metadata_db_path)
                return False
            # Be resilient if database wasn't initialized yet
            try:
                cls.dispose()
            except Exception:
                # Ignore dispose errors during reconnect
                pass

            # engine is a class-level attribute that may be None before first setup
            try:
                if getattr(cls, 'engine', None) is not None:
                    cls.engine.dispose()
            except Exception:
                # Ignore engine dispose errors; we'll rebuild below
                pass

            # Rebuild engine/session factory and update config
            cls.setup_db(config.config_calibre_dir, app_db_path)
            cls.update_config(config)
            return True

    @classmethod
    def refresh_for_new_data(cls):
        """Release the read transaction on every CalibreDB instance.

        Used after external writers (calibredb add during ingest) commit
        new rows to metadata.db. Without this, the web app's SQLAlchemy
        session sits on a stale read snapshot and the new book stays
        invisible until the session's transaction ends. Calling
        expire_all() + rollback() ends the transaction without
        disposing the engine — the next query starts fresh and sees
        the latest committed data.

        Replaces the prior async TaskReconnectDatabase path which
        disposed the shared engine on a worker thread and raced with
        in-flight request greenlets (fork issue #192).

        Every instance is attempted. If any active session cannot be
        refreshed, raise after the sweep so callers never mistake a partial
        refresh for success.
        """
        failures = []
        with cls._reconnect_lock:
            for inst in list(cls.instances):
                try:
                    session = inst._peek_session()
                    if session is None:
                        continue
                except Exception as exc:
                    # Refresh every other instance before reporting failure to
                    # the caller. A partial refresh must not be reported as a
                    # success: request handlers need a defined failure path.
                    failures.append(exc)
                    continue

                session_failure = None
                try:
                    session.expire_all()
                except Exception as exc:
                    session_failure = exc
                try:
                    session.rollback()
                except Exception as exc:
                    if session_failure is None:
                        session_failure = exc
                if session_failure is not None:
                    failures.append(session_failure)

        if failures:
            raise RuntimeError(
                "Could not refresh {} Calibre database session(s)".format(
                    len(failures)
                )
            ) from failures[0]


def lcase(s):
    try:
        return unidecode.unidecode(s.lower())
    except Exception as ex:
        _log = logger.create()
        _log.error_or_exception(ex)
        return s.lower()


class Category:
    name = None
    id = None
    count = None
    rating = None

    def __init__(self, name, cat_id, rating=None):
        self.name = name
        self.id = cat_id
        self.rating = rating
        self.count = 1
