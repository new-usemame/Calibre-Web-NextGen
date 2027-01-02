# -*- coding: utf-8 -*-
# Calibre-Web-NextGen – fork of Calibre-Web-Automated
# SPDX-License-Identifier: GPL-3.0-or-later

"""Carry over highlights, bookmarks, ratings, reviews and KOReader app passwords
from an app.db that Calibre-Web-Automated 5.0 has used.

CWA 5 keeps those in tables of its own (``reader_annotation``, ``reader_review``,
``kosync_app_password``). This runs once on startup after CWNG's tables exist,
inside a single transaction, reading CWA 5's tables without modifying or dropping
them so switching back remains possible.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from . import constants, logger, ub
from .services import annotation_sync, app_passwords, reading_position
from .services.annotation_colors import to_storage_color
from .services.kobo_annotation_capture import (
    LexicalCaptureError,
    extract_updated_annotation_materializations,
)

log = logger.create()

DONE = "cwa5_carried_over"
_SOURCE_TABLES = frozenset(("reader_annotation", "reader_review", "kosync_app_password"))
# Werkzeug's check_password_hash rejects any hash without '$', so no password matches.
_UNMATCHABLE_PASSWORD_HASH = "!"
_NEXTGEN_BOOKMARK_RE = re.compile(r"^nextgen-bookmark-(\d+)$")


def _now(*, aware=False):
    now = datetime.now(timezone.utc)
    return now if aware else now.replace(tzinfo=None)


def _parse_dt(value, *, aware=False):
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc) if aware else dt
    utc = dt.astimezone(timezone.utc)
    return utc if aware else utc.replace(tzinfo=None)


def _ro_uri(path):
    return Path(path).resolve().as_uri() + "?mode=ro"


def _probe(app_db):
    """Cheap check before opening SQLAlchemy or metadata.db.

    Returns ``(present_cwa5_tables, config_calibre_dir)`` or ``None`` when
    there is nothing to carry over (already done or not a CWA 5 database).
    """
    if not app_db or str(app_db) == ":memory:" or not os.path.isfile(app_db):
        return None
    with closing(sqlite3.connect(_ro_uri(app_db), uri=True, timeout=30)) as con:
        names = {
            row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name IN ('cwa5_carried_over', 'reader_annotation', "
                "'reader_review', 'kosync_app_password')"
            )
        }
        if DONE in names or not (names & _SOURCE_TABLES):
            return None
        calibre_dir = None
        if con.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'settings'"
        ).fetchone():
            cols = {row[1] for row in con.execute('PRAGMA table_info("settings")')}
            if "config_calibre_dir" in cols:
                row = con.execute("SELECT config_calibre_dir FROM settings LIMIT 1").fetchone()
                calibre_dir = row[0] if row else None
        return names & _SOURCE_TABLES, calibre_dir


def _books(library_dir, config_calibre_dir):
    """``{book_id: uuid}`` from metadata.db, or ``None`` if the library can't be read."""
    for candidate in (library_dir, config_calibre_dir, constants.detected_calibre_library_dir):
        folder = candidate() if callable(candidate) else candidate
        if not folder:
            continue
        meta = os.path.join(folder, "metadata.db")
        if not os.path.isfile(meta):
            continue
        try:
            with closing(sqlite3.connect(_ro_uri(meta), uri=True, timeout=30)) as lib:
                return {bid: uuid for bid, uuid in lib.execute("SELECT id, uuid FROM books")}
        except (OSError, sqlite3.Error) as ex:
            log.warning("Could not read Calibre library at %s while carrying over CWA 5 data: %s",
                        meta, ex)
            return None
    return None


def _has_table(conn, name):
    return conn.execute(
        text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = :name"),
        {"name": name},
    ).fetchone() is not None


def _columns(conn, table):
    if not _has_table(conn, table):
        return set()
    return {row[1] for row in conn.execute(text(f'PRAGMA table_info("{table}")'))}


def _annotation_exists(session, user_id, book_id, annotation_id):
    return session.query(ub.Annotation.id).filter(
        ub.Annotation.user_id == user_id,
        ub.Annotation.book_id == book_id,
        ub.Annotation.annotation_id == annotation_id,
    ).first() is not None


def _copy_kobo_annotation(session, row, user_id, book_id, books, seen, now):
    raw_text = row.get("device_data")
    payload = None
    raw_record = None
    if isinstance(raw_text, str) and raw_text.strip():
        try:
            parsed = json.loads(raw_text)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            payload = parsed
            try:
                wrapped = b'{"updatedAnnotations":[' + raw_text.encode("utf-8") + b"]}"
                records = extract_updated_annotation_materializations(wrapped)
                if len(records) == 1:
                    raw_record = records[0]
            except LexicalCaptureError:
                raw_record = None

    source_id = (row.get("source_id") or "").strip()
    payload_id = (
        payload["id"].strip()
        if isinstance(payload, dict) and isinstance(payload.get("id"), str)
        else ""
    )
    client_id = (row.get("client_id") or "").strip()
    annotation_id = source_id or payload_id or client_id or f"cwa5-{row['id']}"

    key = (user_id, book_id, annotation_id)
    if key in seen or _annotation_exists(session, user_id, book_id, annotation_id):
        return 0

    created_at = _parse_dt(row.get("created")) or now
    if isinstance(payload, dict):
        upsert_payload = (
            payload if payload.get("id") == annotation_id else {**payload, "id": annotation_id}
        )
        book = SimpleNamespace(id=book_id, uuid=books.get(book_id))
        user = SimpleNamespace(id=user_id)
        ann = annotation_sync._upsert_annotation(session, upsert_payload, book, user)
        if ann is None:
            return 0
        if row.get("created"):
            ann.created_at = created_at
        if raw_record is not None and raw_record.annotation_id == ann.annotation_id:
            if annotation_sync._store_raw_materialization(session, ann, raw_record) is False:
                raise RuntimeError(f"Could not store Kobo materialization for {ann.annotation_id}")
        seen.add(key)
        return 1

    # Missing or unreadable device_data: keep the words so nothing is lost.
    updated_at = _parse_dt(row.get("updated")) or created_at
    cfi = (row.get("cfi") or "").strip()
    has_cfi = cfi.startswith("epubcfi(")
    session.add(ub.Annotation(
        user_id=user_id,
        book_id=book_id,
        annotation_id=annotation_id,
        source="kobo",
        annotation_type="dogear" if (row.get("kind") or "").lower() == "bookmark" else "highlight",
        highlighted_text=row.get("text") or None,
        note_text=row.get("note") or None,
        highlight_color=to_storage_color(row.get("color")),
        cfi_range=cfi if has_cfi else None,
        position_type="cfi" if has_cfi else "unanchored",
        hidden=False,
        created_at=created_at,
        server_modified_at=updated_at,
        last_synced=updated_at,
    ))
    seen.add(key)
    return 1


def _copy_bookmark(session, row, user_id, book_id, cfi, client_id, seen, now):
    match = _NEXTGEN_BOOKMARK_RE.match(client_id)
    if match and session.query(ub.PageBookmark.id).filter(
        ub.PageBookmark.id == int(match.group(1)),
        ub.PageBookmark.user_id == user_id,
        ub.PageBookmark.book_id == book_id,
    ).first() is not None:
        return 0
    key = (user_id, book_id, cfi)
    if key in seen or session.query(ub.PageBookmark.id).filter(
        ub.PageBookmark.user_id == user_id,
        ub.PageBookmark.book_id == book_id,
        ub.PageBookmark.cfi == cfi,
    ).first() is not None:
        return 0
    session.add(ub.PageBookmark(
        user_id=user_id,
        book_id=book_id,
        cfi=cfi,
        chapter=(row.get("chapter") or "").strip(),
        excerpt=(row.get("text") or "").strip(),
        percentage=reading_position.coerce_percentage(row.get("position")),
        created_at=_parse_dt(row.get("created")) or now,
    ))
    seen.add(key)
    return 1


def _copy_other_annotation(session, row, user_id, book_id, source, kind, cfi, client_id, seen, now):
    annotation_id = client_id or f"cwa5-{row['id']}"
    key = (user_id, book_id, annotation_id)
    if key in seen or _annotation_exists(session, user_id, book_id, annotation_id):
        return 0

    pos0 = (row.get("pos0") or "").strip()
    pos1 = (row.get("pos1") or "").strip()
    fmt = (row.get("format") or "").strip().upper()
    format_cfi = (row.get("format_cfi") or "").strip()
    text_val = row.get("text") or None
    note_val = row.get("note") or None
    created_at = _parse_dt(row.get("created")) or now
    updated_at = _parse_dt(row.get("updated")) or created_at

    fields = dict(
        user_id=user_id,
        book_id=book_id,
        annotation_id=annotation_id,
        highlighted_text=text_val,
        note_text=note_val,
        highlight_color=to_storage_color(row.get("color")),
        hidden=False,
        created_at=created_at,
        server_modified_at=updated_at,
        last_synced=updated_at,
    )

    if source == "koreader_export":
        fields.update(
            source="koreader",
            position_type="unanchored",
            annotation_type="highlight" if text_val else "note",
        )
    elif pos0:
        fields.update(
            source="koreader",
            position_type="koreader_xpointer",
            start_xpointer=pos0,
            end_xpointer=pos1 or pos0,
            cfi_range=cfi if cfi.startswith("epubcfi(") else None,
            annotation_type="dogear" if kind == "bookmark" else "highlight",
        )
    elif cfi.startswith("epubcfi(") or (fmt == "EPUB" and format_cfi.startswith("epubcfi(")):
        fields.update(
            source="webreader",
            position_type="cfi",
            cfi_range=cfi if cfi.startswith("epubcfi(") else format_cfi,
            start_container_path="cfi",
            start_container_child_index=-99,
            start_offset=0,
            end_container_path="cfi",
            end_container_child_index=-99,
            end_offset=0,
            annotation_type="highlight",
        )
    else:
        # CWNG's cfi_range is EPUB-only and cannot name another format (e.g. AZW3/KEPUB),
        # so format_cfi highlights and unplaced rows stay unanchored rather than misplacing.
        if kind == "bookmark" and not text_val and not note_val:
            return 0
        fields.update(
            source="koreader" if source == "koreader" else "webreader",
            position_type="unanchored",
            annotation_type="highlight" if text_val else "note",
        )

    session.add(ub.Annotation(**fields))
    seen.add(key)
    return 1


def _annotations(session, conn, books):
    cols = _columns(conn, "reader_annotation")
    if not {"id", "user_id", "book_id"} <= cols:
        return 0, 0
    rows = conn.execute(text("SELECT * FROM reader_annotation ORDER BY id")).mappings().all()
    if not rows:
        return 0, 0
    now = _now()
    users = {row[0] for row in conn.execute(text("SELECT id FROM user"))}
    highlights = 0
    bookmarks = 0
    seen_annotations = set()
    seen_bookmarks = set()
    for raw_row in rows:
        row = dict(raw_row)
        if row.get("deleted") not in (None, ""):
            continue
        user_id = row.get("user_id")
        book_id = row.get("book_id")
        # The id of a book that has left the library can come back for another one.
        if user_id not in users or book_id not in books:
            continue
        source = (row.get("source") or "").strip().lower()
        kind = (row.get("kind") or "highlight").strip().lower()
        cfi = (row.get("cfi") or "").strip()
        client_id = (row.get("client_id") or "").strip()
        if source == "kobo":
            highlights += _copy_kobo_annotation(
                session, row, user_id, book_id, books, seen_annotations, now,
            )
        elif kind == "bookmark" and cfi.startswith("epubcfi("):
            bookmarks += _copy_bookmark(
                session, row, user_id, book_id, cfi, client_id, seen_bookmarks, now,
            )
        else:
            highlights += _copy_other_annotation(
                session, row, user_id, book_id, source, kind, cfi, client_id,
                seen_annotations, now,
            )
    return highlights, bookmarks


def _user_rating_sharing(conn):
    cols = _columns(conn, "user")
    if "id" not in cols:
        return {}
    if "view_settings" not in cols:
        return {row[0]: False for row in conn.execute(text("SELECT id FROM user"))}
    sharing = {}
    for user_id, raw in conn.execute(text("SELECT id, view_settings FROM user")):
        try:
            prefs = (json.loads(raw or "{}") or {}).get("preferences")
            sharing[user_id] = isinstance(prefs, dict) and prefs.get("share_book_ratings") is True
        except (TypeError, ValueError):
            sharing[user_id] = False
    return sharing


def _reviews(session, conn, books):
    cols = _columns(conn, "reader_review")
    if not {"user_id", "book_id", "book_uuid"} <= cols:
        return 0, 0
    rows = conn.execute(text("SELECT * FROM reader_review")).mappings().all()
    if not rows:
        return 0, 0
    sharing = _user_rating_sharing(conn)
    now = _now(aware=True)
    ratings_count = 0
    reviews_count = 0
    seen_ratings = set()
    seen_reviews = set()
    for raw_row in rows:
        row = dict(raw_row)
        user_id = row.get("user_id")
        book_id = row.get("book_id")
        book_uuid = row.get("book_uuid")
        if user_id not in sharing or not book_id or not book_uuid:
            continue
        if books.get(book_id) != book_uuid:
            continue
        updated = _parse_dt(row.get("updated"), aware=True) or now
        key = (user_id, book_id)

        # In CWNG, share_book_ratings exposes every positive BookRating on the account,
        # so an unshared CWA 5 rating must not be copied onto a sharing account.
        rating = row.get("rating")
        shared = bool(row.get("shared"))
        if (isinstance(rating, int) and not isinstance(rating, bool)
                and 1 <= rating <= 10
                and (shared or not sharing[user_id])
                and key not in seen_ratings
                and session.query(ub.BookRating.id).filter(
                    ub.BookRating.user_id == user_id,
                    ub.BookRating.book_id == book_id,
                ).first() is None):
            session.add(ub.BookRating(
                user_id=user_id, book_id=book_id, rating=rating, updated_at=updated,
            ))
            seen_ratings.add(key)
            ratings_count += 1

        # BookReview is always private in CWNG.
        review_text = row.get("text")
        if (isinstance(review_text, str) and review_text.strip()
                and key not in seen_reviews
                and session.query(ub.BookReview.id).filter(
                    ub.BookReview.user_id == user_id,
                    ub.BookReview.book_id == book_id,
                ).first() is None):
            session.add(ub.BookReview(
                user_id=user_id, book_id=book_id, text=review_text.strip(),
                created_at=updated, updated_at=updated,
            ))
            seen_reviews.add(key)
            reviews_count += 1
    return ratings_count, reviews_count


def _app_passwords(session, conn):
    cols = _columns(conn, "kosync_app_password")
    if not {"user_id", "key_hash"} <= cols:
        return 0
    rows = conn.execute(text("SELECT * FROM kosync_app_password ORDER BY id")).mappings().all()
    if not rows:
        return 0
    now = _now()
    count = 0
    seen = set()
    for raw_row in rows:
        row = dict(raw_row)
        user_id = row.get("user_id")
        key_hash = (row.get("key_hash") or "").strip().lower()
        if not user_id or not key_hash:
            continue
        key = (user_id, key_hash)
        if key in seen or session.query(ub.UserAppPassword.id).filter(
            ub.UserAppPassword.user_id == user_id,
            ub.UserAppPassword.kosync_key_digest == key_hash,
        ).first() is not None:
            continue
        session.add(ub.UserAppPassword(
            user_id=user_id,
            label=app_passwords.clip_label(row.get("name")) or "KOReader",
            password_hash=_UNMATCHABLE_PASSWORD_HASH,
            token_digest=None,
            kosync_key_digest=key_hash,
            created_at=_parse_dt(row.get("created")) or now,
            last_used_at=_parse_dt(row.get("last_used")),
            revoked=False,
        ))
        seen.add(key)
        count += 1
    return count


def _copy(session, conn, books):
    highlights, bookmarks = _annotations(session, conn, books)
    ratings, reviews = _reviews(session, conn, books)
    passwords = _app_passwords(session, conn)
    return highlights, bookmarks, ratings, reviews, passwords


def carry_over(app_db, *, library_dir=None):
    """Copy CWA 5's highlights, bookmarks, reviews and KOReader app passwords
    into CWNG's tables, once. Never raises: without it CWNG still starts."""
    try:
        found = _probe(app_db)
        if found is None:
            return
        _tables, config_calibre_dir = found
        books = _books(library_dir, config_calibre_dir)
        if books is None:
            log.warning(
                "This app.db comes from Calibre-Web-Automated 5. Its highlights, "
                "bookmarks, reviews and passwords will be carried over once the "
                "Calibre library can be read."
            )
            return
        log.info(
            "This app.db comes from Calibre-Web-Automated 5: carrying over "
            "highlights, bookmarks, reviews and KOReader app passwords"
        )
        # isolation_level=None keeps CREATE TABLE inside our BEGIN IMMEDIATE
        # transaction so an error rolls back the mark table too.
        engine = create_engine(
            f"sqlite:///{app_db}",
            connect_args={"timeout": 30, "isolation_level": None},
        )
        try:
            session = sessionmaker(bind=engine)()
            try:
                conn = session.connection()
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                try:
                    if _has_table(conn, DONE):
                        conn.exec_driver_sql("ROLLBACK")
                        return
                    highlights, bookmarks, ratings, reviews, passwords = _copy(
                        session, conn, books,
                    )
                    conn.exec_driver_sql(f"CREATE TABLE {DONE} (at TEXT NOT NULL)")
                    conn.exec_driver_sql(
                        f"INSERT INTO {DONE} VALUES (?)", (_now().isoformat(),)
                    )
                    session.flush()
                    conn.exec_driver_sql("COMMIT")
                except Exception:
                    session.rollback()
                    if conn.connection.driver_connection.in_transaction:
                        conn.exec_driver_sql("ROLLBACK")
                    raise
            finally:
                session.close()
        finally:
            engine.dispose()
        log.info("From CWA 5: %d highlights", highlights)
        log.info("From CWA 5: %d bookmarks", bookmarks)
        log.info("From CWA 5: %d ratings and %d reviews", ratings, reviews)
        log.info("From CWA 5: %d KOReader app passwords", passwords)
    except Exception as ex:
        log.error(
            "Could not carry over Calibre-Web-Automated 5 data, trying again "
            "at the next start: %s", ex, exc_info=True,
        )
