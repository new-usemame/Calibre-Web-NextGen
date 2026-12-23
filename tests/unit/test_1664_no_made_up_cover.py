# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Which imports let Calibre make up a cover for a book that has none (#1664)."""

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import ingest_processor  # noqa: E402


def _app_db(path, **settings):
    with sqlite3.connect(path) as connection:
        columns = {"config_cover_generator_auto_enabled": 0, "config_cover_generator_default_preset": "classic", **settings}
        connection.execute("CREATE TABLE settings (%s)" % ", ".join(columns))
        connection.execute("INSERT INTO settings VALUES (%s)" % ", ".join("?" * len(columns)), tuple(columns.values()))


def _commands(tmp_path, monkeypatch, target="epub"):
    """What the import hands to the converter and to the Calibre helper."""
    processor = object.__new__(ingest_processor.NewBookProcessor)
    source = tmp_path / "Notes.txt"
    source.write_text("Hello.")
    processor.filepath, processor.filename = str(source), source.name
    processor.original_filename = source.name
    processor.input_format, processor.target_format = "txt", target
    processor.tmp_conversion_dir = str(tmp_path) + "/"
    processor.library_dir, processor.calibre_env = str(tmp_path), {}
    processor.cwa_settings = {"auto_backup_conversions": False, "auto_ingest_automerge": "ignore"}
    processor.db = type("Stats", (), {"conversion_add_entry": lambda *a, **k: None})()
    converter = []
    monkeypatch.setattr(ingest_processor, "_run_converter_streaming", lambda command, **_: converter.extend(command))
    assert processor.convert_book()[0]
    helper = processor._calibre_transaction_command(source, source, "a", "b", {}, "import")
    return "--no-default-epub-cover" in converter, "--no-made-up-cover" in helper


@pytest.mark.parametrize("settings, left_bare", [
    ({}, False),                                                        # not migrated yet
    ({"config_import_no_made_up_covers": None}, False),
    ({"config_import_no_made_up_covers": 1}, True),
    # A designed cover needs the book to arrive without one.
    ({"config_cover_generator_auto_enabled": 1}, True),
])
def test_the_settings_decide_whether_calibre_may_make_up_a_cover(tmp_path, monkeypatch, settings, left_bare):
    database = tmp_path / "app.db"
    _app_db(database, **settings)
    monkeypatch.setattr(ingest_processor.app_paths, "app_db_path", lambda: database)
    assert _commands(tmp_path, monkeypatch) == (left_bare, left_bare)


def test_only_a_conversion_to_epub_knows_the_option(tmp_path, monkeypatch):
    """ebook-convert stops with an error on an option its output format lacks."""
    database = tmp_path / "app.db"
    _app_db(database, config_import_no_made_up_covers=1)
    monkeypatch.setattr(ingest_processor.app_paths, "app_db_path", lambda: database)
    assert _commands(tmp_path, monkeypatch, target="azw3") == (False, True)
