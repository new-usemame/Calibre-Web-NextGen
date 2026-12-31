# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for #2082: stop repeated DESKTOP_COMPAT_MODE loops and WAL warnings."""

from __future__ import annotations

from contextlib import closing
import os
import sqlite3
import time

import pytest

from cps import db
from cps.sqlite_utils import reset_sqlite_once_guards
from tests.unit.test_2291_replaced_metadata_db_reconnects import library  # noqa: F401

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _reset_once_guards():
    reset_sqlite_once_guards()
    yield
    reset_sqlite_once_guards()


def _capture_warnings(monkeypatch):
    warnings = []
    monkeypatch.setattr(db.log, "warning", lambda msg, *args: warnings.append(msg % args if args else msg))
    return warnings


@pytest.mark.parametrize(
    "env_flags",
    [
        {"NETWORK_SHARE_MODE": "true"},
        {"DESKTOP_COMPAT_MODE": "true"},
        {"NETWORK_SHARE_MODE": "true", "DESKTOP_COMPAT_MODE": "true"},
    ],
)
def test_repeated_setup_and_check_emit_no_repeated_warnings(library, monkeypatch, env_flags):
    lib, app_db, _cdb = library
    for key, value in env_flags.items():
        monkeypatch.setenv(key, value)

    # Hold app.db open in WAL mode when both flags are set so conversion fails
    # on first attempt and we verify subsequent calls emit zero repeats.
    holder = None
    if env_flags.get("NETWORK_SHARE_MODE") and env_flags.get("DESKTOP_COMPAT_MODE"):
        holder = sqlite3.connect(app_db)
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("CREATE TABLE IF NOT EXISTS probe (x INT)")
        holder.commit()
        holder.execute("SELECT * FROM probe").fetchall()

    warnings = _capture_warnings(monkeypatch)
    try:
        per_call_warnings = []
        for _ in range(3):
            before = len(warnings)
            db.CalibreDB.setup_db(lib, app_db)
            valid, _changed = db.CalibreDB.check_valid_db(lib, app_db, "test-library")
            assert valid is True
            per_call_warnings.append(warnings[before:])
    finally:
        if holder is not None:
            holder.close()

    assert not any("WAL mode disabled" in msg for msg in warnings)
    assert per_call_warnings[1] == []
    assert per_call_warnings[2] == []
    delete_warnings = [msg for msg in warnings if "could not convert" in msg]
    assert len(delete_warnings) <= 1


def test_readonly_metadata_db_still_warns(library, monkeypatch):
    lib, app_db, _cdb = library
    metadata_path = os.path.join(lib, "metadata.db")
    real_access = os.access
    monkeypatch.setattr(
        db.os,
        "access",
        lambda path, mode: False if os.path.abspath(path) == os.path.abspath(metadata_path) and mode == os.W_OK else real_access(path, mode),
    )

    warnings = _capture_warnings(monkeypatch)
    valid, _changed = db.CalibreDB.check_valid_db(lib, app_db, "test-library")
    assert valid is True
    db.CalibreDB.setup_db(lib, app_db)

    readonly_warnings = [
        msg for msg in warnings
        if "WAL mode disabled for calibre/app_settings (metadata.db not writable)" in msg
    ]
    assert len(readonly_warnings) == 2


def test_second_calibre_db_does_not_sleep_when_app_db_held_open(library, monkeypatch):
    lib, app_db, _cdb = library
    monkeypatch.setenv("NETWORK_SHARE_MODE", "true")
    monkeypatch.setenv("DESKTOP_COMPAT_MODE", "true")

    metadata_path = os.path.join(lib, "metadata.db")
    db.CalibreDB.dispose()
    if db.CalibreDB.engine is not None:
        db.CalibreDB.engine.dispose()
    with closing(sqlite3.connect(metadata_path)) as con:
        con.execute("PRAGMA journal_mode=WAL")

    holder = sqlite3.connect(app_db)
    holder.execute("PRAGMA journal_mode=WAL")
    holder.execute("CREATE TABLE IF NOT EXISTS probe (x INT)")
    holder.commit()
    holder.execute("SELECT * FROM probe").fetchall()

    try:
        started = time.monotonic()
        db.CalibreDB.setup_db(lib, app_db)
        second = db.CalibreDB(expire_on_commit=False, init=True)
        second.ensure_session()
        db.CalibreDB.setup_db(lib, app_db)
        elapsed = time.monotonic() - started
    finally:
        holder.close()

    assert elapsed < 2.0, f"setup_db blocked for {elapsed:.2f}s while app.db was held open"
    with closing(sqlite3.connect(metadata_path)) as con:
        assert con.execute("PRAGMA journal_mode").fetchone()[0].lower() == "delete"
