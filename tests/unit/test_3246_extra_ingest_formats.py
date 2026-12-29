# SPDX-License-Identifier: GPL-3.0-or-later
"""An admin can have the ingest folder take extra file extensions as they are (#3246)."""

import sqlite3

import pytest

from cps.services.ingest_extra_formats import EXTRA_FORMATS_SETTING, parse_extra_formats
from tests.unit.test_2802_ingest_results import ingest_processor, world  # noqa: F401 - fixtures
from tests.unit.test_ingest_startup_sweep_1360 import harness  # noqa: F401 - fixture

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("typed, accepted, refused", [
    ("", [], []),
    (".Physical, *.print;printed  physical", ["physical", "print", "printed"], []),
    ("tar.gz, part, json, physical, a'b", ["physical"], ["tar.gz", "part", "json", "a'b"]),
])
def test_what_an_admin_types_becomes_a_clean_list(typed, accepted, refused):
    assert parse_extra_formats(typed) == (accepted, refused)


def test_the_saved_list_survives_the_settings_database(temp_cwa_db):
    assert temp_cwa_db.get_cwa_settings()[EXTRA_FORMATS_SETTING] == ""
    temp_cwa_db.update_cwa_settings({EXTRA_FORMATS_SETTING: "physical,print"})
    assert temp_cwa_db.get_cwa_settings()[EXTRA_FORMATS_SETTING] == "physical,print"


def test_the_watcher_takes_an_added_extension_without_a_restart(harness, tmp_path):  # noqa: F811
    with sqlite3.connect(tmp_path / "cwa.db") as con:
        con.execute("CREATE TABLE cwa_settings (auto_ingest_extra_formats TEXT, auto_ingest_unpack_archives INT)")
        con.execute("INSERT INTO cwa_settings VALUES ('', 0)")
    for name in ("before.print", "Bras Cubas.PRINT", "blueprint", "notes.blueprint", "plain.epub"):
        (harness.watch / name).write_bytes(b"book")

    processed = harness(f"""
        CWA_CONFIG_DIR="{tmp_path}"
        handle_event "$WATCH_FOLDER/before.print" CLOSE_WRITE
        sqlite3 "{tmp_path}/cwa.db" "UPDATE cwa_settings SET auto_ingest_extra_formats='physical,print'"
        for name in "Bras Cubas.PRINT" blueprint notes.blueprint plain.epub; do
            handle_event "$WATCH_FOLDER/$name" CLOSE_WRITE
        done
    """)

    assert processed == [str(harness.watch / name) for name in ("Bras Cubas.PRINT", "plain.epub")]


@pytest.mark.parametrize("extra, imported", [(["physical"], True), ([], False)])
def test_the_importer_adds_a_listed_extension_unconverted(world, extra, imported):  # noqa: F811
    added = []
    world.is_target_format = world.can_convert = False
    world.auto_convert_on = True
    world.input_format = "physical"
    world.extra_formats = extra
    world.add_book_to_library = added.append

    world.run()

    assert added == ([str(world.source)] if imported else [])
    assert [row["result"] for row in world.db.results] == ([] if imported else ["failed"])
