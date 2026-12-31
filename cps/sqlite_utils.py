# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Shared SQLite environment and copy helpers."""

import os
import shutil
import sqlite3
import threading
from pathlib import Path


_TRUTHY_ENV_VALUES = frozenset(("1", "true", "yes", "on"))
_ONCE_GUARD_LOCK = threading.Lock()
_ONCE_GUARD_KEYS = set()


def _claim_once(key):
    """Return True the first time ``key`` is claimed in this process."""
    with _ONCE_GUARD_LOCK:
        if key in _ONCE_GUARD_KEYS:
            return False
        _ONCE_GUARD_KEYS.add(key)
        return True


def reset_sqlite_once_guards():
    """Clear process-wide SQLite startup-once guards (intended for tests)."""
    with _ONCE_GUARD_LOCK:
        _ONCE_GUARD_KEYS.clear()


def environment_flag_enabled(name, environ=None):
    """Return whether an environment flag uses a supported truthy spelling."""
    source = os.environ if environ is None else environ
    return source.get(name, "").strip().lower() in _TRUTHY_ENV_VALUES


def network_share_mode_enabled(environ=None):
    """Parse the process-wide ``NETWORK_SHARE_MODE`` contract in one place."""
    return environment_flag_enabled("NETWORK_SHARE_MODE", environ)


def log_sqlite_modes(log):
    """Say once, when the web server starts, what the two database settings do.

    Every book import runs in a process of its own and opens both databases,
    so a line where they are opened came back with each book (#2082).
    """
    if not _claim_once("log_sqlite_modes"):
        return
    network_share = network_share_mode_enabled()
    if network_share:
        log.info(
            "NETWORK_SHARE_MODE is on: SQLite's WAL mode is off for every database, app.db "
            "included, because it is unsafe on network filesystems.")
    if environment_flag_enabled("DESKTOP_COMPAT_MODE"):
        log.info(
            "DESKTOP_COMPAT_MODE is on: each request opens its own database connection, so "
            "Calibre desktop can use the library between requests.")
        if not network_share:
            log.warning(
                "DESKTOP_COMPAT_MODE is on without NETWORK_SHARE_MODE. It should work on a "
                "local library, but that combination is untested.")


def ensure_delete_journal_mode_once(db_path, log, *, timeout=6.0):
    """Convert a SQLite database from WAL to DELETE mode at most once per process.

    Checks ``PRAGMA journal_mode`` first so databases already in ``delete`` mode
    skip conversion without taking a write lock. When conversion is needed,
    attempts once with a short timeout rather than a 10x1s sleep loop so
    repeated ``setup_db()`` calls and short-lived subprocesses do not block or
    spam warnings while another connection holds WAL (#2082).
    """
    if not db_path:
        return False
    resolved = os.path.normcase(
        os.path.realpath(os.path.abspath(os.fsdecode(os.fspath(db_path))))
    )
    if not os.path.exists(resolved) or not os.access(resolved, os.W_OK):
        return False
    if not _claim_once(("delete_journal_mode", resolved)):
        return True
    try:
        conn = sqlite3.connect(resolved, timeout=timeout)
        try:
            row = conn.execute("PRAGMA journal_mode").fetchone()
            current_mode = str(row[0]).lower() if row and row[0] is not None else ""
            if current_mode == "delete":
                return True
            row = conn.execute("PRAGMA journal_mode=DELETE").fetchone()
            mode = str(row[0]).lower() if row and row[0] is not None else ""
        finally:
            conn.close()
        if mode == "delete":
            return True
    except Exception:
        pass
    log.warning(
        "DESKTOP_COMPAT_MODE: could not convert %s to DELETE journal mode; "
        "WAL may still be active.",
        db_path,
    )
    return False


def copy_sqlite_database(source_path, destination_path, timeout=30, *, restore=False):
    """Copy a SQLite database transactionally, including committed WAL frames.

    SQLite's online backup API reads a consistent source snapshot even while
    other connections are writing it. It also writes an existing destination
    through SQLite's own transaction machinery, so a restore cannot combine a
    replacement main file with stale pages from the destination's ``-wal``.
    A newly-created destination is a self-contained database file; no source
    sidecar files need to be copied. Pass ``restore=True`` when the destination
    is the application's live database; its existing journal mode is retained.
    """
    source = os.path.abspath(os.fsdecode(os.fspath(source_path)))
    destination = os.path.abspath(os.fsdecode(os.fspath(destination_path)))
    if (
        os.path.normcase(os.path.realpath(source))
        == os.path.normcase(os.path.realpath(destination))
    ):
        raise ValueError("SQLite source and destination must be different files")

    destination_existed = os.path.exists(destination)
    source_uri = Path(source).as_uri() + "?mode=ro"
    with sqlite3.connect(source_uri, uri=True, timeout=timeout) as source_connection:
        with sqlite3.connect(destination, timeout=timeout) as destination_connection:
            destination_mode = destination_connection.execute(
                "PRAGMA journal_mode"
            ).fetchone()[0]
            source_connection.backup(destination_connection)
            # The backup copies page 1, including the source's persistent WAL
            # marker. A new backup file has no WAL sidecar by design, so make
            # it a portable rollback-journal database after all committed WAL
            # frames have landed in the main file. When replacing an existing
            # live database, retain its prior mode instead.
            requested_mode = (
                destination_mode if restore and destination_existed else "delete"
            )
            resulting_mode = destination_connection.execute(
                "PRAGMA journal_mode={}".format(requested_mode)
            ).fetchone()[0]
            if resulting_mode.lower() != requested_mode.lower():
                raise sqlite3.OperationalError(
                    "could not preserve destination journal mode {!r}".format(requested_mode)
                )

    if not restore:
        # SQLite may leave an empty shared-memory file behind after converting
        # the new snapshot from WAL to DELETE. A backup is deliberately one
        # portable file, and no other connection should have it open yet.
        for suffix in ("-wal", "-shm"):
            try:
                os.remove(destination + suffix)
            except FileNotFoundError:
                pass

    # Match copy2's useful metadata preservation without making a successful
    # database snapshot fail on filesystems that reject timestamp/mode changes.
    try:
        shutil.copystat(source, destination)
    except OSError:
        pass
